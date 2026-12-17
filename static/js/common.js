// 사용자가 입력한 문자열은 항상 .text()로 넣는다.
function formatDate(iso) {
  return iso.slice(0, 10).replaceAll('-', '.');
}

function tagChips(tags, className) {
  return tags.map(function (tag) {
    return $('<span class="typo-label2">').addClass(className).text(tag);
  });
}

function metaItem(icon, text) {
  return $('<span class="meta-item">')
    .append($('<i class="icon">').attr('data-icon', icon), $('<span>').text(text));
}

function errorMessage(xhr) {
  return (xhr.responseJSON && xhr.responseJSON.error) || '서버에 연결하지 못했습니다.';
}

function postJson(url, data) {
  return $.ajax({ url: url, method: 'POST', contentType: 'application/json', data: JSON.stringify(data) });
}

function formData(form) {
  return Object.fromEntries(new FormData(form));
}

// 마크다운을 DOMPurify를 거친 HTML로 바꾼다. 라이브러리를 못 받았으면 null (글자 그대로 보여준다).
function markdownHtml(text, forbidTags) {
  if (!window.marked || !window.DOMPurify) return null;
  return DOMPurify.sanitize(marked.parse(text, { breaks: true }), {
    USE_PROFILES: { html: true },
    FORBID_TAGS: ['style', 'form', 'input', 'button', 'textarea', 'select'].concat(forbidTags || []),
    FORBID_ATTR: ['style', 'id', 'name', 'class']
  });
}

function postLink(post) {
  return $('<a class="link" target="_blank" rel="noopener">')
    .attr('href', '/posts/' + encodeURIComponent(post.id))
    .text('#' + post.id + ' ' + post.title);
}

// Agent 결과의 관련 글, 추천 제목·태그, 실패한 작업, 사용한 tool을 prefix-* 구획에 채운다.
function showRun(prefix, result) {
  // 댓글을 달 글이 있으면 그 글을 먼저 보여준다.
  const posts = result.duplicate ? result.duplicate.posts.slice() : [];
  if (result.target) {
    const index = posts.findIndex(function (post) { return post.id === result.target.id; });
    if (index !== -1) posts.splice(index, 1);
    posts.unshift(result.target);
  }
  $(prefix + '-posts').prop('hidden', !posts.length).find('ul').empty().append(posts.map(function (post) {
    const item = $('<li>').append(postLink(post));
    if (result.target && post.id === result.target.id) item.append($('<span class="muted">').text(' · 댓글로 질문해 보세요'));
    return item;
  }));

  $(prefix + '-title').prop('hidden', !result.title).find('p').text(result.title || '');
  $(prefix + '-tags').prop('hidden', !result.tags.length).find('.tags').empty().append(result.tags.map(function (tag) {
    return $('<span class="tag typo-label2">').append($('<i class="icon" data-icon="plus">'), $('<span>').text(tag));
  }));
  showTools(prefix, result);
}

// Agent가 실패한 작업과 사용한 tool을 prefix-failures, prefix-tools 구획에 채운다. 없으면 숨긴다.
function showTools(prefix, result) {
  const failures = result.failures || [];
  const tools = result.tools || [];
  $(prefix + '-failures').prop('hidden', !failures.length).find('.error').empty().append(failures.map(function (failure) {
    return $('<div>').text(failure.tool + ': ' + failure.reason);
  }));
  $(prefix + '-tools').prop('hidden', !tools.length).find('.tags').empty().append(tools.map(function (tool) {
    const badge = $('<span class="tool-badge typo-label2">').toggleClass('is-failed', !tool.ok);
    if (!tool.ok) badge.append($('<i class="icon" data-icon="circle-close-fill">'));
    return badge.append($('<span>').text(tool.name));
  }));
}

// 오른쪽 AI 도우미 사이드바의 탭. 사이드바는 항상 열려 있다.
function showAssistantTab(panelId) {
  $('.assistant-tabs [role=tab]').each(function () {
    const selected = $(this).data('tab') === panelId;
    $(this).attr('aria-selected', selected);
    $('#' + $(this).data('tab')).prop('hidden', !selected);
  });
}

$(function () {
  if ($('.assistant-tabs').length) showAssistantTab('check-panel');
  $('.assistant-tabs').on('click', '[role=tab]', function () { showAssistantTab($(this).data('tab')); });
});
