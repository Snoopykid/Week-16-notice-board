// 4단계에서 질문·답변·계획 제안 기능을 붙일 자리다. 지금은 영역만 잡는다.
export default function AiPanel() {
  return (
    <aside className="ai-panel" aria-labelledby="ai-panel-title">
      <h2 id="ai-panel-title" className="panel-title">AI 도우미</h2>
      <p className="muted">질문·요약·계획 제안 기능은 아직 연결되지 않았습니다.</p>
    </aside>
  );
}
