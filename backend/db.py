import os
from contextlib import contextmanager
from math import ceil
from pathlib import Path
from time import monotonic

import psycopg
from dotenv import load_dotenv
from psycopg.rows import dict_row

ROOT = Path(__file__).resolve().parent.parent
load_dotenv(ROOT / ".env")


@contextmanager
def transaction(*, write=False, deadline=None):
    url = os.environ.get("DATABASE_URL")
    if not url:
        raise psycopg.OperationalError("DATABASE_URL is required")
    connect_timeout = 5 if deadline is None else max(2, min(5, ceil(deadline - monotonic())))
    with psycopg.connect(url, connect_timeout=connect_timeout, row_factory=dict_row) as db:
        if not write:
            db.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY")
        if deadline is not None:
            budget_ms = int((deadline - monotonic()) * 1000)
            if budget_ms <= 0:
                raise psycopg.errors.QueryCanceled()
            db.execute("SELECT set_config('statement_timeout', %s, true)", (str(budget_ms),))
        if write:
            db.execute("SELECT pg_advisory_xact_lock(160001)")
        yield db
        if deadline is not None and monotonic() >= deadline:
            raise psycopg.errors.QueryCanceled()
