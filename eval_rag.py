"""튜닝 세트로 RAG를 평가한다. --answer 말고는 LLM을 부르지 않는다.

    python eval_rag.py                        # rag.py의 현재 설정
    python eval_rag.py --top-k 8 --max-per-post 1
    python eval_rag.py --sweep                # top-k, 글당 chunk 수 조합 비교
    python eval_rag.py --answer               # 답변까지 만들어 근거 부족 판단 확인 (LLM 호출)
    python eval_rag.py --final                # 최종 세트를 API로 돌려 rag_logs에 남김 (설정 확정 후 한 번만)
    python eval_rag.py --dense                # 하이브리드를 끄고 dense만으로 (전후 비교용, 0064)

질문과 정답은 docs/RAG-테스트-계획.md 3절을 옮긴 채점표다. RAG 코드와 프롬프트에는 넣지 않는다.
최종 세트(F01~F05)는 설정을 확정한 뒤 옮겼다. 결과를 보고 설정을 고치지 않는다.
"""
import argparse
import os
import time

import rag
from rag import MAX_PER_POST, TOP_K, answer_question, vector_search

# (ID, 질문, 핵심 글, 관련 글). 핵심 글이 비어 있으면 근거 부족 질문이다.
TUNING_SET = [
    ("T01", "프로세스를 바꿀 때 왜 느려지는지 이해가 안 가요", ["p17"], ["p01", "p07"]),
    ("T02", "스레드가 CPU를 양보하면서 기다리지 않고 재우는 방법이 뭔가요", ["p21", "p01"], ["p03", "p04"]),
    ("T03", "락이 연달아 꼬여서 기다릴 때 우선순위를 어떻게 올려주나요", ["p20", "p01"], ["p03"]),
    ("T04", "요청한 것보다 큰 덩어리를 주는 이유가 뭔가요", ["p18", "p05"], ["p06"]),
    ("T05", "배열 범위를 넘었는데 바로 안 죽고 나중에 에러가 났어요", ["p08", "p19"], ["p09"]),
    ("T06", "free한 블록을 이웃이랑 합치는 규칙이 궁금해요", ["p06", "p24"], ["p15", "p05", "p18"]),
    ("T07", "점화식을 못 세우겠을 때 어떻게 접근하나요", ["p10", "p23"], []),
    ("T08", "다른 파일의 전역 값을 쓰려면 어떻게 해야 하나요", ["p04"], []),
    ("T09", "AI가 만든 코드를 그대로 제출해도 되는지 고민돼요", ["p31"], ["p03", "p13", "p12"]),
    ("T10", "긴 문서를 나눌 때 길이를 얼마로 하면 되나요", ["p26"], []),
    ("T11", "TCP 연결은 왜 세 번 주고받아야 하나요", [], []),
    ("T12", "도커 컨테이너와 가상머신은 뭐가 다른가요", [], []),
    ("T13", "두 스레드가 서로 상대가 가진 락을 기다리다 멈췄는데 어떻게 풀어야 하나요", [], []),
    ("T14", "메모리가 부족하면 어떤 페이지를 먼저 내보내야 하나요", [], []),
    ("T15", "조회가 느릴 때 데이터베이스 인덱스는 어떻게 도움이 되나요", [], []),
    ("T16", "실수로 올린 커밋을 git에서 되돌리려면 어떻게 하나요", [], []),
    ("T17", "간선마다 가중치가 다를 때 최단 거리는 어떻게 구하나요", [], []),
    ("T18", "퀵 정렬이 최악의 경우에 느려지는 이유가 뭔가요", [], []),
]

FINAL_SET = [
    ("F01", "문맥 교환 비용이 헷갈린다", ["p17", "p01"], ["p07"]),
    ("F02", "버디 시스템에서 낭비되는 공간을 줄이려면 어떤 아이디어가 있나요", ["p05"], ["p18", "p06"]),
    ("F03", "스택이 깨졌다는 오류의 원인을 GDB로 따라가는 방법이 궁금해요", ["p08"], ["p19", "p09"]),
    ("F04", "임베딩 모델을 갈아끼우면 저장한 벡터는 그대로 써도 되나요", ["p27"], []),
    ("F05", "OAuth 로그인은 어떤 순서로 동작하나요", [], []),
]

DEPTH = 20  # 순위를 볼 때 top-k 밖까지 확인하는 깊이


def llm_interval():
    """Gemini 무료 등급의 분당 5회 제한을 넘지 않게 쉬는 시간(초)."""
    return 13 if os.getenv("CHAT_MODEL", "").startswith("gemini") else 0



def score(hits, core, related, top_k):
    """한 질문의 검색 결과를 채점한다. 순위는 chunk 기준이다."""
    top = hits[:top_k]
    top_ids = [h["post_id"] for h in top]
    found = [p for p in core if p in top_ids]
    return {
        "rank": next((i for i, h in enumerate(hits, 1) if h["post_id"] in core), None),
        "hit": bool(found),
        "found": f"{len(found)}/{len(core)}",
        "related_only": not found and any(p in top_ids for p in related),
        "top1": min(h["distance"] for h in top),  # 하이브리드는 거리순이 아니라 가장 가까운 값을 본다
        "top_posts": " ".join(f"{h['post_id']}({h['distance']:.3f})" for h in top),
    }


def report(top_k, max_per_post):
    print(f"{'하이브리드' if rag.HYBRID else 'dense'}, top-k={top_k}, 글당 최대 {max_per_post}개. "
          "거리는 코사인 거리(작을수록 비슷함)\n")
    print("| ID | hit | 첫 핵심 글 순위 | 핵심 글 | 1위 거리 | 상위 결과 |")
    print("|---|---|---|---|---|---|")
    hit_count, answered, unanswered = 0, [], []
    for qid, question, core, related in TUNING_SET:
        hits = vector_search(question, top_k=max(DEPTH, top_k), max_per_post=max_per_post)
        s = score(hits, core, related, top_k)
        if core:
            answered.append((s["top1"], qid))
            hit_count += s["hit"]
            mark = "O" if s["hit"] else "관련만" if s["related_only"] else "X"
            rank, found = s["rank"] or f"{DEPTH}위 밖", s["found"]
        else:
            unanswered.append((s["top1"], qid))
            mark, rank, found = "-", "-", "(근거 부족 질문)"
        print(f"| {qid} | {mark} | {rank} | {found} | {s['top1']:.3f} | {s['top_posts']} |")

    far, far_id = max(answered)
    near, near_id = min(unanswered)
    print(f"\nhit@{top_k}: {hit_count}/{len(answered)}")
    print(f"답 있는 질문의 1위 거리 중 가장 먼 것: {far:.3f} ({far_id})")
    print(f"답 없는 질문의 1위 거리 중 가장 가까운 것: {near:.3f} ({near_id})")
    print(f"간격: {near - far:+.3f} (음수면 기준값 하나로 나눌 수 없음)")


def sweep():
    print("| top-k | 글당 최대 | hit@k | 들어온 핵심 글 |")
    print("|---|---|---|---|")
    for max_per_post in (1, 2, 3):
        results = [(vector_search(q, top_k=DEPTH, max_per_post=max_per_post), core)
                   for _, q, core, _ in TUNING_SET if core]
        for top_k in (3, 5, 8):
            found = [len({h["post_id"] for h in hits[:top_k]} & set(core)) for hits, core in results]
            total = sum(len(core) for _, core in results)
            print(f"| {top_k} | {max_per_post} | {sum(map(bool, found))}/{len(results)} "
                  f"| {sum(found)}/{total} |")


def check_answers():
    """근거 부족 두 단계 판단을 확인한다. 답변 내용은 사람이 읽고 채점한다."""
    false_rejects, rejected, answered, unanswered = [], 0, 0, 0
    for qid, question, core, _ in TUNING_SET:
        result = answer_question(question)
        stage = "LLM" if result["llm_called"] else "거리"
        if result["llm_called"]:
            time.sleep(llm_interval())
        verdict = "답변" if result["grounded"] else f"거절({stage})"
        print(f"{qid} {verdict}\n    {' '.join(result['answer'].split())}", flush=True)
        if core:
            answered += 1
            if not result["grounded"]:
                false_rejects.append(qid)
        else:
            unanswered += 1
            rejected += not result["grounded"]
    print(f"\n오탐(답 있는데 거절): {len(false_rejects)}/{answered} {' '.join(false_rejects)}")
    print(f"근거 부족 정답(답 없는데 거절): {rejected}/{unanswered}")


def run_final():
    """웹 API를 그대로 호출해 rag_logs에 남긴다."""
    from app import app, rag_logs

    client = app.test_client()
    for qid, question, core, related in FINAL_SET:
        response = client.post("/api/rag/ask", json={"question": question})
        log = rag_logs.find_one({"question": question}, sort=[("_id", -1)])
        print(f"\n## {qid} {question}\nHTTP {response.status_code} {response.get_json()}")
        if "error" in log:
            print("오류:", log["error"][:200])
        else:
            s = score(log["chunks"], core, related, TOP_K) if log["chunks"] else None
            print(f"핵심 글 순위 {s and s['rank']}, 들어온 핵심 글 {s and s['found']}, {s and s['top_posts']}")
            if log["llm_called"]:
                time.sleep(llm_interval())


def main():
    parser = argparse.ArgumentParser(description="튜닝 세트 검색 평가")
    parser.add_argument("--top-k", type=int, default=TOP_K)
    parser.add_argument("--max-per-post", type=int, default=MAX_PER_POST)
    parser.add_argument("--sweep", action="store_true")
    parser.add_argument("--answer", action="store_true")
    parser.add_argument("--final", action="store_true")
    parser.add_argument("--dense", action="store_true", help="하이브리드를 끄고 dense만 쓴다")
    args = parser.parse_args()
    if args.dense:
        rag.HYBRID = False
    if args.top_k < 1 or args.max_per_post < 1:
        parser.error("top-k와 글당 최대 chunk 수는 1 이상이어야 합니다.")
    if args.final:
        run_final()
    elif args.answer:
        check_answers()
    elif args.sweep:
        sweep()
    else:
        report(args.top_k, args.max_per_post)


if __name__ == "__main__":
    main()
