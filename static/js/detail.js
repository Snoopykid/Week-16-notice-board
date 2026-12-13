$(function () {
  const url = '/api/posts/' + encodeURIComponent($('#post').data('id'));

  // 이름 첫 글자 아바타. 이름이 없으면 사람 아이콘.
  function fillAvatar(element, name) {
    const first = Array.from(name.trim())[0];
    const $el = $(element).empty();
    if (first) {
      $el.text(first.toUpperCase());
    } else {
      $el.append($('<i class="icon" data-icon="person">'));
      Icons.render($el[0]);
    }
    return $el;
  }

  // 일주일 안이면 상대 시간, 그보다 오래되면 날짜.
  function formatRelative(iso) {
    const minutes = Math.floor((Date.now() - new Date(iso).getTime()) / 60000);
    if (minutes < 1) return '방금 전';
    if (minutes < 60) return minutes + '분 전';
    if (minutes < 60 * 24) return Math.floor(minutes / 60) + '시간 전';
    if (minutes < 60 * 24 * 7) return Math.floor(minutes / (60 * 24)) + '일 전';
    return formatDate(iso);
  }

  // 본문만 마크다운으로 바꾼다. 반드시 DOMPurify를 거친 HTML만 넣는다.
  function renderBody(text) {
    if (!window.marked || !window.DOMPurify) {
      $('#body').addClass('plain').text(text);
      return;
    }
    const html = DOMPurify.sanitize(marked.parse(text, { breaks: true }), {
      USE_PROFILES: { html: true },
      FORBID_TAGS: ['style', 'form', 'input', 'button', 'textarea', 'select'],
      FORBID_ATTR: ['style', 'id', 'name', 'class']
    });
    $('#body').html(html);
    // 글자 크기는 디자인 가이드의 typo 클래스를 쓴다.
    $('#body').find('h1, h2').addClass('typo-heading1');
    $('#body').find('h3, h4').addClass('typo-heading2');
  }

  function commentItem(comment) {
    return $('<li>').append(
      fillAvatar($('<span class="avatar" aria-hidden="true">'), comment.author),
      $('<div class="comment-main">').append(
        $('<div class="comment-head">').append(
          $('<span class="comment-author typo-label1">').text(comment.author),
          $('<time class="typo-label2 muted">')
            .attr({ datetime: comment.created_at, title: comment.created_at.replace('T', ' ').slice(0, 16) })
            .text(formatRelative(comment.created_at))),
        $('<div class="comment-body typo-body2">').text(comment.body)));
  }

  function render(post) {
    document.title = post.title + ' · 학습 Q&A';
    $('#title').text(post.title);
    $('#meta').empty().append(metaItem('person', post.author), metaItem('clock', formatDate(post.created_at)));
    $('#tags').empty().append(tagChips(post.tags, 'tag'));
    renderBody(post.body);
    $('#comment-heading').text('댓글 ' + post.comments.length);
    $('#comments').empty().append(post.comments.map(commentItem));
    $('#comment-empty').prop('hidden', post.comments.length > 0);
    $('#status').text('');
    $('#post').prop('hidden', false);
    Icons.render(document.getElementById('post'));
  }

  function load() {
    $.ajax({ url: url }).done(render).fail(function (xhr) {
      $('#status').attr('class', 'error typo-body2').text(errorMessage(xhr));
    });
  }

  function summarize() {
    const button = $('#summary-button').prop('disabled', true);
    button.find('span').text('요약 중...');
    $('#summary-result, #summary-error').prop('hidden', true);
    $('#summary-loading').prop('hidden', false);
    $.ajax({ url: url + '/summary', method: 'POST' })
      .done(function (result) {
        $('#summary-text').text(result.summary);
        $('#summary-result').prop('hidden', false);
      })
      .fail(function (xhr) {
        $('#summary-error .error').text(errorMessage(xhr));
        $('#summary-error').prop('hidden', false);
      })
      .always(function () {
        $('#summary-loading').prop('hidden', true);
        button.prop('disabled', false).find('span').text('AI 요약');
      });
  }
  $('#summary-button, #summary-error button').on('click', summarize);

  const textarea = $('#comment-form textarea')[0];
  function fitTextarea() {
    textarea.style.height = 'auto';
    textarea.style.height = textarea.scrollHeight + 'px';
  }
  function updateComposerAvatar() {
    fillAvatar('#composer-avatar', $('#comment-form [name=author]').val());
  }
  $(textarea).on('input', fitTextarea);
  $('#comment-form [name=author]').on('input', updateComposerAvatar);

  $('#comment-form').on('submit', function (event) {
    event.preventDefault();
    const form = this;
    const button = $(form).find('button[type=submit]').prop('disabled', true);
    $('#comment-error').prop('hidden', true);
    postJson(url + '/comments', formData(form))
      .done(function () { $('#summary-result').prop('hidden', true); form.reset(); fitTextarea(); updateComposerAvatar(); load(); })
      .fail(function (xhr) { $('#comment-error').text(errorMessage(xhr)).prop('hidden', false); })
      .always(function () { button.prop('disabled', false); });
  });

  load();
});
