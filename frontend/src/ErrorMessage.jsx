// 계약 1절 오류 형식(code, message, details.fields)을 사용자에게 보여 준다.
export default function ErrorMessage({ error, onReload }) {
  if (!error) return null;
  const fields = error.details?.fields ?? {};
  const isConflict = error.code === 'VERSION_CONFLICT';

  return (
    <div className="alert alert-error" role="alert">
      <p>{error.message}</p>
      {Object.keys(fields).length > 0 && (
        <ul>
          {Object.entries(fields).map(([field, reason]) => (
            <li key={field}><code>{field}</code> {reason}</li>
          ))}
        </ul>
      )}
      {isConflict && (
        <p className="alert-hint">
          다른 곳에서 먼저 변경되었습니다. 최신 데이터를 다시 불러온 뒤 수정해 주세요.
          {onReload && <> <button type="button" className="btn btn-small" onClick={onReload}>최신 데이터 불러오기</button></>}
        </p>
      )}
      {error.code && <p className="alert-code">오류 코드: {error.code}</p>}
    </div>
  );
}
