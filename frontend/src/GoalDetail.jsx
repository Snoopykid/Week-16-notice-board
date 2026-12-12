import { useCallback, useEffect, useRef, useState } from 'react';
import { api } from './api.js';
import { formatDate, formatDateTime, formatMinutes, formatTime } from './time.js';
import ErrorMessage from './ErrorMessage.jsx';
import { TagList } from './GoalList.jsx';

const BASIS_LABELS = { source: '자료 근거', estimate: 'AI 추정', user: '직접 입력' };

// 목표 상세 데이터(goal)는 이 화면이 소유한다.
// 메모 작성·수정·삭제는 goal.version을 goal_version으로 보내고, 성공하면 상세를 다시 불러와 version을 맞춘다.
export default function GoalDetail({ goalId, onEdit, onDeleted, onBack }) {
  const [goal, setGoal] = useState(null);
  const [error, setError] = useState(null);
  const [deletePreview, setDeletePreview] = useState(null);

  const loadGoal = useCallback(async () => {
    setError(null);
    try {
      setGoal(await api(`/goals/${goalId}`));
    } catch (loadError) {
      setError(loadError);
    }
  }, [goalId]);

  useEffect(() => {
    loadGoal();
  }, [loadGoal]);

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
    <article className="page" aria-labelledby="goal-title">
      <button type="button" className="link-button" onClick={onBack}>← 목표 목록</button>
      <div className="page-header">
        <h1 id="goal-title">{goal.title}</h1>
        <div className="toolbar-actions">
          <button type="button" className="btn" onClick={onEdit}>수정</button>
          <button type="button" className="btn btn-danger" onClick={openDeletePreview}>삭제</button>
        </div>
      </div>

      <ErrorMessage error={error} onReload={loadGoal} />

      <dl className="meta-list">
        <div><dt>마감</dt><dd>{formatDateTime(goal.due_at)}</dd></div>
        <div><dt>작성일</dt><dd>{formatDate(goal.created_at)}</dd></div>
        <div><dt>태그</dt><dd><TagList tags={goal.tags} /></dd></div>
        <div>
          <dt>완료</dt>
          <dd>작업 {completion.completed_tasks} / {completion.total_tasks} · 준비 구간 {completion.completed_segments} / {completion.total_segments}</dd>
        </div>
      </dl>

      <section className="detail-section" aria-labelledby="goal-body-title">
        <h2 id="goal-body-title">본문</h2>
        {goal.body ? <p className="prose">{goal.body}</p> : <p className="muted">본문이 없습니다.</p>}
      </section>

      <TaskSection tasks={goal.tasks} />
      <NoteSection goal={goal} onChanged={loadGoal} />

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
    </article>
  );
}

function TaskSection({ tasks }) {
  return (
    <section className="detail-section" aria-labelledby="tasks-title">
      <h2 id="tasks-title">준비 작업</h2>
      {tasks.length === 0 && <p className="muted">아직 준비 작업이 없습니다. AI 계획 기능은 이후 단계에서 연결됩니다.</p>}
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
                    {formatDateTime(segment.starts_at)}–{formatTime(segment.ends_at)} {segment.completed ? '완료' : '미완료'}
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

function NoteSection({ goal, onChanged }) {
  const [newBody, setNewBody] = useState('');
  const [editingId, setEditingId] = useState(null);
  const [editingBody, setEditingBody] = useState('');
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
        {goal.notes.map((note) => (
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
                  <button type="button" className="btn btn-small" onClick={() => { setEditingId(note.id); setEditingBody(note.body); }}>수정</button>
                  <button type="button" className="btn btn-small btn-danger" disabled={busy} onClick={() => handleDelete(note.id)}>삭제</button>
                </div>
              </>
            )}
          </li>
        ))}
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
