$(function () {
  if (!$('#ask-panel').length) return;
  const STORE = 'ask.last';  // 다른 글로 옮겨도 마지막 질문과 답을 보여준다.
  // 글쓰기 화면에서 링크를 누르면 초안이 사라지므로 새 탭으로 연다.
  const newTab = $('#write-form').length > 0;
  let retry = null;  // 실패했을 때 [다시 시도]가 부를 마지막 요청.

  function showQuestion(question) {
    $('#ask-intro, .ask-examples').prop('hidden', true);
    $('#ask-question').text(question).prop('hidden', false);
  }

  // 어느 경로로 답했는지 이름 옆에 작게 쓴다. MCP tool 목록과 섞지 않으려고 따로 둔다.
  const ROUTES = { rag: '게시판 검색(RAG)', agent: 'Agent', summary: 'AI 요약' };

  function routeLabel(result) {
    const label = ROUTES[result.route];
    if (!label) return '';
    const count = (result.tools || []).length;
    return result.route === 'agent' && count ? label + ' · tool 호출 ' + count + '번' : label;
  }

  // 새로 받은 답에서만 그리가 움직인다. 주소를 바꿔야 애니메이션이 처음부터 다시 재생된다.
  function show(result, animate) {
    const route = routeLabel(result);
    $('#ask-route').text(route).prop('hidden', !route);
    const geuri = $('#ask-geuri');
    geuri.attr('src', animate ? geuri.data('play') + '?t=' + Date.now() : geuri.data('still'));
    // RAG 답만 마크다운이다. 모델이 쓴 글이라 그림은 넣지 않는다.
    const html = result.plain ? null : markdownHtml(result.answer, ['img']);
    const answer = $('#ask-answer').toggleClass('plain', html === null);
    if (html === null) answer.text(result.answer);
    else answer.html(html);

    $('#ask-sources').prop('hidden', !result.sources.length).find('ul').empty().append(result.sources.map(function (source) {
      const link = postLink({ id: source.post_id, title: source.title });
      if (!newTab) link.removeAttr('target');
      return $('<li>').append(link);
    }));
    showTools('#ask', result);  // Agent가 답했을 때만 있다.
    $('#ask-result').prop('hidden', false);
    Icons.render(document.getElementById('ask-result'));
  }

  // 사이드바에 요청을 띄우고 결과를 보여준다. request는 {answer, sources, route}를 주는 ajax다.
  // Agent나 요약으로 답하면 plain, tools, failures가 더 온다.
  // 다른 요청이 도는 중이면 아무것도 하지 않고 null을 돌려준다.
  function run(question, request) {
    const controls = $('#ask-form button, .ask-example, #ask-error button, #summary-button');
    if ($('#ask-loading').is(':visible') || !question) return null;
    controls.prop('disabled', true);
    retry = function () { run(question, request); };
    showQuestion(question);
    $('#ask-error, #ask-result').prop('hidden', true);
    $('#ask-loading').prop('hidden', false);
    return request()
      .done(function (result) {
        show(result, true);
        sessionStorage.setItem(STORE, JSON.stringify({ question: question, result: result }));
      })
      .fail(function (xhr) {
        $('#ask-error .error').text(errorMessage(xhr));
        $('#ask-error').prop('hidden', false);
      })
      .always(function () {
        $('#ask-loading').prop('hidden', true);
        controls.prop('disabled', false);
      });
  }
  window.geuri = { run: run };  // 상세 화면의 [AI 요약]도 여기에 띄운다.

  // 상세 화면에서는 보고 있는 글 ID를 함께 보내 "이 글 요약해줘"를 그 글로 처리하게 한다.
  function send(question) {
    if (run(question, function () { return postJson('/api/ask', { question: question, post_id: $('#post').data('id') || null }); })) $('#ask-input').val('');
  }

  $('#ask-form').on('submit', function (event) {
    event.preventDefault();
    send($('#ask-input').val().trim());
  });
  $('.ask-example').on('click', function () { send($(this).text()); });
  // Enter는 보내기, Shift+Enter는 줄 바꿈. 한글 조합 중의 Enter는 무시한다.
  $('#ask-input').on('keydown', function (event) {
    if (event.key !== 'Enter' || event.shiftKey || event.originalEvent.isComposing) return;
    event.preventDefault();
    $('#ask-form').trigger('submit');
  });
  $('#ask-error button').on('click', function () { if (retry) retry(); });

  const saved = JSON.parse(sessionStorage.getItem(STORE) || 'null');
  if (saved) {
    showQuestion(saved.question);
    show(saved.result);
  }
});
