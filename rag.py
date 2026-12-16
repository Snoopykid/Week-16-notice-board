from math import sqrt
import re

MODEL = "gemini-embedding-2"

# 적재 스크립트와 Flask의 검색 API가 함께 쓰는 도우미 함수들이다.
def build_search_text(post):
    # MongoDB에서 읽은 글 한 편의 필드를 검색에 사용할 텍스트로 모은다.
    sections = [
        f"제목: {post['title']}",
        f"본문: {post['body']}",
        f"태그: {', '.join(post['tags'])}",
    ]

    # 댓글이 여러 개면 본문만 꺼내 한 줄씩 붙인다.
    comments = [comment["body"] for comment in post["comments"]]
    if comments:
        sections.append("댓글:\n" + "\n".join(comments))

    return "\n\n".join(sections)

def paragraphs(text, limit):
    if limit < 1:
        raise ValueError("청크 크기는 양수여야 합니다.")
    for part in text.replace("\r\n", "\n").split("\n\n"):
        part = part.strip()
        while len(part) > limit:
            # 끝에 가까운 문장 경계부터 찾고, 없으면 공백 또는 글자 수로 자른다.
            window = part[:limit + 1]
            end = max((m.start() for m in re.finditer(r"(?<=[.!?。！？])\s", window)), default=0)
            if not end:
                end = max((m.start() for m in re.finditer(r"\s", window)), default=limit)
            yield part[:end].strip()
            part = part[end:].lstrip()
        if part:
            yield part


def split_into_chunks(text, target_chars=300):
    chunks = []
    current_chunk = ""

    for paragraph in paragraphs(text, target_chars):
        paragraph = paragraph.strip()
        if not paragraph:
            continue

        # 같은 조각에 다음 문단까지 넣어도 되는지 미리 본다.
        combined = f"{current_chunk}\n\n{paragraph}" if current_chunk else paragraph

        # 목표 크기를 넘으면 지금까지 모은 문단을 저장하고 새 조각을 시작한다.
        if current_chunk and len(combined) > target_chars:
            chunks.append(current_chunk)
            current_chunk = paragraph
        else:
            current_chunk = combined

    # 반복이 끝났을 때 마지막으로 모아 둔 조각도 저장한다.
    if current_chunk:
        chunks.append(current_chunk)

    return chunks

def cosine_similarity(left, right):
    # 벡터의 크기로 나눠 두 벡터가 가리키는 방향이 얼마나 비슷한지 비교한다.
    dot_product = sum(a * b for a, b in zip(left, right, strict=True))
    left_length = sqrt(sum(value * value for value in left))
    right_length = sqrt(sum(value * value for value in right))
    return dot_product / (left_length * right_length)

def find_relevant_chunks(question, gemini, collection, top_k=3, *, post_ids=None, trace=None):
    # 적재할 때와 같은 임베딩 모델로 질문을 벡터로 바꾼다.
    model = MODEL
    result = gemini.models.embed_content(
        model=model,
        contents=f"task: question answering | query: {question}",
    )
    question_vector = result.embeddings[0].values
    if trace is not None:
        trace.append(f"질문 임베딩 · {model} ({len(question_vector)}차원)")

    # MongoDB에서 같은 모델의 청크를 읽고, 파이썬에서 유사도를 직접 계산한다.
    filters = {"embedding_model": model}
    if post_ids is not None:
        filters["post_id"] = {"$in": post_ids}

    ranked = []
    for chunk in collection.find(filters):
        score = cosine_similarity(question_vector, chunk["embedding"])
        ranked.append((score, chunk))

    # 호출한 쪽에서 원문과 출처 정보도 쓸 수 있도록 점수와 청크를 함께 돌려준다.
    ranked.sort(key=lambda item: item[0], reverse=True)
    if trace is not None:
        trace.append(f"코사인 유사도 비교 · 청크 {len(ranked)}개")
        trace.append(f"상위 청크 {len(ranked[:top_k])}개 선택")
    return ranked[:top_k]
