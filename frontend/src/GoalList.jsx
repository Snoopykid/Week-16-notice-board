import { useEffect, useState } from 'react';
import { api } from './api.js';
import { formatDate, formatDateTime } from './time.js';
import ErrorMessage from './ErrorMessage.jsx';

const PAGE_SIZE = 20;

// 페이지 위치(offset)는 App이 소유하고, 이 화면은 해당 페이지의 목록만 불러온다.
export default function GoalList({ offset, onChangeOffset, onOpen, onCreate }) {
  const [page, setPage] = useState(null);
  const [error, setError] = useState(null);

  useEffect(() => {
    let ignore = false;
    setError(null);
    api(`/goals?limit=${PAGE_SIZE}&offset=${offset}`)
      .then((data) => { if (!ignore) setPage(data); })
      .catch((loadError) => { if (!ignore) setError(loadError); });
    return () => { ignore = true; };
  }, [offset]);

  const total = page?.total ?? 0;
  const firstIndex = total === 0 ? 0 : offset + 1;
  const lastIndex = Math.min(offset + PAGE_SIZE, total);

  return (
    <section className="page" aria-labelledby="goals-title">
      <div className="page-header">
        <h1 id="goals-title">목표</h1>
        <button type="button" className="btn btn-primary" onClick={onCreate}>새 목표</button>
      </div>

      <ErrorMessage error={error} />
      {!page && !error && <p className="muted">불러오는 중…</p>}
      {page && page.items.length === 0 && <p className="muted">아직 목표가 없습니다.</p>}

      {page && page.items.length > 0 && (
        <table className="table">
          <thead>
            <tr>
              <th scope="col">제목</th>
              <th scope="col">태그</th>
              <th scope="col">마감</th>
              <th scope="col">완료한 작업</th>
              <th scope="col">작성일</th>
            </tr>
          </thead>
          <tbody>
            {page.items.map((goal) => (
              <tr key={goal.id}>
                <td>
                  <button type="button" className="link-button" onClick={() => onOpen(goal.id)}>{goal.title}</button>
                </td>
                <td><TagList tags={goal.tags} /></td>
                <td>{formatDateTime(goal.due_at)}</td>
                <td>{goal.completion.completed_tasks} / {goal.completion.total_tasks}</td>
                <td>{formatDate(goal.created_at)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      )}

      {page && total > 0 && (
        <nav className="pagination" aria-label="목표 목록 페이지">
          <button type="button" className="btn" disabled={offset === 0} onClick={() => onChangeOffset(Math.max(offset - PAGE_SIZE, 0))}>이전</button>
          <span>{firstIndex}–{lastIndex} / 전체 {total}개</span>
          <button type="button" className="btn" disabled={lastIndex >= total} onClick={() => onChangeOffset(offset + PAGE_SIZE)}>다음</button>
        </nav>
      )}
    </section>
  );
}

export function TagList({ tags }) {
  if (tags.length === 0) return <span className="muted">없음</span>;
  return (
    <ul className="tag-list">
      {tags.map((tag) => <li key={tag} className="tag">{tag}</li>)}
    </ul>
  );
}
