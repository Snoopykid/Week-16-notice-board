from backend import schedule_store


def mark_processing(db, source_ids):
    return db.execute("""
        UPDATE knowledge_sources
        SET revision = revision + 1, status = 'processing', failure_code = NULL,
            failure_message = NULL, updated_at = now()
        WHERE id = ANY(%s::uuid[])
        RETURNING id, status, revision
    """, (source_ids,)).fetchall()


def retry_failed_sources(db, goal_id=None):
    failed = db.execute("""
        SELECT id FROM knowledge_sources
        WHERE status = 'failed' AND (%s::uuid IS NULL OR goal_id = %s)
    """, (goal_id, goal_id))
    return len(mark_processing(db, [row["id"] for row in failed]))


def refresh_source(db, kind, goal_id, *, note_id=None, file_id=None):
    source = db.execute("""
        SELECT id FROM knowledge_sources
        WHERE goal_id = %s AND kind = %s
          AND note_id IS NOT DISTINCT FROM %s::uuid AND file_id IS NOT DISTINCT FROM %s::uuid
    """, (goal_id, kind, note_id, file_id)).fetchone()
    if source:
        return mark_processing(db, [source["id"]])[0]
    return schedule_store.insert(
        db, "knowledge_sources", goal_id=goal_id, kind=kind, status="processing",
        note_id=note_id, file_id=file_id,
    )


def source_status(row):
    result = dict(row)
    code = result.pop("failure_code")
    message = result.pop("failure_message")
    result["failure"] = {"code": code, "message": message} if code else None
    return result


def goal_sources(db, goal_id):
    rows = db.execute("""
        SELECT id, kind, note_id, file_id, status, failure_code, failure_message,
               revision, indexed_revision
        FROM knowledge_sources WHERE goal_id = %s
        ORDER BY kind, id
    """, (goal_id,))
    return [source_status(row) for row in rows]
