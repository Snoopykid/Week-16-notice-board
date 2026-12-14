"""Shared board operations for Flask and the future MCP process."""
import re
from datetime import datetime, timezone

from bson import ObjectId
from pymongo import ReturnDocument


class BoardError(Exception):
    def __init__(self, code, message, status=400):
        self.code, self.message, self.status = code, message, status
        super().__init__(message)


def text(value, label, limit, required=True):
    if not isinstance(value, str) or len(value) > limit or (required and not value.strip()):
        raise BoardError('invalid_input', f'{label}: 문자열과 길이 제한을 확인하세요 (최대 {limit}자).')
    return value.strip()


def validate_id(post_id):
    if not isinstance(post_id, str) or not re.fullmatch(r'[1-9][0-9]{0,18}', post_id):
        raise BoardError('invalid_id', '글 ID는 1~19자리 양의 ASCII 숫자 문자열이어야 합니다.')
    return post_id


def post_fields(title, body, tags, author):
    title = text(title, '제목', 120)
    body = text(body, '본문', 4000)
    author = '익명' if author is None else text(author, '작성자', 40, False) or '익명'
    if not isinstance(tags, list) or len(tags) > 8:
        raise BoardError('invalid_input', '태그는 최대 8개의 문자열 배열이어야 합니다.')
    tags = list(dict.fromkeys(text(tag, '태그', 24) for tag in tags))
    return {'title': title, 'body': body, 'tags': tags, 'author': author}


def comment_filter(post_id, comment_id):
    validate_id(post_id)
    if not isinstance(comment_id, str) or not ObjectId.is_valid(comment_id):
        raise BoardError('invalid_id', '올바른 댓글 ID를 보내 주세요.')
    return {'_id': post_id, 'comments.id': ObjectId(comment_id)}


def serialize(document):
    if isinstance(document, datetime):
        return document.astimezone(timezone.utc).isoformat(timespec='milliseconds').replace('+00:00', 'Z')
    if isinstance(document, ObjectId):
        return str(document)
    if isinstance(document, list):
        return [serialize(item) for item in document]
    if isinstance(document, dict):
        return {('id' if key == '_id' else key): serialize(value)
                for key, value in document.items() if key != 'embedding'}
    return document


class BoardDB:
    def __init__(self, db):
        self.db = db

    def list_posts(self):
        return [serialize(post) for post in self.db.posts.find(
            {}, {'title': 1, 'author': 1, 'tags': 1, 'created_at': 1}
        ).sort([('created_at', -1), ('_id', 1)])]

    def get_post(self, post_id):
        post = self.db.posts.find_one({'_id': validate_id(post_id)}, {'embedding': 0})
        if post is None:
            raise BoardError('post_not_found', '게시글을 찾을 수 없습니다.', 404)
        return serialize(post)

    def search_posts(self, keyword, tag, date_from, date_to):
        query = {}
        if keyword:
            pattern = re.escape(keyword)
            query['$or'] = [{field: {'$regex': pattern, '$options': 'i'}}
                            for field in ('title', 'body', 'comments.body')]
        if tag:
            query['tags'] = tag
        if date_from or date_to:
            query['created_at'] = {key: datetime.combine(value, datetime.min.time(), timezone.utc)
                                   for key, value in (('$gte', date_from), ('$lt', date_to)) if value}
        return [serialize(post) for post in self.db.posts.find(
            query, {'title': 1, 'tags': 1, 'created_at': 1, 'revision': 1}
        ).sort([('created_at', -1), ('_id', 1)]).limit(10)]

    def create_post(self, title, body, tags, author=None):
        fields = post_fields(title, body, tags, author)
        counter = self.db.counters.find_one_and_update(
            {'_id': 'posts', 'seq': {'$lt': 999999999999999999}}, {'$inc': {'seq': 1}},
            return_document=ReturnDocument.AFTER)
        if counter is None:
            raise BoardError('id_exhausted', '게시글 번호를 할당할 수 없습니다.', 500)
        post = {'_id': str(counter['seq']), **fields, 'created_at': datetime.now(timezone.utc),
                'revision': 1, 'comments': []}
        self.db.posts.insert_one(post)
        return serialize(post)

    def update_post(self, post_id, title, body, tags, author=None):
        validate_id(post_id)
        fields = post_fields(title, body, tags, author)
        post = self.db.posts.find_one_and_update(
            {'_id': post_id}, {'$set': fields, '$inc': {'revision': 1}, '$unset': {'embedding': ''}},
            return_document=ReturnDocument.AFTER)
        if post is None:
            raise BoardError('post_not_found', '게시글을 찾을 수 없습니다.', 404)
        return serialize(post)

    def delete_post(self, post_id):
        result = self.db.posts.delete_one({'_id': validate_id(post_id)})
        if not result.deleted_count:
            raise BoardError('post_not_found', '게시글을 찾을 수 없습니다.', 404)

    def add_comment(self, post_id, body, author=None):
        validate_id(post_id)
        body = text(body, '댓글', 500)
        author = '익명' if author is None else text(author, '작성자', 40, False) or '익명'
        comment = {'id': ObjectId(), 'body': body, 'author': author,
                   'created_at': datetime.now(timezone.utc)}
        result = self.db.posts.update_one(
            {'_id': post_id, 'comments.99': {'$exists': False}},
            {'$push': {'comments': comment}, '$inc': {'revision': 1}, '$unset': {'embedding': ''}})
        if not result.matched_count:
            self.get_post(post_id)
            raise BoardError('comment_limit', '댓글은 글당 최대 100개까지 작성할 수 있습니다.', 409)
        return serialize(comment)

    def update_comment(self, post_id, comment_id, body, author=None):
        query = comment_filter(post_id, comment_id)
        body = text(body, '댓글', 500)
        author = '익명' if author is None else text(author, '작성자', 40, False) or '익명'
        post = self.db.posts.find_one_and_update(
            query, {'$set': {'comments.$.body': body, 'comments.$.author': author},
                    '$inc': {'revision': 1}, '$unset': {'embedding': ''}},
            return_document=ReturnDocument.AFTER)
        if post is None:
            self.get_post(post_id)
            raise BoardError('comment_not_found', '댓글을 찾을 수 없습니다.', 404)
        return next(serialize(comment) for comment in post['comments']
                    if comment['id'] == query['comments.id'])

    def delete_comment(self, post_id, comment_id):
        query = comment_filter(post_id, comment_id)
        result = self.db.posts.update_one(
            query, {'$pull': {'comments': {'id': query['comments.id']}},
                    '$inc': {'revision': 1}, '$unset': {'embedding': ''}})
        if not result.matched_count:
            self.get_post(post_id)
            raise BoardError('comment_not_found', '댓글을 찾을 수 없습니다.', 404)
