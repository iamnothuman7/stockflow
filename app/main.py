"""API FastAPI e entrega de ativos locais; domínio mantido em service.py."""
import os
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Annotated, Literal

from fastapi import FastAPI, Path as ApiPath, Query, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from starlette.exceptions import HTTPException
from starlette.middleware.trustedhost import TrustedHostMiddleware

from .database import Database
from .errors import InventoryError
from .schemas import (
    ErrorResponse, MovementCreate, MovementPage, MovementResult,
    Product, ProductCreate, ProductPage, ProductUpdate, Summary, MAX_DATABASE_ID,
)
from .service import InventoryService

PROJECT_ROOT = Path(__file__).resolve().parent.parent
STATIC_ROOT = Path(__file__).with_name("static")
ERRORS = {
    404: {"model": ErrorResponse, "description": "Produto inexistente."},
    409: {"model": ErrorResponse, "description": "Conflito de SKU, saldo ou idempotência."},
    422: {"model": ErrorResponse, "description": "Dados inválidos."},
    503: {"model": ErrorResponse, "description": "Banco temporariamente ocupado."},
}


def default_database_path():
    return Path(os.environ.get("STOCKFLOW_DB_PATH", PROJECT_ROOT / "data" / "stockflow.sqlite3"))


def error_response(code, message, status, **extra):
    return JSONResponse(
        status_code=status, content={"error": {"code": code, "message": message, **extra}}
    )


def field_error_message(error):
    translations = {
        "int_type": "Informe um número inteiro, sem casas decimais.",
        "int_parsing": "Informe um número inteiro válido.",
        "extra_forbidden": "Este campo não é permitido.",
        "missing": "Campo obrigatório.",
        "string_type": "Informe um texto.",
        "string_pattern_mismatch": "Formato inválido.",
        "literal_error": "Selecione uma das opções permitidas.",
        "uuid_parsing": "Informe um identificador UUID válido.",
    }
    kind = error["type"]
    context = error.get("ctx", {})
    if kind == "greater_than_equal":
        return f"O valor mínimo é {context['ge']}."
    if kind == "less_than_equal":
        return f"O valor máximo é {context['le']}."
    if kind == "string_too_short":
        return f"Use pelo menos {context['min_length']} caracteres."
    if kind == "string_too_long":
        return f"Use no máximo {context['max_length']} caracteres."
    return translations.get(kind, error["msg"].removeprefix("Value error, "))


def create_app(database_path=None):
    database = Database(database_path or default_database_path())
    service = InventoryService(database)

    @asynccontextmanager
    async def lifespan(application):
        database.initialize()
        yield

    application = FastAPI(
        title="StockFlow API",
        version="1.0.0",
        description=(
            "Demonstração local de estoque. Sem autenticação: execute apenas em localhost. "
            "Preços unitários são inteiros em centavos; o total agregado de centavos é "
            "serializado como texto decimal para preservar precisão."
        ),
        docs_url=None,
        redoc_url=None,
        openapi_url="/api/openapi.json",
        lifespan=lifespan,
    )
    application.state.inventory = service
    application.state.database = database

    @application.middleware("http")
    async def local_request_boundaries(request: Request, call_next):
        response = None
        if request.url.path.startswith("/api/") and request.method in {"POST", "PATCH", "PUT", "DELETE"}:
            origin = request.headers.get("origin")
            expected_origin = f"{request.url.scheme}://{request.headers.get('host', '')}"
            if (origin and origin != expected_origin) or request.headers.get("sec-fetch-site") == "cross-site":
                response = error_response("origin_rejected", "Origem da solicitação não permitida.", 403)
            elif request.headers.get("content-type", "").split(";")[0].strip() != "application/json":
                response = error_response("json_required", "Envie o corpo como application/json.", 415)
        if response is None:
            response = await call_next(request)
        response.headers["Content-Security-Policy"] = (
            "default-src 'self'; script-src 'self'; style-src 'self'; "
            "connect-src 'self'; img-src 'self' data:; object-src 'none'; "
            "base-uri 'self'; frame-ancestors 'none'; form-action 'self'"
        )
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["Referrer-Policy"] = "no-referrer"
        response.headers["Cache-Control"] = "no-store"
        return response

    application.add_middleware(
        TrustedHostMiddleware, allowed_hosts=["localhost", "127.0.0.1"]
    )

    @application.exception_handler(InventoryError)
    async def inventory_error(request, exc):
        response = error_response(exc.code, exc.message, exc.status)
        if exc.status == 503:
            response.headers["Retry-After"] = "1"
        return response

    @application.exception_handler(RequestValidationError)
    async def validation_error(request, exc):
        fields = [
            {
                "field": ".".join(str(part) for part in error["loc"] if part not in ("body", "query")),
                "message": field_error_message(error),
            }
            for error in exc.errors()
        ]
        return error_response("validation_error", "Revise os campos informados.", 422, fields=fields)

    @application.exception_handler(HTTPException)
    async def http_error(request, exc):
        return error_response(
            "http_error",
            "Recurso não encontrado." if exc.status_code == 404 else "Solicitação não permitida.",
            exc.status_code,
        )

    @application.get("/", include_in_schema=False)
    def dashboard():
        return FileResponse(STATIC_ROOT / "index.html")

    @application.get("/api-docs", include_in_schema=False)
    def api_documentation():
        return FileResponse(STATIC_ROOT / "api-docs.html")

    @application.get("/api/health", tags=["Operação"], summary="Verificar leitura do banco")
    def health():
        with database.transaction() as connection:
            connection.execute("SELECT 1").fetchone()
        return {"status": "ok", "version": "1.0.0"}

    @application.get("/api/summary", response_model=Summary, tags=["Estoque"], summary="Resumo consistente do estoque")
    def summary():
        return service.summary()

    @application.get(
        "/api/products", response_model=ProductPage, tags=["Produtos"],
        responses={422: ERRORS[422]}, summary="Buscar e filtrar produtos",
    )
    def products(
        q: Annotated[str, Query(max_length=80)] = "",
        stock: Literal["all", "low", "zero"] = "all",
        page: Annotated[int, Query(ge=1)] = 1,
        page_size: Annotated[int, Query(ge=1, le=100)] = 12,
    ):
        """Filtro low inclui produtos zerados; páginas além do fim usam a última página."""
        return service.list_products(q=q, stock=stock, page=page, page_size=page_size)

    @application.post(
        "/api/products", response_model=Product, status_code=201,
        tags=["Produtos"], responses=ERRORS, summary="Cadastrar produto com saldo zero",
    )
    def create_product(data: ProductCreate):
        """SKU é normalizado para maiúsculas e não pode ser reutilizado."""
        return service.create_product(data)

    @application.get(
        "/api/products/{product_id}", response_model=Product,
        tags=["Produtos"], responses=ERRORS, summary="Consultar um produto",
    )
    def product(product_id: Annotated[int, ApiPath(gt=0, le=MAX_DATABASE_ID)]):
        return service.get_product(product_id)

    @application.patch(
        "/api/products/{product_id}", response_model=Product,
        tags=["Produtos"], responses=ERRORS, summary="Editar metadados do produto",
    )
    def update_product(product_id: Annotated[int, ApiPath(gt=0, le=MAX_DATABASE_ID)], data: ProductUpdate):
        """Não permite editar SKU ou saldo. Movimentos anteriores preservam seu preço unitário."""
        return service.update_product(product_id, data)

    @application.get(
        "/api/movements", response_model=MovementPage,
        tags=["Movimentos"], responses=ERRORS, summary="Consultar histórico de entradas e saídas",
    )
    def movements(
        product_id: Annotated[int | None, Query(gt=0, le=MAX_DATABASE_ID)] = None,
        kind: Literal["in", "out"] | None = None,
        page: Annotated[int, Query(ge=1)] = 1,
        page_size: Annotated[int, Query(ge=1, le=100)] = 8,
    ):
        return service.list_movements(product_id=product_id, kind=kind, page=page, page_size=page_size)

    @application.post(
        "/api/movements", response_model=MovementResult, status_code=201,
        tags=["Movimentos"], responses={**ERRORS, 200: {"model": MovementResult, "description": "Reenvio idêntico."}},
        summary="Movimentar estoque de forma atômica",
    )
    def create_movement(data: MovementCreate, response: Response):
        """O mesmo UUID e corpo retorna o movimento anterior; UUID com outro corpo gera 409."""
        result = service.move(data)
        if result["replayed"]:
            response.status_code = 200
        return result

    application.mount("/assets", StaticFiles(directory=STATIC_ROOT, check_dir=False), name="assets")
    return application


app = create_app()
