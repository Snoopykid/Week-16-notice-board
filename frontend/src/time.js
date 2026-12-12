// 계약 2.1: 표시 시간대는 Asia/Seoul 고정. 한국은 일광 절약 시간이 없어 +09:00 고정 오프셋이 정확하다.
// "wall" Date는 getUTC* 필드에 서울 현지 시각을 담은 Date다. 브라우저 시간대와 무관하게 계산하려고 쓴다.
const SEOUL_OFFSET_MS = 9 * 60 * 60 * 1000;
const DAY_MS = 24 * 60 * 60 * 1000;

export function toSeoulWall(isoOrDate) {
  return new Date(new Date(isoOrDate).getTime() + SEOUL_OFFSET_MS);
}

export function wallToInstantMs(wall) {
  return wall.getTime() - SEOUL_OFFSET_MS;
}

export function wallToIso(wall) {
  return `${wall.toISOString().slice(0, 16)}:00+09:00`;
}

export function addDays(wall, days) {
  return new Date(wall.getTime() + days * DAY_MS);
}

export function addMinutes(wall, minutes) {
  return new Date(wall.getTime() + minutes * 60 * 1000);
}

// 월요일 00:00 (계약: 월요일=1)
export function startOfWeek(wall) {
  const day = new Date(Date.UTC(wall.getUTCFullYear(), wall.getUTCMonth(), wall.getUTCDate()));
  const mondayIndex = (day.getUTCDay() + 6) % 7;
  return addDays(day, -mondayIndex);
}

// <input type="datetime-local">의 값과 서버 시각 문자열 변환
export function toInputValue(isoOrWall, isWall = false) {
  const wall = isWall ? isoOrWall : toSeoulWall(isoOrWall);
  return wall.toISOString().slice(0, 16);
}

export function inputValueToIso(value) {
  return `${value}:00+09:00`;
}

const dateTimeFormat = new Intl.DateTimeFormat('ko-KR', {
  timeZone: 'Asia/Seoul', month: 'long', day: 'numeric', weekday: 'short', hour: '2-digit', minute: '2-digit', hourCycle: 'h23',
});
const timeFormat = new Intl.DateTimeFormat('ko-KR', {
  timeZone: 'Asia/Seoul', hour: '2-digit', minute: '2-digit', hourCycle: 'h23',
});
const dateFormat = new Intl.DateTimeFormat('ko-KR', {
  timeZone: 'Asia/Seoul', year: 'numeric', month: 'long', day: 'numeric', weekday: 'short',
});

const monthDayFormat = new Intl.DateTimeFormat('ko-KR', { timeZone: 'Asia/Seoul', year: 'numeric', month: 'long', day: 'numeric' });

export const formatMonthDay = (iso) => monthDayFormat.format(new Date(iso));
export const formatDateTime = (iso) => dateTimeFormat.format(new Date(iso));
export const formatTime = (iso) => timeFormat.format(new Date(iso));
export const formatDate = (iso) => dateFormat.format(new Date(iso));

export function formatMinutes(minutes) {
  const hours = Math.floor(minutes / 60);
  const rest = minutes % 60;
  if (hours === 0) return `${rest}분`;
  return rest === 0 ? `${hours}시간` : `${hours}시간 ${rest}분`;
}
