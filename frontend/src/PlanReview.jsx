import { useCallback, useEffect, useState } from 'react';
import { api } from './api.js';
import { formatDateTime, formatMinutes, formatTime, inputValueToIso, toInputValue } from './time.js';
import ErrorMessage from './ErrorMessage.jsx';
import { WarningList } from './AiPanel.jsx';
import {
  BASIS_LABELS, SHORTFALL_LABELS, changedSegments, conflictingSegmentIndexes, defaultSegment, isEditable,
  newTask, proposalToDraft, removeTask, removedTasks, shortfallByTask, toPatchBody,
} from './planView.js';

// 계약 6절 계획 초안 검토. 제안(proposal)과 편집본(draft)은 이 화면이 소유한다.
// 편집은 PATCH로 저장해야 서버가 부족분을 다시 계산하고, 확정은 저장된 초안만 보낸다.
// contextRef: AI 패널이 대화 수정(B1) 전에 읽는 {id, editable, flush}. flush는 미저장 편집을 먼저 PATCH한다.
export default function PlanReview({ proposalId, goal, contextRef, onEditableChange, onCommitted, onRequestPlan, onClose }) {
  const [proposal, setProposal] = useState(null);
  const [draft, setDraft] = useState(null);
  const [dirty, setDirty] = useState(false);
  const [busy, setBusy] = useState(null); // 진행 중 문구
  const [error, setError] = useState(null);
  const [conflict, setConflict] = useState(null); // EVENT_CONFLICT: {indexes:Set, events:Event[]}
  const [acceptPartial, setAcceptPartial] = useState(false);

  function showProposal(next) {
    setProposal(next);
    setDraft(proposalToDraft(next));
    setDirty(false);
  }

  const load = useCallback(async () => {
    setError(null);
    setConflict(null);
    try {
      showProposal(await api(`/plan-proposals/${proposalId}`));
    } catch (loadError) {
      setError(loadError);
    }
  }, [proposalId]);

  useEffect(() => {
    load();
  }, [load]);

  const editable = proposal ? isEditable(proposal) : false;
  useEffect(() => {
    onEditableChange?.(editable);
  }, [editable]); // eslint-disable-line react-hooks/exhaustive-deps

  // 겹친 기존 일정은 ID만 오므로 조회해서 제목·시간을 보여 주고, 걸치는 편집본 구간을 표시한다.
  async function reportError(reportedError, segments) {
    setError(reportedError);
    if (reportedError.code !== 'EVENT_CONFLICT') {
      setConflict(null);
      return;
    }
    const ids = reportedError.details?.event_ids ?? [];
    const results = await Promise.allSettled(ids.map((id) => api(`/events/${id}`)));
    const events = results.filter((result) => result.status === 'fulfilled').map((result) => result.value);
    setConflict({ indexes: conflictingSegmentIndexes(segments, reportedError.details, events), events });
  }

  async function save() {
    setBusy('초안을 저장하는 중…');
    setError(null);
    try {
      showProposal(await api(`/plan-proposals/${proposalId}`, { method: 'PATCH', body: toPatchBody(draft, proposal.goal_version) }));
      setConflict(null);
      return true;
    } catch (saveError) {
      await reportError(saveError, draft.segments);
      return false;
    } finally {
      setBusy(null);
    }
  }

  useEffect(() => {
    contextRef.current = proposal ? { id: proposal.id, editable, flush: dirty ? save : null } : null;
  });
  useEffect(() => () => { contextRef.current = null; }, [contextRef]);

  async function commit() {
    setBusy('확정하는 중…');
    setError(null);
    const partial = proposal.feasibility === 'partial';
    try {
      await api(`/plan-proposals/${proposalId}/commit`, {
        method: 'POST',
        body: { goal_version: proposal.goal_version, confirm: true, accept_partial: partial && acceptPartial },
      });
      onCommitted();
    } catch (commitError) {
      if (commitError.status === 0) {
        // 응답을 받지 못함: 다시 보내지 않고 확정 여부를 조회로 확인한다(계약 6절).
        setError(commitError);
        try {
          const latest = await api(`/plan-proposals/${proposalId}`);
          if (latest.status === 'committed') onCommitted();
          else showProposal(latest);
        } catch { /* 위 연결 오류 안내로 충분 */ }
        return;
      }
      await reportError(commitError, proposal.segments);
    } finally {
      setBusy(null);
    }
  }

  function edit(next) {
    setDraft(next);
    setDirty(true);
  }

  function updateTask(taskId, patch) {
    edit({ ...draft, tasks: draft.tasks.map((task) => (task.id === taskId ? { ...task, ...patch } : task)) });
  }

  function toggleDependency(taskId, dependencyId) {
    const task = draft.tasks.find((item) => item.id === taskId);
    const depends_on = task.depends_on.includes(dependencyId)
      ? task.depends_on.filter((id) => id !== dependencyId)
      : [...task.depends_on, dependencyId];
    updateTask(taskId, { depends_on });
  }

  function updateSegment(index, field, inputValue) {
    if (!inputValue) return;
    edit({ ...draft, segments: draft.segments.map((segment, i) => (i === index ? { ...segment, [field]: inputValueToIso(inputValue) } : segment)) });
  }

  if (!proposal) {
    return (
      <section className="detail-section plan-review" aria-labelledby="plan-review-title">
        <h2 id="plan-review-title">계획 초안</h2>
        {error ? <ErrorMessage error={error} onReload={load} /> : <p className="muted">초안을 불러오는 중…</p>}
        <button type="button" className="btn btn-small" onClick={onClose}>검토 닫기</button>
      </section>
    );
  }

  const partial = proposal.feasibility === 'partial';
  const shortfalls = shortfallByTask(proposal.shortfalls);
  const titles = new Map([...goal.tasks, ...draft.tasks].map((task) => [task.id, task.title]));
  const statusText = proposal.status === 'committed'
    ? '이미 확정한 초안입니다. 반영된 내용은 아래 준비 작업에서 확인해 주세요.'
    : editable
      ? `${formatDateTime(proposal.expires_at)}까지 편집하고 확정할 수 있습니다.`
      : '유효 시간이 지났거나 새 초안으로 교체된 초안입니다. 확정할 수 없습니다.';

  return (
    <section className="detail-section plan-review" aria-labelledby="plan-review-title">
      <div className="page-header">
        <h2 id="plan-review-title">{proposal.mode === 'replan' ? '재계획' : '계획'} 초안 검토</h2>
        <button type="button" className="btn btn-small" onClick={onClose}>검토 닫기</button>
      </div>
      <p className="draft-state">아직 저장되지 않은 초안입니다. 확정하기 전에는 작업과 캘린더 일정이 바뀌지 않습니다.</p>
      <p className="muted">{statusText}</p>
      {!editable && proposal.status !== 'committed' && (
        <button type="button" className="btn btn-small" onClick={onRequestPlan}>새 계획 요청</button>
      )}

      <WarningList warnings={proposal.warnings ?? []} isGoalScope />
      {partial && (
        <div className="alert alert-warning">
          <p>마감까지 시간이 부족해 일부 작업을 다 배치하지 못했습니다.</p>
          <ul>
            {proposal.shortfalls.map((item) => (
              <li key={item.task_id}>
                {titles.get(item.task_id) ?? item.task_id}: {formatMinutes(item.minutes)} 부족 ({SHORTFALL_LABELS[item.reason] ?? item.reason})
              </li>
            ))}
          </ul>
        </div>
      )}

      {proposal.mode === 'replan' && <ChangeSummary changes={proposal.changes} goal={goal} />}

      <fieldset className="plan-fieldset" disabled={!editable || busy !== null}>
        <legend className="visually-hidden">초안 작업 편집</legend>
        <ol className="task-list">
          {draft.tasks.map((task, taskIndex) => (
            <TaskEditor
              key={task.id}
              task={task}
              number={taskIndex + 1}
              segments={draft.segments.map((segment, index) => ({ segment, index })).filter(({ segment }) => segment.task_id === task.id)}
              shortfall={shortfalls[task.id]}
              options={[
                ...draft.tasks.filter((other) => other.id !== task.id),
                ...goal.tasks.filter((done) => done.is_completed && !draft.tasks.some((other) => other.id === done.id)),
              ]}
              conflictIndexes={conflict?.indexes}
              onChange={(patch) => updateTask(task.id, patch)}
              onToggleDependency={(dependencyId) => toggleDependency(task.id, dependencyId)}
              onChangeSegment={updateSegment}
              onRemoveSegment={(index) => edit({ ...draft, segments: draft.segments.filter((_, i) => i !== index) })}
              onAddSegment={() => edit({ ...draft, segments: [...draft.segments, defaultSegment(task.id)] })}
              onRemove={() => edit(removeTask(draft, task.id))}
            />
          ))}
        </ol>
        {draft.tasks.length === 0 && <p className="muted">작업이 없습니다. 확정하려면 작업이 하나 이상 있어야 합니다.</p>}
      </fieldset>

      {conflict?.events.length > 0 && (
        <div className="alert alert-error">
          <p>겹친 기존 일정</p>
          <ul>
            {conflict.events.map((event) => (
              <li key={event.id}>{event.title} ({formatDateTime(event.starts_at)}–{formatTime(event.ends_at)})</li>
            ))}
          </ul>
        </div>
      )}
      <ErrorMessage error={error} onReload={load} />
      {error?.code === 'STALE_PROPOSAL' && (
        <button type="button" className="btn btn-small" onClick={onRequestPlan}>새 계획 요청</button>
      )}

      <p className="muted" aria-live="polite">
        {busy ?? (dirty ? '저장하지 않은 변경이 있습니다. 저장하면 부족분을 다시 계산합니다.' : '')}
      </p>
      {editable && (
        <div className="plan-actions">
          <button type="button" className="btn" disabled={busy !== null || draft.tasks.length >= 100} onClick={() => edit({ ...draft, tasks: [...draft.tasks, newTask(draft.tasks.length)] })}>
            작업 추가
          </button>
          <span className="spacer" />
          {partial && (
            <label className="checkbox">
              <input type="checkbox" checked={acceptPartial} onChange={(e) => setAcceptPartial(e.target.checked)} />
              부족분을 확인했고, 배치된 구간만 저장합니다
            </label>
          )}
          <button type="button" className="btn" disabled={!dirty || busy !== null} onClick={save}>편집 저장</button>
          <button
            type="button"
            className="btn btn-primary"
            disabled={dirty || busy !== null || draft.tasks.length === 0 || (partial && !acceptPartial)}
            onClick={commit}
          >
            확정해 캘린더에 반영
          </button>
        </div>
      )}
      {editable && dirty && <p className="muted">확정하려면 먼저 편집을 저장해 주세요.</p>}
    </section>
  );
}

function TaskEditor({ task, number, segments, shortfall, options, conflictIndexes, onChange, onToggleDependency, onChangeSegment, onRemoveSegment, onAddSegment, onRemove }) {
  const name = task.title || `작업 ${number}`;
  return (
    <li className="task-item plan-task">
      <div className="field-row">
        <label className="field">
          <span>작업 {number} 제목</span>
          <input type="text" value={task.title} maxLength={200} required onChange={(e) => onChange({ title: e.target.value, basis: 'user' })} />
        </label>
        <label className="field plan-minutes">
          <span>예상 시간(분, 15분 단위)</span>
          <input
            type="number" min={15} max={10080} step={15} value={task.estimated_minutes}
            onChange={(e) => onChange({ estimated_minutes: Number(e.target.value), basis: 'user' })}
          />
        </label>
      </div>
      <p className="muted">
        {BASIS_LABELS[task.basis] ?? task.basis}
        {shortfall && <strong className="text-warning"> · {formatMinutes(shortfall.minutes)} 부족({SHORTFALL_LABELS[shortfall.reason] ?? shortfall.reason})</strong>}
      </p>

      {options.length > 0 && (
        <fieldset className="dep-fieldset">
          <legend>먼저 끝낼 작업</legend>
          {options.map((option) => (
            <label key={option.id} className="checkbox">
              <input type="checkbox" checked={task.depends_on.includes(option.id)} onChange={() => onToggleDependency(option.id)} />
              {option.title}{option.is_completed && ' (완료)'}
            </label>
          ))}
        </fieldset>
      )}

      {segments.length === 0 && <p className="muted">배치된 구간이 없습니다.</p>}
      <ul className="plan-segments">
        {segments.map(({ segment, index }, order) => {
          const isConflict = conflictIndexes?.has(index);
          const label = `${name} 구간 ${order + 1}`;
          return (
            <li key={index} className={isConflict ? 'is-conflict' : undefined}>
              <label className="field">
                <span>시작<span className="visually-hidden"> ({label})</span></span>
                <input type="datetime-local" step={900} value={toInputValue(segment.starts_at)} onChange={(e) => onChangeSegment(index, 'starts_at', e.target.value)} />
              </label>
              <label className="field">
                <span>종료<span className="visually-hidden"> ({label})</span></span>
                <input type="datetime-local" step={900} value={toInputValue(segment.ends_at)} onChange={(e) => onChangeSegment(index, 'ends_at', e.target.value)} />
              </label>
              {isConflict && <strong className="text-danger">겹침</strong>}
              <button type="button" className="btn btn-small" onClick={() => onRemoveSegment(index)}>
                구간 삭제<span className="visually-hidden"> ({label})</span>
              </button>
            </li>
          );
        })}
      </ul>
      <div className="toolbar-actions">
        <button type="button" className="btn btn-small" onClick={onAddSegment}>구간 추가<span className="visually-hidden"> ({name})</span></button>
        <button type="button" className="btn btn-small btn-danger" onClick={onRemove}>작업 삭제<span className="visually-hidden"> ({name})</span></button>
      </div>
    </li>
  );
}

// 재계획 변경 내용(계약 6절 changes): 제거할 작업, 교체될 미완료 구간, 보존할 완료 구간.
function ChangeSummary({ changes, goal }) {
  const removed = removedTasks(changes, goal);
  const { replaced, preserved } = changedSegments(changes, goal);
  const row = (item) => (
    <li key={item.id}>{item.title}{item.starts_at && ` (${formatDateTime(item.starts_at)}–${formatTime(item.ends_at)})`}</li>
  );
  return (
    <div className="change-summary">
      <div>
        <h3>제거할 작업 {removed.length}개</h3>
        {removed.length > 0 ? <ul>{removed.map(row)}</ul> : <p className="muted">없음</p>}
      </div>
      <div>
        <h3>교체할 미완료 구간 {replaced.length}개</h3>
        {replaced.length > 0 ? <ul>{replaced.map(row)}</ul> : <p className="muted">없음</p>}
      </div>
      <div>
        <h3>그대로 두는 완료 구간 {preserved.length}개</h3>
        {preserved.length > 0 ? <ul>{preserved.map(row)}</ul> : <p className="muted">없음</p>}
      </div>
    </div>
  );
}
