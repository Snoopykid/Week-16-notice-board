import os
import json
from pathlib import Path
from uuid import uuid4

import pytest
from dotenv import load_dotenv

from app import create_app
from seed import seed_database


def test_seed_tags_are_readable():
    rows = json.loads(Path('seed_data.json').read_text(encoding='utf-8'))
    assert len(rows) == 32
    assert rows[6]['tags'] == ['3주차', 'BFS']
    assert all('?' not in tag for row in rows for tag in row['tags'])


@pytest.fixture
def app():
    load_dotenv()
    uri = os.getenv('BOARD_TEST_MONGODB_URI')
    if not uri:
        pytest.skip('BOARD_TEST_MONGODB_URI is required for database integration')
    if uri == os.getenv('BOARD_MONGODB_URI'):
        pytest.fail('Test URI must differ from application URI')
    name = 'board_test_' + uuid4().hex
    application = create_app({'TESTING': True, 'BOARD_MONGODB_URI': uri,
                              'BOARD_MONGODB_DB': name})
    yield application
    application.extensions['mongo_client'].drop_database(name)
    application.extensions['mongo_client'].close()


def test_board_crud_and_seed(app):
    db = app.extensions['board_db']
    client = app.test_client()
    seed_database(db)
    seed_database(db)
    assert db.posts.count_documents({}) == 32
    detail = client.get('/api/posts/7').json['post']
    assert detail['comments'][0]['created_at'].endswith('Z')
    created = client.post('/api/posts', json={'title': '새 질문', 'body': '본문', 'tags': ['BFS']})
    assert created.status_code == 201
    post_id = created.json['post']['id']
    assert int(post_id) > 32
    assert created.json['post']['author'] == '익명'
    assert client.get('/api/posts').json['posts'][0]['id'] == post_id
    db.posts.update_one({'_id': post_id}, {'$set': {'embedding': {'old': True}}})
    comment = client.post(f'/api/posts/{post_id}/comments', json={'body': '추가 댓글'})
    assert comment.status_code == 201
    stored = db.posts.find_one({'_id': post_id})
    assert stored['revision'] == 2 and 'embedding' not in stored
    db.posts.delete_one({'_id': '3'})
    client.post('/api/posts/7/comments', json={'body': '보존할 댓글'})
    seed_database(db)
    assert db.posts.count_documents({}) == 33
    assert len(client.get('/api/posts/7').json['post']['comments']) == 2
    assert db.posts.find_one({'_id': post_id})['comments'][0]['body'] == '추가 댓글'
    assert int(client.post('/api/posts', json={'title': '다음', 'body': '본문', 'tags': []}).json['post']['id']) > int(post_id)


def test_invalid_or_missing_post(app):
    client = app.test_client()
    for payload in [{'title': ' ', 'body': '본문', 'tags': []},
                    {'title': '제목', 'body': '본문', 'tags': [3]},
                    {'title': '제목', 'body': '본문', 'tags': '태그'},
                    {'title': '제목', 'body': '본문', 'tags': [], 'author': 3},
                    {'title': '제목', 'body': 'x' * 4001, 'tags': []}, [], None]:
        response = client.post('/api/posts', json=payload)
        assert response.status_code == 400
        assert 'code' in response.json['error']
    for post_id, status in [('999', 404), ('01', 400), ('１', 400), ('abc', 400)]:
        assert client.get(f'/api/posts/{post_id}').status_code == status
        assert client.post(f'/api/posts/{post_id}/comments', json={'body': '댓글'}).status_code == status
    assert app.extensions['board_db'].posts.count_documents({}) == 0


def test_comment_limit(app):
    client = app.test_client()
    post = client.post('/api/posts', json={'title': '제목', 'body': '본문', 'tags': []}).json['post']
    for _ in range(100):
        assert client.post(f"/api/posts/{post['id']}/comments", json={'body': '댓글'}).status_code == 201
    assert client.post(f"/api/posts/{post['id']}/comments", json={'body': '초과'}).status_code == 409
    assert len(client.get(f"/api/posts/{post['id']}").json['post']['comments']) == 100


def test_invalid_json_and_database_failure(app, monkeypatch):
    from pymongo.errors import AutoReconnect
    from pymongo.collection import Collection

    client = app.test_client()
    for data, content_type in [('{', 'application/json'), ('{}', 'text/plain'),
                               ('x' * 131073, 'application/json')]:
        assert client.post('/api/posts', data=data, content_type=content_type).status_code == 400

    def fail(*args, **kwargs):
        raise AutoReconnect('private connection details')

    monkeypatch.setattr(Collection, 'find', fail)
    response = client.get('/api/posts')
    assert response.status_code == 500
    assert response.json['error']['code'] == 'database_error'
    assert 'private connection' not in response.text


def test_atomic_comment_limit_and_ids(app):
    from concurrent.futures import ThreadPoolExecutor
    from board_db import BoardDB, BoardError

    board = BoardDB(app.extensions['board_db'])
    with ThreadPoolExecutor(max_workers=8) as pool:
        posts = list(pool.map(lambda _: board.create_post('동시 생성', '본문', []), range(12)))
    assert len({post['id'] for post in posts}) == 12
    post_id = posts[0]['id']
    for _ in range(99):
        board.add_comment(post_id, '댓글')

    def comment(_):
        try:
            board.add_comment(post_id, '동시 댓글')
            return 201
        except BoardError as error:
            return error.status

    with ThreadPoolExecutor(max_workers=8) as pool:
        statuses = list(pool.map(comment, range(8)))
    assert statuses.count(201) == 1
    assert statuses.count(409) == 7
    assert len(board.get_post(post_id)['comments']) == 100


def test_missing_config(monkeypatch):
    monkeypatch.setattr('app.load_dotenv', lambda: None)
    monkeypatch.delenv('BOARD_MONGODB_URI', raising=False)
    monkeypatch.delenv('BOARD_MONGODB_DB', raising=False)
    with pytest.raises(ValueError, match='BOARD_MONGODB'):
        create_app()


def test_page(app):
    response = app.test_client().get('/')
    assert response.status_code == 200
    assert '송하우의 뇌' in response.text


def test_edit_and_delete_post_and_comment(app):
    client = app.test_client()
    db = app.extensions['board_db']
    original = client.post('/api/posts', json={'title': '원래 제목', 'body': '본문', 'tags': []}).json['post']
    path = f"/api/posts/{original['id']}"
    comment = client.post(path + '/comments', json={'body': '원래 댓글'}).json['comment']
    db.posts.update_one({'_id': original['id']}, {'$set': {'embedding': {'old': True}}})
    response = client.put(path, json={'title': '수정 제목', 'body': '수정 본문', 'tags': ['수정'], 'author': '작성자'})
    assert response.status_code == 200
    post = response.json['post']
    assert (post['title'], post['body'], post['tags'], post['author']) == ('수정 제목', '수정 본문', ['수정'], '작성자')
    assert post['created_at'] == original['created_at']
    assert post['comments'] == [comment]
    assert post['revision'] == 3
    assert 'embedding' not in db.posts.find_one({'_id': original['id']})
    comment_path = path + '/comments/' + comment['id']
    db.posts.update_one({'_id': original['id']}, {'$set': {'embedding': {'old': True}}})
    response = client.put(comment_path, json={'body': '수정 댓글', 'author': '댓글 작성자'})
    assert response.status_code == 200
    assert response.json['comment'] == {**comment, 'body': '수정 댓글', 'author': '댓글 작성자'}
    stored = db.posts.find_one({'_id': original['id']})
    assert stored['revision'] == 4 and 'embedding' not in stored
    db.posts.update_one({'_id': original['id']}, {'$set': {'embedding': {'old': True}}})
    assert client.delete(comment_path).status_code == 200
    stored = db.posts.find_one({'_id': original['id']})
    assert stored['comments'] == [] and stored['revision'] == 5 and 'embedding' not in stored
    client.post(path + '/comments', json={'body': '함께 삭제할 댓글'})
    assert client.delete(path).status_code == 200
    assert client.get(path).status_code == 404
    assert db.posts.count_documents({}) == 0


def test_edit_delete_validation_and_missing_targets(app):
    client = app.test_client()
    post = client.post('/api/posts', json={'title': '제목', 'body': '본문', 'tags': []}).json['post']
    path = f"/api/posts/{post['id']}"
    for payload in [{'title': ' ', 'body': '본문', 'tags': []},
                    {'title': '제목', 'body': '본문', 'tags': [1]}, [],
                    {'title': '제목', 'body': 'x' * 4001, 'tags': []}]:
        assert client.put(path, json=payload).status_code == 400
    assert client.get(path).json['post'] == post
    missing_comment = path + '/comments/' + '0' * 24
    assert client.put(missing_comment, json={'body': '댓글'}).status_code == 404
    assert client.delete(missing_comment).status_code == 404
    assert client.put(missing_comment, json={'body': ' '}).status_code == 400
    for method in [client.put, client.delete]:
        kwargs = {'json': {'title': '제목', 'body': '본문', 'tags': []}} if method == client.put else {}
        assert method('/api/posts/999', **kwargs).status_code == 404
        assert method('/api/posts/01', **kwargs).status_code == 400
        assert method(path + '/comments/invalid', **kwargs).status_code == 400
    assert client.get(path).json['post'] == post
