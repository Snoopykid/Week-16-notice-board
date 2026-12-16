import {
  $,
  node,
  link,
  params,
  forum,
  postDate,
  api,
  notice,
  activity,
} from "./common.js";
import { calendar } from "./calendar.js";
const mobile = matchMedia("(max-width:880px)");
function expand(open) {
  $("#tools").hidden = !open;
  $("#toggle").textContent = open ? "닫기" : "열기";
  $("#toggle").setAttribute("aria-expanded", open);
}
expand(!mobile.matches || params.has("panel"));
mobile.onchange = () => expand(!mobile.matches);
$("#toggle").onclick = () => expand($("#tools").hidden);
if (forum) document.title = $("#board-title").textContent = "포럼 원문";
let posts = [],
  sources = [],
  loaded = false;
function row(post, pinned) {
  const item = node("li", "");
  const a = link(post);
  if (pinned) {
    item.append(
      node(
        "span",
        post.post_type === "forum" ? "포럼 원문" : "학습 게시판",
        "badge",
      ),
      a,
    );
    if (post.learning_at || post.created_at)
      item.append(node("div", postDate(post), "meta"));
    const info = node("details", "", "source-info");
    info.append(node("summary", "출처 정보"), node("code", "게시글 ID · " + post.id));
    item.append(info);
  } else {
    const meta = node("div", "", "meta");
    meta.append(
      node("span", post.author),
      node("span", postDate(post)),
    );
    const tags = node("div", "", "tags");
    for (const tag of post.tags) tags.append(node("span", tag));
    item.append(a, meta, tags);
  }
  return item;
}
// 출처를 따로 보여 주고 원래 목록의 순서는 보존한다.
function render() {
  const ids = new Set(sources.map((s) => s.id));
  $("#references").hidden = !ids.size;
  $("#pins").replaceChildren(...sources.map((p) => row(p, true)));
  const term = $("#filter").value.toLowerCase().trim();
  const filtered = posts.filter((p) =>
    [p.title, ...p.tags].join(" ").toLowerCase().includes(term),
  );
  $("#posts").replaceChildren(
    ...filtered.filter((p) => !ids.has(p.id)).map((p) => row(p, false)),
  );
  $("#count").textContent = filtered.length + "편";
  if (loaded)
    $("#status").textContent = filtered.length
      ? ""
      : "조건에 맞는 글이 없어요.";
}
$("#filter").oninput = render;
api("/api/posts" + (forum ? "?source=forum" : ""))
  .then((data) => {
    posts = data;
    loaded = true;
    render();
  })
  .catch((e) => notice($("#status"), e.message, true));
let report = false,
  version = 0;
function clear() {
  version++;
  $("#period").hidden = !report;
  $("#question-form").hidden = report;
  sources = [];
  render();
  $("#result").hidden = true;
  $("#answer").replaceChildren();
  notice($("#progress"), "");
  $("#examples").hidden = report;
  for (const button of document.querySelectorAll("form .primary"))
    button.disabled = false;
}
function switchPanel(show) {
  report = show;
  $("#ask").setAttribute("aria-pressed", !show);
  $("#report").setAttribute("aria-pressed", show);
  clear();
}
$("#ask").onclick = () => switchPanel(false);
$("#report").onclick = () => switchPanel(true);
$("#close").onclick = () => {
  clear();
  $(report ? "#start" : "textarea").focus();
};
calendar(clear);
if (params.get("panel") === "report") switchPanel(true);
for (const button of document.querySelectorAll("#examples button"))
  button.onclick = () => {
    $("textarea").value = button.textContent;
    $("textarea").focus();
  };
async function submit(event) {
  event.preventDefault();
  clear();
  const current = version;
  const button = event.target.querySelector(".primary");
  const question = $("textarea").value.trim();
  if (!report && !question)
    return notice($("#progress"), "질문을 입력해 주세요.", true);
  const start = $("#start").value,
    end = $("#end").value;
  if (report && start > end)
    return notice($("#progress"), "날짜 순서를 확인해 주세요.", true);
  button.disabled = true;
  // 같은 자리에서 진행 상태와 결과를 보여 주고 입력값은 그대로 보관한다.
  event.target.hidden = true;
  $("#examples").hidden = true;
  $("#panel").scrollTop = 0;
  notice(
    $("#progress"),
    report
      ? "기간 내 글을 집계하고 있어요."
      : "관련 글을 찾아 답변을 만들고 있어요.",
  );
  $("#progress").scrollIntoView({ block: "nearest" });
  try {
    const data = report
      ? await api("/api/agent/run", { intent: "weekly_report", start, end })
      : $("#full").checked
        ? await api("/api/agent/run", { intent: "board_qa", request: question })
        : await api("/api/rag/ask", { question });
    if (version !== current) return;
    notice($("#progress"), "");
    $("#examples").hidden = true;
    const isReport = report || data.intent === "weekly_report";
    $("#label").textContent = isReport ? "게시판 리포트" : "답변";
    $("#references h2").textContent = isReport ? "리포트에 포함된 글 · 최신순" : "답변에 참고한 글";
    const box = $("#answer");
    if (!report) box.append(node("strong", question));
    box.append(node("p", data.answer, "prose"));
    sources = [...new Map(data.sources.map((s) => [s.id, s])).values()];
    render();
    if (sources.length) {
      const jump = node(
        "a",
        (isReport ? "집계한 글 " : "참고 글 ") + sources.length + "편 보기 ↗",
        "btn",
      );
      jump.href = "#references";
      box.append(jump);
    }
    if (data.tools) activity(box, data);
    if (data.rag_steps) {
      const details = node("details", "", "activity");
      const steps = node("ol", "");
      for (const step of data.rag_steps) steps.append(node("li", step));
      details.append(node("summary", "실행 내역 · RAG 질의응답"), steps,
        node("div", "Flask에서 직접 검색했어요. MCP 도구 호출 없음"));
      box.append(details);
    }
    $("#result").hidden = false;
    $("#close").focus({ preventScroll: true });
    $("#label").scrollIntoView({ block: "nearest" });
  } catch (e) {
    if (current !== version) return;
    event.target.hidden = false;
    notice($("#progress"), e.message, true);
    $("#progress").scrollIntoView({ block: "nearest" });
  } finally {
    if (current === version) button.disabled = false;
  }
}
$("#question-form").oninput = () => {
  if (sources.length || !$("#result").hidden) clear();
};
$("#period").onsubmit = $("#question-form").onsubmit = submit;
