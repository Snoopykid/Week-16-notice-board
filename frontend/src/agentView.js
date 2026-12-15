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

// 배치 경고(계약 7절)는 새 구간이 0개인 이유라서 고칠 곳을 함께 알려 준다.
const PLACEMENT_HINTS = {
  DEADLINE_PASSED: '목표 수정 화면에서 마감을 뒤로 옮긴 뒤 다시 계획을 요청해 주세요.',
  NO_AVAILABILITY: '활동 시간 화면에서 기본 활동 시간을 입력한 뒤 다시 계획을 요청해 주세요.',
};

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
  const hint = PLACEMENT_HINTS[warning.code];
  return { text: warning.message, items: hint ? [hint] : [] };
}

// 다시 연 대화에서도 제한 답변 표시를 유지한다. 서버가 status를 주면 그대로, 없으면 경고 코드로 판단한다.
const LIMITED_WARNING_CODES = new Set(['INSUFFICIENT_EVIDENCE', 'TOOL_FAILED', 'AGENT_LIMIT', 'SOURCE_CHANGED']);
export function isLimited(message) {
  if (message.status) return message.status === 'limited';
  return (message.warnings ?? []).some((warning) => LIMITED_WARNING_CODES.has(warning.code));
}

// 저장한 약속 초안(F1): 해당 assistant 메시지에 저장된 event id를 기록한다.
export function withSavedDraft(messages, messageId, eventId) {
  return messages.map((message) => (message.id === messageId ? { ...message, event_draft_saved_event_id: eventId } : message));
}

// 이미 저장한 초안을 다시 저장하면 409 INVALID_STATE + details.event_id. 그 id, 아니면 null.
export function alreadySavedEventId(error) {
  return error?.status === 409 && error.code === 'INVALID_STATE' ? error.details?.event_id ?? null : null;
}
