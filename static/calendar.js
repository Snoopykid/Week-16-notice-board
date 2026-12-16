import { $, node } from "./common.js";
// 한국 날짜에서 출발하고 날짜 산술은 UTC 기준으로 통일한다.
const iso = (date) => date.toISOString().slice(0, 10);
const today = new Date().toLocaleDateString("sv-SE", {
  timeZone: "Asia/Seoul",
});
export function calendar(clear) {
  const start = $("#start"),
    end = $("#end");
  let month = today.slice(0, 7),
    pickingEnd = false;
  function move(delta) {
    const date = new Date(month + "-01");
    date.setUTCMonth(date.getUTCMonth() + delta);
    if (date.getUTCFullYear() < 1 || date.getUTCFullYear() > 9999) return;
    month = iso(date).slice(0, 7);
    render();
  }
  function choose(day) {
    if (pickingEnd) {
      end.value = day;
      if (day < start.value) [start.value, end.value] = [day, start.value];
    } else start.value = end.value = day;
    pickingEnd = !pickingEnd;
    clear();
    render(day);
  }
  function render(focus) {
    const cursor = new Date(month + "-01");
    $("#month").textContent =
      month.slice(0, 4) + "년 " + Number(month.slice(5)) + "월";
    const grid = $("#days");
    grid.replaceChildren();
    while (iso(cursor).startsWith(month)) {
      const day = iso(cursor);
      const button = node("button", cursor.getUTCDate());
      button.type = "button";
      button.setAttribute("aria-label", day);
      button.setAttribute(
        "aria-pressed",
        Boolean(start.value && day >= start.value && day <= end.value),
      );
      if (day === start.value || day === end.value) button.className = "edge";
      if (day === today) button.setAttribute("aria-current", "date");
      if (cursor.getUTCDate() === 1)
        button.style.gridColumnStart = cursor.getUTCDay() + 1;
      button.onclick = () => choose(day);
      button.onkeydown = (e) => {
        const delta = {
          ArrowLeft: -1,
          ArrowRight: 1,
          ArrowUp: -7,
          ArrowDown: 7,
        }[e.key];
        if (!delta) return;
        e.preventDefault();
        const date = new Date(day);
        date.setUTCDate(date.getUTCDate() + delta);
        if (date.getUTCFullYear() < 1 || date.getUTCFullYear() > 9999) return;
        month = iso(date).slice(0, 7);
        render(iso(date));
      };
      grid.append(button);
      if (day === focus) button.focus();
      cursor.setUTCDate(cursor.getUTCDate() + 1);
    }
    $("#range").textContent = pickingEnd
      ? "하루가 선택됐어요. 다른 날짜를 눌러 기간을 늘릴 수 있어요."
      : start.value && end.value
        ? start.value + " ~ " + end.value
        : "시작할 날짜를 선택하세요.";
  }
  $("#prev").onclick = () => move(-1);
  $("#next").onclick = () => move(1);
  $("#reset").onclick = () => {
    start.value = end.value = "";
    pickingEnd = false;
    month = today.slice(0, 7);
    clear();
    render();
  };
  for (const input of [start, end])
    input.oninput = () => {
      pickingEnd = false;
      if (input.value.length === 10) month = input.value.slice(0, 7);
      clear();
      render();
    };
  end.value = today;
  start.value = iso(new Date(Date.parse(today) - 6 * 86400000));
  render();
}
