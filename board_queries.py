"""Shared PostgreSQL reads for the board HTTP API and MCP tools."""

POST_SUMMARY = """
    p.id,p.title,p.author,p.created_at,i.source_date::text AS source_date,
    ARRAY(SELECT t.name FROM post_tags pt JOIN tags t ON t.id=pt.tag_id
          WHERE pt.post_id=p.id ORDER BY t.name) AS tags
"""
POST_FILTERS = """
    (%(tag)s='' OR EXISTS (SELECT 1 FROM post_tags pt JOIN tags t ON t.id=pt.tag_id
                             WHERE pt.post_id=p.id AND lower(t.name)=lower(%(tag)s)))
    AND (%(date_from)s::date IS NULL OR
         COALESCE(i.source_date,(p.created_at AT TIME ZONE 'Asia/Seoul')::date) >= %(date_from)s::date)
    AND (%(date_to)s::date IS NULL OR
         COALESCE(i.source_date,(p.created_at AT TIME ZONE 'Asia/Seoul')::date) <= %(date_to)s::date)
"""


def keyword_posts(conn, query, tag, limit, offset=0, date_from=None, date_to=None, *, source_order=False):
    order = ("COALESCE(i.source_date,(p.created_at AT TIME ZONE 'Asia/Seoul')::date) DESC,"
             if source_order else "")
    return conn.execute(f"""
        SELECT {POST_SUMMARY}
        FROM posts p LEFT JOIN imported_posts i ON i.post_id=p.id
        WHERE (%(query)s='' OR position(lower(%(query)s) in lower(p.title || ' ' || p.body || ' ' || p.author)) > 0)
          AND {POST_FILTERS}
        ORDER BY {order} p.created_at DESC,p.id DESC LIMIT %(limit)s OFFSET %(offset)s
    """, {"query": query, "tag": tag, "limit": limit, "offset": offset,
          "date_from": date_from, "date_to": date_to}).fetchall()


def similar_posts(conn, vector, config, tag, limit, date_from, date_to):
    return conn.execute(f"""
        SELECT {POST_SUMMARY}, 1-h.distance AS similarity
        FROM (
            SELECT DISTINCT ON (post_id) post_id, distance
            FROM (
                SELECT post_id, embedding <=> %(vector)s::vector AS distance
                FROM rag_openai_chunks WHERE config=%(config)s
            ) chunks ORDER BY post_id, distance
        ) h JOIN posts p ON p.id=h.post_id LEFT JOIN imported_posts i ON i.post_id=p.id
        WHERE {POST_FILTERS}
        ORDER BY h.distance,p.id LIMIT %(limit)s
    """, {"vector": str(vector), "config": config, "tag": tag, "limit": limit,
          "date_from": date_from, "date_to": date_to}).fetchall()


def read_post(conn, post_id, comment_limit=None, comment_offset=0):
    post = conn.execute("""
        SELECT id,title,body,author,created_at FROM posts WHERE id=%s
    """, (post_id,)).fetchone()
    if not post:
        return None
    post["tags"] = [row["name"] for row in conn.execute("""
        SELECT t.name FROM tags t JOIN post_tags pt ON pt.tag_id=t.id
        WHERE pt.post_id=%s ORDER BY t.name
    """, (post_id,))]
    post["comments"] = conn.execute("""
        SELECT id,author,body,created_at FROM comments WHERE post_id=%s
        ORDER BY created_at,id LIMIT %s OFFSET %s
    """, (post_id, comment_limit, comment_offset)).fetchall()
    source = conn.execute("""
        SELECT forum_url,body_source_url,source_date::text FROM imported_posts WHERE post_id=%s
    """, (post_id,)).fetchone()
    if source:
        post.update(source, source_comments_status="not_collected")
    return post
