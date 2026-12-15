import { fixed, QUESTION_TYPES, range, ratio } from './format.js';

// 실험 A: 같은 생성 코드·지시에 검색 문맥만 넣고 뺀 결과. 자동 채점 아래에 답변 원문을 나란히 둔다.
export default function GenerationResult({ result }) {
  const arms = [result.arms.rag, result.arms.no_rag];
  const rows = [
    ['필요한 사실 포함률', (s) => (s.fact_recall === null ? '—' : `${(s.fact_recall * 100).toFixed(1)}%`)],
    ['사실을 모두 맞힌 질문', (s) => ratio(s.fully_correct, s.answerable)],
    ['답이 있는데 근거 부족으로 표시', (s) => ratio(s.answerable_marked_insufficient, s.answerable)],
    ['답 없는 질문을 근거 부족으로 표시', (s) => ratio(s.unanswerable_marked_insufficient, s.unanswerable)],
    ['유사 문서의 다른 값을 답함', (s) => ratio(s.confused, s.confusable)],
    ['인용 수 / 잘못된 라벨 / 근거 포함 인용', (s) => `${s.citations} / ${s.invalid_citations} / ${s.supporting_citations}`],
    ['입력 토큰 (최소/중앙/최대)', (s) => range(s.input_tokens, 0)],
    ['출력 토큰 (최소/중앙/최대)', (s) => range(s.output_tokens, 0)],
    ['응답 시간 초 (최소/중앙/최대)', (s) => range(s.seconds, 2)],
    ['실패한 호출', (s) => s.failed],
  ];

  return (
    <section className="sandbox-section" aria-labelledby="generation-title">
      <h2 id="generation-title">A. RAG 사용·미사용 비교 ({result.split})</h2>
      <p className="muted">
        모델 {result.generation_model} · 검색 {result.chunking}, top-k {result.top_k}, 임계값 {result.threshold} ·
        저장: <code>{result.saved_to}</code>
      </p>
      <div className="table-scroll">
        <table className="table">
          <thead>
            <tr><th>자동 채점</th>{arms.map((arm) => <th key={arm.label} className="num">{arm.label}</th>)}</tr>
          </thead>
          <tbody>
            {rows.map(([label, value]) => (
              <tr key={label}>
                <th scope="row">{label}</th>
                {arms.map((arm) => <td key={arm.label} className="num">{value(arm.summary)}</td>)}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <p className="muted">
        자동 채점은 정답 사실 문자열의 포함 여부만 봅니다. 표현의 자연스러움과 설명의 충분함은 아래 답변을 직접 비교해 주세요.
      </p>

      <h3>질문별 답변</h3>
      {result.questions.map((question, index) => (
        <article key={question.id} className="sandbox-answer">
          <h4>
            {question.id} [{QUESTION_TYPES[question.type]}] {question.question}
          </h4>
          <p className="muted">
            정답 사실: {question.facts.length ? question.facts.map((options) => options[0]).join(', ') : '자료에 없음'}
          </p>
          <div className="sandbox-columns">
            {arms.map((arm) => (
              <AnswerCard key={arm.label} label={arm.label} row={arm.rows[index]} />
            ))}
          </div>
          <details>
            <summary>RAG에 전달한 문맥 {result.contexts[index].length}개</summary>
            <ol className="sandbox-chunks">
              {result.contexts[index].map((chunk, number) => (
                <li key={number}>
                  C{number + 1} · {chunk.title}{chunk.page ? ` p.${chunk.page}` : ''}
                  <pre className="sandbox-pre">{chunk.content}</pre>
                </li>
              ))}
            </ol>
          </details>
        </article>
      ))}
    </section>
  );
}

function AnswerCard({ label, row }) {
  if (row.error) {
    return <div className="sandbox-card"><strong>{label}</strong><p className="text-warning">호출 실패: {row.error}</p></div>;
  }
  const { check } = row;
  return (
    <div className="sandbox-card">
      <strong>{label}</strong>
      <p className="sandbox-answer-text">{row.answer.content}</p>
      <p className="muted">
        사실 {check.facts_matched}/{check.facts_total}
        {check.insufficient && ' · 근거 부족 표시'}
        {check.wrong_facts.length > 0 && ` · 혼동 값: ${check.wrong_facts.join(', ')}`}
        {check.citations.length > 0 && ` · 인용 ${check.citations.join(', ')}`}
        {' · '}{fixed(row.seconds, 2)}초
      </p>
    </div>
  );
}
