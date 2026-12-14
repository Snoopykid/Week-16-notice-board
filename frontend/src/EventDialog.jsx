import { useEffect, useRef, useState } from 'react';
import { api } from './api.js';
import { inputValueToIso, toInputValue } from './time.js';
import ErrorMessage from './ErrorMessage.jsx';

// event가 있으면 조회·수정·삭제, 없으면 startsAt/endsAt(wall Date)로 새 일반 약속을 등록한다.
// 폼 입력값은 이 대화상자가 소유하고, 저장 결과(warnings)만 부모에게 넘긴다.
// onCompleted: 완료 체크 응답 {event,task,goal_version,completion,warnings}을 받아 목표 상세를 갱신한다(계약 4절).
export default function EventDialog({ event, startsAt, endsAt, onClose, onSaved, onCompleted, onConflictReload }) {
  const dialogRef = useRef(null);
  const isNew = !event;
  const isTask = event?.kind === 'task';
  const [title, setTitle] = useState(event?.title ?? '');
  const [memo, setMemo] = useState(event?.memo ?? '');
  const [start, setStart] = useState(isNew ? toInputValue(startsAt, true) : toInputValue(event.starts_at));
  const [end, setEnd] = useState(isNew ? toInputValue(endsAt, true) : toInputValue(event.ends_at));
  const [completed, setCompleted] = useState(event?.completed ?? false);
  const [version, setVersion] = useState(event?.version);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState(null);
  const [progress, setProgress] = useState(null); // 완료 체크 응답의 목표 집계
  // 완료 표시는 즉시 저장되므로, 닫을 때 캘린더가 다시 불러오도록 결과 경고를 기억해 둔다.
  const completionWarningsRef = useRef(null);

  function handleDialogClose() {
    if (completionWarningsRef.current) onSaved(completionWarningsRef.current);
    else onClose();
  }

  useEffect(() => {
    dialogRef.current.showModal();
  }, []);

  async function run(action) {
    setBusy(true);
    setError(null);
    try {
      await action();
    } catch (actionError) {
      setError(actionError);
    } finally {
      setBusy(false);
    }
  }

  function handleSubmit(submitEvent) {
    submitEvent.preventDefault();
    if (end <= start) {
      setError({ message: '종료 시각은 시작 시각보다 뒤여야 합니다.' });
      return;
    }
    const fields = { title, memo, starts_at: inputValueToIso(start), ends_at: inputValueToIso(end) };
    run(async () => {
      const result = isNew
        ? await api('/events', { method: 'POST', body: { kind: 'appointment', ...fields } })
        : await api(`/events/${event.id}`, { method: 'PATCH', body: { version, ...fields } });
      onSaved(result.warnings);
    });
  }

  function handleDelete() {
    if (!window.confirm(`"${event.title}" 일정을 삭제할까요?`)) return;
    run(async () => {
      await api(`/events/${event.id}`, { method: 'DELETE', body: { version } });
      onSaved([]);
    });
  }

  function handleCompletionChange(changeEvent) {
    const nextCompleted = changeEvent.target.checked;
    run(async () => {
      const result = await api(`/events/${event.id}/completion`, {
        method: 'PATCH',
        body: { version, completed: nextCompleted },
      });
      setCompleted(result.event.completed);
      setVersion(result.event.version);
      setProgress(result.completion);
      completionWarningsRef.current = result.warnings ?? [];
      onCompleted?.(result);
    });
  }

  const heading = isNew ? '새 일반 약속' : isTask ? '준비 구간' : '일반 약속';

  return (
    <dialog ref={dialogRef} className="dialog" aria-labelledby="event-dialog-title" onClose={handleDialogClose}>
      <form onSubmit={handleSubmit}>
        <h2 id="event-dialog-title" className="dialog-title">{heading}</h2>

        {isTask && (
          <div className="task-info">
            <p>목표: <strong>{event.goal_title}</strong></p>
            <label className="checkbox">
              <input type="checkbox" checked={completed} onChange={handleCompletionChange} disabled={busy} />
              이 준비 구간을 완료했습니다
            </label>
            <p className="muted" aria-live="polite">
              {progress && `목표 진행: 작업 ${progress.completed_tasks} / ${progress.total_tasks} · 준비 구간 ${progress.completed_segments} / ${progress.total_segments}`}
            </p>
          </div>
        )}

        <label className="field">
          <span>제목</span>
          <input type="text" value={title} onChange={(e) => setTitle(e.target.value)} required maxLength={200} />
        </label>
        <div className="field-row">
          <label className="field">
            <span>시작</span>
            <input type="datetime-local" value={start} onChange={(e) => setStart(e.target.value)} required disabled={isTask && completed} />
          </label>
          <label className="field">
            <span>종료</span>
            <input type="datetime-local" value={end} onChange={(e) => setEnd(e.target.value)} required disabled={isTask && completed} />
          </label>
        </div>
        {isTask && completed && <p className="muted">완료한 준비 구간은 시간을 바꾸거나 삭제할 수 없습니다.</p>}
        <label className="field">
          <span>메모</span>
          <textarea value={memo} onChange={(e) => setMemo(e.target.value)} rows={3} maxLength={20000} />
        </label>

        <ErrorMessage error={error} onReload={onConflictReload} />

        <div className="dialog-actions">
          {!isNew && (
            <button type="button" className="btn btn-danger" onClick={handleDelete} disabled={busy || (isTask && completed)}>
              삭제
            </button>
          )}
          <span className="spacer" />
          <button type="button" className="btn" onClick={() => dialogRef.current.close()}>닫기</button>
          <button type="submit" className="btn btn-primary" disabled={busy}>{isNew ? '약속 등록' : '변경 저장'}</button>
        </div>
      </form>
    </dialog>
  );
}
