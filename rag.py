"""게시글을 검색용 청크로 변환한다."""

import re


MAX_CHUNK_LENGTH = 800
MAX_HEADER_LENGTH = 120
CHUNK_OVERLAP = 100
MAX_CHUNKS = 128


def build_chunks(post: dict) -> list[dict]:
    title = post['title']
    header = '\n'.join(filter(None, (title, ', '.join(post.get('tags', [])))))
    header = (header + '\n')[:MAX_HEADER_LENGTH] if header else ''
    body = post.get('body', '')
    sections = [section for section in re.split(r'(?<=\n\n)|(?<=\r\n\r\n)', body) if section]
    for comment in post.get('comments', []):
        sections.append(('\n\n' if sections else '') + comment['body'])

    capacity = MAX_CHUNK_LENGTH - len(header)
    parts = []
    current = ''
    carried = 0
    for section in sections:
        # 새 내용이 들어간 청크는 다음 단락이나 댓글의 경계에서 닫는다.
        if len(current) > carried and len(current) + len(section) > capacity:
            parts.append(current)
            current = current[-CHUNK_OVERLAP:]
            carried = len(current)
        while len(current) + len(section) > capacity:
            available = capacity - len(current)
            current += section[:available]
            parts.append(current)
            current = current[-CHUNK_OVERLAP:]
            carried = len(current)
            section = section[available:]
        current += section

    if current:
        parts.append(current)
    elif header:
        header = header.removesuffix('\n')
        parts.append('')
    if len(parts) > MAX_CHUNKS:
        raise ValueError('게시글의 검색 청크가 128개를 초과했습니다.')

    post_id = post['_id'] if '_id' in post else post['id']
    return [
        {'post_id': post_id, 'revision': post['revision'], 'chunk_no': index,
         'title': title, 'text': header + part}
        for index, part in enumerate(parts)
    ]
