const $ = (selector) => document.querySelector(selector);
let currentPost = null;
let routeVersion = 0;
let editingPost = null;
const pendingForms = new WeakSet();
let writeReady = true;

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
  editingPost = null;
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
        $('#post-form button[type="submit"]').disabled = pendingForms.has($('#post-form'));
      }
      $('#write-title').focus();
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
      $('#detail-title').focus();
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
$('#post-form').addEventListener('submit', (event) => submit(event, async (form) => {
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
window.addEventListener('hashchange', route);
route();
