import test from 'node:test';
import assert from 'node:assert/strict';
import { assignLanes, piecesForDay } from './calendarLayout.js';
import { startOfWeek, toSeoulWall, addDays } from './time.js';

const event = (id, starts_at, ends_at) => ({ id, starts_at, ends_at });

test('겹치는 일정은 다른 열, 맞닿은 일정은 같은 열을 쓴다', () => {
  const pieces = [
    { event: 'a', startMinute: 600, endMinute: 660 },
    { event: 'b', startMinute: 630, endMinute: 690 },
    { event: 'c', startMinute: 690, endMinute: 720 },
  ];
  const byEvent = Object.fromEntries(assignLanes(pieces).map((p) => [p.event, p]));
  assert.equal(byEvent.a.lane, 0);
  assert.equal(byEvent.b.lane, 1);
  assert.equal(byEvent.a.laneCount, 2);
  assert.equal(byEvent.c.lane, 0);
  assert.equal(byEvent.c.laneCount, 1);
});

test('자정을 넘는 일정은 서울 날짜 기준으로 두 날에 나뉜다', () => {
  // 서울 2026-12-14(월) 23:00 ~ 12-15 01:00
  const overnight = event('n', '2026-12-14T14:00:00Z', '2026-12-14T16:00:00Z');
  const monday = startOfWeek(toSeoulWall('2026-12-16T03:00:00Z'));
  assert.equal(monday.toISOString(), '2026-12-14T00:00:00.000Z');
  assert.deepEqual(piecesForDay([overnight], monday).map((p) => [p.startMinute, p.endMinute]), [[1380, 1440]]);
  assert.deepEqual(piecesForDay([overnight], addDays(monday, 1)).map((p) => [p.startMinute, p.endMinute]), [[0, 60]]);
});
