$(function () {
  function postCard(post) {
    const head = $('<span class="card-head">').append(
      $('<span class="typo-label1">').text(post.author),
      $('<span class="typo-label2 muted">').text(post.author === 'oz' ? '블로그 글' : '학습 Q&A'));

    const banner = $('<span class="card-banner">').append(tagChips(post.tags, 'card-chip'));

    const body = $('<span class="card-body">').append(
      $('<span class="card-title typo-headline1">').text(post.title),
      $('<span class="card-foot">').append(
        $('<span>').append(
          $('<span class="typo-caption1 muted">').text('작성일'),
          $('<span class="typo-label1">').text(formatDate(post.created_at))),
        metaItem('bubble', '댓글 ' + post.comment_count).addClass('typo-label1 card-comments')));

    return $('<a class="post-card">')
      .attr('href', '/posts/' + encodeURIComponent(post.id))
      .append(head, banner, body);
  }

  $.ajax({ url: '/api/posts' })
    .done(function (posts) {
      $('#status').text(posts.length ? '' : '아직 글이 없습니다.');
      $('h1').append($('<span class="post-count typo-heading2">').text(posts.length));
      posts.forEach(function (post) {
        $('#posts').append($('<li>').append(postCard(post)));
      });
      Icons.render(document.getElementById('posts'));
    })
    .fail(function (xhr) {
      $('#status').attr('class', 'error typo-body2').text(errorMessage(xhr));
    });
});
