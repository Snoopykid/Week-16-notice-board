import argparse
import logging
import os
import re
from threading import Thread
from time import monotonic, sleep
from uuid import UUID, uuid4

import psycopg
from openai import OpenAI, OpenAIError
from psycopg.types.json import Jsonb

from backend import file_store, knowledge_store
from backend.db import transaction
from backend.validation import ApiError


logger = logging.getLogger(__name__)
PARAGRAPH = re.compile(r"\r?\n[ \t]*\r?\n")
CHUNK_SIZE = 1000
OVERLAP = 150
MAX_EXTRACTED_CHARS = 1_000_000


# The parameters exist for the sandbox chunking comparison; the service always uses the defaults.
# boundary_window=0 disables paragraph boundaries (fixed-length split).
def split_text(text, size=CHUNK_SIZE, overlap=OVERLAP, boundary_window=200):
    start = 0
    while start < len(text):
        end = min(start + size, len(text))
        if end < len(text) and boundary_window:
            boundaries = list(PARAGRAPH.finditer(text, end - boundary_window, end))
            if boundaries:
                end = boundaries[-1].end()
        yield text[start:end]
        if end == len(text):
            break
        start = end - overlap


def embed_texts(texts):
    key = os.environ.get("OPENAI_API_KEY", "").strip()
    if not key:
        raise ApiError(502, "MODEL_ERROR", "OpenAI API 키가 설정되지 않았습니다.")

    vectors = []
    try:
        with OpenAI(api_key=key, timeout=30, max_retries=0) as client:
            for start in range(0, len(texts), 64):
                batch = texts[start:start + 64]
                response = client.embeddings.create(
                    model="text-embedding-3-small", input=batch, encoding_format="float",
                )
                embeddings = sorted(response.data, key=lambda item: item.index)
                assert [item.index for item in embeddings] == list(range(len(batch)))
                for item in embeddings:
                    assert len(item.embedding) == 1536
                    vectors.append(item.embedding)
    except (OpenAIError, ValueError, AssertionError) as error:
        if isinstance(error, OpenAIError):
            status = getattr(error, "status_code", None)
            code = getattr(error, "code", None)
            # The SDK error code comes from the response and may contain arbitrary text.
            if not isinstance(code, str) or not re.fullmatch(r"[a-z][a-z0-9_]{0,63}", code) or key in code:
                code = "-"
            logger.warning("OpenAI embedding failed (%s %s %s)", type(error).__name__,
                           status if type(status) is int else "-", code)
        raise ApiError(502, "MODEL_ERROR", "임베딩을 생성할 수 없습니다.") from None
    return vectors


def extraction_limit():
    return ApiError(422, "EXTRACTION_LIMIT", "파일의 텍스트 추출 한도를 초과했습니다.")


def extract_file(source):
    deadline = monotonic() + 30
    pages = []
    with file_store.open_original(source["storage_key"]) as original:
        if source["media_type"] == "application/pdf":
            try:
                reader = file_store.pdf_reader(original)
                total_chars = 0
                for number, page in enumerate(reader.pages, 1):
                    if monotonic() >= deadline:
                        raise extraction_limit()
                    text = page.extract_text().replace("\x00", "")
                    total_chars += len(text)
                    # shortcut: a single pypdf call cannot be interrupted here, isolate extraction if a hard timeout is needed.
                    if total_chars > MAX_EXTRACTED_CHARS or monotonic() >= deadline:
                        raise extraction_limit()
                    if not text.strip():
                        logger.info("PDF page %d contains no extractable text", number)
                    pages.append({"page": number, "text": text})
            except file_store.PDF_ERRORS:
                raise file_store.unsupported_type() from None
        else:
            raw = original.read(file_store.MAX_FILE_SIZE + 1)
            if len(raw) > file_store.MAX_FILE_SIZE:
                raise extraction_limit()
            text = file_store.read_text(raw)
            if len(text) > MAX_EXTRACTED_CHARS:
                raise extraction_limit()
            pages.append({"page": None, "text": text})
    return pages


def extract_pages(source):
    if source["kind"] == "file":
        return extract_file(source)
    if source["kind"] == "goal":
        text = "\n\n".join((source["title"], source["body"], ", ".join(source["tags"])))
    else:
        text = source["note_body"]
    return [{"page": None, "text": text}]


def index_next():
    with transaction() as db:
        source = db.execute("""
            SELECT s.id, s.revision, s.kind, g.title, g.body, g.tags,
                   n.body AS note_body, f.storage_key, f.media_type
            FROM knowledge_sources s JOIN goals g ON g.id = s.goal_id
            LEFT JOIN notes n ON n.id = s.note_id
            LEFT JOIN files f ON f.id = s.file_id
            WHERE s.status = 'processing' ORDER BY s.updated_at, s.id LIMIT 1
        """).fetchone()
    if source is None:
        return False

    failure = None
    try:
        pages = extract_pages(source)
        chunks = [
            (page["page"], content)
            for page in pages
            for content in split_text(page["text"])
            if content.strip()
        ]
        if not chunks:
            raise ApiError(422, "NO_EXTRACTABLE_TEXT", "텍스트를 추출할 수 없습니다.")
        embeddings = embed_texts([content for _, content in chunks])
    except ApiError as error:
        failure = error
    except OSError:
        failure = file_store.storage_error()
    except Exception as error:
        logger.error("Indexing input failed (%s)", type(error).__name__)
        failure = ApiError(500, "INTERNAL_ERROR", "자료를 처리할 수 없습니다.")

    with transaction(write=True) as db:
        current = db.execute("""
            SELECT 1 FROM knowledge_sources WHERE id = %s AND revision = %s AND status = 'processing'
        """, (source["id"], source["revision"])).fetchone()
        if not current:
            return True
        if failure:
            db.execute("""
                UPDATE knowledge_sources
                SET status = 'failed', failure_code = %s, failure_message = %s, updated_at = now()
                WHERE id = %s
            """, (failure.code, str(failure), source["id"]))
            return True
        db.execute("DELETE FROM chunks WHERE source_id = %s", (source["id"],))
        with db.cursor() as cursor:
            cursor.executemany("""
                INSERT INTO chunks (id, source_id, revision, ordinal, page, content, embedding)
                VALUES (%s, %s, %s, %s, %s, %s, %s::vector)
            """, [
                (uuid4(), source["id"], source["revision"], ordinal, page, content, str(vector))
                for ordinal, ((page, content), vector) in enumerate(zip(chunks, embeddings, strict=True))
            ])
        db.execute("""
            UPDATE knowledge_sources
            SET status = 'ready', indexed_revision = revision, extracted_pages = %s, updated_at = now()
            WHERE id = %s
        """, (Jsonb(pages), source["id"]))
    return True


def run_worker():
    next_cleanup = 0
    orphans_checked = False
    while True:
        if monotonic() >= next_cleanup:
            next_cleanup = monotonic() + 60
            try:
                file_store.purge_deletions()
                if not orphans_checked:
                    file_store.purge_orphans()
                    orphans_checked = True
            except (psycopg.Error, OSError) as error:
                logger.error("File cleanup could not run (%s)", type(error).__name__)
        try:
            if index_next():
                continue
        except psycopg.Error as error:
            logger.error("Indexing database is unavailable (%s)", type(error).__name__)
        sleep(1)


def start_worker():
    Thread(target=run_worker, name="knowledge-indexer", daemon=True).start()


def main():
    parser = argparse.ArgumentParser(description="실패한 검색 자료를 다시 처리하도록 등록합니다.")
    parser.add_argument("--retry-failed", action="store_true", required=True)
    parser.add_argument("--goal-id", type=UUID, help="이 목표에 연결된 자료만 다시 등록합니다.")
    args = parser.parse_args()
    try:
        with transaction(write=True) as db:
            count = knowledge_store.retry_failed_sources(db, args.goal_id)
    except psycopg.Error:
        parser.exit(1, "실패 자료를 다시 등록하지 못했습니다. DB 연결과 마이그레이션을 확인해 주세요.\n")
    print(f"실패 자료 {count}개를 다시 처리하도록 등록했습니다.")


if __name__ == "__main__":
    main()
