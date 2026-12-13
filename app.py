import os

from dotenv import load_dotenv
from flask import Flask, jsonify, render_template, request
from pymongo import MongoClient
from pymongo.errors import PyMongoError
from werkzeug.exceptions import BadRequest, RequestEntityTooLarge, UnsupportedMediaType

from board_db import BoardDB, BoardError, text, validate_id
from board_mcp_client import StdioBoard
from chat_agent import MAX_CHAT_LENGTH, run_chat
from draft_agent import review_draft
from llm import ModelError
from mongo_schema import initialize_database
from rag import RAG


def create_app(config=None):
    load_dotenv()
    app = Flask(__name__)
    app.config.from_mapping(BOARD_MONGODB_URI=os.getenv('BOARD_MONGODB_URI'),
                            BOARD_MONGODB_DB=os.getenv('BOARD_MONGODB_DB'),
                            MAX_CONTENT_LENGTH=128 * 1024)
    app.config.update(config or {})
    if not app.config['BOARD_MONGODB_URI'] or not app.config['BOARD_MONGODB_DB']:
        raise ValueError('BOARD_MONGODB_URI and BOARD_MONGODB_DB are required')
    client = MongoClient(app.config['BOARD_MONGODB_URI'], tz_aware=True,
                         serverSelectionTimeoutMS=5000)
    db = client[app.config['BOARD_MONGODB_DB']]
    try:
        initialize_database(db)
    except PyMongoError:
        client.close()
        raise RuntimeError('게시판 DB 초기화에 실패했습니다. 접속 설정과 권한을 확인하세요.') from None
    app.extensions['mongo_client'] = client
    app.extensions['board_db'] = db
    board = BoardDB(db)
    rag = RAG(db)
    mcp = StdioBoard(app.config['BOARD_MONGODB_URI'], app.config['BOARD_MONGODB_DB'])
    app.extensions['board_mcp'] = mcp

    def payload():
        data = request.get_json()
        if not isinstance(data, dict):
            raise BoardError('invalid_input', 'JSON 객체를 보내 주세요.')
        return data

    @app.errorhandler(BoardError)
    @app.errorhandler(ModelError)
    def board_error(error):
        return jsonify(error={'code': error.code, 'message': error.message}), error.status

    @app.errorhandler(BadRequest)
    @app.errorhandler(UnsupportedMediaType)
    @app.errorhandler(RequestEntityTooLarge)
    def invalid_json(error):
        return jsonify(error={'code': 'invalid_input', 'message': '올바른 크기의 JSON 객체를 보내 주세요.'}), 400

    @app.errorhandler(PyMongoError)
    def database_error(error):
        return jsonify(error={'code': 'database_error', 'message': '저장소 요청에 실패했습니다. 잠시 후 다시 시도하세요.'}), 500

    @app.get('/')
    def index():
        return render_template('board.html', max_chat_length=MAX_CHAT_LENGTH)

    @app.post('/api/rag/ask')
    def ask():
        return jsonify(rag.ask(payload().get('question')))

    @app.post('/api/agent/run')
    def run_agent():
        data = payload()
        if data.get('mode') == 'chat':
            message = text(data.get('message'), '메시지', MAX_CHAT_LENGTH)
            return jsonify(run_chat(db, rag, mcp, message=message))
        if data.get('mode') == 'summary':
            return jsonify(run_chat(db, rag, mcp, post_id=validate_id(data.get('post_id'))))
        if data.get('mode') != 'draft':
            raise BoardError('invalid_mode', '채팅, 요약 또는 초안 점검 모드를 선택하세요.')
        title = text(data.get('title'), '제목', 120)
        body = text(data.get('body'), '본문', 4000)
        post_id = data.get('post_id')
        if post_id is not None:
            validate_id(post_id)
        return jsonify(review_draft(db, rag, mcp, title, body, post_id))

    @app.get('/api/posts')
    def list_posts():
        return jsonify(posts=board.list_posts())

    @app.get('/api/posts/<post_id>')
    def get_post(post_id):
        return jsonify(post=board.get_post(post_id))

    @app.post('/api/posts')
    def create_post():
        data = payload()
        return jsonify(post=board.create_post(data.get('title'), data.get('body'),
                                               data.get('tags'), data.get('author'))), 201

    @app.post('/api/posts/<post_id>/comments')
    def add_comment(post_id):
        data = payload()
        return jsonify(comment=board.add_comment(post_id, data.get('body'), data.get('author'))), 201

    @app.put('/api/posts/<post_id>')
    def update_post(post_id):
        data = payload()
        return jsonify(post=board.update_post(post_id, data.get('title'), data.get('body'),
                                               data.get('tags'), data.get('author')))

    @app.delete('/api/posts/<post_id>')
    def delete_post(post_id):
        board.delete_post(post_id)
        return jsonify(deleted=True)

    @app.put('/api/posts/<post_id>/comments/<comment_id>')
    def update_comment(post_id, comment_id):
        data = payload()
        return jsonify(comment=board.update_comment(post_id, comment_id, data.get('body'), data.get('author')))

    @app.delete('/api/posts/<post_id>/comments/<comment_id>')
    def delete_comment(post_id, comment_id):
        board.delete_comment(post_id, comment_id)
        return jsonify(deleted=True)

    return app
