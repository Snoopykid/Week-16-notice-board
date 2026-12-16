"""게시글 한 편의 검색 색인 갱신. Flask 저장 API와 수동 복구 명령이 공유한다."""
import os
import sys
from threading import Lock

from google import genai
from pymongo import UpdateOne

from rag import MODEL, build_search_text, split_into_chunks

# 같은 글에 댓글이 연달아 달려도 최신 본문을 다시 읽어 순서대로 처리한다.
_locks = [Lock() for _ in range(32)]


def index_post(posts, post_id, client, *, progress=None):
    with _locks[hash(post_id) % len(_locks)]:
        post = posts.find_one({"id": post_id})
        if post is None:
            raise ValueError(f"게시글을 찾을 수 없어요. 글 ID: {post_id}")
        collection = posts.database["rag_chunks"]
        chunks = split_into_chunks(build_search_text(post))
        changes = []
        for i, text in enumerate(chunks):
            key = f"{post_id}:{i}"
            fields = dict(post_id=post_id, title=post["title"], chunk_index=i,
                          text=text, embedding_model=MODEL)
            if collection.find_one({"_id": key, **fields, "embedding.0": {"$exists": True}}, {"_id": 1}):
                if progress:
                    progress("Reused:", key)
                continue
            result = client.models.embed_content(
                model=MODEL, contents=f"title: {post['title']} | text: {text}",
            )
            vector = result.embeddings[0].values
            if not vector:
                raise ValueError("빈 임베딩")
            fields["embedding"] = vector
            changes.append(UpdateOne({"_id": key}, {"$set": fields}, upsert=True))
            if progress:
                progress("Embedded:", key, "| Vector length:", len(vector))

        # 모든 벡터를 준비한 뒤 쓰므로 Gemini 실패 시 기존 색인은 유지된다.
        if changes:
            collection.bulk_write(changes)
        collection.delete_many({"post_id": post_id, "chunk_index": {"$gte": len(chunks)}})
        return len(chunks)


if __name__ == "__main__":
    from app import posts

    post_id = sys.argv[1] if len(sys.argv) > 1 else "jungle13-concept-03"
    with genai.Client(api_key=os.environ["GEMINI_API_KEY"]) as client:
        print("Stored chunks:", index_post(posts, post_id, client, progress=print))
