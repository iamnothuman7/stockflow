"""Conexões curtas e transações explícitas, sem conexões globais compartilhadas."""
import sqlite3
from contextlib import contextmanager
from pathlib import Path

from .errors import InventoryError


class Database:
    def __init__(self, path: str | Path, timeout: float = 5.0):
        self.path = Path(path)
        self.timeout = timeout

    def connect(self):
        connection = sqlite3.connect(
            self.path, timeout=self.timeout, isolation_level=None
        )
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA foreign_keys = ON")
        return connection

    def initialize(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        connection = self.connect()
        try:
            version = connection.execute("PRAGMA user_version").fetchone()[0]
            if version not in (0, 1):
                raise RuntimeError("Versão do banco não suportada por esta aplicação.")
            connection.execute("PRAGMA journal_mode = WAL")
            if version == 0:
                schema = Path(__file__).with_name("schema.sql").read_text()
                connection.executescript(
                    "BEGIN IMMEDIATE;\n" + schema + "\nPRAGMA user_version = 1;\nCOMMIT;"
                )
        finally:
            connection.close()

    @contextmanager
    def transaction(self, *, write=False):
        connection = self.connect()
        try:
            connection.execute("BEGIN IMMEDIATE" if write else "BEGIN")
            yield connection
            connection.commit()
        except sqlite3.OperationalError as exc:
            connection.rollback()
            if "locked" in str(exc).lower() or "busy" in str(exc).lower():
                raise InventoryError(
                    "database_busy",
                    "O estoque está ocupado. Tente novamente com o mesmo identificador.",
                    503,
                ) from exc
            raise
        except Exception:
            connection.rollback()
            raise
        finally:
            connection.close()
