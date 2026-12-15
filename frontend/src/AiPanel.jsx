import { useEffect, useRef, useState } from 'react';
import { api } from './api.js';
import { formatDateTime } from './time.js';
import { alreadySavedEventId, citationLabel, isLimited, warningView, withSavedDraft } from './agentView.js';
import ErrorMessage from './ErrorMessage.jsx';

export const SUMMARY_PROMPT = '이 목표의 본문과 추가 메모, 참고할 수 있는 자료를 요약해 주세요.';
export const PLAN_PROMPT = '이 목표의 마감까지 필요한 준비 작업을 나누고 일정을 계획해 주세요.';
export const REPLAN_PROMPT = '남은 미완료 작업을 바탕으로 마감까지 일정을 다시 계획해 주세요.';
const MESSAGE_PAGE = 100;

// 계약 5.2 M3: 범위(목표 또는 전체)의 가장 최근 대화 하나를 열고 메시지를 불러온다. 없으면 null.
async function openConversation(goalId) {
  const scope = goalId ? `goal_id=${encodeURIComponent(goalId)}` : 'scope=global';
  const list = await api(`/conversations?${scope}&limit=1`);
  const conversation = list.items[0];
  if (!conversation) return null;
  let page = await api(`/conversations/${conversation.id}/messages?limit=${MESSAGE_PAGE}`);
  // 메시지는 오래된 순이라, 100개를 넘으면 마지막 100개만 다시 읽는다.
  if (page.total > MESSAGE_PAGE) {
    page = await api(`/conversations/${conversation.id}/messages?limit=${MESSAGE_PAGE}&offset=${page.total - MESSAGE_PAGE}`);
  }
  return { id: conversation.id, messages: page.items, hidden: page.total - page.items.length };
}

// 대화 상태는 이 패널이 소유한다. 목표가 바뀌면 부모가 key로 새로 마운트하므로,
// 늦게 도착한 응답은 사라진 옛 패널에만 반영되고(React가 무시) 새 목표 대화에 섞이지 않는다.
// agentRequest: 목표 상세의 AI 요약·계획 버튼이 보내는 {seq,type,text}. seq가 바뀔 때마다 한 번 보낸다.
// reviewRef: 검토 중인 초안 {id, editable, flush}. 있으면 입력창 요청을 그 초안의 대화 수정(B1)으로 보낸다.
// onProposal: 계획·재계획 답변의 proposal_id로 검토 화면을 연다. onReviewStale: 기준 초안이 거부되면 검토 화면을 다시 읽게 한다.
export default function AiPanel({
  goalId = null, goalTitle, agentRequest = null, reviewRef = null, reviewingDraft = false, openProposalId = null,
  onProposal, onReviewStale, onEventSaved,
}) {
  const [conversationId, setConversationId] = useState(null);
  const [messages, setMessages] = useState([]);
  const [hiddenCount, setHiddenCount] = useState(0);
  const [loading, setLoading] = useState(true);
  const [loadError, setLoadError] = useState(null);
  const [input, setInput] = useState('');
  const [pending, setPending] = useState(null); // 보내는 중인 질문 문구
  const [error, setError] = useState(null);
  const [fieldHint, setFieldHint] = useState(null);
  const [notice, setNotice] = useState(null);
  const listRef = useRef(null);
  const handledRequestRef = useRef(0);
  const busy = pending !== null;

  useEffect(() => {
    let alive = true;
    openConversation(goalId)
      .then((opened) => {
        if (!alive || !opened) return;
        setConversationId(opened.id);
        setMessages(opened.messages);
        setHiddenCount(opened.hidden);
      })
      .catch((openError) => alive && setLoadError(openError))
      .finally(() => alive && setLoading(false));
    return () => { alive = false; };
  }, [goalId]);

  useEffect(() => {
    if (listRef.current) listRef.current.scrollTop = listRef.current.scrollHeight;
  }, [messages, pending]);

  // 실패한 요청은 다시 보내지 않는다(계약 5.2). 입력은 성공했을 때만 비운다.
  // withDraft: 입력창 요청만 검토 중인 초안을 기준으로 보낸다. 직접 편집이 있으면 PATCH가 성공한 뒤에만 보낸다.
  async function send(type, text, withDraft = false) {
    const base = withDraft && reviewRef?.current?.editable ? reviewRef.current : null;
    setPending(text);
    setError(null);
    setFieldHint(null);
    setNotice(null);
    try {
      if (base?.flush && !(await base.flush())) {
        setError({ message: '직접 편집한 초안을 저장하지 못해 요청을 보내지 않았습니다. 검토 화면의 오류를 확인해 주세요.' });
        return false;
      }
      let id = conversationId;
      if (!id) {
        id = (await api('/conversations', { method: 'POST', body: { goal_id: goalId } })).id;
        setConversationId(id);
      }
      const body = { conversation_id: id, type, message: text };
      if (base) body.base_proposal_id = base.id;
      const result = await api('/agent/run', { method: 'POST', body });
      setMessages((prev) => [
        ...prev,
        { id: `local-${result.message.id}`, role: 'user', content: text },
        {
          ...result.message,
          status: result.status,
          event_draft: result.event_draft,
          clarification: result.clarification,
          proposal_id: result.proposal_id,
          event_draft_saved_event_id: result.message.event_draft_saved_event_id ?? null,
        },
      ]);
      if (result.proposal_id) onProposal?.(result.proposal_id);
      return true;
    } catch (sendError) {
      const hint = sendError.details?.fields?.conversation_id;
      if (sendError.status === 422 && hint) setFieldHint(hint);
      else setError(sendError);
      if (base && ['STALE_PROPOSAL', 'INVALID_STATE'].includes(sendError.code)) onReviewStale?.();
      return false;
    } finally {
      setPending(null);
    }
  }

  useEffect(() => {
    if (!agentRequest || handledRequestRef.current === agentRequest.seq) return;
    handledRequestRef.current = agentRequest.seq;
    if (busy) {
      setNotice('앞선 요청의 답변을 기다리는 중입니다. 답변이 온 뒤 다시 요청해 주세요.');
      return;
    }
    send(agentRequest.type, agentRequest.text);
  }, [agentRequest]); // eslint-disable-line react-hooks/exhaustive-deps

  async function handleSubmit(submitEvent) {
    submitEvent.preventDefault();
    if (busy || input.trim() === '') return;
    if (await send('auto', input, true)) setInput('');
  }

  function handleKeyDown(keyEvent) {
    // Enter는 줄바꿈, Ctrl/⌘+Enter로 보낸다.
    if (keyEvent.key === 'Enter' && (keyEvent.ctrlKey || keyEvent.metaKey)) handleSubmit(keyEvent);
  }

  const isGoalScope = Boolean(goalId);
  const inputId = `ai-input-${goalId ?? 'global'}`;

  return (
    <aside className="ai-panel" aria-labelledby="ai-panel-title">
      <div>
        <h2 id="ai-panel-title" className="panel-title">AI 도우미</h2>
        <p className="muted">
          대상: {isGoalScope ? <strong className="scope-name">목표 “{goalTitle}”</strong> : <strong className="scope-name">전체 기록과 일정</strong>}
        </p>
      </div>

      <ErrorMessage error={loadError} />

      <div className="chat-log" ref={listRef}>
        {loading && <p className="muted">대화를 불러오는 중…</p>}
        {!loading && messages.length === 0 && !pending && (
          <p className="muted">
            {isGoalScope ? '이 목표의 자료·메모·일정에 대해 물어보세요.' : '전체 기록 검색, 일정 조회, 새 약속 등록을 요청할 수 있습니다.'}
          </p>
        )}
        {hiddenCount > 0 && <p className="muted">이전 메시지 {hiddenCount}개는 표시하지 않았습니다.</p>}
        <ol className="chat-list">
          {messages.map((message) => (
            <ChatMessage
              key={message.id}
              message={message}
              isGoalScope={isGoalScope}
              onEventSaved={onEventSaved}
              onDraftSaved={(eventId) => setMessages((prev) => withSavedDraft(prev, message.id, eventId))}
              openProposalId={openProposalId}
              onOpenProposal={onProposal}
            />
          ))}
          {pending && (
            <li className="chat-message is-user">
              <span className="visually-hidden">내 질문: </span>
              <p className="prose">{pending}</p>
            </li>
          )}
        </ol>
      </div>

      <p className="muted" aria-live="polite">{busy ? '답변을 기다리는 중… (최대 90초)' : ''}</p>
      {notice && <p className="text-warning" role="status">{notice}</p>}
      {error && (
        <>
          <ErrorMessage error={error} />
          <p className="muted">요청은 자동으로 다시 보내지 않았습니다. 입력한 내용은 그대로 남아 있습니다.</p>
        </>
      )}

      {reviewingDraft && <p className="muted">검토 중인 초안이 있어, 입력한 내용은 그 초안을 고쳐 달라는 요청으로 보냅니다.</p>}
      <form className="chat-form" onSubmit={handleSubmit}>
        <label className="chat-label" htmlFor={inputId}>질문</label>
        <textarea
          id={inputId}
          className="chat-input"
          value={input}
          onChange={(e) => setInput(e.target.value)}
          onKeyDown={handleKeyDown}
          rows={3}
          maxLength={10000}
          disabled={busy}
          aria-invalid={fieldHint ? true : undefined}
          aria-describedby={fieldHint ? `${inputId}-hint` : undefined}
        />
        {fieldHint && <p id={`${inputId}-hint`} className="field-hint" role="alert">{fieldHint}</p>}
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

function ChatMessage({ message, isGoalScope, onEventSaved, onDraftSaved, openProposalId, onOpenProposal }) {
  if (message.role === 'user') {
    return (
      <li className="chat-message is-user">
        <span className="visually-hidden">내 질문: </span>
        <p className="prose">{message.content}</p>
      </li>
    );
  }
  const citations = message.citations ?? [];
  const tools = message.tools_used ?? [];
  return (
    <li className="chat-message is-assistant">
      <span className="visually-hidden">AI 답변: </span>
      {isLimited(message) && (
        <p className="limited-badge">제한된 답변: 근거나 도구 결과가 부족해 일부만 답했습니다.</p>
      )}
      <p className="prose">{message.content}</p>
      {citations.length > 0 && <CitationList citations={citations} />}
      {tools.length > 0 && (
        <p className="chat-meta">
          <span className="chat-meta-label">사용 도구</span> {tools.map((tool) => <code key={tool}>{tool}</code>)}
        </p>
      )}
      <WarningList warnings={message.warnings ?? []} isGoalScope={isGoalScope} />
      {message.clarification && (
        <p className="alert alert-warning">{message.clarification.question}</p>
      )}
      {message.event_draft?.starts_at && message.event_draft?.ends_at && (
        <EventDraftCard
          draft={message.event_draft}
          messageId={message.id}
          savedEventId={message.event_draft_saved_event_id ?? null}
          onSaved={onEventSaved}
          onDraftSaved={onDraftSaved}
        />
      )}
      {message.proposal_id && (
        <div className="draft-card">
          <p className="draft-state">계획 초안 · 확정 전에는 일정에 반영되지 않음</p>
          {onOpenProposal && (
            <button
              type="button"
              className="btn btn-small"
              aria-pressed={openProposalId === message.proposal_id}
              onClick={() => onOpenProposal(message.proposal_id)}
            >
              {openProposalId === message.proposal_id ? '검토 중인 초안' : '초안 검토 열기'}
            </button>
          )}
        </div>
      )}
    </li>
  );
}

// 좁은 패널에서 길어지지 않게 처음 2개만 보이고 나머지는 펼쳐서 본다.
const CITATIONS_SHOWN = 2;
function CitationList({ citations }) {
  const [expanded, setExpanded] = useState(false);
  const shown = expanded ? citations : citations.slice(0, CITATIONS_SHOWN);
  return (
    <div className="chat-meta">
      <span className="chat-meta-label">참고 기록 {citations.length}개</span>
      <ul className="citation-list">
        {shown.map((citation, index) => (
          <li key={`${citation.source_id}-${citation.chunk_id ?? index}`}>
            <strong>{citationLabel(citation)}</strong>
            {citation.excerpt && <span className="citation-excerpt">{citation.excerpt}</span>}
          </li>
        ))}
      </ul>
      {citations.length > CITATIONS_SHOWN && (
        <button type="button" className="link-button" aria-expanded={expanded} onClick={() => setExpanded(!expanded)}>
          {expanded ? '접기' : `더 보기 (${citations.length - CITATIONS_SHOWN}개)`}
        </button>
      )}
    </div>
  );
}

export function WarningList({ warnings, isGoalScope }) {
  if (warnings.length === 0) return null;
  return (
    <div className="alert alert-warning">
      {warnings.map((warning, index) => {
        const view = warningView(warning, isGoalScope);
        return (
          <div key={`${warning.code}-${index}`}>
            <p>{view.text}</p>
            {view.items.length > 0 && <ul>{view.items.map((item) => <li key={item}>{item}</li>)}</ul>}
          </div>
        );
      })}
    </div>
  );
}

// 계약 5.2: event_draft는 저장 전 초안이다. 사용자가 누르면 4절 POST /api/events로 저장한다.
// 저장 여부는 메시지의 event_draft_saved_event_id로 서버가 기억한다. source_message_id로 같은 초안의 재저장을 막는다.
function EventDraftCard({ draft, messageId, savedEventId, onSaved, onDraftSaved }) {
  const [busy, setBusy] = useState(false);
  const [saved, setSaved] = useState(null); // 이번에 저장한 응답(경고 표시용)
  const [alreadySaved, setAlreadySaved] = useState(false);
  const [error, setError] = useState(null);
  const isSaved = Boolean(savedEventId || saved);

  async function handleSave() {
    setBusy(true);
    setError(null);
    try {
      const result = await api('/events', {
        method: 'POST',
        body: {
          kind: 'appointment', title: draft.title, memo: draft.memo ?? '', starts_at: draft.starts_at, ends_at: draft.ends_at,
          source_message_id: messageId,
        },
      });
      setSaved(result);
      onDraftSaved?.(result.event.id);
      onSaved?.();
    } catch (saveError) {
      const existingId = alreadySavedEventId(saveError);
      if (existingId) {
        setAlreadySaved(true);
        onDraftSaved?.(existingId);
      } else setError(saveError);
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="draft-card">
      <p className="draft-state" role="status">
        {alreadySaved ? '이미 저장한 약속입니다. 캘린더에서 확인해 주세요.'
          : saved ? '캘린더에 저장했습니다.'
          : isSaved ? '캘린더에 저장됨' : '약속 초안 · 아직 저장되지 않음'}
      </p>
      <p><strong>{draft.title}</strong></p>
      <p>{formatDateTime(draft.starts_at)} – {formatDateTime(draft.ends_at)}</p>
      {draft.memo && <p className="prose">{draft.memo}</p>}
      {saved && <WarningList warnings={saved.warnings ?? []} isGoalScope={false} />}
      <ErrorMessage error={error} />
      <button type="button" className="btn btn-primary btn-small" onClick={handleSave} disabled={busy || isSaved}>
        {busy ? '저장하는 중…' : isSaved ? '저장됨' : '약속으로 저장'}
      </button>
    </div>
  );
}
