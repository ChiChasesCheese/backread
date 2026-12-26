import sqlite3

import pytest
from evidence_tools import ledger, play, shop  # noqa: F401


@pytest.fixture(autouse=True)
def plain_sqlite(monkeypatch):
    """Some builds of SQLite overwrite deleted bytes by themselves. Test as if none did."""
    real = sqlite3.connect

    def connect(*args, **options):
        db = real(*args, **options)
        db.execute("PRAGMA secure_delete = OFF")
        return db

    monkeypatch.setattr(sqlite3, "connect", connect)
