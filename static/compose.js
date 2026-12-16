import { $, node, api, activity, link, notice } from "./common.js";
const form = $("#post-form"),
  fields = form.elements;
const box = $("#draft-result"),
  status = $("#draft-status");
const tags = () =>
  fields.tags.value
    .split(",")
    .map((t) => t.trim())
    .filter(Boolean);
let version = 0;
form.oninput = (e) => {
  if (e.target.name === "tags") return;
  version++;
  box.replaceChildren();
  notice(status, "");
};
function apply(label, action) {
  const button = node("button", label);
  button.onclick = () => {
    action();
    button.disabled = true;
    button.textContent = "적용 완료";
  };
  box.append(button);
}
async function assist(check) {
  const body = fields.body.value.trim(),
    title = fields.title.value.trim();
  if (!body || (check && !title))
    return notice(
      status,
      check ? "제목과 본문을 입력해 주세요." : "본문을 입력해 주세요.",
      true,
    );
  const current = version;
  const buttons = document.querySelectorAll("#choices button");
  buttons.forEach((b) => (b.disabled = true));
  box.replaceChildren();
  notice(
    status,
    check ? "비슷한 글을 비교하고 있어요." : "초안을 읽고 있어요.",
  );
  try {
    const result = check
      ? await api("/api/agent/check-draft", { title, body })
      : await api("/api/agent/run", { intent: "writing_help", title, body });
    // 응답을 기다리며 초안을 수정했다면 이전 결과를 적용하지 않는다.
    if (current !== version) return;
    notice(status, "");
    box.append(
      node("h3", check ? "비교 결과" : "구성 제안"),
      node("p", result.answer, "prose"),
    );
    if (result.outline?.length)
      apply(
        "본문 끝에 구성 추가",
        () => (fields.body.value += "\n\n" + result.outline.join("\n")),
      );
    if (result.suggested_title) {
      box.append(node("h3", "추천 제목"), node("p", result.suggested_title));
      const original = fields.title.value;
      apply("추천 제목 적용", () => {
        fields.title.value = result.suggested_title;
        apply("원래 제목 복원", () => (fields.title.value = original));
      });
    }
    if (result.tags.length) {
      box.append(node("h3", "추천 태그"));
      for (const tag of result.tags)
        apply(
          "+ " + tag,
          () => (fields.tags.value = [...new Set([...tags(), tag])].join(", ")),
        );
    }
    if (result.sources.length) box.append(node("h3", "관련 글"));
    for (const source of result.sources) {
      const a = link(source);
      a.target = "_blank";
      a.rel = "noopener";
      box.append(a);
    }
    activity(box, result);
    box.scrollIntoView({ block: "nearest" });
  } catch (e) {
    if (current === version) notice(status, e.message, true);
  } finally {
    buttons.forEach((b) => (b.disabled = false));
  }
}
$("#check-draft").onclick = () => assist(true);
$("#help").onclick = () => assist(false);
form.onsubmit = async (event) => {
  event.preventDefault();
  const button = form.querySelector("button");
  button.disabled = true;
  notice($("#status"), "저장하고 검색에 반영하고 있어요.");
  try {
    const post = await api("/api/posts", {
      title: fields.title.value,
      body: fields.body.value,
      tags: tags(),
    });
    location.href = link(post).href + (post.indexed === false ? "&index=pending" : "");
  } catch (e) {
    notice($("#status"), e.message, true);
    button.disabled = false;
  }
};
