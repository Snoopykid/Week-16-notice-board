export const $ = (selector) => document.querySelector(selector);
export const params = new URLSearchParams(location.search);
export const forum = params.get("source") === "forum";
export const home = forum ? "index.html?source=forum" : "index.html";

$("header").innerHTML =
  `<div class="bar"><a class="logo" href="index.html"><i></i>Jungle</a>
<nav><a href="index.html">학습 게시판</a><a href="index.html?source=forum">포럼 원문</a></nav>
<a class="btn primary" href="new-post.html">＋ 글쓰기</a></div>`;
if (location.pathname.endsWith("index.html"))
  document
    .querySelectorAll("nav a")
    [Number(forum)].setAttribute("aria-current", "page");
if (location.pathname.endsWith("new-post.html")) $(".bar .btn").remove();

export function node(tag, text, cls) {
  const el = document.createElement(tag);
  el.textContent = text;
  if (cls) el.className = cls;
  return el;
}
export function link(post) {
  const a = node("a", post.title);
  a.href = "post.html?id=" + encodeURIComponent(post.id);
  return a;
}
export function postDate(post) {
  const dates = [];
  if (post.learning_at) dates.push("학습 기준일 " + dateText(post.learning_at));
  if (post.created_at) dates.push("작성일 " + dateText(post.created_at));
  return dates.join(" · ");
}
function dateText(value) {
  return new Date(value).toLocaleDateString("ko-KR", {
    timeZone: "Asia/Seoul",
  });
}
export async function api(url, data) {
  const response = await fetch(
    url,
    data
      ? {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify(data),
        }
      : {},
  );
  const result = await response.json().catch(() => null);
  if (url === "/api/agent/run" &&
      (response.status === 404 || result?.error === "게시판에서 할 일을 입력해 주세요.")) {
    throw Error("이 서버는 이전 버전이에요. 최신 Flask 서버에서 게시판을 열어 주세요.");
  }
  if (!response.ok || !result)
    throw Error(
      result?.error || "요청에 실패했어요. 잠시 뒤 다시 시도해 주세요.",
    );
  return result;
}
// tools는 반복 호출을 한 번으로 묶은 목록이므로 호출 횟수로 표시하지 않는다.
const toolNames = {
  search_posts: "관련 글 검색",
  get_post: "게시글 상세 조회",
  suggest_tags: "태그 추천",
  get_board_activity: "게시판 활동 집계",
};

export function activity(box, result) {
  const descriptions = {
    search_posts: result.intent === "duplicate_check"
      ? "초안과 내용이 겹칠 만한 글을 찾는 단계예요."
      : "학습 게시판과 포럼에서 질문과 관련된 글을 찾아요.",
    get_post: ["comment_summary", "moderation"].includes(result.intent)
      ? "현재 글에 달린 댓글을 읽어 요약이나 검토에 사용해요."
      : "검색된 글의 본문과 댓글을 읽어 판단 근거를 확인해요.",
    suggest_tags: "초안의 제목과 본문을 바탕으로 주제를 나타내는 태그를 골라요.",
    get_board_activity: "선택한 기간의 글 수와 자주 쓰인 태그를 집계해요.",
  };
  for (const message of result.errors) {
    if (result.answer.includes(message)) continue;
    const tool = message.split(":")[0];
    box.append(node("p", toolNames[tool] ? message.replace(tool, toolNames[tool]) : message, "error"));
  }
  const details = node("details", "", "activity");
  details.append(node("summary", "실행 내역 · MCP 도구 호출"));
  const calls = result.tool_calls ?? result.tools.map(step => ({ step }));
  if (calls.length) {
    details.append(node("p", "AI 도우미가 MCP를 통해 게시판 기능을 호출한 순서예요."));
  } else {
    details.append(node("div", "호출한 게시판 도구가 없어요."));
  }
  const explained = new Set();
  calls.forEach(({ step, status }, index) => {
    const state = status === "ok" ? " · 성공" : status === "error" ? " · 실패" : "";
    details.append(
      node("strong", (index + 1) + ". " + (toolNames[step] || step) + state),
      node("code", step),
    );
    if (!explained.has(step) && descriptions[step])
      details.append(node("div", descriptions[step]));
    explained.add(step);
  });
  if (result.errors.length && result.run_id) {
    details.append(
      node("strong", "오류 문의용 실행 번호"),
      node("code", result.run_id),
      node("div", "이 번호로 서버 로그에서 이번 요청을 찾을 수 있어요."),
    );
  }
  box.append(details);
}
export function notice(box, message, error = false) {
  box.classList.toggle("error", error);
  box.textContent = message;
}
