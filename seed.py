"""Initialize the database and insert repeatable demonstration data."""
from pathlib import Path
from app import db
import sys

topics = {
    "운영체제": ["프로세스와 스레드", "문맥 교환", "가상 메모리", "교착 상태", "스케줄링", "시스템 호출"],
    "네트워크": ["TCP와 UDP", "HTTP 상태 코드", "DNS 조회", "TLS 연결", "쿠키와 세션", "네트워크 지연"],
    "알고리즘": ["너비 우선 탐색", "깊이 우선 탐색", "이진 탐색", "동적 계획법", "시간 복잡도", "해시 충돌"],
    "AI": ["RAG 청크 크기", "임베딩", "벡터 유사도", "프롬프트 인젝션", "검색 출처", "모델 평가"],
    "프로젝트": ["코드 리뷰", "오류 처리", "테스트 설계", "데이터 모델", "회고 작성", "배포 점검"],
}
with db() as conn:
    conn.execute(Path("schema.sql").read_text(encoding="utf-8"))
    if conn.execute("SELECT 1 FROM imported_posts LIMIT 1").fetchone():
        sys.exit("수집 게시글이 이미 있어 예시 시드는 추가하지 않습니다.")
    for category, names in topics.items():
        tag = conn.execute("INSERT INTO tags(name) VALUES (%s) ON CONFLICT(name) DO UPDATE SET name=EXCLUDED.name RETURNING id", (category.lower(),)).fetchone()
        for index, name in enumerate(names):
            key = f"{category}:{name}"
            if conn.execute("SELECT 1 FROM seed_records WHERE seed_key=%s", (key,)).fetchone():
                continue
            post = conn.execute("INSERT INTO posts(title,body,author) VALUES (%s,%s,%s) RETURNING id", (f"{name}을 이해하는 방법", f"{name}을 학습하고 있습니다. 핵심 개념과 실제 적용 사례를 어떻게 정리하면 좋을까요?\n함께 비교하면 좋은 개념도 궁금합니다.", f"student{index+1:02d}")).fetchone()
            conn.execute("INSERT INTO seed_records(seed_key,post_id) VALUES (%s,%s)", (key,post["id"]))
            conn.execute("INSERT INTO post_tags(post_id,tag_id) VALUES (%s,%s)", (post["id"],tag["id"]))
            conn.execute("INSERT INTO comments(post_id,author,body) VALUES (%s,%s,%s)", (post["id"],"mentor",f"{name}의 정의를 정리하고 작은 예제로 직접 확인해 보세요."))
print("스키마 및 시드 데이터 준비 완료")
