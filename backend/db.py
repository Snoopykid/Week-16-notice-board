import os
from contextlib import contextmanager
from pathlib import Path

import psycopg
from dotenv import load_dotenv
from psycopg.rows import dict_row

ROOT = Path(__file__).resolve().parent.parent


@contextmanager
def transaction(*, write=False):
    load_dotenv(ROOT / ".env")
    url = os.environ.get("DATABASE_URL")
    if not url:
        raise psycopg.OperationalError("DATABASE_URL is required")
    with psycopg.connect(url, connect_timeout=5, row_factory=dict_row) as db:
        if write:
            db.execute("SELECT pg_advisory_xact_lock(160001)")
        else:
            db.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY")
        yield db
