import { fixed, MISS_REASONS, QUESTION_TYPES, range, ratio } from './format.js';

// 실험 B와 같은 벡터로 재평가한 top-k·임계값, 거리 척도, 실행 위치 비교를 보여 준다.
export default function RetrievalResult({ result }) {
  const baseline = result.configs[0];
  return (
    <section className="sandbox-section" aria-labelledby="retrieval-title">
      <h2 id="retrieval-title">검색 실험 결과 ({result.split})</h2>
      <p className="muted">
        top-k {result.top_k}, 임계값 {result.threshold} 고정 · 저장: <code>{result.saved_to}</code>
      </p>

      <h3>B. 청킹 설정별 상위 {result.top_k}개</h3>
      <div className="table-scroll">
        <table className="table">
          <thead>
            <tr>
              <th>지표</th>
              {result.configs.map((config) => <th key={config.name} className="num">{config.label}</th>)}
            </tr>
          </thead>
          <tbody>
            <MetricRow label="청크 수" configs={result.configs} value={(c) => c.chunk_count} />
            <MetricRow label="임베딩 입력 문자 수" configs={result.configs}
              value={(c) => c.embedded_chars.toLocaleString()} />
            <MetricRow label="근거가 한 청크에 온전히 남은 항목" configs={result.configs}
              value={(c) => ratio(c.evidence_preserved.kept, c.evidence_preserved.total)} />
            <MetricRow label="첫 근거가 상위 k에 나온 질문" configs={result.configs}
              value={(c) => ratio(c.summary.first_evidence_in_top_k, c.summary.answerable)} />
            <MetricRow label="필요한 근거를 모두 찾은 질문" configs={result.configs}
              value={(c) => ratio(c.summary.all_evidence_found, c.summary.answerable)} />
            <MetricRow label="한 청크에 근거가 모두 있는 질문" configs={result.configs}
              value={(c) => ratio(c.summary.all_evidence_in_one_chunk, c.summary.answerable)} />
            <MetricRow label="MRR (첫 근거 순위의 역수 평균)" configs={result.configs} value={(c) => fixed(c.summary.mrr)} />
            <MetricRow label="근거 누락 원인" configs={result.configs} value={(c) => missText(c.summary.miss_reasons)} />
            <MetricRow label="답 없는 질문에서 검색 결과 0개" configs={result.configs}
              value={(c) => ratio(c.summary.unanswerable_no_match, c.summary.unanswerable)} />
            <MetricRow label="질문당 평균 문맥 문자 수" configs={result.configs} value={(c) => c.summary.mean_context_chars} />
            <MetricRow label="문맥 중 겹침 중복 비율" configs={result.configs}
              value={(c) => `${(c.summary.duplicate_ratio * 100).toFixed(1)}%`} />
            <MetricRow label="DB 순위 계산 (질문당 ms)" configs={result.configs} value={(c) => fixed(c.rank_ms_per_question, 2)} />
          </tbody>
        </table>
      </div>

      <h3>top-k·임계값 재평가 ({baseline.label} 벡터)</h3>
      <p className="muted">
        근거 청크 점수(최소/중앙/최대): {range(baseline.summary.evidence_scores)} · 답 없는 질문의 1위 점수:{' '}
        {range(baseline.summary.unanswerable_top_scores)}
      </p>
      <div className="table-scroll">
        <table className="table">
          <thead>
            <tr>
              <th>k</th><th>임계값</th><th className="num">첫 근거 포함</th><th className="num">근거 전부</th>
              <th className="num">답 없는 질문 0개 반환</th><th className="num">평균 문맥 문자</th><th>누락 원인</th>
            </tr>
          </thead>
          <tbody>
            {result.k_threshold.map((row) => (
              <tr key={`${row.k}-${row.threshold}`}>
                <td>{row.k}</td><td>{row.threshold.toFixed(2)}</td>
                <td className="num">{ratio(row.summary.first_evidence_in_top_k, row.summary.answerable)}</td>
                <td className="num">{ratio(row.summary.all_evidence_found, row.summary.answerable)}</td>
                <td className="num">{ratio(row.summary.unanswerable_no_match, row.summary.unanswerable)}</td>
                <td className="num">{row.summary.mean_context_chars}</td>
                <td>{missText(row.summary.miss_reasons)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>

      <h3>거리 척도와 실행 위치</h3>
      <div className="table-scroll">
        <table className="table">
          <tbody>
            <tr>
              <th>코사인과 같은 상위 {result.top_k}개(순서 포함)</th>
              <td>
                내적 {ratio(result.distance_operators.same_as_cosine.inner_product, result.distance_operators.questions)} ·
                유클리드 {ratio(result.distance_operators.same_as_cosine.euclidean, result.distance_operators.questions)}
              </td>
            </tr>
            <tr>
              <th>pgvector SQL 검색 (중앙값)</th>
              <td>{fixed(result.execution.sql_median_ms, 2)} ms · 청크 {result.execution.chunk_count}개,
                질문당 {result.execution.sql_repeats_per_question}회 반복</td>
            </tr>
            <tr>
              <th>벡터 전체를 가져와 Python 계산 (중앙값)</th>
              <td>{fixed(result.execution.python_median_ms, 2)} ms · 질문당 전송{' '}
                {(result.execution.python_bytes_per_query / 1024).toFixed(0)} KiB · SQL과 같은 결과{' '}
                {ratio(result.execution.same_top_k, result.execution.questions)}</td>
            </tr>
          </tbody>
        </table>
      </div>

      <h3>질문별 상위 결과</h3>
      {result.questions.map((question, index) => (
        <QuestionDetail key={question.id} question={question} configs={result.configs} index={index} />
      ))}
    </section>
  );
}

function MetricRow({ label, configs, value }) {
  return (
    <tr>
      <th scope="row">{label}</th>
      {configs.map((config) => <td key={config.name} className="num">{value(config)}</td>)}
    </tr>
  );
}

function missText(reasons) {
  const entries = Object.entries(reasons);
  if (entries.length === 0) return '없음';
  return entries.map(([code, count]) => `${MISS_REASONS[code] ?? code} ${count}`).join(', ');
}

function QuestionDetail({ question, configs, index }) {
  return (
    <details className="sandbox-details">
      <summary>
        <strong>{question.id}</strong> [{QUESTION_TYPES[question.type]}] {question.question}{' '}
        <span className="muted">
          {configs.map((config) => `${config.name}: ${rankText(config.questions[index])}`).join(' · ')}
        </span>
      </summary>
      {configs.map((config) => (
        <div key={config.name} className="sandbox-config">
          <h4>{config.label}</h4>
          <ol className="sandbox-chunks">
            {config.questions[index].returned.map((row) => (
              <li key={row.chunk}>
                <span className={row.supports.length ? 'sandbox-hit' : undefined}>
                  {fixed(row.score)} · {row.title}{row.page ? ` p.${row.page}` : ''}
                  {row.supports.length > 0 && ` · 근거 ${row.supports.map((n) => n + 1).join(', ')}`}
                </span>
                <details>
                  <summary>청크 본문 ({row.content.length}자, 원문 {row.start}–{row.end})</summary>
                  <pre className="sandbox-pre">{row.content}</pre>
                </details>
              </li>
            ))}
          </ol>
          {config.questions[index].returned.length === 0 && <p className="muted">임계값을 넘은 청크가 없습니다.</p>}
        </div>
      ))}
    </details>
  );
}

function rankText(result) {
  if (result.evidence_total === undefined) return `반환 ${result.returned_count}개`;
  if (result.first_rank) return `${result.first_rank}위`;
  return MISS_REASONS[result.miss_reason] ?? '누락';
}
