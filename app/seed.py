"""Exemplos fictícios, somente quando o banco ainda está vazio."""
from uuid import uuid4

from .database import Database
from .main import default_database_path
from .schemas import MovementCreate, ProductCreate
from .service import InventoryService


def seed(database_path=None):
    database = Database(database_path or default_database_path())
    database.initialize()
    inventory = InventoryService(database)
    if inventory.summary()["product_count"]:
        return 0
    examples = [
        ("DEMO-CAD", "Caderno de planejamento", 2490, 8, 32, 5),
        ("DEMO-CAN", "Caneta técnica", 850, 12, 18, 9),
        ("DEMO-CAB", "Cabo de teste USB", 3290, 5, 10, 10),
        ("DEMO-SUP", "Suporte de mesa", 8990, 3, 7, 1),
        ("DEMO-ORG", "Organizador modular", 4590, 4, 12, 2),
        ("DEMO-ETQ", "Etiquetas de identificação", 1590, 6, 15, 3),
    ]
    for sku, name, cents, minimum, incoming, outgoing in examples:
        product = inventory.create_product(ProductCreate(
            sku=sku, name=name, unit_price_cents=cents, min_stock=minimum
        ))
        for kind, quantity in (("in", incoming), ("out", outgoing)):
            inventory.move(MovementCreate(
                request_id=uuid4(), product_id=product["id"], kind=kind,
                quantity=quantity, note="Movimentação fictícia de demonstração."
            ))
    return len(examples)


if __name__ == "__main__":
    count = seed()
    print(f"{count} produtos fictícios adicionados." if count else "Banco já possui produtos; nenhum exemplo foi adicionado.")
