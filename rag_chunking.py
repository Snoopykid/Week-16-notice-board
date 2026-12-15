"""Token-bounded chunks for the D retrieval index."""

from llm import EMBEDDING_MODEL, call

D_MAX_TOKENS = 1000
D_OVERLAP_TOKENS = 130


def count_tokens(value):
    return call(EMBEDDING_MODEL, "countTokens", {
        "contents": [{"parts": [{"text": value}]}],
    })["totalTokens"]


def token_chunks(text, prefix, limit, overlap, tokens=count_tokens):
    start = 0
    width = max(1, limit * 2)
    while start < len(text):
        end = min(len(text), start + width)
        size = tokens(prefix + text[start:end].strip())
        while size > limit:
            if end - start == 1:
                raise ValueError("청크 제목과 태그를 포함한 입력이 토큰 상한을 넘습니다.")
            end = start + max(1, int((end-start) * limit/size * .98))
            size = tokens(prefix + text[start:end].strip())
        if end < len(text):
            mark = max(text.rfind("\n", start+(end-start)*4//5, end),
                       text.rfind(" ", start+(end-start)*4//5, end))
            if mark > start and tokens(prefix + text[start:mark+1].strip()) <= limit:
                end = mark+1
        part = text[start:end].strip()
        if part:
            yield part
        if end == len(text):
            break
        tail = 0
        if overlap:
            tail = min(end-start-1, max(1, int((end-start)*overlap/max(size, 1))))
            while tail > 1 and tokens(text[end-tail:end]) > overlap:
                tail = max(1, int(tail*.85))
        start = end-tail


def document_prefix(title, tags, comment=False):
    prefix = f"title: {title} | text: "
    if tags:
        prefix += f"태그: {', '.join(tags)}\n"
    return prefix + ("댓글: " if comment else "")


def d_documents(title, body, tags, comments, tokens=count_tokens,
                limit=D_MAX_TOKENS, overlap=D_OVERLAP_TOKENS):
    for source, comment in [(body, False), *((row["body"], True) for row in comments)]:
        prefix = document_prefix(title, tags, comment)
        for part in token_chunks(source.strip(), prefix, limit, overlap, tokens):
            yield prefix+part
