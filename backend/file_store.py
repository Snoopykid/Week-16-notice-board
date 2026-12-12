import re
from pathlib import Path
from tempfile import NamedTemporaryFile
from time import time
from uuid import uuid4

import psycopg
from pypdf import PdfReader
from pypdf.errors import PyPdfError

from backend import knowledge_store, schedule_store
from backend.db import ROOT, transaction
from backend.validation import ApiError, invalid, require_version, string


UPLOAD_ROOT = ROOT / "uploads"
MAX_FILE_SIZE = 10 * 1024 * 1024
MAX_PDF_PAGES = 200
MEDIA_TYPES = {".txt": "text/plain", ".md": "text/markdown", ".pdf": "application/pdf"}
PDF_ERRORS = (PyPdfError, ValueError, TypeError, KeyError, IndexError, RecursionError, OverflowError)
FILE_SELECT = """
    SELECT f.id, f.goal_id, f.original_name, f.media_type, f.size_bytes, f.created_at,
           s.id AS source_id, s.status, s.failure_code, s.failure_message
    FROM files f JOIN knowledge_sources s ON s.file_id = f.id
    WHERE f.goal_id = %s
"""


def goal_files(db, goal_id):
    rows = db.execute(FILE_SELECT + " ORDER BY f.created_at DESC, f.id", (goal_id,))
    return [knowledge_store.source_status(row) for row in rows]


def get_file(db, goal_id, file_id):
    row = db.execute(FILE_SELECT + " AND f.id = %s", (goal_id, file_id)).fetchone()
    return knowledge_store.source_status(schedule_store.require_found(row))


def storage_error():
    return ApiError(503, "FILE_STORAGE_UNAVAILABLE", "파일 저장소에 접근할 수 없습니다.")


def storage_path(key):
    if not re.fullmatch(r"[0-9a-f]{32}", key):
        raise ValueError("INVALID_STORAGE_KEY")
    path = UPLOAD_ROOT / key
    if path.is_symlink() or path.resolve().parent != UPLOAD_ROOT.absolute():
        raise ValueError("INVALID_STORAGE_KEY")
    return path


def open_original(key):
    try:
        return storage_path(key).open("rb")
    except FileNotFoundError:
        raise ApiError(404, "FILE_MISSING", "첨부 파일 원본을 찾을 수 없습니다.") from None
    except (OSError, ValueError, RuntimeError):
        raise storage_error() from None


def unsupported_type():
    return ApiError(415, "UNSUPPORTED_FILE_TYPE", "UTF-8 TXT, MD 또는 암호화되지 않은 PDF가 필요합니다.")


def read_text(raw):
    try:
        if b"\x00" in raw:
            raise UnicodeError
        return raw.decode("utf-8-sig")
    except UnicodeError:
        raise ApiError(415, "UNSUPPORTED_ENCODING", "UTF-8 텍스트 파일이 필요합니다.") from None


def pdf_reader(stream):
    if stream.read(5) != b"%PDF-":
        raise unsupported_type()
    stream.seek(0)
    try:
        reader = PdfReader(stream, strict=True)
        if reader.is_encrypted:
            raise unsupported_type()
        page_count = len(reader.pages)
    except PDF_ERRORS:
        raise unsupported_type() from None
    if page_count > MAX_PDF_PAGES:
        raise ApiError(413, "FILE_TOO_LARGE", "PDF는 최대 200페이지까지 첨부할 수 있습니다.")
    return reader


def store_upload(goal_id, stream, filename, *, goal_version=None, skip_existing=False):
    filename = filename.replace("\\", "/").rsplit("/", 1)[-1]
    try:
        string(255, required=True)(filename)
        if any(ord(char) < 32 or ord(char) == 127 for char in filename):
            raise ValueError
    except ValueError:
        raise invalid(file="올바른 파일명이 필요합니다.") from None
    extension = "." + filename.rsplit(".", 1)[-1].lower() if "." in filename else ""
    media_type = MEDIA_TYPES.get(extension)
    if media_type is None:
        raise unsupported_type()

    temporary = None
    moved = False
    key = uuid4().hex
    try:
        if UPLOAD_ROOT.resolve() != UPLOAD_ROOT.absolute():
            raise storage_error()
        UPLOAD_ROOT.mkdir(parents=True, exist_ok=True)
        with NamedTemporaryFile(dir=UPLOAD_ROOT, prefix=".upload-", delete=False) as staging:
            temporary = Path(staging.name)
            size = 0
            while block := stream.read(64 * 1024):
                size += len(block)
                if size > MAX_FILE_SIZE:
                    raise ApiError(413, "FILE_TOO_LARGE", "파일은 최대 10 MiB까지 첨부할 수 있습니다.")
                staging.write(block)
        with temporary.open("rb") as staged:
            if media_type == "application/pdf":
                pdf_reader(staged)
            else:
                raw = staged.read()
                if raw.startswith(b"%PDF-"):
                    raise unsupported_type()
                read_text(raw)

        with transaction(write=True) as db:
            goal = schedule_store.get_goal(db, goal_id)
            if goal_version is not None:
                require_version(goal, goal_version)
            if skip_existing and db.execute("""
                SELECT 1 FROM files WHERE goal_id = %s AND original_name = %s
            """, (goal_id, filename)).fetchone():
                return None
            count = db.execute("SELECT count(*) AS count FROM files WHERE goal_id = %s", (goal_id,))
            if count.fetchone()["count"] >= 20:
                raise invalid(file="목표당 최대 20개까지 첨부할 수 있습니다.")
            saved = storage_path(key)
            temporary.replace(saved)
            moved = True
            row = schedule_store.insert(
                db, "files", goal_id=goal_id, original_name=filename, storage_key=key,
                media_type=media_type, size_bytes=size,
            )
            knowledge_store.refresh_source(db, "file", goal_id, file_id=row["id"])
            goal = schedule_store.update(db, "goals", goal_id, versioned=True)
            result = {"file": get_file(db, goal_id, row["id"]), "goal_version": goal["version"]}
        moved = False
        return result
    except OSError:
        raise storage_error() from None
    finally:
        if temporary is not None:
            try:
                temporary.unlink(missing_ok=True)
            except OSError:
                pass
        if moved:
            try:
                # A lost COMMIT response can leave the file registered.
                with transaction(write=True) as db:
                    if not db.execute("SELECT 1 FROM files WHERE storage_key = %s", (key,)).fetchone():
                        storage_path(key).unlink(missing_ok=True)
            except (psycopg.Error, OSError, ValueError, RuntimeError):
                pass


def enqueue_deletions(db, goal_id, file_id=None):
    db.execute("""
        INSERT INTO file_deletions (storage_key)
        SELECT storage_key FROM files WHERE goal_id = %s AND (%s::uuid IS NULL OR id = %s)
        ON CONFLICT DO NOTHING
    """, (goal_id, file_id, file_id))


def purge_deletions():
    with transaction(write=True) as db:
        rows = db.execute("""
            SELECT d.storage_key FROM file_deletions d
            WHERE NOT EXISTS (SELECT 1 FROM files f WHERE f.storage_key = d.storage_key)
            ORDER BY d.created_at, d.storage_key
        """)
        for row in rows:
            key = row["storage_key"]
            try:
                storage_path(key).unlink(missing_ok=True)
            except (ValueError, RuntimeError):
                error = "INVALID_STORAGE_KEY"
            except OSError:
                error = "UNLINK_FAILED"
            else:
                db.execute("DELETE FROM file_deletions WHERE storage_key = %s", (key,))
                continue
            db.execute("""
                UPDATE file_deletions SET attempts = attempts + 1, last_error = %s WHERE storage_key = %s
            """, (error, key))


def purge_orphans():
    if not UPLOAD_ROOT.is_dir():
        return
    cutoff = time() - 24 * 60 * 60
    with transaction(write=True) as db:
        referenced = {row["storage_key"] for row in db.execute("""
            SELECT storage_key FROM files UNION SELECT storage_key FROM file_deletions
        """)}
        for entry in UPLOAD_ROOT.iterdir():
            if entry.name in referenced:
                continue
            try:
                path = storage_path(entry.name)
                if path.is_file() and path.stat().st_mtime < cutoff:
                    path.unlink()
            except (OSError, ValueError, RuntimeError):
                continue
