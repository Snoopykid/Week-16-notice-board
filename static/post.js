import { $, node, params, postDate, api, activity, notice } from "./common.js";
const id = params.get("id");
const path = "/api/posts/" + encodeURIComponent(id);
const analysis = $("#analysis");
let comments = [];
function display() {
  $("#count").textContent = "댓글 " + comments.length + "개";
  $("#choices").hidden = !comments.length;
  $("#comments").replaceChildren(
    ...comments.map((c) => {
      const item = node("li", "");
      item.append(node("strong", c.author), node("div", c.body, "prose"));
      return item;
    }),
  );
  if (!comments.length)
    $("#comments").append(
      node("li", "아직 댓글이 없어요. 첫 댓글을 남겨보세요."),
    );
}
async function load() {
  if (!id) throw Error("목록에서 글을 선택해 주세요.");
  const post = await api(path);
  document.title = $("#title").textContent = post.title;
  $("#info").textContent = post.author + " · " + postDate(post);
  if (params.get("index") === "pending") {
    notice($("#summary"), "글은 저장됐지만 검색 반영에 실패했어요. 다시 게시할 필요는 없어요.", true);
    history.replaceState(null, "", location.href.replace("&index=pending", ""));
  }
  $("#body").textContent = post.body;
  if (post.post_type === "forum") {
    $("#back").href = "index.html?source=forum";
    const url = post.sources?.[0]?.url;
    if (url?.startsWith("https://")) {
      $("#original").href = url;
      $("#original").hidden = false;
    }
  }
  comments = post.comments;
  display();
  $("#content").hidden = $("#discussion").hidden = false;
  if (location.hash === "#discussion") $("#discussion").scrollIntoView();
}
load().catch((e) => notice($("#title"), e.message, true));
$("#summary-button").onclick = async (event) => {
  const button = event.currentTarget,
    box = $("#summary");
  button.disabled = true;
  notice(box, "본문을 요약하고 있어요.");
  try {
    const result = await api(path + "/summary", {});
    box.replaceChildren();
    if (result.paragraph || !result.bullets?.length)
      box.append(node("p", result.paragraph || result.summary));
    if (result.bullets?.length) {
      const list = node("ul", "");
      for (const item of result.bullets) list.append(node("li", item));
      box.append(list);
    }
  } catch (e) {
    notice(box, e.message, true);
  } finally {
    button.disabled = false;
  }
};
async function check(intent) {
  const count = comments.length;
  const buttons = document.querySelectorAll("#choices button");
  buttons.forEach((b) => (b.disabled = true));
  notice(analysis, "댓글을 읽고 있어요.");
  try {
    const result = await api("/api/agent/run", { intent, post_id: id });
    if (count !== comments.length) return;
    analysis.replaceChildren(
      node(
        "strong",
        intent === "moderation" ? "운영 참고용 검토 의견" : "댓글 요약",
      ),
      node("div", result.answer, "prose"),
    );
    activity(analysis, result);
  } catch (e) {
    if (count === comments.length) notice(analysis, e.message, true);
  } finally {
    buttons.forEach((b) => (b.disabled = false));
  }
}
$("#brief").onclick = () => check("comment_summary");
$("#review").onclick = () => check("moderation");
$("#comment-form").onsubmit = async (e) => {
  e.preventDefault();
  const button = $("#comment-form button"),
    input = $("textarea");
  button.disabled = input.disabled = true;
  notice($("#status"), "댓글을 저장하고 검색에 반영하고 있어요.");
  try {
    const comment = await api(path + "/comments", { body: input.value });
    comments.push(comment);
    display();
    analysis.replaceChildren();
    input.value = "";
    if (comment.indexed === false)
      notice($("#status"), "댓글은 저장됐지만 검색 반영에 실패했어요. 다시 작성할 필요는 없어요.", true);
    else notice($("#status"), "저장했어요.");
  } catch (e) {
    notice($("#status"), e.message, true);
  } finally {
    button.disabled = input.disabled = false;
  }
};
