"""샌드박스 실험의 순수 계산: 데이터셋 읽기, 설정별 청크 분할, 검색·답변 채점과 합계.

DB·OpenAI 호출은 experiments.py가 맡는다. 여기 함수는 입력만으로 결과가 정해진다.
"""
import json
import re
from pathlib import Path
from statistics import median

from backend.rag_index import split_text


ROOT = Path(__file__).resolve().parent.parent
DATASET = Path(__file__).resolve().parent / "datasets" / "rag_eval.json"
SPLITS = ("tune", "eval", "all")

# 실험 B: 현재 설정에서 한 번에 한 조건만 바꾼다.
CHUNK_CONFIGS = {
    "baseline": {"label": "1,000 / 150, 문단 경계 우선 (현재)", "size": 1000, "overlap": 150, "boundary_window": 200},
    "no_overlap": {"label": "1,000 / 0, 문단 경계 우선", "size": 1000, "overlap": 0, "boundary_window": 200},
    "short": {"label": "600 / 150, 문단 경계 우선", "size": 600, "overlap": 150, "boundary_window": 200},
    "fixed": {"label": "1,000 / 150, 고정 길이", "size": 1000, "overlap": 150, "boundary_window": 0},
}
BASELINE = "baseline"
TOP_K = 5
THRESHOLD = 0.30
# 청킹 비교 뒤 같은 벡터로 재평가하는 top-k·임계값 조합
K_THRESHOLD_GRID = [(k, threshold) for k in (3, 5) for threshold in (0.20, 0.30, 0.40)]


def read_text(relative_path):
    # 서비스는 파일 바이트를 그대로 디코딩하므로 줄바꿈 변환 없이 읽는다.
    with open(ROOT / relative_path, encoding="utf-8", newline="") as file:
        return file.read()


def load_dataset():
    data = json.loads(DATASET.read_text(encoding="utf-8"))
    sources = []
    for doc in data["documents"]:
        if "pages" in doc:
            pages = [{"page": number, "text": read_text(path)} for number, path in enumerate(doc["pages"], 1)]
        else:
            pages = [{"page": None, "text": read_text(doc["path"])}]
        sources.append({"id": doc["id"], "title": doc["title"], "kind": "file", "split": doc["split"],
                        "doc_type": doc["doc_type"], "pages": pages})

    # 서비스처럼 seed 목표(제목+본문+태그)와 메모도 검색 대상에 넣어 혼동 가능한 출처로 쓴다.
    seed = json.loads(read_text(data["seed_goals"]))
    for goal in seed["goals"]:
        goal_text = "\n\n".join((goal["title"], goal["body"], ", ".join(goal["tags"])))
        sources.append({"id": f"goal:{goal['title']}", "title": goal["title"], "kind": "goal", "split": "seed",
                        "doc_type": "목표", "pages": [{"page": None, "text": goal_text}]})
        for number, note in enumerate(goal.get("notes", []), 1):
            sources.append({"id": f"note:{goal['title']}#{number}", "title": f"{goal['title']} 메모 {number}",
                            "kind": "note", "split": "seed", "doc_type": "메모",
                            "pages": [{"page": None, "text": note["body"]}]})
    return sources, data["questions"]


def select_questions(questions, split):
    return [question for question in questions if split == "all" or question["split"] == split]


def chunk_corpus(sources, config):
    chunks = []
    for source in sources:
        for page in source["pages"]:
            text = page["text"]
            search_from = 0
            for content in split_text(text, config["size"], config["overlap"], config["boundary_window"]):
                # split_text는 원문 조각을 순서대로 내므로 다음 조각의 시작은 항상 이전 시작보다 뒤다.
                start = text.index(content, search_from)
                search_from = start + 1
                if not content.strip():
                    continue
                chunks.append({
                    "index": len(chunks), "source_id": source["id"], "title": source["title"],
                    "kind": source["kind"], "page": page["page"], "start": start,
                    "end": start + len(content), "content": content,
                })
    return chunks


def normalize(text):
    return re.sub(r"\s+", " ", text).strip()


def compact(text):
    return re.sub(r"\s+", "", text).lower()


def supports_item(chunk, item):
    """근거 항목(대체 출처 목록) 중 하나가 이 청크에 온전히 들어 있는지."""
    for alternative in item:
        if alternative["source"] != chunk["source_id"]:
            continue
        if alternative.get("page") is not None and alternative["page"] != chunk["page"]:
            continue
        if normalize(alternative["text"]) in normalize(chunk["content"]):
            return True
    return False


def supported_items(question, chunk):
    return [number for number, item in enumerate(question["evidence"]) if supports_item(chunk, item)]


def duplicate_chars(chunks):
    """같은 원문 구간이 여러 청크에 겹쳐 들어간 문자 수(겹침 때문에 생기는 중복)."""
    by_page = {}
    for chunk in chunks:
        by_page.setdefault((chunk["source_id"], chunk["page"]), []).append((chunk["start"], chunk["end"]))
    duplicated = 0
    for spans in by_page.values():
        spans.sort()
        covered_until = -1
        for start, end in spans:
            if start < covered_until:
                duplicated += min(end, covered_until) - start
            covered_until = max(covered_until, end)
    return duplicated


def evaluate_retrieval(question, ranked, chunks, k=TOP_K, threshold=THRESHOLD):
    """ranked: 임계값·k 적용 전 전체 순위 [{"index", "score"}], 점수 내림차순."""
    returned = [row for row in ranked if row["score"] >= threshold][:k]
    top = [{"rank": rank, "score": row["score"], "chunk": row["index"],
            "supports": supported_items(question, chunks[row["index"]])}
           for rank, row in enumerate(returned, 1)]
    returned_chunks = [chunks[row["chunk"]] for row in top]
    result = {
        "question_id": question["id"], "returned": top, "returned_count": len(top),
        "context_chars": sum(len(chunk["content"]) for chunk in returned_chunks),
        "duplicate_chars": duplicate_chars(returned_chunks),
        "top_score": ranked[0]["score"] if ranked else None,
    }
    total = len(question["evidence"])
    if total == 0:
        return result

    found = {number for row in top for number in row["supports"]}
    first_rank = next((row["rank"] for row in top if row["supports"]), None)
    raw_rank = next((rank for rank, row in enumerate(ranked, 1)
                     if supported_items(question, chunks[row["index"]])), None)
    raw_score = ranked[raw_rank - 1]["score"] if raw_rank else None
    if first_rank is not None:
        miss_reason = None
    elif raw_rank is None:
        miss_reason = "NOT_IN_ANY_CHUNK"
    elif raw_score < threshold:
        miss_reason = "BELOW_THRESHOLD"
    else:
        miss_reason = "OUTSIDE_TOP_K"
    result.update({
        "first_rank": first_rank, "raw_rank": raw_rank, "raw_score": raw_score,
        "evidence_found": len(found), "evidence_total": total,
        "single_chunk_all": any(len(row["supports"]) == total for row in top),
        "miss_reason": miss_reason,
    })
    return result


def evidence_preserved(questions, chunks):
    """정답 근거 항목 중 어떤 청크 하나에 온전히 들어 있는 항목의 수."""
    items = [(question, item) for question in questions for item in question["evidence"]]
    kept = sum(1 for _, item in items if any(supports_item(chunk, item) for chunk in chunks))
    return {"kept": kept, "total": len(items)}


def describe(values):
    if not values:
        return None
    return {"min": min(values), "median": median(values), "max": max(values)}


def summarize_retrieval(results):
    answerable = [result for result in results if "evidence_total" in result]
    unanswerable = [result for result in results if "evidence_total" not in result]
    hits = [result for result in answerable if result["first_rank"] is not None]
    misses = {}
    for result in answerable:
        if result["miss_reason"]:
            misses[result["miss_reason"]] = misses.get(result["miss_reason"], 0) + 1
    context_chars = sum(result["context_chars"] for result in results)
    return {
        "answerable": len(answerable),
        "first_evidence_in_top_k": len(hits),
        "all_evidence_found": sum(1 for result in answerable if result["evidence_found"] == result["evidence_total"]),
        "all_evidence_in_one_chunk": sum(1 for result in answerable if result["single_chunk_all"]),
        "evidence_items_found": sum(result["evidence_found"] for result in answerable),
        "evidence_items_total": sum(result["evidence_total"] for result in answerable),
        "mrr": round(sum(1 / result["first_rank"] for result in hits) / len(answerable), 4) if answerable else None,
        "miss_reasons": misses,
        "unanswerable": len(unanswerable),
        "unanswerable_no_match": sum(1 for result in unanswerable if result["returned_count"] == 0),
        "evidence_scores": describe([result["raw_score"] for result in answerable if result["raw_score"] is not None]),
        "unanswerable_top_scores": describe([result["top_score"] for result in unanswerable
                                             if result["top_score"] is not None]),
        "mean_context_chars": round(context_chars / len(results)) if results else 0,
        "duplicate_ratio": round(sum(result["duplicate_chars"] for result in results) / context_chars, 4)
        if context_chars else 0,
    }


def check_answer(question, answer, provided_chunks):
    """자동 채점: 필요한 사실 문자열의 포함 여부, 인용의 유효성, 근거 부족 표시."""
    text = compact(answer["content"])
    matched = [any(compact(option) in text for option in options) for options in question["facts"]]
    wrong = [fact for fact in question.get("wrong_facts", []) if compact(fact) in text]
    labels = {f"C{number}": chunk for number, chunk in enumerate(provided_chunks, 1)}
    cited = list(dict.fromkeys(answer["citations"]))
    valid = [label for label in cited if label in labels]
    supporting = [label for label in valid if supported_items(question, labels[label])]
    return {
        "facts_matched": sum(matched), "facts_total": len(matched), "fact_hits": matched,
        "wrong_facts": wrong, "insufficient": answer["insufficient_evidence"],
        "citations": cited, "invalid_citations": len(cited) - len(valid), "supporting_citations": len(supporting),
    }


def summarize_generation(questions, rows):
    """rows: 질문 순서대로 {"check", "usage", "seconds"} 또는 {"error"}."""
    by_id = {question["id"]: question for question in questions}
    done = [row for row in rows if "check" in row]
    answerable = [row for row in done if by_id[row["question_id"]]["evidence"]]
    unanswerable = [row for row in done if not by_id[row["question_id"]]["evidence"]]
    confusable = [row for row in done if by_id[row["question_id"]].get("wrong_facts")]
    facts_total = sum(row["check"]["facts_total"] for row in answerable)
    cited = sum(len(row["check"]["citations"]) for row in done)
    return {
        "completed": len(done), "failed": len(rows) - len(done),
        "answerable": len(answerable),
        "fact_recall": round(sum(row["check"]["facts_matched"] for row in answerable) / facts_total, 4)
        if facts_total else None,
        "fully_correct": sum(1 for row in answerable
                             if row["check"]["facts_matched"] == row["check"]["facts_total"]),
        "answerable_marked_insufficient": sum(1 for row in answerable if row["check"]["insufficient"]),
        "unanswerable": len(unanswerable),
        "unanswerable_marked_insufficient": sum(1 for row in unanswerable if row["check"]["insufficient"]),
        "confusable": len(confusable),
        "confused": sum(1 for row in confusable if row["check"]["wrong_facts"]),
        "citations": cited,
        "invalid_citations": sum(row["check"]["invalid_citations"] for row in done),
        "supporting_citations": sum(row["check"]["supporting_citations"] for row in done),
        "input_tokens": describe([row["usage"]["input_tokens"] for row in done if row["usage"]]),
        "output_tokens": describe([row["usage"]["output_tokens"] for row in done if row["usage"]]),
        "seconds": describe([row["seconds"] for row in done]),
    }
