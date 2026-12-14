import { formatDateTime, formatTime } from './time.js';

// 계약 5.2·8절 응답을 화면 문장으로 바꾼다. 화면은 이 결과를 텍스트로만 렌더링한다.
const SOURCE_KIND_LABELS = { goal: '목표 본문', note: '추가 메모' };
const SOURCE_STATUS_LABELS = { processing: '처리 중', failed: '처리 실패', ready: '사용 가능' };

// Citation: file은 파일명(+PDF 쪽), goal/note는 종류와 목표 제목.
export function citationLabel(citation) {
  if (citation.kind === 'file') {
    const name = citation.filename ?? '이름 없는 파일';
    return citation.page ? `${name} ${citation.page}쪽` : name;
  }
  const kind = SOURCE_KIND_LABELS[citation.kind] ?? citation.kind;
  return citation.goal_title ? `${kind} · ${citation.goal_title}` : kind;
}

// Warning 하나 → {text, items}. 코드별 필드를 쓰고, 모르는 코드는 message만 보여 준다(5.2 공통 경고).
// SOURCE_UNAVAILABLE: 선택 목표 대화면 자료 이름·상태 목록, 전체 대화면 건수만(R7).
export function warningView(warning, isGoalScope) {
  if (warning.code === 'EVENT_OVERLAP' && Array.isArray(warning.overlaps)) {
    return {
      text: warning.message,
      items: warning.overlaps.map((overlap) =>
        `${overlap.title} (${overlap.kind === 'task' ? '준비 구간' : '일반 약속'}, ${formatDateTime(overlap.starts_at)}–${formatTime(overlap.ends_at)})`),
    };
  }
  if (warning.code === 'SOURCE_UNAVAILABLE') {
    if (isGoalScope && Array.isArray(warning.sources)) {
      return {
        text: warning.message,
        items: warning.sources.map((source) => {
          const name = source.filename ?? SOURCE_KIND_LABELS[source.kind] ?? source.kind;
          return `${name}: ${SOURCE_STATUS_LABELS[source.status] ?? source.status}`;
        }),
      };
    }
    const count = warning.unavailable_count ?? warning.source_ids?.length ?? 0;
    return { text: `참고하지 못한 자료가 ${count}건 있습니다.`, items: [] };
  }
  return { text: warning.message, items: [] };
}
