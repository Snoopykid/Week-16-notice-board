import { useEffect, useRef, useState } from 'react';
import { api } from '../api.js';
import ErrorMessage from '../ErrorMessage.jsx';

const NO_RAG = { name: 'no_rag', label: 'RAG 미사용' };

// 개발자 모드 대화 창: 샌드박스 데이터셋에 실험 조건을 골라 질문한다.
// 서비스 대화(AiPanel)와 같은 모양을 쓰지만 기록은 저장하지 않고, 질문마다 독립적으로 답한다.
export default function SandboxChat({ configs }) {
  const modes = [...configs.map((config) => ({ name: config.name, label: `RAG · ${config.label}` })), NO_RAG];
  const [mode, setMode] = useState(modes[0].name);
  const [messages, setMessages] = useState([]);
  const [input, setInput] = useState('');
  const [pending, setPending] = useState(null);
  const [error, setError] = useState(null);
  const listRef = useRef(null);
  const busy = pending !== null;

  useEffect(() => {
    if (listRef.current) listRef.current.scrollTop = listRef.current.scrollHeight;
  }, [messages, pending]);

  async function handleSubmit(submitEvent) {
    submitEvent.preventDefault();
    const text = input.trim();
    if (busy || text === '') return;
    const label = modes.find((option) => option.name === mode).label;
    setPending(text);
    setError(null);
    try {
      const result = await api('/sandbox/chat', { method: 'POST', body: { message: text, mode } });
      setMessages((prev) => [...prev, { id: prev.length, text, label, result }]);
      setInput('');
    } catch (sendError) {
      setError(sendError);
    } finally {
      setPending(null);
    }
  }

  function handleKeyDown(keyEvent) {
    if (keyEvent.key === 'Enter' && (keyEvent.ctrlKey || keyEvent.metaKey)) handleSubmit(keyEvent);
  }

  return (
    <aside className="ai-panel" aria-labelledby="sandbox-chat-title">
      <div>
        <h2 id="sandbox-chat-title" className="panel-title">AI 도우미 · 실험용</h2>
        <p className="muted">대상: <strong className="scope-name">샌드박스 데이터셋</strong> (서비스 기록 아님)</p>
      </div>

      <div className="chat-log" ref={listRef}>
        {messages.length === 0 && !pending && (
          <p className="muted">모드를 고르고 질문하면, 답변과 함께 모델에 넘긴 청크와 점수를 보여 줍니다. 모드는 문서 검색(RAG)만 바꾸며, 일정은 어느 모드에서나 MCP list_events로 실제 캘린더를 조회합니다.</p>
        )}
        <ol className="chat-list">
          {messages.map((message) => (
            <ChatTurn key={message.id} message={message} />
          ))}
          {pending && (
            <li className="chat-message is-user">
              <span className="visually-hidden">내 질문: </span>
              <p className="prose">{pending}</p>
            </li>
          )}
        </ol>
      </div>

      <p className="muted" aria-live="polite">{busy ? '답변을 기다리는 중…' : ''}</p>
      {error && (
        <>
          <ErrorMessage error={error} />
          <p className="muted">요청은 자동으로 다시 보내지 않았습니다. 입력한 내용은 그대로 남아 있습니다.</p>
        </>
      )}

      <form className="chat-form" onSubmit={handleSubmit}>
        <label className="chat-label" htmlFor="sandbox-chat-mode">모드</label>
        <select id="sandbox-chat-mode" className="sandbox-chat-mode" value={mode} onChange={(e) => setMode(e.target.value)} disabled={busy}>
          {modes.map((option) => <option key={option.name} value={option.name}>{option.label}</option>)}
        </select>
        <label className="chat-label" htmlFor="sandbox-chat-input">질문</label>
        <textarea
          id="sandbox-chat-input"
          className="chat-input"
          value={input}
          onChange={(e) => setInput(e.target.value)}
          onKeyDown={handleKeyDown}
          rows={3}
          maxLength={2000}
          disabled={busy}
        />
        <div className="form-actions">
          <span className="muted chat-shortcut">Ctrl+Enter로 보내기</span>
          <button type="submit" className="btn btn-primary" disabled={busy || input.trim() === ''}>
            {busy ? '보내는 중…' : '보내기'}
          </button>
        </div>
      </form>
    </aside>
  );
}

function ChatTurn({ message }) {
  const { answer, context, seconds, usage, threshold, top_k: topK, tool_calls: toolCalls = [] } = message.result;
  return (
    <>
      <li className="chat-message is-user">
        <span className="visually-hidden">내 질문: </span>
        <p className="prose">{message.text}</p>
      </li>
      <li className="chat-message is-assistant">
        <span className="visually-hidden">AI 답변: </span>
        <p className="chat-meta"><span className="chat-meta-label">모드</span> {message.label}</p>
        {answer.insufficient_evidence && <p className="limited-badge">근거 부족으로 표시한 답변</p>}
        <p className="prose">{answer.content}</p>
        <p className="chat-meta">
          <span className="chat-meta-label">인용</span> {answer.citations.length ? answer.citations.join(', ') : '없음'}
          {' · '}{seconds}초{usage && ` · 입력 ${usage.input_tokens} / 출력 ${usage.output_tokens} 토큰`}
        </p>
        <p className="chat-meta">
          <span className="chat-meta-label">MCP</span>{' '}
          {toolCalls.length === 0 ? '일정 조회 안 함' : toolCalls.map((call, index) => (
            <span key={index}>
              {index > 0 && ', '}
              list_events({call.arguments?.from?.slice(0, 10)} ~ {call.arguments?.to?.slice(0, 10)})
              {call.ok ? ` → 일정 ${call.events.length}개` : ` → 실패${call.error ? ` ${call.error}` : ''}`}
            </span>
          ))}
        </p>
        {message.result.mode !== NO_RAG.name && (
          <details className="chat-meta">
            <summary>넘긴 청크 {context.length}개 (점수 ≥ {threshold}, 최대 {topK}개)</summary>
            <ol className="sandbox-chunks">
              {context.map((chunk, index) => (
                <li key={`${chunk.source_id}-${chunk.start}`}>
                  <strong>C{index + 1}</strong> {chunk.title}{chunk.page ? ` p.${chunk.page}` : ''} · 점수 {chunk.score}
                  <pre className="sandbox-pre">{chunk.content}</pre>
                </li>
              ))}
            </ol>
          </details>
        )}
      </li>
    </>
  );
}
