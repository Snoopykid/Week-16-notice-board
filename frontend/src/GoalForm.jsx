import { useEffect, useState } from 'react';
import { api } from './api.js';
import { inputValueToIso, toInputValue } from './time.js';
import ErrorMessage from './ErrorMessage.jsx';

function parseTags(text) {
  return text.split(',').map((tag) => tag.trim()).filter((tag) => tag !== '');
}

// goalId가 있으면 수정, 없으면 새 목표 작성. 입력값은 이 폼이 소유한다.
export default function GoalForm({ goalId, onSaved, onCancel }) {
  const isEdit = Boolean(goalId);
  const [loaded, setLoaded] = useState(!isEdit);
  const [title, setTitle] = useState('');
  const [body, setBody] = useState('');
  const [tagsText, setTagsText] = useState('');
  const [dueAt, setDueAt] = useState('');
  const [version, setVersion] = useState(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState(null);

  async function loadGoal() {
    setError(null);
    try {
      const goal = await api(`/goals/${goalId}`);
      setTitle(goal.title);
      setBody(goal.body);
      setTagsText(goal.tags.join(', '));
      setDueAt(toInputValue(goal.due_at));
      setVersion(goal.version);
      setLoaded(true);
    } catch (loadError) {
      setError(loadError);
    }
  }

  useEffect(() => {
    if (isEdit) loadGoal();
  }, [goalId]);

  async function handleSubmit(submitEvent) {
    submitEvent.preventDefault();
    setBusy(true);
    setError(null);
    const fields = { title, body, tags: parseTags(tagsText), due_at: inputValueToIso(dueAt) };
    try {
      const goal = isEdit
        ? await api(`/goals/${goalId}`, { method: 'PATCH', body: { version, ...fields } })
        : await api('/goals', { method: 'POST', body: fields });
      onSaved(goal);
    } catch (saveError) {
      setError(saveError);
    } finally {
      setBusy(false);
    }
  }

  return (
    <section className="page page-narrow" aria-labelledby="goal-form-title">
      <h1 id="goal-form-title">{isEdit ? '목표 수정' : '새 목표'}</h1>
      {!loaded && !error && <p className="muted">불러오는 중…</p>}
      {loaded && (
        <form onSubmit={handleSubmit} className="form">
          <label className="field">
            <span>제목</span>
            <input type="text" value={title} onChange={(e) => setTitle(e.target.value)} required maxLength={200} />
          </label>
          <label className="field">
            <span>마감 날짜와 시각</span>
            <input type="datetime-local" value={dueAt} onChange={(e) => setDueAt(e.target.value)} required />
          </label>
          <label className="field">
            <span>태그 <span className="muted">(쉼표로 구분, 최대 20개)</span></span>
            <input type="text" value={tagsText} onChange={(e) => setTagsText(e.target.value)} placeholder="발표, 수업" />
          </label>
          <label className="field">
            <span>본문</span>
            <textarea value={body} onChange={(e) => setBody(e.target.value)} rows={10} maxLength={50000} />
          </label>
          <ErrorMessage error={error} onReload={isEdit ? loadGoal : undefined} />
          <div className="form-actions">
            <button type="button" className="btn" onClick={onCancel}>취소</button>
            <button type="submit" className="btn btn-primary" disabled={busy}>{isEdit ? '변경 저장' : '목표 만들기'}</button>
          </div>
        </form>
      )}
      {!loaded && <ErrorMessage error={error} />}
    </section>
  );
}
