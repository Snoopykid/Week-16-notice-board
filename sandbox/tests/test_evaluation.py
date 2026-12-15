import unittest

from backend.rag_index import split_text
from sandbox import evaluation as ev


def chunk(index, source, content, start=0, page=None):
    return {"index": index, "source_id": source, "title": source, "kind": "file", "page": page,
            "start": start, "end": start + len(content), "content": content}


QUESTION = {"id": "q", "question": "?", "facts": [["13:00", "13시"], ["HDMI"]], "wrong_facts": ["12:00"],
            "evidence": [[{"source": "a", "text": "마감 13:00"}], [{"source": "b", "text": "HDMI 어댑터"}]]}


class EvaluationTests(unittest.TestCase):
    def test_dataset_evidence_exists_in_its_source(self):
        sources, questions = ev.load_dataset()
        by_id = {source["id"]: source for source in sources}
        splits = {source["id"]: source["split"] for source in sources}
        for question in questions:
            self.assertIn(question["split"], ("tune", "eval"))
            for item in question["evidence"]:
                for alternative in item:
                    pages = [page for page in by_id[alternative["source"]]["pages"]
                             if alternative.get("page") in (None, page["page"])]
                    self.assertTrue(any(ev.normalize(alternative["text"]) in ev.normalize(page["text"])
                                        for page in pages), (question["id"], alternative))
                # 설정 조정 자료와 평가 자료는 문서 단위로 나뉜다(seed 목표·메모는 공통 대체 출처).
                self.assertIn(splits[item[0]["source"]], (question["split"], "seed"), question["id"])

    def test_split_parameters_keep_service_default_and_allow_fixed_length(self):
        text = ("가" * 900 + "\n\n") + "나" * 300
        self.assertEqual(list(split_text(text)), list(split_text(text, 1000, 150, 200)))
        self.assertEqual(len(next(split_text(text))), 902)  # 문단 경계에서 자름
        fixed = list(split_text(text, 1000, 150, 0))
        self.assertEqual(len(fixed[0]), 1000)
        self.assertEqual(fixed[0][-150:], fixed[1][:150])

    def test_miss_reasons_distinguish_threshold_rank_and_split_evidence(self):
        chunks = [chunk(0, "x", "관련 없음"), chunk(1, "a", "마감 13:00 입니다"), chunk(2, "b", "HDMI")]
        ranked = [{"index": 0, "score": 0.9}, {"index": 1, "score": 0.5}, {"index": 2, "score": 0.4}]
        outside = ev.evaluate_retrieval(QUESTION, ranked, chunks, k=1, threshold=0.3)
        self.assertEqual((outside["first_rank"], outside["raw_rank"], outside["miss_reason"]), (None, 2, "OUTSIDE_TOP_K"))
        below = ev.evaluate_retrieval(QUESTION, ranked, chunks, k=5, threshold=0.6)
        self.assertEqual(below["miss_reason"], "BELOW_THRESHOLD")
        hit = ev.evaluate_retrieval(QUESTION, ranked, chunks, k=5, threshold=0.3)
        self.assertEqual((hit["first_rank"], hit["evidence_found"], hit["single_chunk_all"]), (2, 1, False))
        # "HDMI 어댑터"가 두 청크로 갈라지면 어느 청크에도 온전히 없다.
        split = [chunk(0, "b", "HDMI"), chunk(1, "b", " 어댑터", start=4)]
        result = ev.evaluate_retrieval({**QUESTION, "evidence": QUESTION["evidence"][1:]},
                                       [{"index": 0, "score": 0.9}, {"index": 1, "score": 0.8}], split)
        self.assertEqual(result["miss_reason"], "NOT_IN_ANY_CHUNK")

    def test_duplicate_chars_counts_only_overlapping_spans(self):
        chunks = [chunk(0, "a", "x" * 100, start=0), chunk(1, "a", "x" * 100, start=80),
                  chunk(2, "a", "x" * 10, start=300), chunk(3, "a", "x" * 50, start=60, page=2)]
        self.assertEqual(ev.duplicate_chars(chunks), 20)

    def test_check_answer_scores_facts_confusion_and_citations(self):
        provided = [chunk(0, "a", "마감 13:00"), chunk(1, "x", "무관")]
        answer = {"content": "마감은 13 시가 아니라 12:00입니다. HDMI 필요", "insufficient_evidence": False,
                  "citations": ["C1", "C2", "C9", "C1"]}
        check = ev.check_answer(QUESTION, answer, provided)
        self.assertEqual((check["facts_matched"], check["facts_total"]), (2, 2))  # 공백 무시: "13 시"
        self.assertEqual(check["wrong_facts"], ["12:00"])
        self.assertEqual((check["invalid_citations"], check["supporting_citations"]), (1, 1))


if __name__ == "__main__":
    unittest.main()
