import test from 'node:test';
import assert from 'node:assert/strict';
import { citationLabel, warningView } from './agentView.js';

test('인용 라벨: 파일명·쪽, 목표 본문·메모', () => {
  const base = { goal_title: '발표 준비', filename: null, page: null };
  assert.equal(citationLabel({ ...base, kind: 'file', filename: '발표안내.pdf', page: 2 }), '발표안내.pdf 2쪽');
  assert.equal(citationLabel({ ...base, kind: 'file', filename: 'a.md' }), 'a.md');
  assert.equal(citationLabel({ ...base, kind: 'goal' }), '목표 본문 · 발표 준비');
  assert.equal(citationLabel({ ...base, kind: 'note' }), '추가 메모 · 발표 준비');
});

test('SOURCE_UNAVAILABLE: 목표 대화는 이름·상태 목록, 전체 대화는 건수만', () => {
  const warning = {
    code: 'SOURCE_UNAVAILABLE',
    message: '일부 자료를 참고하지 못했습니다.',
    source_ids: ['S1', 'S2'],
    sources: [
      { source_id: 'S1', kind: 'file', filename: '안내.pdf', status: 'processing' },
      { source_id: 'S2', kind: 'note', filename: null, status: 'failed' },
    ],
  };
  assert.deepEqual(warningView(warning, true).items, ['안내.pdf: 처리 중', '추가 메모: 처리 실패']);
  const global = warningView({ code: 'SOURCE_UNAVAILABLE', message: 'x', source_ids: ['S1'], unavailable_count: 3 }, false);
  assert.deepEqual(global, { text: '참고하지 못한 자료가 3건 있습니다.', items: [] });
});

test('겹침 경고는 겹친 일정 목록, 모르는 코드는 message', () => {
  const overlap = warningView({
    code: 'EVENT_OVERLAP',
    message: '겹칩니다.',
    overlaps: [{ event_id: 'E', title: '자료 조사', kind: 'task', goal_id: 'G', starts_at: '2026-12-14T01:00:00Z', ends_at: '2026-12-14T01:30:00Z' }],
  }, false);
  assert.equal(overlap.items.length, 1);
  assert.match(overlap.items[0], /^자료 조사 \(준비 구간, /);
  assert.deepEqual(warningView({ code: 'NEW_CODE', message: '새 경고' }, true), { text: '새 경고', items: [] });
});

test('약속 초안 저장: 해당 메시지만 event id 갱신, 409 INVALID_STATE 해석', async () => {
  const { withSavedDraft, alreadySavedEventId } = await import('./agentView.js');
  const messages = [{ id: 'M1' }, { id: 'M2', event_draft_saved_event_id: null }];
  assert.deepEqual(withSavedDraft(messages, 'M2', 'E1'), [{ id: 'M1' }, { id: 'M2', event_draft_saved_event_id: 'E1' }]);
  assert.equal(alreadySavedEventId({ status: 409, code: 'INVALID_STATE', details: { event_id: 'E1' } }), 'E1');
  assert.equal(alreadySavedEventId({ status: 409, code: 'VERSION_CONFLICT', details: { event_id: 'E1' } }), null);
  assert.equal(alreadySavedEventId({ status: 409, code: 'INVALID_STATE', details: {} }), null);
  assert.equal(alreadySavedEventId(null), null);
});
