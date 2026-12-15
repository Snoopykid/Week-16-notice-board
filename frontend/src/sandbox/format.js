// 샌드박스 결과 표의 숫자 표기. 비율은 분자/분모를 함께 보여 표본 크기를 숨기지 않는다.
export function ratio(part, total) {
  if (!total) return '—';
  return `${part}/${total} (${Math.round((part / total) * 100)}%)`;
}

export function fixed(value, digits = 3) {
  return value === null || value === undefined ? '—' : Number(value).toFixed(digits);
}

export function range(stats, digits = 3) {
  if (!stats) return '—';
  return `${fixed(stats.min, digits)} / ${fixed(stats.median, digits)} / ${fixed(stats.max, digits)}`;
}

export const QUESTION_TYPES = {
  single: '단일 사실',
  paraphrase: '표현 바꿈',
  boundary: '경계 근거',
  multi: '여러 근거',
  unanswerable: '답 없음',
  confusable: '출처 혼동',
};

export const MISS_REASONS = {
  NOT_IN_ANY_CHUNK: '근거가 청크 경계에서 잘림',
  BELOW_THRESHOLD: '임계값 미달',
  OUTSIDE_TOP_K: 'k위 밖',
};
