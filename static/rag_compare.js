const form = document.querySelector('#compare-form');
const results = document.querySelector('#compare-results');
const evidenceList = document.querySelector('#compare-evidence');
const cells = document.querySelector('#compare-cells');
const statusLine = document.querySelector('#status');

function node(tag, text, className = '') {
  const element = document.createElement(tag);
  element.textContent = text;
  element.className = className;
  return element;
}

function sourceList(sources) {
  const list = document.createElement('ul');
  for (const {post_id, title} of sources) {
    const link = node('a', title);
    link.href = `/#post/${encodeURIComponent(post_id)}`;
    const item = document.createElement('li');
    item.append(link);
    list.append(item);
  }
  return list;
}

async function request(path, data) {
  const response = await fetch(path, {
    method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify(data),
  });
  const body = await response.json();
  if (!response.ok) {
    const error = body.error;
    throw new Error(error?.message || '요청에 실패했습니다');
  }
  return body;
}

function renderCell(panel, cell, question, evidence, intent) {
  const {model, model_name, rag, status, answer, sources, error, insufficient_evidence} = cell;
  panel.replaceChildren(node('h3', `${model === 'gpt' ? 'GPT' : 'Gemini'} ${rag ? '+ RAG' : '단독'}`),
    node('p', model_name || '모델명 미설정', 'meta'));
  if (!rag) panel.append(node('p', '게시판 근거 없음 · 비교용', 'meta'));
  if (status === 'ok') {
    if (insufficient_evidence) panel.append(node('p', '근거 부족', 'meta'));
    panel.append(node('p', answer, 'body'));
    if (sources.length) panel.append(sourceList(sources));
    return;
  }
  const message = node('p', error.code === 'model_not_configured' ? '모델 설정 필요' : error.message);
  message.setAttribute('role', 'status');
  const retry = node('button', '다시 시도', 'secondary');
  retry.addEventListener('click', async () => {
    retry.disabled = true;
    message.textContent = '다시 시도 중…';
    try {
      const updated = await request('/api/rag/compare/cell', {question, model, rag, evidence, intent});
      renderCell(panel, updated.cell, question, evidence, intent);
      panel.focus();
    } catch (error) {
      message.textContent = error.message;
    } finally {
      retry.disabled = false;
    }
  });
  panel.append(message, retry);
}

form.addEventListener('submit', async (event) => {
  event.preventDefault();
  const button = form.querySelector('button');
  if (button.disabled) return;
  const question = form.elements.question.value;
  results.hidden = true;
  cells.replaceChildren();
  if (!question.trim() || Array.from(question).length > 1000) {
    statusLine.textContent = '질문을 1~1000자로 입력해 주세요.';
    return;
  }
  button.disabled = true;
  statusLine.textContent = '비교 중…';
  try {
    const data = await request('/api/rag/compare', {question});
    const evidence = data.evidence.map(({post_id, chunk_no, revision, scope}) => ({post_id, chunk_no, revision, scope}));
    const sources = [...new Map(data.evidence.map(item => [item.post_id, item])).values()];
    evidenceList.replaceChildren(sources.length
      ? sourceList(sources) : node('p', '검색된 게시판 근거가 없습니다'));
    for (const cell of data.cells) {
      const panel = node('article', '', 'comment');
      panel.tabIndex = -1;
      renderCell(panel, cell, question, evidence, data.intent);
      cells.append(panel);
    }
    results.hidden = !data.cells.length;
    statusLine.textContent = data.notice || '';
  } catch (error) {
    statusLine.textContent = error.message;
  } finally {
    button.disabled = false;
  }
});
