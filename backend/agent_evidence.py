from backend.validation import timestamp


class Evidence:
    def __init__(self):
        self.remaining_text = 5000
        self.citations = {}
        self.changed_during_read = False
        self.partial_summary = False
        self.event_ranges = []
        self.global_unavailable = None
        self.unavailable_sources = {}

    def document(self, citation, body, revision=None):
        text = body[:self.remaining_text]
        self.partial_summary |= len(text) < len(body) or citation["chunk_id"] is not None
        if not text.strip():
            return None
        self.remaining_text -= len(text)
        citation = {**citation, "excerpt": text[:300]}
        key = (citation["source_id"], citation["chunk_id"])
        previous = self.citations.setdefault(key, (citation, revision))
        if previous[1] != revision or previous[0]["goal_title"] != citation["goal_title"]:
            self.changed_during_read = True
        return {"citation": citation, "content": text, "partial": len(text) < len(body)}

    def context(self, name, args, data):
        if name == "search_knowledge":
            if self.global_unavailable is None:
                self.global_unavailable = (data["unavailable_count"], data["unavailable_sources"])
            self.unavailable_sources.update((source["source_id"], source) for source in data["unavailable_sources"])
            documents = []
            for match in data["matches"]:
                document = self.document(match["citation"], match["content"])
                if document:
                    documents.append(document)
            return {"matches": documents, "unavailable_count": data["unavailable_count"],
                    "truncated": len(documents) < len(data["matches"])}
        if name == "list_events":
            events = data["events"]
            start, end = timestamp(args["from"]), timestamp(args["to"])
            self.event_ranges.append((start, end, events))
            return {"from": args["from"], "to": args["to"], "total": len(events),
                    "events": [{key: event[key] for key in
                                ("id", "kind", "title", "starts_at", "ends_at", "completed", "goal_id")}
                               for event in events[:50]],
                    "truncated": len(events) > 50}

        goal = data["goal"]
        notes = {note["id"]: note["body"] for note in goal["notes"]}
        documents = []
        for source in goal["sources"]:
            if source["status"] != "ready":
                self.unavailable_sources[source["id"]] = {
                    "status": source["status"], "code": (source["failure"] or {}).get("code", "PROCESSING"),
                }
                continue
            if source["kind"] == "file":
                continue
            body = goal["body"] if source["kind"] == "goal" else notes[source["note_id"]]
            if source["kind"] == "goal":
                body = goal["title"] + "\n" + body
            citation = {
                "source_id": source["id"], "chunk_id": None, "kind": source["kind"],
                "goal_id": goal["id"], "goal_title": goal["title"], "note_id": source["note_id"],
                "file_id": None, "filename": None, "page": None,
            }
            document = self.document(citation, body, source["revision"])
            if document:
                documents.append(document)
        return {"documents": documents, "title": goal["title"], "due_at": goal["due_at"], "tasks": goal["tasks"],
                "files": [{"filename": file["original_name"], "status": file["status"]} for file in goal["files"]],
                "truncated": self.remaining_text == 0}

    def select_citations(self, references):
        keys = dict.fromkeys(
            (ref["source_id"], ref["chunk_id"]) for ref in references
            if isinstance(ref, dict) and isinstance(ref.get("source_id"), str)
            and "chunk_id" in ref and (ref["chunk_id"] is None or isinstance(ref["chunk_id"], str))
        )
        return [self.citations[key][0] for key in keys if key in self.citations]

    def source_changed(self, db):
        if self.changed_during_read:
            return True
        if not self.citations:
            return False
        rows = db.execute("""
            SELECT s.id::text AS source_id, s.revision, g.title,
                   coalesce(array_agg(c.id::text) FILTER (WHERE c.id IS NOT NULL), '{}') AS chunks
            FROM knowledge_sources s JOIN goals g ON g.id = s.goal_id
            LEFT JOIN chunks c ON c.source_id = s.id AND c.revision = s.revision
                AND c.id = ANY(%s::uuid[])
            WHERE s.id = ANY(%s::uuid[]) AND s.status = 'ready' AND s.indexed_revision = s.revision
            GROUP BY s.id, g.title
        """, ([chunk for _, chunk in self.citations if chunk is not None],
              list({source for source, _ in self.citations}))).fetchall()
        current = {row["source_id"]: row for row in rows}
        for (source, chunk), (citation, revision) in self.citations.items():
            row = current.get(source)
            if (row is None or row["title"] != citation["goal_title"]
                    or (chunk is None and revision != row["revision"])
                    or (chunk is not None and chunk not in row["chunks"])):
                return True
        return False

    def unavailable_warning(self, db, goal_id):
        if goal_id is None:
            count, sources = self.global_unavailable or (0, [])
            if sources:
                exists = db.execute("""
                    SELECT count(*) AS total FROM knowledge_sources WHERE id = ANY(%s::uuid[])
                """, ([source["source_id"] for source in sources],)).fetchone()["total"]
                if exists != len(sources):
                    return None
            fields = {"unavailable_count": count}
        else:
            sources = db.execute("""
                SELECT s.id::text AS source_id, s.goal_id::text, s.kind,
                       f.original_name AS filename, s.status,
                       coalesce(s.failure_code, 'PROCESSING') AS code
                FROM knowledge_sources s LEFT JOIN files f ON f.id = s.file_id
                WHERE s.goal_id = %s AND (s.status <> 'ready' OR s.id = ANY(%s::uuid[]))
                ORDER BY s.updated_at DESC, s.id
            """, (goal_id, list(self.unavailable_sources))).fetchall()
            for source in sources:
                if source["status"] == "ready":
                    seen = self.unavailable_sources[source["source_id"]]
                    source.update(status=seen["status"], code=seen["code"])
            count = len(sources)
            fields = {"sources": sources}
        if count:
            return {"code": "SOURCE_UNAVAILABLE", "message": f"참고할 수 없는 자료가 {count}개 있습니다.",
                    "source_ids": [source["source_id"] for source in sources], **fields}

    def draft_overlaps(self, draft):
        start, end = timestamp(draft["starts_at"]), timestamp(draft["ends_at"])
        events = next((events for left, right, events in reversed(self.event_ranges)
                       if left <= start and end <= right), None)
        if events is None:
            return None
        return [
            {"event_id": event["id"], **{key: event[key] for key in
                                       ("title", "kind", "goal_id", "starts_at", "ends_at")}}
            for event in events if timestamp(event["starts_at"]) < end and start < timestamp(event["ends_at"])
        ]
