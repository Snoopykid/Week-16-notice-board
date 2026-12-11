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
