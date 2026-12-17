"""MongoDB의 게시글을 chunk로 나눠 BGE-M3로 임베딩하고 Chroma를 다시 만든다.

    python build_index.py            # 전체 재생성
    python build_index.py --dry-run  # 임베딩 없이 chunk 결과만 확인

원본은 MongoDB이고 Chroma는 언제든 다시 만들 수 있는 파생 데이터다.
"""
import os
import sys
import time

# transformers가 쓰지 않는 safetensors 변환본을 뒤에서 내려받지 않게 한다 (import 전에 설정).
os.environ.setdefault("DISABLE_SAFETENSORS_CONVERSION", "true")

from dotenv import load_dotenv
from langchain_text_splitters import Language, RecursiveCharacterTextSplitter
from pymongo import MongoClient

load_dotenv()

EMBEDDING_MODEL = "BAAI/bge-m3"
CHUNK_SIZE = 800
CHUNK_OVERLAP = 120
CHROMA_DIR = os.getenv("CHROMA_DIR", "chroma_db")
COLLECTION = "posts"
BATCH = 8

_model = None


def make_splitter():
    separators = RecursiveCharacterTextSplitter.get_separators_for_language(Language.MARKDOWN)
    separators.insert(separators.index(" "), r"(?<=[.?!])\s+")  # 문장 경계
    return RecursiveCharacterTextSplitter(
        chunk_size=CHUNK_SIZE, chunk_overlap=CHUNK_OVERLAP, separators=separators,
        is_separator_regex=True, keep_separator=True)


def make_chunks(post):
    """글 하나를 chunk 목록으로 바꾼다. 댓글은 본문 뒤에 합쳐 자른다.

    text는 화면과 답변에 쓰는 원문, embed_text는 제목·태그를 붙인 임베딩용이다.
    """
    text = post["body"]
    comments = [f"{c['author']}: {c['body']}" for c in post.get("comments", [])]
    if comments:
        text += "\n\n## 댓글\n" + "\n\n".join(comments)

    tags = ", ".join(post.get("tags", []))
    head = f"제목: {post['title']}\n태그: {tags}\n"
    return [
        {
            "id": f"{post['_id']}:{i}",
            "text": piece,
            "embed_text": head + piece,
            "metadata": {"post_id": post["_id"], "title": post["title"], "tags": tags},
        }
        for i, piece in enumerate(make_splitter().split_text(text))
    ]


def embed(texts):
    """저장할 때와 검색할 때 같은 함수를 쓴다. 모델은 처음 한 번만 로딩한다."""
    global _model
    if _model is None:
        from sentence_transformers import SentenceTransformer
        _model = SentenceTransformer(EMBEDDING_MODEL)
    return _model.encode(texts, normalize_embeddings=True, batch_size=BATCH).tolist()


def get_client():
    import chromadb
    return chromadb.PersistentClient(path=CHROMA_DIR)


def create_collection(client):
    # 거리는 코사인(0에 가까울수록 비슷함). Chroma 기본값은 L2라 명시한다.
    return client.get_or_create_collection(
        COLLECTION, configuration={"hnsw": {"space": "cosine"}}, embedding_function=None)


def index_post(post):
    """글 하나의 chunk를 다시 만든다. 글을 쓰거나 댓글이 달리면 부른다.

    새 chunk를 먼저 덮어쓰고 남은 것을 지워, 중간에 실패해도 글이 검색에서 사라지지 않게 한다.
    """
    chunks = make_chunks(post)
    vectors = embed([c["embed_text"] for c in chunks])
    collection = create_collection(get_client())
    old_ids = collection.get(where={"post_id": post["_id"]}, include=[])["ids"]
    collection.upsert(
        ids=[c["id"] for c in chunks],
        embeddings=vectors,
        documents=[c["text"] for c in chunks],
        metadatas=[c["metadata"] for c in chunks],
    )
    stale = list(set(old_ids) - {c["id"] for c in chunks})
    if stale:
        collection.delete(ids=stale)
    return len(chunks)


def load_posts():
    uri = os.getenv("MONGO_URI", "mongodb://localhost:27017/jungle_board")
    db = MongoClient(uri, serverSelectionTimeoutMS=3000).get_default_database("jungle_board")
    return list(db.posts.find().sort("_id", 1))


def main():
    posts = load_posts()
    if not posts:
        sys.exit("게시글이 없습니다. 먼저 python seed.py를 실행해 주세요.")
    chunks = [c for p in posts for c in make_chunks(p)]
    print(f"글 {len(posts)}개 → chunk {len(chunks)}개", flush=True)
    if "--dry-run" in sys.argv:
        return

    started = time.time()
    vectors = []
    for i in range(0, len(chunks), BATCH):
        vectors += embed([c["embed_text"] for c in chunks[i:i + BATCH]])
        print(f"임베딩 {len(vectors)}/{len(chunks)} ({time.time() - started:.0f}초)", flush=True)

    # 임베딩이 모두 끝난 뒤에 지워서, 중간에 실패해도 기존 인덱스가 남게 한다.
    client = get_client()
    if COLLECTION in [c.name for c in client.list_collections()]:
        client.delete_collection(COLLECTION)
    collection = create_collection(client)
    collection.add(
        ids=[c["id"] for c in chunks],
        embeddings=vectors,
        documents=[c["text"] for c in chunks],
        metadatas=[c["metadata"] for c in chunks],
    )
    print(f"{CHROMA_DIR}/{COLLECTION}에 {collection.count()}개 저장 (총 {time.time() - started:.0f}초)")


if __name__ == "__main__":
    main()
