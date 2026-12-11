import os
import sys

from google import genai

from app import posts
from rag import build_search_text, split_into_chunks

# 브라우저에서 질문하기 전에 실행해 게시글 한 편을 검색할 수 있게 준비한다.
post_id = sys.argv[1] if len(sys.argv) > 1 else "jungle13-concept-03"
model = "gemini-embedding-2"

# 터미널에서 받은 ID로 MongoDB에서 게시글 문서 한 편을 읽는다.
post = posts.find_one({"id": post_id})
if post is None:
    raise SystemExit(f"게시글을 찾을 수 없어요. 글 ID: {post_id}")

chunks = split_into_chunks(build_search_text(post))
rag_chunks = posts.database["rag_chunks"]

with genai.Client(api_key=os.environ["GEMINI_API_KEY"]) as client:
    for chunk_index, chunk in enumerate(chunks):
        # 예를 들어 글 ID 뒤의 :0은 그 글의 첫 번째 청크를 뜻한다.
        chunk_id = f"{post_id}:{chunk_index}"

        # 같은 내용과 모델로 이미 저장한 벡터는 다시 사용한다.
        existing = rag_chunks.find_one({
            "_id": chunk_id,
            "title": post["title"],
            "text": chunk,
            "embedding_model": model,
        })
        if existing is not None:
            print("Reused:", chunk_id)
            continue

        result = client.models.embed_content(
            model=model,
            contents=f"title: {post['title']} | text: {chunk}",
        )
        vector = result.embeddings[0].values

        # 벡터는 검색에, 원문은 답변 생성에, 글 ID는 참고 글 링크에 쓴다.
        rag_chunks.update_one(
            {"_id": chunk_id},
            {"$set": {
                "post_id": post_id,
                "title": post["title"],
                "chunk_index": chunk_index,
                "text": chunk,
                "embedding_model": model,
                "embedding": vector,
            }},
            upsert=True,
        )
        print("Saved:", chunk_id, "| Vector length:", len(vector))

print("Stored chunks:", rag_chunks.count_documents({"post_id": post_id}))
