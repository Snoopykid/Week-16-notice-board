import { useEffect, useState } from 'react';
import { api } from '../api.js';
import ErrorMessage from '../ErrorMessage.jsx';
import RetrievalResult from './RetrievalResult.jsx';
import GenerationResult from './GenerationResult.jsx';
import SandboxChat from './SandboxChat.jsx';
import { QUESTION_TYPES } from './format.js';
import './sandbox.css';

const SPLITS = [
  { value: 'tune', label: '조정용 (tune)' },
  { value: 'eval', label: '평가용 (eval)' },
  { value: 'all', label: '전체' },
];

// 개발자 모드: RAG 설계 선택을 수치로 비교한다. 서비스 데이터는 읽거나 바꾸지 않는다.
export default function SandboxPage() {
  const [dataset, setDataset] = useState(null);
  const [split, setSplit] = useState('eval');
  const [running, setRunning] = useState(null); // 'retrieval' | 'generation' | null
  const [retrieval, setRetrieval] = useState(null);
  const [generation, setGeneration] = useState(null);
  const [error, setError] = useState(null);

  useEffect(() => {
    api('/sandbox/dataset').then(setDataset, setError);
  }, []);

  async function run(kind) {
    setRunning(kind);
    setError(null);
    try {
      const result = await api(`/sandbox/${kind}`, { method: 'POST', body: { split } });
      if (kind === 'retrieval') setRetrieval(result);
      else setGeneration(result);
    } catch (caught) {
      setError(caught);
    } finally {
      setRunning(null);
    }
  }

  const questionCount = dataset?.questions.filter((q) => split === 'all' || q.split === split).length ?? 0;

  return (
    <div className="layout-goal">
    <section className="page sandbox" aria-labelledby="sandbox-title">
      <div className="page-header">
        <h1 id="sandbox-title">개발자 모드 · RAG 비교 실험</h1>
      </div>
      <p className="muted">
        설계 근거 문서(docs/design-rationale-and-rag-evaluation.md)의 실험 A·B를 실행합니다. 결과는 서버의
        sandbox/results 폴더에 JSON으로 저장되며, 서비스의 목표·자료·검색 색인은 바뀌지 않습니다.
      </p>

      <ErrorMessage error={error} />
      {dataset && <DatasetSummary dataset={dataset} />}

      <fieldset className="sandbox-controls" disabled={running !== null}>
        <legend>실행할 질문</legend>
        {SPLITS.map((option) => (
          <label key={option.value} className="sandbox-radio">
            <input type="radio" name="split" value={option.value} checked={split === option.value}
              onChange={() => setSplit(option.value)} />
            {option.label}
          </label>
        ))}
        <span className="muted">질문 {questionCount}개</span>
        <div className="sandbox-actions">
          <button type="button" className="btn btn-primary" onClick={() => run('retrieval')}>
            검색 실험 실행 (B)
          </button>
          <button type="button" className="btn" onClick={() => run('generation')}>
            생성 비교 실행 (A) · 모델 {questionCount * 2}회 호출
          </button>
        </div>
      </fieldset>
      <p role="status" className="muted">
        {running === 'retrieval' && '검색 실험 실행 중… 처음 실행할 때는 임베딩 생성으로 10초 정도 걸립니다.'}
        {running === 'generation' && '생성 비교 실행 중… 질문 수에 따라 수십 초 걸립니다.'}
      </p>

      {retrieval && <RetrievalResult result={retrieval} />}
      {generation && <GenerationResult result={generation} />}
    </section>
    {dataset && <SandboxChat configs={dataset.configs} />}
    </div>
  );
}

function DatasetSummary({ dataset }) {
  const counts = {};
  for (const question of dataset.questions) {
    const key = `${question.split}:${question.type}`;
    counts[key] = (counts[key] ?? 0) + 1;
  }
  return (
    <details className="sandbox-details">
      <summary>
        데이터셋: 문서 {dataset.documents.length}개 + seed 목표·메모 {dataset.seed_sources}개,
        질문 {dataset.questions.length}개 · 임베딩 {dataset.embedding_model} · 생성 {dataset.generation_model}
      </summary>
      <div className="table-scroll">
        <table className="table">
          <thead><tr><th>문서</th><th>split</th><th>유형</th><th className="num">페이지</th><th className="num">문자 수</th></tr></thead>
          <tbody>
            {dataset.documents.map((doc) => (
              <tr key={doc.id}>
                <td>{doc.title}</td><td>{doc.split}</td><td>{doc.doc_type}</td>
                <td className="num">{doc.pages}</td><td className="num">{doc.chars.toLocaleString()}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <div className="table-scroll">
        <table className="table">
          <thead><tr><th>질문 유형</th><th className="num">tune</th><th className="num">eval</th></tr></thead>
          <tbody>
            {Object.entries(QUESTION_TYPES).map(([type, label]) => (
              <tr key={type}>
                <td>{label}</td>
                <td className="num">{counts[`tune:${type}`] ?? 0}</td>
                <td className="num">{counts[`eval:${type}`] ?? 0}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </details>
  );
}
