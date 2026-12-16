"""Project database connection and local environment loading."""

from contextlib import contextmanager
import os
from pathlib import Path

from dotenv import load_dotenv
import psycopg
from psycopg.rows import dict_row

load_dotenv(Path(__file__).resolve().with_name(".env"), override=False)
DATABASE_URL = os.environ.get("DATABASE_URL", "postgresql://board:board@localhost:5432/board")


@contextmanager
def db():
    with psycopg.connect(DATABASE_URL, row_factory=dict_row) as connection:
        yield connection
