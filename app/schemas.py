"""Contratos de entrada e saída; dinheiro unitário usa inteiros em centavos."""
from typing import Annotated, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

MAX_DATABASE_ID = 9_223_372_036_854_775_807
Cents = Annotated[int, Field(strict=True, ge=0, le=100_000_000)]
StockLevel = Annotated[int, Field(strict=True, ge=0, le=1_000_000)]
Name = Annotated[str, Field(strict=True, min_length=2, max_length=100)]


class InputModel(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class ProductCreate(InputModel):
    sku: Annotated[
        str, Field(strict=True, min_length=2, max_length=32, pattern=r"^[A-Z0-9][A-Z0-9._-]+$")
    ]
    name: Name
    unit_price_cents: Cents
    min_stock: StockLevel = 0

    @field_validator("sku", mode="before")
    @classmethod
    def normalize_sku(cls, value):
        return value.strip().upper() if isinstance(value, str) else value


class ProductUpdate(InputModel):
    name: Name | None = None
    unit_price_cents: Cents | None = None
    min_stock: StockLevel | None = None

    @model_validator(mode="after")
    def require_real_changes(self):
        if not self.model_fields_set:
            raise ValueError("Informe ao menos um campo para atualizar.")
        if any(getattr(self, key) is None for key in self.model_fields_set):
            raise ValueError("Os campos informados não podem ser nulos.")
        return self


class MovementCreate(InputModel):
    request_id: UUID = Field(description="UUID único da operação, reutilizado em reenvios.")
    product_id: Annotated[int, Field(strict=True, gt=0, le=MAX_DATABASE_ID)]
    kind: Literal["in", "out"]
    quantity: Annotated[int, Field(strict=True, ge=1, le=1_000_000)]
    note: Annotated[str, Field(strict=True, max_length=500)] = ""


class Product(BaseModel):
    id: int
    sku: str
    name: str
    unit_price_cents: int
    min_stock: int
    stock: int
    stock_status: Literal["zero", "low", "ok"]
    created_at: str
    updated_at: str


class Movement(BaseModel):
    id: int
    request_id: str
    product_id: int
    sku: str
    product_name: str
    kind: Literal["in", "out"]
    quantity: int
    unit_price_cents: int
    balance_after: int
    note: str
    created_at: str


class Page(BaseModel):
    total: int
    page: int
    page_size: int
    pages: int


class ProductPage(Page):
    items: list[Product]


class MovementPage(Page):
    items: list[Movement]


class MovementResult(BaseModel):
    movement: Movement
    replayed: bool


class Summary(BaseModel):
    product_count: int
    total_units: int
    low_stock_count: int
    inventory_value_cents: str = Field(
        pattern=r"^[0-9]+$",
        description="Total inteiro em centavos, serializado como texto para preservar precisão no JavaScript.",
    )
    movement_count: int


class ErrorDetail(BaseModel):
    code: str
    message: str
    fields: list[dict[str, str]] | None = None


class ErrorResponse(BaseModel):
    error: ErrorDetail
