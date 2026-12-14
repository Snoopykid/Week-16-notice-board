import { errorGuide } from './planView.js';

// 서버 message에 덧붙이는 자료 관련 안내(계약 1절·10.1).
const CODE_HINTS = {
  FILE_TOO_LARGE: '파일은 10 MiB 이하만 올릴 수 있습니다.',
  REQUEST_TOO_LARGE: '요청 크기가 너무 큽니다. 10 MiB 이하 파일 하나만 올려 주세요.',
  UNSUPPORTED_FILE_TYPE: 'TXT, MD, PDF 파일만 올릴 수 있습니다.',
  UNSUPPORTED_ENCODING: '텍스트 파일은 UTF-8로 저장된 것만 올릴 수 있습니다.',
  NO_EXTRACTABLE_TEXT: '스캔 이미지 PDF처럼 글자를 뽑을 수 없는 파일은 검색에 쓸 수 없습니다.',
  FILE_MISSING: '서버에 원본 파일이 없습니다. 이 자료를 삭제하고 다시 올려 주세요.',
  // AI 패널(계약 5.2·9절): 응답 자체가 실패한 경우
  AGENT_TIMEOUT: '답변이 90초 안에 끝나지 않아 중단되었습니다. 질문을 짧게 나누거나 잠시 뒤 다시 보내 주세요.',
  MODEL_ERROR: 'AI 모델 호출에 실패했습니다. 잠시 뒤 다시 시도해 주세요.',
  TOOL_TRANSPORT_ERROR: 'AI가 일정·자료 도구에 연결하지 못했습니다. 잠시 뒤 다시 시도해 주세요.',
  DB_UNAVAILABLE: '데이터베이스에 연결할 수 없습니다. 백엔드와 DB가 실행 중인지 확인해 주세요.',
  INTERNAL_ERROR: '서버에서 예상하지 못한 오류가 났습니다. 잠시 뒤 다시 시도해 주세요.',
};

// 계약 1절 오류 형식(code, message, details.fields)을 사용자에게 보여 준다.
export default function ErrorMessage({ error, onReload }) {
  if (!error) return null;
  const fields = error.details?.fields ?? {};
  const isConflict = error.code === 'VERSION_CONFLICT';
  const hint = errorGuide(error) ?? CODE_HINTS[error.code];

  return (
    <div className="alert alert-error" role="alert">
      <p>{error.message}</p>
      {hint && hint !== error.message && <p>{hint}</p>}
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
