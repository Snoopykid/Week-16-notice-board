import { useCallback, useEffect, useRef, useState } from 'react';
import { api } from './api.js';
import { formatDate, formatDateTime, formatMinutes, formatTime } from './time.js';
import ErrorMessage from './ErrorMessage.jsx';
import AiPanel, { PLAN_PROMPT, REPLAN_PROMPT, SUMMARY_PROMPT } from './AiPanel.jsx';
import PlanReview from './PlanReview.jsx';
import EventDialog from './EventDialog.jsx';
import { BASIS_LABELS, applyCompletion } from './planView.js';
import { TagList } from './GoalList.jsx';
import { ACCEPTED_EXTENSIONS, formatBytes, hasProcessing, uploadProblem } from './sources.js';

// 목표 상세 데이터(goal)는 이 화면이 소유한다.
// 메모·파일 쓰기는 goal.version을 goal_version으로 보내고, 성공하면 상세를 다시 불러와 version을 맞춘다.
export default function GoalDetail({ goalId, onEdit, onDeleted, onBack }) {
  const [goal, setGoal] = useState(null);
  const [error, setError] = useState(null);
  const [deletePreview, setDeletePreview] = useState(null);
  const [agentRequest, setAgentRequest] = useState(null); // AI 패널로 보낼 {seq,type,text}
  const [review, setReview] = useState(null); // 검토 중인 초안 {id, key}
  const [reviewEditable, setReviewEditable] = useState(false);
  const reviewRef = useRef(null);
  const [notice, setNotice] = useState(null);
  const [segment, setSegment] = useState(null); // 대화상자로 연 준비 구간 Event
  const [refreshError, setRefreshError] = useState(null);

  const fetchGoal = useCallback(async () => {
    const next = await api(`/goals/${goalId}`);
    // 폴링 응답이 쓰기 뒤의 재조회보다 늦게 와도 옛 version으로 되돌리지 않는다.
    setGoal((prev) => (prev && next.version < prev.version ? prev : next));
  }, [goalId]);

  const loadGoal = useCallback(async () => {
    setError(null);
    try {
      await fetchGoal();
    } catch (loadError) {
      setError(loadError);
    }
  }, [fetchGoal]);

  useEffect(() => {
    loadGoal();
  }, [loadGoal]);

  // 계약 5.1: processing 자료가 있을 때만 2초 뒤 다시 조회한다. 새 goal이 오면 다시 판단하고, 화면을 떠나면 타이머를 지운다.
  // 폴링 실패는 화면 위 오류로 보여 주고 거기서 멈춘다(다음 쓰기나 새로고침 때 다시 시작).
  const processing = hasProcessing(goal);
  useEffect(() => {
    if (!processing) return undefined;
    const timer = setTimeout(() => fetchGoal().catch(setError), 2000);
    return () => clearTimeout(timer);
  }, [goal, processing, fetchGoal]);

  function requestAgent(type, text) {
    setNotice(null);
    setAgentRequest((prev) => ({ seq: (prev?.seq ?? 0) + 1, type, text }));
  }

  // 작업이 있으면 plan은 409이므로 replan으로 보낸다(계약 6절).
  function requestPlan() {
    if (goal.tasks.length > 0) requestAgent('replan', REPLAN_PROMPT);
    else requestAgent('plan', PLAN_PROMPT);
  }

  function openReview(id) {
    setNotice(null);
    setReview((prev) => (prev?.id === id ? prev : { id, key: 0 }));
  }

  async function handleCommitted() {
    setReview(null);
    setNotice('계획을 확정했습니다. 준비 작업과 캘린더 일정에 반영했습니다.');
    await loadGoal();
  }

  // R5: 준비 구간 수정·삭제·완료 뒤 목표 상세를 다시 읽는다. 실패하면 일정 저장 성공과 구분해 알리고, 자동 재전송하지 않는다.
  async function handleSegmentSaved() {
    setSegment(null);
    setRefreshError(null);
    try {
      await fetchGoal();
    } catch (fetchError) {
      setRefreshError(fetchError);
    }
  }

  async function openDeletePreview() {
    setError(null);
    try {
      setDeletePreview(await api(`/goals/${goalId}/deletion-preview`));
    } catch (previewError) {
      setError(previewError);
    }
  }

  if (!goal) {
    return (
      <section className="page">
        <button type="button" className="link-button" onClick={onBack}>← 목표 목록</button>
        {error ? <ErrorMessage error={error} /> : <p className="muted">불러오는 중…</p>}
      </section>
    );
  }

  const { completion } = goal;

  return (
    <div className="layout-goal">
    <article className="page" aria-labelledby="goal-title">
      <button type="button" className="link-button" onClick={onBack}>← 목표 목록</button>
      <div className="page-header">
        <h1 id="goal-title">{goal.title}</h1>
        <div className="toolbar-actions">
          <button type="button" className="btn" onClick={() => requestAgent('summarize', SUMMARY_PROMPT)}>AI 요약</button>
          <button type="button" className="btn" onClick={requestPlan}>{goal.tasks.length > 0 ? 'AI 재계획 요청' : 'AI 계획 요청'}</button>
          <button type="button" className="btn" onClick={onEdit}>수정</button>
          <button type="button" className="btn btn-danger" onClick={openDeletePreview}>삭제</button>
        </div>
      </div>

      <ErrorMessage error={error} onReload={loadGoal} />
      {refreshError && (
        <div className="alert alert-warning" role="alert">
          <p>일정 변경은 저장했지만, 목표 상세를 다시 불러오지 못했습니다. 아래 작업 분량과 완료 집계가 오래된 값일 수 있습니다.</p>
          <p>{refreshError.message}</p>
          <button type="button" className="btn btn-small" onClick={() => { setRefreshError(null); loadGoal(); }}>목표 상세 다시 불러오기</button>
        </div>
      )}
      {notice && <p className="text-success" role="status">{notice}</p>}

      <dl className="meta-list">
        <div><dt>마감</dt><dd>{formatDateTime(goal.due_at)}</dd></div>
        <div><dt>작성일</dt><dd>{formatDate(goal.created_at)}</dd></div>
        <div><dt>태그</dt><dd><TagList tags={goal.tags} /></dd></div>
        <div>
          <dt>완료</dt>
          <dd>작업 {completion.completed_tasks} / {completion.total_tasks} · 준비 구간 {completion.completed_segments} / {completion.total_segments}</dd>
        </div>
      </dl>

      {review && (
        <PlanReview
          key={`${review.id}-${review.key}`}
          proposalId={review.id}
          goal={goal}
          contextRef={reviewRef}
          onEditableChange={setReviewEditable}
          onCommitted={handleCommitted}
          onRequestPlan={requestPlan}
          onClose={() => { setReview(null); setReviewEditable(false); }}
        />
      )}

      <section className="detail-section" aria-labelledby="goal-body-title">
        <h2 id="goal-body-title">본문</h2>
        {goal.body ? <p className="prose">{goal.body}</p> : <p className="muted">본문이 없습니다.</p>}
        <GoalSourceStatus goal={goal} onChanged={loadGoal} />
      </section>

      <TaskSection tasks={goal.tasks} onOpenSegment={setSegment} />
      <NoteSection goal={goal} onChanged={loadGoal} />
      <FileSection goal={goal} onChanged={loadGoal} />

      {deletePreview && (
        <DeleteGoalDialog
          goal={goal}
          preview={deletePreview}
          onCancel={() => setDeletePreview(null)}
          onDeleted={onDeleted}
          onConflictReload={() => {
            setDeletePreview(null);
            loadGoal();
          }}
        />
      )}
      {segment && (
        <EventDialog
          event={segment}
          onClose={() => setSegment(null)}
          onSaved={handleSegmentSaved}
          onCompleted={(result) => setGoal((prev) => applyCompletion(prev, result))}
          onConflictReload={() => { setSegment(null); loadGoal(); }}
        />
      )}
    </article>
    <AiPanel
      goalId={goal.id}
      goalTitle={goal.title}
      agentRequest={agentRequest}
      reviewRef={reviewRef}
      reviewingDraft={Boolean(review) && reviewEditable}
      openProposalId={review?.id ?? null}
      onProposal={openReview}
      onReviewStale={() => setReview((prev) => prev && { ...prev, key: prev.key + 1 })}
    />
    </div>
  );
}

function TaskSection({ tasks, onOpenSegment }) {
  return (
    <section className="detail-section" aria-labelledby="tasks-title">
      <h2 id="tasks-title">준비 작업</h2>
      {tasks.length === 0 && <p className="muted">아직 준비 작업이 없습니다. “AI 계획 요청”으로 초안을 받아 검토한 뒤 확정해 주세요.</p>}
      {tasks.length > 0 && <p className="muted">작업의 제목·예상 시간·순서를 바꾸려면 “AI 재계획 요청” 후 초안에서 고쳐 확정합니다. 구간을 누르면 시간 수정·완료 체크를 할 수 있습니다.</p>}
      <ol className="task-list">
        {tasks.map((task) => (
          <li key={task.id} className={`task-item${task.is_completed ? ' is-done' : ''}`}>
            <div className="task-head">
              <span className="task-title">{task.is_completed && <span aria-hidden="true">✓ </span>}{task.title}</span>
              <span className="muted">{BASIS_LABELS[task.basis] ?? task.basis}</span>
            </div>
            <p className="task-stats">
              예상 {formatMinutes(task.estimated_minutes)} · 완료 {formatMinutes(task.completed_minutes)} · 남음 {formatMinutes(task.remaining_minutes)}
              {task.unscheduled_minutes > 0 && <strong className="text-warning"> · 미배치 {formatMinutes(task.unscheduled_minutes)}</strong>}
            </p>
            {task.memo && <p className="prose">{task.memo}</p>}
            {task.segments.length > 0 && (
              <ul className="segment-list">
                {task.segments.map((segment) => (
                  <li key={segment.id} className={segment.completed ? 'is-done' : undefined}>
                    <button type="button" className="link-button" onClick={() => onOpenSegment(segment)}>
                      {formatDateTime(segment.starts_at)}–{formatTime(segment.ends_at)} {segment.completed ? '완료' : '미완료'}
                    </button>
                  </li>
                ))}
              </ul>
            )}
          </li>
        ))}
      </ol>
    </section>
  );
}

// 쓰기 요청 하나를 실행하고 성공하면 상세를 다시 불러온다. 실패는 그 영역의 error로 보여 준다.
function useAction(onChanged) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState(null);

  async function run(action) {
    setBusy(true);
    setError(null);
    try {
      await action();
      await onChanged();
      return true;
    } catch (actionError) {
      setError(actionError);
      return false;
    } finally {
      setBusy(false);
    }
  }

  return { busy, error, setError, run };
}

const retrySource = (goalId, sourceId) => api(`/goals/${goalId}/sources/${sourceId}/retry`, { method: 'POST', body: {} });

// 자료 처리 상태. ready는 readyLabel이 있을 때만 조용히 보여 준다.
function SourceStatus({ status, failure, readyLabel, busy, onRetry }) {
  if (status === 'processing') return <span className="source-status is-processing">검색용 처리 중…</span>;
  if (status === 'failed') {
    return (
      <span className="source-status is-failed">
        처리 실패{failure?.message ? `: ${failure.message}` : ''}
        {onRetry && <button type="button" className="btn btn-small" disabled={busy} onClick={onRetry}>다시 시도</button>}
      </span>
    );
  }
  if (status === 'ready' && readyLabel) return <span className="muted">{readyLabel}</span>;
  return null;
}

function GoalSourceStatus({ goal, onChanged }) {
  const { busy, error, setError, run } = useAction(onChanged);
  const source = goal.sources?.find((item) => item.kind === 'goal');
  if (!source) return null;
  return (
    <>
      <SourceStatus status={source.status} failure={source.failure} busy={busy} onRetry={() => run(() => retrySource(goal.id, source.id))} />
      <ErrorMessage error={error} onReload={() => { setError(null); onChanged(); }} />
    </>
  );
}

function NoteSection({ goal, onChanged }) {
  const [newBody, setNewBody] = useState('');
  const [editingId, setEditingId] = useState(null);
  const [editingBody, setEditingBody] = useState('');
  const { busy, error, setError, run } = useAction(onChanged);

  async function handleCreate(submitEvent) {
    submitEvent.preventDefault();
    const ok = await run(() => api(`/goals/${goal.id}/notes`, { method: 'POST', body: { goal_version: goal.version, body: newBody } }));
    if (ok) setNewBody('');
  }

  async function handleUpdate(noteId) {
    const ok = await run(() => api(`/goals/${goal.id}/notes/${noteId}`, { method: 'PATCH', body: { goal_version: goal.version, body: editingBody } }));
    if (ok) setEditingId(null);
  }

  function handleDelete(noteId) {
    if (!window.confirm('이 메모를 삭제할까요?')) return;
    run(() => api(`/goals/${goal.id}/notes/${noteId}`, { method: 'DELETE', body: { goal_version: goal.version } }));
  }

  return (
    <section className="detail-section" aria-labelledby="notes-title">
      <h2 id="notes-title">추가 메모 <span className="muted">{goal.notes.length}개</span></h2>
      <ErrorMessage error={error} onReload={() => { setError(null); onChanged(); }} />
      <ul className="note-list">
        {goal.notes.map((note) => {
          const source = goal.sources?.find((item) => item.note_id === note.id);
          return (
          <li key={note.id} className="note-item">
            {editingId === note.id ? (
              <>
                <label className="field">
                  <span className="visually-hidden">메모 수정</span>
                  <textarea value={editingBody} onChange={(e) => setEditingBody(e.target.value)} rows={4} maxLength={20000} />
                </label>
                <div className="form-actions">
                  <button type="button" className="btn" onClick={() => setEditingId(null)}>취소</button>
                  <button type="button" className="btn btn-primary" disabled={busy || editingBody.trim() === ''} onClick={() => handleUpdate(note.id)}>메모 저장</button>
                </div>
              </>
            ) : (
              <>
                <p className="prose">{note.body}</p>
                <div className="note-footer">
                  <span className="muted">{formatDateTime(note.created_at)}{note.updated_at !== note.created_at && ' (수정됨)'}</span>
                  {source && <SourceStatus status={source.status} failure={source.failure} busy={busy} onRetry={() => run(() => retrySource(goal.id, source.id))} />}
                  <button type="button" className="btn btn-small" onClick={() => { setEditingId(note.id); setEditingBody(note.body); }}>수정</button>
                  <button type="button" className="btn btn-small btn-danger" disabled={busy} onClick={() => handleDelete(note.id)}>삭제</button>
                </div>
              </>
            )}
          </li>
          );
        })}
      </ul>
      <form onSubmit={handleCreate} className="form">
        <label className="field">
          <span>새 메모</span>
          <textarea value={newBody} onChange={(e) => setNewBody(e.target.value)} rows={3} maxLength={20000} />
        </label>
        <div className="form-actions">
          <button type="submit" className="btn btn-primary" disabled={busy || newBody.trim() === ''}>메모 추가</button>
        </div>
      </form>
    </section>
  );
}

// 계약 5.1·10.1: 파일 1개씩 multipart(file, goal_version)로 올리고, 삭제는 확인 뒤 goal_version을 보낸다.
function FileSection({ goal, onChanged }) {
  const inputRef = useRef(null);
  const { busy, error, setError, run } = useAction(onChanged);
  const files = goal.files ?? [];

  async function handleUpload(submitEvent) {
    submitEvent.preventDefault();
    const file = inputRef.current.files[0];
    const problem = uploadProblem(file, files.length);
    if (problem) {
      setError({ message: problem });
      return;
    }
    const form = new FormData();
    form.append('file', file);
    form.append('goal_version', String(goal.version));
    const ok = await run(() => api(`/goals/${goal.id}/files`, { method: 'POST', body: form }));
    if (ok) inputRef.current.value = '';
  }

  function handleDelete(file) {
    if (!window.confirm(`“${file.original_name}” 파일을 삭제할까요? 검색용 자료도 함께 지워지고 복원할 수 없습니다.`)) return;
    run(() => api(`/goals/${goal.id}/files/${file.id}`, { method: 'DELETE', body: { goal_version: goal.version } }));
  }

  return (
    <section className="detail-section" aria-labelledby="files-title">
      <h2 id="files-title">참고 파일 <span className="muted">{files.length}개</span></h2>
      <ErrorMessage error={error} onReload={() => { setError(null); onChanged(); }} />
      {files.length === 0 && <p className="muted">첨부한 파일이 없습니다.</p>}
      <ul className="note-list">
        {files.map((file) => (
          <li key={file.id} className="note-item file-row">
            <span className="file-name">{file.original_name}</span>
            <span className="muted">{formatBytes(file.size_bytes)}</span>
            <SourceStatus
              status={file.status}
              failure={file.failure}
              readyLabel="검색 가능"
              busy={busy}
              onRetry={() => run(() => retrySource(goal.id, file.source_id))}
            />
            <a className="btn btn-small" href={`/api/goals/${goal.id}/files/${file.id}/content`}>
              다운로드<span className="visually-hidden"> {file.original_name}</span>
            </a>
            <button type="button" className="btn btn-small btn-danger" disabled={busy} onClick={() => handleDelete(file)}>
              삭제<span className="visually-hidden"> {file.original_name}</span>
            </button>
          </li>
        ))}
      </ul>
      <form onSubmit={handleUpload} className="form">
        <label className="field">
          <span>파일 추가 <span className="muted">TXT·MD·PDF, 10 MiB 이하, 목표당 최대 20개</span></span>
          <input ref={inputRef} type="file" accept={ACCEPTED_EXTENSIONS.join(',')} onChange={() => setError(null)} />
        </label>
        <div className="form-actions">
          <button type="submit" className="btn btn-primary" disabled={busy}>{busy ? '처리 중…' : '파일 올리기'}</button>
        </div>
      </form>
    </section>
  );
}

const COUNT_LABELS = {
  tasks: '준비 작업',
  events: '준비 일정',
  notes: '추가 메모',
  files: '첨부 파일',
  conversations: 'AI 대화',
  chunks: '검색용 문서 조각',
};

// 계약 4절: deletion-preview의 개수를 보여 주고, 확인을 받은 뒤 preview.version으로 삭제한다.
function DeleteGoalDialog({ goal, preview, onCancel, onDeleted, onConflictReload }) {
  const dialogRef = useRef(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState(null);

  useEffect(() => {
    dialogRef.current.showModal();
  }, []);

  async function handleDelete() {
    setBusy(true);
    setError(null);
    try {
      await api(`/goals/${goal.id}`, { method: 'DELETE', body: { version: preview.version, confirm: true } });
      onDeleted();
    } catch (deleteError) {
      setError(deleteError);
      setBusy(false);
    }
  }

  return (
    <dialog ref={dialogRef} className="dialog" aria-labelledby="delete-dialog-title" onClose={onCancel}>
      <h2 id="delete-dialog-title" className="dialog-title">목표 삭제</h2>
      <p>“{goal.title}” 목표와 아래 연결 데이터가 함께 삭제됩니다. 완료한 작업도 포함되며 복원할 수 없습니다. 일반 약속과 다른 목표는 유지됩니다.</p>
      <ul className="count-list">
        {Object.entries(COUNT_LABELS).map(([key, label]) => (
          <li key={key}><span>{label}</span><strong>{preview.counts[key] ?? 0}개</strong></li>
        ))}
      </ul>
      <ErrorMessage error={error} onReload={onConflictReload} />
      <div className="dialog-actions">
        <span className="spacer" />
        <button type="button" className="btn" onClick={() => dialogRef.current.close()}>취소</button>
        <button type="button" className="btn btn-danger-solid" onClick={handleDelete} disabled={busy}>모두 삭제</button>
      </div>
    </dialog>
  );
}
