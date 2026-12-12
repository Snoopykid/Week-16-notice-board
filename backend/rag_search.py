import argparse
import json
from uuid import UUID

import psycopg

from backend import rag_index, schedule_store
from backend.db import transaction
from backend.validation import ApiError, check_fields, invalid, string, tags as validate_tags, timestamp


SCOPE = """
    WITH scoped_sources AS (
        SELECT s.*, g.title AS goal_title
        FROM knowledge_sources s JOIN goals g ON g.id = s.goal_id
        WHERE (%(goal_id)s::uuid IS NULL OR g.id = %(goal_id)s)
          AND (%(tags)s::text[] IS NULL OR g.tags && %(tags)s)
          AND (%(created_from)s::timestamptz IS NULL OR g.created_at >= %(created_from)s)
          AND (%(created_to)s::timestamptz IS NULL OR g.created_at < %(created_to)s)
    )
"""


def goal_uuid(value):
    if isinstance(value, str):
        try:
            return UUID(value)
        except ValueError:
            pass
    raise ValueError("올바른 목표 UUID가 필요합니다.")


def search_knowledge(query, *, goal_id=None, tags=None, created_from=None, created_to=None):
    fields = {
        "query": query, "goal_id": goal_id, "tags": tags,
        "created_from": created_from, "created_to": created_to,
    }
    parsed = check_fields(
        {name: value for name, value in fields.items() if name == "query" or value is not None},
        {"query": string(10000, required=True), "goal_id": goal_uuid, "tags": validate_tags,
         "created_from": timestamp, "created_to": timestamp},
    )
    query = parsed.pop("query")
    filters = {name: parsed.get(name) for name in fields if name != "query"}
    start, end = filters["created_from"], filters["created_to"]
    if start is not None and end is not None and start >= end:
        raise invalid(created_to="종료 시각은 시작 시각보다 뒤여야 합니다.")

    try:
        return search_matches(query, filters)
    except (psycopg.OperationalError, psycopg.InterfaceError):
        raise ApiError(503, "DB_UNAVAILABLE", "데이터베이스에 연결할 수 없습니다.") from None


def search_matches(query, filters):
    goal_id = filters["goal_id"]
    if goal_id is not None:
        with transaction() as db:
            schedule_store.get_goal(db, goal_id)
    vector, = rag_index.embed_texts([query])
    with transaction() as db:
        if goal_id is not None:
            schedule_store.get_goal(db, goal_id)
        rows = db.execute(SCOPE + """
            , scored AS (
                SELECT c.id AS chunk_id, c.content, c.page, s.id::text AS source_id,
                       s.kind, s.goal_id::text, s.goal_title, s.note_id::text, s.file_id::text,
                       f.original_name AS filename, 1 - (c.embedding <=> %(vector)s::vector) AS score
                FROM scoped_sources s JOIN chunks c ON c.source_id = s.id AND c.revision = s.revision
                LEFT JOIN files f ON f.id = s.file_id
                WHERE s.status = 'ready' AND s.indexed_revision = s.revision
            )
            SELECT * FROM scored WHERE score BETWEEN 0.30 AND 1.0 ORDER BY score DESC, chunk_id LIMIT 5
        """, {**filters, "vector": str(vector)}).fetchall()
        unavailable = db.execute(SCOPE + """
            SELECT id::text AS source_id, goal_id::text, status,
                   coalesce(failure_code, 'PROCESSING') AS code, count(*) OVER () AS total
            FROM scoped_sources WHERE status <> 'ready'
            ORDER BY updated_at DESC, id LIMIT 100
        """, filters).fetchall()
    matches = []
    for row in rows:
        score = row.pop("score")
        content = row.pop("content")
        row["chunk_id"] = str(row["chunk_id"])
        matches.append({
            "chunk_id": row["chunk_id"], "score": score, "content": content,
            "citation": {**row, "excerpt": content[:300]},
        })
    total = unavailable[0]["total"] if unavailable else 0
    for row in unavailable:
        del row["total"]
    return {
        "matches": matches, "unavailable_sources": unavailable, "unavailable_count": total,
        "evidence": {"sufficient": bool(matches), "reason": "MATCHES_FOUND" if matches else "NO_RELEVANT_MATCHES"},
    }


def main():
    parser = argparse.ArgumentParser(description="자료 검색 결과를 JSON으로 출력합니다.")
    parser.add_argument("query")
    parser.add_argument("--goal-id")
    args = parser.parse_args()
    try:
        result = search_knowledge(args.query, goal_id=args.goal_id)
    except ApiError as error:
        parser.exit(1, json.dumps({
            "error": {"code": error.code, "message": str(error), "details": error.details},
        }, ensure_ascii=False) + "\n")
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
