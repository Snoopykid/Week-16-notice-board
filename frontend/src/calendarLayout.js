import { wallToInstantMs } from './time.js';

const DAY_MINUTES = 24 * 60;

// 일정을 하루 칸 안의 조각으로 자른다. 자정을 넘는 일정은 두 날에 나뉘어 보인다.
export function piecesForDay(events, dayStartWall) {
  const dayStartMs = wallToInstantMs(dayStartWall);
  const dayEndMs = dayStartMs + DAY_MINUTES * 60 * 1000;
  const pieces = [];
  for (const event of events) {
    const startMs = Math.max(new Date(event.starts_at).getTime(), dayStartMs);
    const endMs = Math.min(new Date(event.ends_at).getTime(), dayEndMs);
    if (startMs < endMs) {
      pieces.push({
        event,
        startMinute: (startMs - dayStartMs) / 60000,
        endMinute: (endMs - dayStartMs) / 60000,
      });
    }
  }
  return pieces;
}

// 겹치는 일정(EVENT_OVERLAP 허용)을 나란히 보이도록 열(lane)을 나눈다.
// 서로 이어서 겹치는 묶음 단위로 열 개수를 정하므로, 겹치지 않는 일정은 전체 폭을 쓴다.
// 구간은 [start, end)라 끝과 시작이 맞닿으면 겹치지 않는다.
export function assignLanes(pieces) {
  const sorted = [...pieces].sort((a, b) => a.startMinute - b.startMinute || b.endMinute - a.endMinute);
  const result = [];
  let cluster = [];
  let laneEnds = [];
  let clusterEnd = -1;

  const closeCluster = () => {
    for (const piece of cluster) piece.laneCount = laneEnds.length;
    result.push(...cluster);
    cluster = [];
    laneEnds = [];
  };

  for (const piece of sorted) {
    if (piece.startMinute >= clusterEnd) closeCluster();
    let lane = laneEnds.findIndex((end) => end <= piece.startMinute);
    if (lane === -1) {
      lane = laneEnds.length;
      laneEnds.push(piece.endMinute);
    } else {
      laneEnds[lane] = piece.endMinute;
    }
    cluster.push({ ...piece, lane });
    clusterEnd = Math.max(clusterEnd, piece.endMinute);
  }
  closeCluster();
  return result;
}
