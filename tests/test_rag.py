from bson import BSON
import pytest

from rag import build_chunks


def make_post(body='', comments=(), **fields):
    return {'_id': '42', 'revision': 7, 'title': '제목', 'tags': ['태그'],
            'body': body, 'comments': [{'body': item} for item in comments], **fields}


def test_long_post_keeps_tail_comment():
    post = make_post('본문🙂' * 400, ['첫 댓글', '마지막 댓글'])
    chunks = build_chunks(post)

    assert len(chunks) > 1
    assert '마지막 댓글' in chunks[-1]['text']
    for index, chunk in enumerate(chunks):
        assert {k: v for k, v in chunk.items() if k != 'text'} == {
            'post_id': '42', 'revision': 7, 'chunk_no': index, 'title': '제목'}
        assert chunk['text'].startswith('제목\n태그\n')
        assert len(chunk['text']) <= 800


def assert_preserved(chunks, header, source):
    parts = [chunk['text'].removeprefix(header) for chunk in chunks]
    assert all(chunk['text'].startswith(header) for chunk in chunks)
    for previous, current in zip(parts, parts[1:]):
        assert current[:100] == previous[-100:]
    assert parts[0] + ''.join(part[100:] for part in parts[1:]) == source


def test_maximum_input_preserves_every_character():
    title = '제' * 120
    body = ('앞🙂\n\n' * 979 + '뒷' * 84)
    comments = [f'{i:03}' + '댓🙂' * 248 + '끝' for i in range(100)]
    post = make_post(body, comments)
    post.update(title=title, tags=['태' * 24] * 8)
    chunks = build_chunks(post)

    assert len(body) == 4000
    assert all(len(comment) == 500 for comment in comments)
    assert len(chunks) <= 128
    assert max(len(chunk['text']) for chunk in chunks) <= 800
    assert_preserved(chunks, title, '\n\n'.join([body, *comments]))
    stored = {**post, 'embedding': {'revision': 7, 'model': 'text-embedding-3-small',
              'dimensions': 1536, 'chunk_version': 1,
              'chunks': [{'chunk_no': chunk['chunk_no'], 'text': chunk['text'],
                          'vector': [1.0] * 1536} for chunk in chunks]}}
    assert len(BSON.encode(stored)) < 16 * 1024**2


@pytest.mark.parametrize('break_line', ['\n\n', '\r\n\r\n'])
def test_paragraph_and_short_comment_boundaries(break_line):
    body = '가' * 670 + break_line + ' 나🙂 ' * 34
    comment = '댓글🙂' * 100
    chunks = build_chunks(make_post(body, [comment, ' 마지막  ']))

    assert chunks[0]['text'].endswith(break_line)
    assert any(comment in chunk['text'] for chunk in chunks)
    assert_preserved(chunks, '제목\n태그\n', body + '\n\n' + comment + '\n\n 마지막  ')


def test_header_limit_and_overlap_after_short_paragraph():
    title = '제' * 110
    tags = ['태' * 24] * 8
    post = make_post('짧음\n\n' + '긴' * 800)
    post.update(title=title, tags=tags)
    first, second, *_ = build_chunks(post)
    header = (title + '\n' + ', '.join(tags))[:120]
    assert first['text'] == header + '짧음\n\n'
    assert second['text'].startswith(first['text'])
    assert len(second['text']) == 800


@pytest.mark.parametrize('body', ['', ' ', '\n'])
def test_header_only_and_public_id(body):
    post = {'id': '42', 'revision': 1, 'title': '제목', 'body': body}
    chunks = build_chunks(post)
    assert chunks == [{'post_id': '42', 'revision': 1, 'chunk_no': 0, 'title': '제목',
                       'text': '제목' + ('\n' + body if body else '')}]


def test_fully_empty_text_is_not_embedded():
    assert build_chunks({'_id': '42', 'revision': 1, 'title': '', 'body': ''}) == []
