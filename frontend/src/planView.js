import { toSeoulWall, wallToIso } from './time.js';

// 계약 6절 제안(Proposal)을 검토 화면 데이터로 바꾸는 순수 함수들. 화면은 텍스트로만 렌더링한다.

export const BASIS_LABELS = { source: '자료 근거', estimate: 'AI 추정', user: '직접 입력' };
export const SHORTFALL_LABELS = { INSUFFICIENT_TIME: '시간 부족', DEPENDENCY_UNSCHEDULED: '선행 작업 미배치' };

// 편집본: tasks는 position 순, segments는 응답 순서 그대로(EVENT_CONFLICT의 segment_indexes가 이 순서를 가리킨다).
export function proposalToDraft(proposal) {
  return {
    tasks: [...proposal.tasks]
      .sort((a, b) => a.position - b.position)
      .map((task) => ({ ...task, depends_on: [...task.depends_on], citations: task.citations ?? [] })),
    segments: proposal.segments.map((segment) => ({ ...segment })),
  };
}

// 제안 PATCH 본문(전체 편집본 교체). position은 배열 순서와 일치해야 한다.
export function toPatchBody(draft, goalVersion) {
  return {
    goal_version: goalVersion,
    tasks: draft.tasks.map((task, position) => ({ ...task, position })),
    segments: draft.segments,
  };
}

// draft 상태 + 만료 시각으로 편집·확정 가능 여부를 정한다. 확정·만료된 초안은 조회만 한다.
export function isEditable(proposal, nowMs = Date.now()) {
  return proposal.status === 'draft' && Date.parse(proposal.expires_at) > nowMs;
}

// 작업을 빼면 그 작업의 구간과, 다른 작업의 의존성에서 그 ID도 뺀다(계약 6절).
export function removeTask(draft, taskId) {
  return {
    tasks: draft.tasks
      .filter((task) => task.id !== taskId)
      .map((task) => ({ ...task, depends_on: task.depends_on.filter((id) => id !== taskId) })),
    segments: draft.segments.filter((segment) => segment.task_id !== taskId),
  };
}

export function newTask(position) {
  return {
    id: crypto.randomUUID(), // R4: 추가 시점에 한 번 만들고 재전송에도 유지
    title: '새 작업',
    memo: '',
    estimated_minutes: 60,
    position,
    depends_on: [],
    basis: 'user',
    citations: [],
  };
}

// 새 구간 기본값: 다음 정시(서울)부터 1시간. 사용자가 시각을 고친다.
export function defaultSegment(taskId, nowMs = Date.now()) {
  const wall = toSeoulWall(nowMs);
  wall.setUTCMinutes(0, 0, 0);
  const start = new Date(wall.getTime() + 60 * 60 * 1000);
  const end = new Date(start.getTime() + 60 * 60 * 1000);
  return { task_id: taskId, starts_at: wallToIso(start), ends_at: wallToIso(end) };
}

export function shortfallByTask(shortfalls = []) {
  return Object.fromEntries(shortfalls.map((item) => [item.task_id, item]));
}

// 목표 상세에서 작업·구간을 ID로 찾는 표. changes.before(교체 대상 Event 전체)도 함께 쓴다.
function goalLookup(goal, before = []) {
  const tasks = new Map((goal?.tasks ?? []).map((task) => [task.id, task]));
  const events = new Map();
  for (const task of goal?.tasks ?? []) for (const segment of task.segments ?? []) events.set(segment.id, segment);
  for (const event of before) events.set(event.id, event);
  return { tasks, events };
}

// 재계획에서 제거될 기존 작업. 제목은 목표 상세에서 찾는다(구간 없는 작업도 표시).
export function removedTasks(changes, goal) {
  const { tasks } = goalLookup(goal);
  return (changes?.removed_task_ids ?? []).map((id) => ({ id, title: tasks.get(id)?.title ?? '(목표 상세에 없는 작업)' }));
}

// 교체(삭제 후 새로 배치)될 미완료 구간과 보존할 완료 구간.
export function changedSegments(changes, goal) {
  const { events } = goalLookup(goal, changes?.before);
  const toRow = (id) => {
    const event = events.get(id);
    return event
      ? { id, title: event.title, starts_at: event.starts_at, ends_at: event.ends_at }
      : { id, title: '(목표 상세에 없는 구간)', starts_at: null, ends_at: null };
  };
  return {
    replaced: (changes?.remove_event_ids ?? []).map(toRow),
    preserved: (changes?.preserved_event_ids ?? []).map(toRow),
  };
}

// EVENT_CONFLICT: 서버의 segment_indexes(제안 내부 충돌)와, 겹친 기존 일정에 실제로 걸치는 편집본 구간을 합친다.
export function conflictingSegmentIndexes(segments, details = {}, conflictEvents = []) {
  const indexes = new Set(details.segment_indexes ?? []);
  segments.forEach((segment, index) => {
    const start = Date.parse(segment.starts_at);
    const end = Date.parse(segment.ends_at);
    if (conflictEvents.some((event) => Date.parse(event.starts_at) < end && Date.parse(event.ends_at) > start)) indexes.add(index);
  });
  return indexes;
}

// 완료 체크 응답 {event,task,goal_version,completion}을 목표 상세에 반영한다(계약 4절).
export function applyCompletion(goal, result) {
  return {
    ...goal,
    version: result.goal_version,
    completion: result.completion,
    tasks: goal.tasks.map((task) => (task.id === result.task.id ? result.task : task)),
  };
}

// 오류 → 다음 행동 안내 문장. 서버 message 아래에 덧붙인다. 해당 없으면 null.
export function errorGuide(error) {
  if (!error) return null;
  const details = error.details ?? {};
  switch (error.code) {
    case 'STALE_PROPOSAL':
      return details.reason === 'BASE_CHANGED'
        ? '초안을 만든 뒤 목표나 활동 시간이 바뀌었습니다. 이 초안은 확정할 수 없으니 새 계획을 요청해 주세요.'
        : '초안의 유효 시간(30분)이 지났거나 대화로 새 초안이 만들어졌습니다. 최신 초안을 열거나 새 계획을 요청해 주세요.';
    case 'EVENT_CONFLICT':
      return '표시한 구간이 다른 일정과 겹칩니다. 같은 초안에서 시간을 고친 뒤 저장해 주세요.';
    case 'DEPENDENCY_CONFLICT':
      return details.event_ids
        ? '완료를 취소하면 뒤에 이어지는 작업의 순서가 맞지 않습니다. 목표 상세에서 AI 재계획을 요청해 주세요.'
        : '완료 기록이 있는 작업은 빼거나 순서를 바꿀 수 없습니다. 해당 작업을 초안에 다시 넣어 주세요.';
    case 'INVALID_DEPENDENCY':
      return '작업 순서에 문제가 있습니다(순환, 자기 참조, 제거된 작업 참조). 먼저 끝낼 작업을 다시 골라 주세요.';
    case 'INVALID_STATE':
      return details.proposal_id ? '이미 확정된 초안입니다. 목표 상세에서 반영된 일정을 확인해 주세요.' : null;
    default:
      return null;
  }
}
