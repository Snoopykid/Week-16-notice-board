import test from 'node:test';
import assert from 'node:assert/strict';
import {
  applyCompletion, changedSegments, conflictingSegmentIndexes, errorGuide, isEditable, newTask,
  proposalToDraft, removeTask, removedTasks, toPatchBody,
} from './planView.js';
import { isLimited, warningView } from './agentView.js';

const proposal = {
  id: 'P', goal_id: 'G', mode: 'replan', status: 'draft', goal_version: 3, feasibility: 'partial',
  tasks: [
    { id: 'T2', title: '연습', memo: '', estimated_minutes: 30, position: 1, depends_on: ['T1'], basis: 'estimate', citations: [] },
    { id: 'T1', title: '자료 조사', memo: '', estimated_minutes: 60, position: 0, depends_on: [], basis: 'estimate', citations: [] },
  ],
  segments: [
    { task_id: 'T1', starts_at: '2026-12-15T00:00:00Z', ends_at: '2026-12-15T01:00:00Z' },
    { task_id: 'T2', starts_at: '2026-12-15T02:00:00Z', ends_at: '2026-12-15T02:30:00Z' },
  ],
  shortfalls: [],
  changes: { remove_event_ids: ['E1'], preserved_event_ids: ['E2'], removed_task_ids: ['T9'], before: [] },
  expires_at: '2026-12-14T01:30:00Z',
  warnings: [],
};

const goal = {
  version: 3,
  completion: { completed_tasks: 0, total_tasks: 2, completed_segments: 0, total_segments: 2 },
  tasks: [
    { id: 'T9', title: '빠질 작업', is_completed: false, segments: [] },
    { id: 'T0', title: '끝난 작업', is_completed: true, segments: [
      { id: 'E1', title: '끝난 작업', starts_at: '2026-12-13T00:00:00Z', ends_at: '2026-12-13T00:30:00Z' },
      { id: 'E2', title: '끝난 작업', starts_at: '2026-12-12T00:00:00Z', ends_at: '2026-12-12T00:30:00Z' },
    ] },
  ],
};

test('제안 → 편집본: position 순 정렬, 원본을 바꾸지 않음, PATCH는 배열 순서로 position 재부여', () => {
  const draft = proposalToDraft(proposal);
  assert.deepEqual(draft.tasks.map((task) => task.id), ['T1', 'T2']);
  draft.tasks[1].depends_on.push('X');
  assert.deepEqual(proposal.tasks[0].depends_on, ['T1']);

  const added = newTask(2);
  const body = toPatchBody({ ...draft, tasks: [added, ...draft.tasks] }, 3);
  assert.equal(body.goal_version, 3);
  assert.deepEqual(body.tasks.map((task) => [task.id, task.position]), [[added.id, 0], ['T1', 1], ['T2', 2]]);
  assert.match(added.id, /^[0-9a-f-]{36}$/);
  assert.equal(added.basis, 'user');
});

test('작업 삭제는 그 작업의 구간과 다른 작업의 의존성도 지운다', () => {
  const next = removeTask(proposalToDraft(proposal), 'T1');
  assert.deepEqual(next.tasks.map((task) => [task.id, task.depends_on]), [['T2', []]]);
  assert.deepEqual(next.segments.map((segment) => segment.task_id), ['T2']);
});

test('재계획 변경: 제거 작업 제목은 목표 상세에서, 구간은 before·상세에서 찾는다', () => {
  assert.deepEqual(removedTasks(proposal.changes, goal), [{ id: 'T9', title: '빠질 작업' }]);
  assert.deepEqual(removedTasks({ removed_task_ids: ['T?'] }, goal)[0].title, '(목표 상세에 없는 작업)');
  const before = [{ id: 'E1', title: '교체 전', starts_at: '2026-12-13T00:00:00Z', ends_at: '2026-12-13T00:30:00Z' }];
  const { replaced, preserved } = changedSegments({ ...proposal.changes, before }, goal);
  assert.equal(replaced[0].title, '교체 전');
  assert.equal(preserved[0].starts_at, '2026-12-12T00:00:00Z');
});

test('편집 가능: draft이고 만료 전일 때만', () => {
  const now = Date.parse('2026-12-14T01:00:00Z');
  assert.equal(isEditable(proposal, now), true);
  assert.equal(isEditable(proposal, Date.parse('2026-12-14T01:30:00Z')), false);
  assert.equal(isEditable({ ...proposal, status: 'expired' }, now), false);
  assert.equal(isEditable({ ...proposal, status: 'committed' }, now), false);
});

test('EVENT_CONFLICT: segment_indexes와 기존 일정에 걸친 구간을 합친다(맞닿기만 하면 제외)', () => {
  const events = [{ starts_at: '2026-12-15T02:15:00Z', ends_at: '2026-12-15T03:00:00Z' }, { starts_at: '2026-12-15T01:00:00Z', ends_at: '2026-12-15T02:00:00Z' }];
  assert.deepEqual([...conflictingSegmentIndexes(proposal.segments, { segment_indexes: [0] }, events)].sort(), [0, 1]);
  assert.deepEqual([...conflictingSegmentIndexes(proposal.segments, {}, [events[1]])], []);
});

test('오류 → 안내 문장', () => {
  assert.match(errorGuide({ code: 'STALE_PROPOSAL', details: { reason: 'EXPIRED' } }), /유효 시간/);
  assert.match(errorGuide({ code: 'STALE_PROPOSAL', details: { reason: 'BASE_CHANGED' } }), /새 계획을 요청/);
  assert.match(errorGuide({ code: 'DEPENDENCY_CONFLICT', details: { task_ids: ['T'], event_ids: ['E'] } }), /재계획/);
  assert.match(errorGuide({ code: 'DEPENDENCY_CONFLICT', details: { task_ids: ['T'] } }), /완료 기록/);
  assert.match(errorGuide({ code: 'EVENT_CONFLICT', details: {} }), /같은 초안/);
  assert.equal(errorGuide({ code: 'INVALID_STATE', details: { goal_id: 'G' } }), null);
  assert.equal(errorGuide({ code: 'VALIDATION_ERROR', details: {} }), null);
});

test('완료 체크 응답으로 목표 상세의 버전·집계·작업을 바꾼다', () => {
  const task = { id: 'T9', title: '빠질 작업', is_completed: true, segments: [] };
  const completion = { completed_tasks: 1, total_tasks: 2, completed_segments: 1, total_segments: 2 };
  const next = applyCompletion(goal, { task, goal_version: 4, completion });
  assert.equal(next.version, 4);
  assert.deepEqual(next.completion, completion);
  assert.equal(next.tasks[0].is_completed, true);
  assert.equal(next.tasks[1], goal.tasks[1]);
});

test('제한 답변 표시: status 우선, 없으면 경고 코드', () => {
  assert.equal(isLimited({ status: 'succeeded', warnings: [{ code: 'TOOL_FAILED' }] }), false);
  assert.equal(isLimited({ warnings: [{ code: 'INSUFFICIENT_EVIDENCE' }] }), true);
  assert.equal(isLimited({ warnings: [{ code: 'EVENT_OVERLAP' }] }), false);
});

test('배치 경고에는 고칠 곳 안내가 붙는다', () => {
  assert.equal(warningView({ code: 'NO_AVAILABILITY', message: '활동 시간 없음' }, true).items.length, 1);
  assert.equal(warningView({ code: 'DEADLINE_PASSED', message: '마감 지남' }, true).text, '마감 지남');
});
