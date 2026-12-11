"""Insert the 32 reviewed learning posts without replacing existing data."""
import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

from bson import ObjectId
from pymongo.errors import DuplicateKeyError

from mongo_schema import initialize_database


def seed_database(db):
    initialize_database(db)
    rows = json.loads(Path(__file__).with_name('seed_data.json').read_text(encoding='utf-8'))
    for row in rows:
        created = datetime(2026, 12, 1, 9, tzinfo=timezone.utc) + timedelta(hours=int(row['id']))
        post = {'_id': row['id'], 'title': row['title'], 'body': row['body'],
                'author': ['코드새싹', '정글탐험가', '메모리곰', '큐레이터'][int(row['id']) % 4],
                'tags': row['tags'], 'created_at': created, 'revision': 1,
                'comments': [{'id': ObjectId(), 'author': '배움친구', 'body': row['comment'],
                              'created_at': created + timedelta(minutes=30)}]}
        try:
            db.posts.update_one({'_id': row['id']}, {'$setOnInsert': post}, upsert=True)
        except DuplicateKeyError:
            if db.posts.find_one({'_id': row['id']}) is None:
                raise
    return db.posts.count_documents({'_id': {'$in': [str(n) for n in range(1, 33)]}})


if __name__ == '__main__':
    from app import create_app
    app = create_app()
    try:
        print(f"Seed posts: {seed_database(app.extensions['board_db'])}/32")
    finally:
        app.extensions['mongo_client'].close()
