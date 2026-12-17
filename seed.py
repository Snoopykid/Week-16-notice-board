"""seed.json을 MongoDB의 posts 컬렉션에 적재한다.

같은 ID의 글은 덮어쓰고, 화면에서 직접 쓴 글은 건드리지 않는다.
(seed 글에 화면에서 단 댓글은 덮어쓰면서 사라진다.)

    python seed.py            # 적재
    python seed.py --dry-run  # DB 없이 날짜 계산 결과만 확인
"""
import json
import os
import sys
from datetime import datetime, timedelta
from pathlib import Path

SEED_FILE = Path(__file__).with_name("seed.json")


def resolve(post, now):
    """days_ago, after_hours를 실제 시각 문자열로 바꾼 글을 돌려준다."""
    post = dict(post)
    if "days_ago" in post:
        day = now - timedelta(days=post.pop("days_ago"))
        created = day.replace(hour=9, minute=30, second=0, microsecond=0)
    else:
        created = datetime.fromisoformat(post["created_at"])
    post["created_at"] = created.isoformat()
    post["comments"] = [
        {
            "author": c["author"],
            "body": c["body"],
            "created_at": (created + timedelta(hours=c["after_hours"])).isoformat(),
        }
        for c in post["comments"]
    ]
    post["_id"] = post.pop("id")
    return post


def main():
    now = datetime.now()
    posts = [resolve(p, now) for p in json.loads(SEED_FILE.read_text(encoding="utf-8"))]

    if "--dry-run" in sys.argv:
        for p in posts:
            print(p["_id"], p["created_at"], f'댓글 {len(p["comments"])}', p["title"])
        print(f"총 {len(posts)}개")
        return

    from dotenv import load_dotenv
    from pymongo import MongoClient

    load_dotenv()
    uri = os.getenv("MONGO_URI", "mongodb://localhost:27017/jungle_board")
    db = MongoClient(uri, serverSelectionTimeoutMS=3000).get_default_database("jungle_board")
    for p in posts:
        db.posts.replace_one({"_id": p["_id"]}, p, upsert=True)
    print(f"{db.name}.posts에 seed 글 {len(posts)}개 적재 (전체 {db.posts.count_documents({})}개)")


if __name__ == "__main__":
    main()
