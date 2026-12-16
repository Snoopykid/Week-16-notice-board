import os

from dotenv import load_dotenv
from flask import Flask, abort, jsonify, render_template, request
from pymongo import MongoClient
from pymongo.errors import PyMongoError
from werkzeug.exceptions import BadRequest, RequestEntityTooLarge, UnsupportedMediaType

from board_db import BoardDB, BoardError, text, validate_id
from board_mcp_client import StdioBoard
from chat_agent import MAX_CHAT_LENGTH, run_chat, run_compare
from draft_agent import review_draft
from llm import CHAT_PROVIDERS, ModelError
from mongo_schema import initialize_database
from rag import MAX_QUESTION_LENGTH, RAG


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
        if error.code == 'rag_revision_changed' and request.endpoint in ('compare', 'compare_cell'):
            return jsonify(error={'code': error.code, 'message': '게시글이 변경되었습니다. 다시 비교해 주세요'}), 409
        return jsonify(error={'code': error.code, 'message': error.message}), error.status

    @app.errorhandler(BadRequest)
    @app.errorhandler(UnsupportedMediaType)
    @app.errorhandler(RequestEntityTooLarge)
    def invalid_json(error):
        return jsonify(error={'code': 'invalid_input', 'message': '올바른 크기의 JSON 객체를 보내 주세요.'}), 400

    @app.errorhandler(PyMongoError)
    def database_error(error):
        message = '저장소 요청에 실패했습니다. 잠시 후 다시 시도하세요.'
        if request.endpoint == 'logs':
            return render_template('logs.html', database_error=message), 500
        return jsonify(error={'code': 'database_error', 'message': message}), 500

    @app.get('/')
    def index():
        return render_template('board.html', max_chat_length=MAX_CHAT_LENGTH)

    @app.get('/logs')
    def logs():
        if request.remote_addr not in ('127.0.0.1', '::1'):
            abort(404)
        statuses = ('ok', 'partial', 'timed_out')
        status = request.args.get('status')
        unknown_status = status is not None and status not in statuses
        status = status if status in statuses else None
        with db.agent_runs.find({'status': status} if status else {}).sort('started_at', -1).limit(100) as cursor:
            runs = list(cursor)
        run_id = request.args.get('run')
        selection = {'run_id': run_id}
        selected = db.agent_runs.find_one({'_id': run_id}) if run_id is not None else None
        agent_calls, mcp_calls = [], []
        if selected is not None:
            with db.agent_tool_calls.find(selection).sort('order', 1) as cursor:
                retries = 0
                for call in cursor:
                    retries = retries + 1 if call.get('retry') is True else 0
                    agent_calls.append({**call, 'retry_number': retries})
            with db.mcp_tool_calls.find(selection).sort('started_at', 1) as cursor:
                mcp_calls = list(cursor)
        return render_template('logs.html', runs=runs, statuses=statuses, status=status,
                               unknown_status=unknown_status, run_id=run_id, selected=selected,
                               agent_calls=agent_calls, mcp_calls=mcp_calls)

    @app.get('/rag/compare')
    def compare_page():
        return render_template('rag_compare.html')

    @app.post('/api/rag/compare')
    def compare():
        question = text(payload().get('question'), '질문', MAX_QUESTION_LENGTH)
        return jsonify(run_compare(db, rag, mcp, question))

    @app.post('/api/rag/compare/cell')
    def compare_cell():
        data = payload()
        question = text(data.get('question'), '질문', MAX_QUESTION_LENGTH)
        model, use_rag = data.get('model'), data.get('rag')
        if not isinstance(model, str) or model not in CHAT_PROVIDERS or type(use_rag) is not bool:
            raise BoardError('invalid_input', '모델과 RAG 사용 여부를 확인해 주세요.')
        hits = rag.read_compare_evidence(data.get('evidence')) if use_rag else []
        cell = rag.compare_cell(question, model, use_rag, hits, summary=use_rag and data.get('intent') == 'summary')
        rag.check_compare_revisions(hits)
        return jsonify(cell=cell)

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
