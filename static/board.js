const $ = (selector) => document.querySelector(selector);
let currentPost = null;
let routeVersion = 0;
let editingPost = null;
const pendingForms = new WeakSet();
let writeReady = true;
let draftVersion = 0;
const postForm = $('#post-form');
const draftCheck = $('#check-draft');
const draftStatus = $('#draft-status');
const draftResult = $('#draft-result');
const summaryButton = $('#summarize-post');
const summaryResult = $('#detail-summary');
const summaryStatus = $('#summary-status');
const chatPanel = $('#chat-panel');
const chatToggle = $('#open-chat');

function node(tag, value, className) {
  const element = document.createElement(tag);
  if (value !== undefined) element.textContent = value;
  if (className) element.className = className;
  return element;
}
function tags(values) {
  const container = node('div', undefined, 'tags');
  for (const tag of values) container.append(node('span', tag));
  return container;
}
function date(value) {
  return new Intl.DateTimeFormat('ko-KR', {dateStyle: 'medium', timeStyle: 'short'}).format(new Date(value));
}
async function api(path, data, method = data === undefined ? 'GET' : 'POST') {
  const response = await fetch(path, {method, ...(data === undefined ? {} : {
    headers: {'Content-Type': 'application/json'}, body: JSON.stringify(data)
  })});
  const result = await response.json();
  if (!response.ok) throw new Error(result.error?.message || '요청에 실패했습니다.');
  return result;
}
function error(error) { $('#status').textContent = error.message; }

async function route() {
  const previousPost = currentPost;
  const version = ++routeVersion;
  const hash = location.hash.slice(1);
  const edit = hash.startsWith('edit/');
  const view = hash === 'write' || edit ? 'write' : hash.startsWith('post/') ? 'detail' : 'list';
  for (const name of ['list', 'detail', 'write']) $(`#${name}-view`).hidden = name !== view;
  $('#status').textContent = view === 'write' ? '' : '기록을 불러오는 중…';
  currentPost = null;
  summaryButton.disabled = true;
  summaryResult.hidden = true;
  summaryResult.replaceChildren();
  summaryStatus.textContent = '';
  editingPost = null;
  draftResult.hidden = true;
  draftResult.replaceChildren();
  draftStatus.textContent = '';
  draftCheck.disabled = edit;
  try {
    if (view === 'write') {
      writeReady = !edit;
      $('#post-form').reset();
      $('#post-form button[type="submit"]').disabled = edit || pendingForms.has($('#post-form'));
      $('#write-title').textContent = edit ? '학습 기록 수정' : '새로운 학습 기록';
      $('#post-form button[type="submit"]').textContent = edit ? '수정 저장하기' : '기록 저장하기';
      $('#cancel-post').href = edit ? `#post/${hash.slice(5)}` : '#';
      if (edit) {
        const {post} = await api(`/api/posts/${encodeURIComponent(hash.slice(5))}`);
        if (version !== routeVersion) return;
        for (const field of ['title', 'body', 'author', 'tags']) {
          $('#post-form').elements[field].value = field === 'tags' ? post.tags.join(', ') : post[field];
        }
        editingPost = post.id;
        writeReady = true;
        draftCheck.disabled = false;
        $('#post-form button[type="submit"]').disabled = pendingForms.has($('#post-form'));
      }
      if (!chatPanel.contains(document.activeElement)) $('#write-title').focus();
    } else if (view === 'list') {
      const {posts} = await api('/api/posts');
      if (version !== routeVersion) return;
      $('#posts').replaceChildren();
      $('#count').textContent = posts.length;
      for (const post of posts) {
        const card = node('a', undefined, 'post-card');
        card.href = `#post/${post.id}`;
        card.append(tags(post.tags), node('h3', post.title), node('p', `${post.author} · ${date(post.created_at)}`, 'meta'));
        $('#posts').append(card);
      }
      if (!posts.length) $('#posts').append(node('p', '아직 기록이 없어요. 첫 배움을 남겨 주세요.'));
    } else if (view === 'detail') {
      const {post} = await api(`/api/posts/${encodeURIComponent(hash.slice(5))}`);
      if (version !== routeVersion) return;
      if (post.id !== previousPost) $('#comment-form').reset();
      currentPost = post.id;
      summaryButton.disabled = false;
      $('#edit-post').href = `#edit/${post.id}`;
      $('#detail-title').textContent = post.title;
      $('#detail-meta').textContent = `${post.author} · ${date(post.created_at)}`;
      $('#detail-body').textContent = post.body;
      $('#detail-tags').replaceChildren(tags(post.tags));
      $('#comments').replaceChildren();
      $('#comment-count').textContent = post.comments.length;
      for (const comment of post.comments) {
        const item = node('article', undefined, 'comment');
        item.append(node('p', `${comment.author} · ${date(comment.created_at)}`, 'meta'), node('p', comment.body, 'body'));
        const controls = node('div', undefined, 'actions');
        const editButton = node('button', '수정', 'secondary edit-comment');
        const deleteButton = node('button', '삭제', 'danger delete-comment');
        editButton.type = deleteButton.type = 'button';
        controls.append(editButton, deleteButton);
        item.append(controls);
        editButton.addEventListener('click', () => {
          controls.hidden = true;
          const form = node('form', undefined, 'comment-edit-form');
          for (const [name, caption, limit] of [['author', '작성자', 40], ['body', '댓글', 500]]) {
            const label = node('label', caption);
            const input = node(name === 'body' ? 'textarea' : 'input');
            input.name = name;
            input.maxLength = limit;
            input.required = name === 'body';
            input.value = comment[name];
            label.append(input);
            form.append(label);
          }
          const save = node('button', '저장');
          save.type = 'submit';
          const cancel = node('button', '취소', 'secondary cancel-comment');
          cancel.type = 'button';
          cancel.addEventListener('click', () => { form.remove(); controls.hidden = false; editButton.focus(); });
          form.append(save, cancel);
          form.addEventListener('submit', event => submit(event, async data => {
            await api(`/api/posts/${post.id}/comments/${comment.id}`, Object.fromEntries(data), 'PUT');
            if (version === routeVersion) await route();
          }));
          item.append(form);
          form.elements.body.focus();
        });
        deleteButton.addEventListener('click', () => remove(deleteButton,
          `/api/posts/${post.id}/comments/${comment.id}`, '댓글을 삭제할까요?', false));
        $('#comments').append(item);
      }
      if (!chatPanel.contains(document.activeElement)) $('#detail-title').focus();
    }
    if (version === routeVersion) $('#status').textContent = '';
  } catch (failure) {
    if (version === routeVersion) {
      error(failure);
      if (view === 'detail') $('#detail-view').hidden = true;
    }
  }
}

async function submit(event, save) {
  event.preventDefault();
  const button = event.target.querySelector('button[type="submit"]');
  if (button.disabled || pendingForms.has(event.target)) return;
  pendingForms.add(event.target);
  const version = routeVersion;
  button.disabled = true;
  $('#status').textContent = '저장하는 중…';
  try { await save(new FormData(event.target)); }
  catch (failure) { if (version === routeVersion) error(failure); }
  finally {
    pendingForms.delete(event.target);
    button.disabled = event.target.id === 'post-form' && !writeReady;
  }
}
postForm.addEventListener('submit', (event) => submit(event, async (form) => {
  const payload = Object.fromEntries(form);
  payload.tags = payload.tags.split(',').map(tag => tag.trim()).filter(Boolean);
  const version = routeVersion;
  const postId = editingPost;
  const {post} = await api(postId ? `/api/posts/${postId}` : '/api/posts', payload, postId ? 'PUT' : 'POST');
  if (version === routeVersion) {
    event.target.reset();
    location.hash = `post/${post.id}`;
  }
}));

function invalidateDraftCheck() {
  draftVersion += 1;
  const apply = $('#apply-draft');
  if (apply) {
    apply.disabled = true;
    draftStatus.textContent = '초안이 바뀌었습니다. 다시 점검해 주세요.';
  }
}
postForm.addEventListener('input', invalidateDraftCheck);

function draftPostLink({post_id, title}) {
  const link = node('a', title);
  link.href = `#post/${encodeURIComponent(post_id)}`;
  link.target = '_blank';
  link.rel = 'noopener';
  return link;
}

draftCheck.addEventListener('click', async () => {
  if (!writeReady || draftCheck.disabled || !postForm.reportValidity()) return;
  const draft = Object.fromEntries(new FormData(postForm));
  const version = routeVersion;
  const revision = draftVersion;
  const hash = location.hash;
  const sameView = () => version === routeVersion && hash === location.hash;
  const fresh = () => sameView() && revision === draftVersion &&
    Object.entries(draft).every(([field, value]) => postForm.elements[field].value === value);
  draftCheck.disabled = true;
  draftResult.hidden = true;
  draftResult.replaceChildren();
  draftStatus.textContent = '초안을 점검하는 중…';
  try {
    const result = await api('/api/agent/run', {
      mode: 'draft', title: draft.title, body: draft.body, post_id: editingPost
    });
    if (!sameView()) return;
    const heading = node('h3', '초안 점검 결과');
    heading.id = 'draft-result-heading';
    const duplicate = {high: '높음', low: '낮음', hold: '판단 보류'}[result.duplicate];
    const recommendation = node('p', '근거가 부족해 작성 방향을 추천하기 어렵습니다.');
    if (result.recommendation === 'new_post') recommendation.textContent = '새 글 작성을 추천합니다.';
    if (result.recommendation === 'comment') {
      recommendation.replaceChildren('댓글 작성을 추천합니다 · ', draftPostLink(result.target_post));
    }
    draftResult.append(heading, node('strong', `중복 가능성 · ${duplicate}`),
      node('p', result.reason), recommendation);
    if (result.related_posts.length) {
      const related = node('ul');
      for (const post of result.related_posts) {
        const item = node('li');
        item.append(draftPostLink(post));
        related.append(item);
      }
      draftResult.append(node('h4', '관련 글'), related);
    }
    draftResult.append(node('p', `추천 제목 · ${result.suggested_title || '없음'}`),
      node('p', `추천 태그 · ${result.suggested_tags?.join(', ') || '없음'}`));
    const apply = node('button', '제목·태그 적용');
    apply.id = 'apply-draft';
    apply.type = 'button';
    apply.disabled = !fresh() || !(result.suggested_title || result.suggested_tags?.length);
    apply.addEventListener('click', () => {
      if (!fresh()) return;
      if (result.suggested_title) postForm.elements.title.value = result.suggested_title;
      if (result.suggested_tags?.length) postForm.elements.tags.value = result.suggested_tags.join(', ');
      invalidateDraftCheck();
      draftStatus.textContent = '제안을 입력란에 반영했습니다. 저장하려면 저장 버튼을 누르세요.';
    });
    draftResult.append(apply);
    const steps = node('ul');
    for (const tool of result.tools) {
      steps.append(node('li', `${tool.tool}${tool.post_id ? ` · 글 ${tool.post_id}` : ''}` +
        `${tool.retry ? ' · 재시도' : ''} · ${tool.status === 'ok' ? '성공' : '실패'}`));
    }
    draftResult.append(node('h4', '사용 도구'), steps);
    if (result.failures.length) {
      const errors = node('ul');
      const messages = {
        deadline_exceeded: '시간 제한 초과',
        tool_budget_exhausted: '도구 시도 횟수 제한 도달',
        mcp_disconnected: '도구 서버 연결 끊김',
        model_not_configured: '모델 설정 필요',
        model_timeout: '모델 응답 시간 초과',
        model_transient: '일시적인 모델 호출 오류',
        database_timeout: '저장소 응답 시간 초과',
        post_not_found: '글을 찾을 수 없음',
        log_unavailable: '실행 기록 저장 실패'
      };
      for (const failure of result.failures) {
        errors.append(node('li', `${failure.tool} · ${messages[failure.error] || failure.error}`));
      }
      draftResult.append(node('h4', '완료하지 못한 항목'), errors);
    }
    draftResult.hidden = false;
    draftStatus.textContent = !fresh() ? '초안이 바뀌었습니다. 다시 점검해 주세요.' :
      result.status === 'timed_out' ? '시간 제한까지 완료한 결과를 표시합니다.' : '초안 점검 결과가 준비되었습니다.';
  } catch (failure) {
    if (sameView()) draftStatus.textContent = failure.message;
  } finally {
    if (sameView()) draftCheck.disabled = false;
  }
});
async function remove(button, path, message, post) {
  if (button.disabled || !confirm(message)) return;
  const version = routeVersion;
  button.disabled = true;
  try {
    await api(path, undefined, 'DELETE');
    if (version === routeVersion) {
      if (post) location.hash = '';
      else await route();
    }
  } catch (failure) { if (version === routeVersion) error(failure); }
  finally { button.disabled = false; }
}
$('#delete-post').addEventListener('click', () => {
  if (currentPost) remove($('#delete-post'), `/api/posts/${currentPost}`, '게시글과 모든 댓글을 삭제할까요?', true);
});
$('#comment-form').addEventListener('submit', (event) => submit(event, async (form) => {
  if (!currentPost) throw new Error('게시글을 먼저 선택하세요.');
  const postId = currentPost;
  const version = routeVersion;
  await api(`/api/posts/${postId}/comments`, Object.fromEntries(form));
  if (postId === currentPost && version === routeVersion) {
    event.target.reset();
    await route();
  }
}));
function openChat(open) {
  chatPanel.hidden = !open;
  chatToggle.setAttribute('aria-expanded', String(open));
  if (open) $('#ask-form').elements.message.focus();
  else chatToggle.focus();
}
chatToggle.addEventListener('click', () => openChat(chatPanel.hidden));
$('#close-chat').addEventListener('click', () => openChat(false));
chatPanel.addEventListener('keydown', (event) => {
  if (event.key === 'Escape') openChat(false);
});

function renderSummary(container, summary) {
  if (summary.scope === 'full') {
    container.append(node('h3', '본문 핵심'), node('p', summary.body_summary, 'body'));
  }
  container.append(node('h3', '댓글 요약'),
    node('p', summary.comment_count ? summary.comments_summary : '아직 댓글이 없다.', 'body'));
}

const failureMessages = {
  deadline_exceeded: '시간 제한 초과', tool_budget_exhausted: '도구 시도 횟수 제한 도달',
  mcp_disconnected: '도구 서버 연결 끊김', mcp_tool_error: '도구가 요청을 처리하지 못함',
  model_not_configured: '모델 설정 필요', model_timeout: '모델 응답 시간 초과',
  model_transient: '일시적인 모델 호출 오류', model_unavailable: '모델 호출 실패',
  database_timeout: '저장소 응답 시간 초과', database_error: '저장소 요청 실패',
  post_not_found: '글을 찾을 수 없음', log_unavailable: '실행 기록 저장 실패',
  invalid_input: '입력 조건 오류', invalid_source: '출처 확인 실패'
};

function renderFailures(container, failures) {
  if (!failures.length) return;
  const errors = node('ul', undefined, 'chat-notice');
  for (const {tool, error} of failures) {
    errors.append(node('li', `${tool} · ${failureMessages[error] || error}`));
  }
  container.append(node('strong', '실패한 시도'), errors);
}

summaryButton.addEventListener('click', async () => {
  const postId = currentPost;
  const version = routeVersion;
  const hash = location.hash;
  const sameView = () => currentPost === postId && routeVersion === version && location.hash === hash;
  if (!postId || summaryButton.disabled) return;
  summaryButton.disabled = true;
  summaryResult.hidden = true;
  summaryResult.replaceChildren();
  summaryStatus.textContent = '본문과 댓글을 요약하는 중…';
  try {
    const result = await api('/api/agent/run', {mode: 'summary', post_id: postId});
    if (!sameView()) return;
    if (result.summary) renderSummary(summaryResult, result.summary);
    renderFailures(summaryResult, result.failures);
    summaryResult.hidden = !summaryResult.childElementCount;
    summaryStatus.textContent = result.summary ? 'AI 요약이 준비되었습니다.' : result.answer;
  } catch (failure) {
    if (sameView()) summaryStatus.textContent = `요약 요청 실패 · ${failure.message}`;
  } finally {
    if (sameView()) summaryButton.disabled = false;
  }
});

$('#ask-form').addEventListener('submit', async (event) => {
  event.preventDefault();
  const form = event.currentTarget;
  const button = form.querySelector('button[type="submit"]');
  if (button.disabled) return;
  const input = form.elements.message;
  const message = input.value.trim();
  const transcript = $('#ask-transcript');
  const status = $('#ask-status');
  if (!message) {
    status.textContent = '메시지를 입력해 주세요.';
    return;
  }
  const pending = '요청을 확인하는 중…';
  const questionBubble = node('div', undefined, 'chat-message chat-question');
  questionBubble.append(node('strong', '나'), node('p', message, 'body'));
  const reply = node('div', undefined, 'chat-message');
  const answer = node('p', pending, 'body');
  reply.append(node('strong', 'AI'), answer);
  transcript.append(questionBubble, reply);
  transcript.hidden = false;
  transcript.scrollTop = transcript.scrollHeight;
  status.textContent = pending;
  input.focus({preventScroll: true});
  input.readOnly = true;
  button.disabled = true;
  const followReply = () => transcript.scrollHeight - transcript.scrollTop - transcript.clientHeight <= 2;
  let stickToBottom;
  try {
    const result = await api('/api/agent/run', {mode: 'chat', message});
    stickToBottom = followReply();
    answer.textContent = result.summary && !result.summary.comment_count ? '' : result.answer;
    answer.hidden = !answer.textContent;
    if (result.status !== 'ok') answer.classList.add('chat-notice');
    if (result.summary) renderSummary(reply, result.summary);
    if (result.suggested_title) reply.append(node('p', `추천 제목 · ${result.suggested_title}`, 'body'));
    if (result.suggested_tags) {
      reply.append(node('p', `추천 태그 · ${result.suggested_tags.join(', ') || '없음'}`, 'body'));
    }
    if (result.sources.length) {
      const sources = node('ul', undefined, 'chat-sources');
      const posts = result.target_post ? [result.target_post, ...result.sources.filter(
        post => post.post_id !== result.target_post.post_id)] : result.sources;
      for (const {post_id, title} of posts) {
        const link = node('a', `${title} · 글 ${post_id}`);
        link.href = `#post/${encodeURIComponent(post_id)}`;
        link.addEventListener('click', () => openChat(false));
        const item = node('li');
        item.append(link);
        sources.append(item);
      }
      reply.append(node('strong', '참고 게시글'), sources);
    }
    if (result.tools.length) {
      const steps = node('ul');
      for (const tool of result.tools) {
        steps.append(node('li', `${tool.tool}${tool.post_id ? ` · 글 ${tool.post_id}` : ''}` +
          `${tool.retry ? ' · 재시도' : ''} · ${tool.status === 'ok' ? '성공' : '실패'}`));
      }
      reply.append(node('strong', '사용 도구'), steps);
    }
    renderFailures(reply, result.failures);
    input.value = '';
    status.textContent = result.answer || '답변이 준비되었습니다.';
  } catch {
    stickToBottom ??= followReply();
    answer.textContent = '답변을 가져오지 못했습니다. 질문을 다시 보내 주세요.';
    answer.classList.add('chat-notice');
    status.textContent = answer.textContent;
  } finally {
    if (stickToBottom) transcript.scrollTop = transcript.scrollHeight;
    button.disabled = false;
    input.readOnly = false;
  }
});
window.addEventListener('hashchange', route);
route();
