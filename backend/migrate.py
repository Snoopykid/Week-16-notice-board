import psycopg

from backend.db import ROOT, transaction


def migrate():
    with transaction(write=True) as db:
        db.execute("CREATE TABLE IF NOT EXISTS schema_migrations (name text PRIMARY KEY)")
        applied = {row["name"] for row in db.execute("SELECT name FROM schema_migrations")}
        for file in sorted((ROOT / "backend/migrations").glob("*.sql")):
            if file.name not in applied:
                db.execute(file.read_text(encoding="utf-8"))
                db.execute("INSERT INTO schema_migrations (name) VALUES (%s)", (file.name,))


if __name__ == "__main__":
    try:
        migrate()
    except psycopg.Error as error:
        raise SystemExit(f"Migration failed ({type(error).__name__}).") from None
    print("Migrations applied.")
