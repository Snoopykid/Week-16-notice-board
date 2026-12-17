$(function () {
  const textarea = $('#write-form textarea')[0];
  const wrappers = { bold: '**', italic: '_', strike: '~~', code: '`' };
  const prefixes = { quote: '> ', ul: '- ', ol: '1. ' };
  const blockPrefix = /^(#{1,6} |> |- |\d+\. )/;

  function selection() {
    const start = textarea.selectionStart;
    const end = textarea.selectionEnd;
    return { start: start, end: end, text: textarea.value.slice(start, end) };
  }

  // [start, end]를 text로 바꾼다. execCommand를 써야 되돌리기(⌘Z)가 유지된다.
  function replaceRange(start, end, text, selectStart, selectEnd) {
    textarea.focus();
    textarea.setSelectionRange(start, end);
    if (!document.execCommand(text ? 'insertText' : 'delete', false, text)) {
      textarea.setRangeText(text, start, end);
    }
    textarea.setSelectionRange(selectStart, selectEnd);
    updateState();
  }

  function isWrapped(mark) {
    const { start, end } = selection();
    const value = textarea.value;
    return value.slice(start - mark.length, start) === mark && value.slice(end, end + mark.length) === mark;
  }

  function toggleWrap(mark) {
    const { start, end, text: selected } = selection();
    if (isWrapped(mark)) {
      replaceRange(start - mark.length, end + mark.length, selected, start - mark.length, end - mark.length);
      return;
    }
    const text = selected || '텍스트';
    replaceRange(start, end, mark + text + mark, start + mark.length, start + mark.length + text.length);
  }

  // 선택 영역이 걸친 줄 전체의 범위
  function lineRange() {
    const value = textarea.value;
    const start = value.lastIndexOf('\n', textarea.selectionStart - 1) + 1;
    const next = value.indexOf('\n', Math.max(textarea.selectionEnd - 1, start));
    return { start: textarea.selectionStart === 0 ? 0 : start, end: next === -1 ? value.length : next };
  }

  // 각 줄의 기존 머리 기호를 지우고 prefix를 붙인다. prefix가 ''면 본문이 된다.
  function setLinePrefix(prefix) {
    const range = lineRange();
    const lines = textarea.value.slice(range.start, range.end).split('\n');
    const text = lines.map(function (line, index) {
      const mark = prefix === '1. ' ? (index + 1) + '. ' : prefix;
      return mark + line.replace(blockPrefix, '');
    }).join('\n');
    const caret = range.start + text.length;
    replaceRange(range.start, range.end, text, lines.length > 1 ? range.start : caret, caret);
  }

  function hasLinePrefix(name) {
    const range = lineRange();
    const pattern = name === 'ol' ? /^\d+\. / : new RegExp('^' + prefixes[name]);
    return textarea.value.slice(range.start, range.end).split('\n').every(function (line) { return pattern.test(line); });
  }

  function run(command) {
    const { start, end, text: selected } = selection();
    if (command === 'undo' || command === 'redo') {
      textarea.focus();
      document.execCommand(command);
    } else if (wrappers[command]) {
      toggleWrap(wrappers[command]);
    } else if (prefixes[command]) {
      setLinePrefix(hasLinePrefix(command) ? '' : prefixes[command]);
    } else if (command === 'link') {
      const label = selected || '링크 이름';
      const urlStart = start + label.length + 3;
      replaceRange(start, end, '[' + label + '](https://)', urlStart, urlStart + 8);
    } else if (command === 'codeblock') {
      const lead = start > 0 && textarea.value[start - 1] !== '\n' ? '\n' : '';
      const code = selected || '코드';
      const codeStart = start + lead.length + 4;
      replaceRange(start, end, lead + '```\n' + code + '\n```\n', codeStart, codeStart + code.length);
    }
  }

  function openMenu(open) {
    $('.style-menu').prop('hidden', !open);
    $('#block-style').attr('aria-expanded', open);
  }

  function showStyle(prefix) {
    $('.style-menu button').each(function () {
      const checked = $(this).attr('data-prefix') === prefix;
      $(this).attr('aria-checked', checked);
      if (checked) $('#block-style span').text($(this).text().trim());
    });
  }

  function setPressed(command, pressed) {
    $('.tool[data-cmd="' + command + '"]').attr('aria-pressed', pressed);
  }

  // 커서 위치의 서식을 도구 모음에 표시한다.
  function updateState() {
    Object.keys(wrappers).forEach(function (name) {
      setPressed(name, isWrapped(wrappers[name]));
    });
    Object.keys(prefixes).forEach(function (name) {
      setPressed(name, hasLinePrefix(name));
    });
    const heading = textarea.value.slice(lineRange().start).match(/^#{1,3} /);
    showStyle(heading ? heading[0] : '');
  }

  // 버튼을 눌러도 본문의 선택 영역이 풀리지 않게 한다.
  $('#write-form').on('mousedown', '.tool', function (event) { event.preventDefault(); });
  $('#write-form').on('click', '.tool', function () { run($(this).data('cmd')); });
  // 문단 스타일 목록 (기본 select는 목록 색을 바꿀 수 없어 직접 만든다)
  $('#block-style').on('mousedown', function (event) { event.preventDefault(); });
  $('#block-style').on('click', function () {
    const open = $('.style-menu').prop('hidden');
    openMenu(open);
    if (open) $('.style-menu [aria-checked="true"]').trigger('focus');
  });
  $('.style-menu').on('click', 'button', function () {
    openMenu(false);
    setLinePrefix($(this).attr('data-prefix'));
  });
  $('.tool-select').on('keydown', function (event) {
    const items = $('.style-menu button');
    if (event.key === 'Escape') {
      openMenu(false);
      $('#block-style').trigger('focus');
    } else if ((event.key === 'ArrowDown' || event.key === 'ArrowUp') && !$('.style-menu').prop('hidden')) {
      event.preventDefault();
      const step = event.key === 'ArrowDown' ? 1 : -1;
      items.eq((items.index(document.activeElement) + step + items.length) % items.length).trigger('focus');
    }
  });
  $(document).on('click focusin', function (event) {
    if (!$(event.target).closest('.tool-select').length) openMenu(false);
  });
  $(textarea).on('input click keyup select focus', updateState);
  $(textarea).on('keydown', function (event) {
    if (!(event.metaKey || event.ctrlKey) || event.shiftKey || event.altKey) return;
    const command = { b: 'bold', i: 'italic' }[event.key.toLowerCase()];
    if (!command) return;
    event.preventDefault();
    run(command);
  });

  // AI 점검
  const levels = {
    low: ['circle-check-fill', '중복 가능성 낮음'],
    medium: ['triangle-exclamation-fill', '비슷한 글이 있어요'],
    high: ['circle-close-fill', '거의 같은 글이 있어요']
  };
  let suggested = { title: '', tags: [] };

  function showResult(result) {
    suggested = { title: result.title, tags: result.tags };

    const level = result.duplicate && levels[result.duplicate.level];
    $('#check-level').prop('hidden', !level);
    if (level) {
      $('#check-level').attr('class', 'dup-level typo-label1 is-' + result.duplicate.level);
      $('#check-level i').attr('data-icon', level[0]);
      $('#check-level span').text(level[1]);
    }
    $('#check-answer').text(result.answer);

    showRun('#check', result);

    $('#check-result').prop('hidden', false);
    Icons.render(document.getElementById('check-result'));
  }

  function check() {
    // 좁은 화면에서는 도우미가 본문 아래에 있어 결과가 보이도록 내려 준다.
    document.getElementById('assistant').scrollIntoView({ behavior: 'smooth', block: 'nearest' });
    showAssistantTab('check-panel');
    const data = formData($('#write-form')[0]);
    const button = $('#check-button').prop('disabled', true);
    button.find('span').text('점검 중...');
    $('#check-empty, #check-error, #check-result').prop('hidden', true);
    $('#check-loading').prop('hidden', false);
    postJson('/api/agent/run', { draft: { title: data.title, body: data.body, tags: data.tags } })
      .done(showResult)
      .fail(function (xhr) {
        $('#check-error .error').text(errorMessage(xhr));
        $('#check-error').prop('hidden', false);
      })
      .always(function () {
        $('#check-loading').prop('hidden', true);
        button.prop('disabled', false).find('span').text('그리 AI로 점검');
      });
  }
  $('#check-button, #check-error button').on('click', check);
  $('#check-title button').on('click', function () { $('#post-title').val(suggested.title); });
  $('#check-tags button').on('click', function () {
    const current = $('#post-tags').val().split(',').map(function (tag) { return tag.trim(); }).filter(Boolean);
    $('#post-tags').val(Array.from(new Set(current.concat(suggested.tags))).join(', '));
  });

  $('#write-form').on('submit', function (event) {
    event.preventDefault();
    const button = $(this).find('button[type=submit]').prop('disabled', true);
    $('#write-error').prop('hidden', true);
    postJson('/api/posts', formData(this))
      .done(function (post) { location.href = '/posts/' + encodeURIComponent(post.id); })
      .fail(function (xhr) {
        $('#write-error').text(errorMessage(xhr)).prop('hidden', false);
        button.prop('disabled', false);
      });
  });
});
