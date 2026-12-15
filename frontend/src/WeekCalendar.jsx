import { useCallback, useEffect, useRef, useState } from 'react';
import { fetchAllEvents } from './api.js';
import { addDays, addMinutes, formatDateTime, formatMonthDay, formatTime, startOfWeek, toSeoulWall, wallToIso, wallToInstantMs } from './time.js';
import { assignLanes, piecesForDay } from './calendarLayout.js';
import EventDialog from './EventDialog.jsx';
import ErrorMessage from './ErrorMessage.jsx';

const HOUR_HEIGHT = 56;
const SLOT_MINUTES = 30;
const NEW_EVENT_MINUTES = 60;
const WEEKDAY_LABELS = ['월', '화', '수', '목', '금', '토', '일'];
const HOURS = Array.from({ length: 24 }, (_, hour) => hour);

// 상태 소유: 보고 있는 주(weekStart), 그 주의 일정 목록, 열린 대화상자, 겹침 경고.
// 일정 저장·삭제가 끝나면 EventDialog가 onSaved를 부르고 여기서 주 일정을 다시 불러온다.
export default function WeekCalendar({ refreshKey = 0 }) {
  const [weekStart, setWeekStart] = useState(() => startOfWeek(toSeoulWall(new Date())));
  const [events, setEvents] = useState([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState(null);
  const [dialog, setDialog] = useState(null); // {event} 또는 {startsAt, endsAt}
  const [overlapWarning, setOverlapWarning] = useState(null);
  const scrollRef = useRef(null);

  const loadEvents = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      setEvents(await fetchAllEvents(wallToIso(weekStart), wallToIso(addDays(weekStart, 7))));
    } catch (loadError) {
      setError(loadError);
    } finally {
      setLoading(false);
    }
  }, [weekStart, refreshKey]); // eslint-disable-line react-hooks/exhaustive-deps

  useEffect(() => {
    loadEvents();
  }, [loadEvents]);

  useEffect(() => {
    scrollRef.current.scrollTop = 8 * HOUR_HEIGHT;
  }, []);

  const days = WEEKDAY_LABELS.map((label, index) => ({ label, start: addDays(weekStart, index) }));
  const todayKey = toSeoulWall(new Date()).toISOString().slice(0, 10);

  function openNewEvent(dayStart, minute) {
    const startsAt = addMinutes(dayStart, minute);
    setDialog({ startsAt, endsAt: addMinutes(startsAt, NEW_EVENT_MINUTES) });
  }

  function handleColumnClick(clickEvent, dayStart) {
    if (clickEvent.target !== clickEvent.currentTarget) return;
    const offsetY = clickEvent.clientY - clickEvent.currentTarget.getBoundingClientRect().top;
    // 위쪽 테두리의 서브픽셀 클릭은 offsetY가 음수가 될 수 있어 0으로 묶는다.
    const minute = Math.max(0, Math.floor((offsetY / HOUR_HEIGHT) * 60 / SLOT_MINUTES) * SLOT_MINUTES);
    openNewEvent(dayStart, Math.min(minute, 24 * 60 - NEW_EVENT_MINUTES));
  }

  function handleSaved(warnings) {
    setDialog(null);
    setOverlapWarning(warnings?.find((warning) => warning.code === 'EVENT_OVERLAP') ?? null);
    loadEvents();
  }

  function handleNewButton() {
    const now = toSeoulWall(new Date());
    const inThisWeek = now >= weekStart && now < addDays(weekStart, 7);
    const day = inThisWeek ? new Date(now.toISOString().slice(0, 10)) : weekStart;
    openNewEvent(day, inThisWeek ? Math.min((now.getUTCHours() + 1) * 60, 23 * 60) : 9 * 60);
  }

  const weekEnd = addDays(weekStart, 6);
  const weekLabel = `${formatMonthDay(new Date(wallToInstantMs(weekStart)))} – ${formatMonthDay(new Date(wallToInstantMs(weekEnd)))}`;

  return (
    <section className="calendar" aria-labelledby="calendar-title">
      <div className="calendar-toolbar">
        <div className="week-nav">
          <button type="button" className="btn-arrow" aria-label="이전 주" onClick={() => setWeekStart(addDays(weekStart, -7))}>
            <svg className="icon" viewBox="0 0 24 24" aria-hidden="true"><path d="M15 6l-6 6 6 6" /></svg>
          </button>
          <h1 id="calendar-title" className="calendar-title">
            <span>{weekLabel}</span>
            {/* 가장 긴 날짜 문구만큼 자리를 미리 잡아, 주가 바뀌어도 다음 주 버튼이 움직이지 않게 한다. */}
            <span className="calendar-title-sizer" aria-hidden="true">2088년 88월 88일 – 2088년 88월 88일</span>
          </h1>
          <button type="button" className="btn-arrow" aria-label="다음 주" onClick={() => setWeekStart(addDays(weekStart, 7))}>
            <svg className="icon" viewBox="0 0 24 24" aria-hidden="true"><path d="M9 6l6 6-6 6" /></svg>
          </button>
          <button type="button" className="btn-text" onClick={() => setWeekStart(startOfWeek(toSeoulWall(new Date())))}>이번 주</button>
        </div>
        <button type="button" className="btn btn-ink" onClick={handleNewButton}>새 약속</button>
      </div>

      <div className="calendar-legend" aria-label="일정 종류">
        <span className="legend-item"><span className="legend-swatch swatch-appointment" />일반 약속</span>
        <span className="legend-item"><span className="legend-swatch swatch-task" />준비 구간</span>
        <span className="legend-item"><span className="legend-swatch swatch-done" />완료한 준비 구간</span>
        <span className="muted" aria-live="polite">{loading ? '불러오는 중…' : `이번 주 일정 ${events.length}개`}</span>
      </div>

      <ErrorMessage error={error} />
      {overlapWarning && <OverlapNotice warning={overlapWarning} onClose={() => setOverlapWarning(null)} />}

      <div className="calendar-head" aria-hidden="true">
        <div className="time-gutter" />
        {days.map(({ label, start }) => {
          const isToday = start.toISOString().slice(0, 10) === todayKey;
          return (
            <div key={label} className={`day-head${isToday ? ' is-today' : ''}`}>
              <span className="day-label">{label}</span>
              <span className="day-number">{start.getUTCDate()}</span>
            </div>
          );
        })}
      </div>

      <div className="calendar-body" ref={scrollRef}>
        <div className="calendar-grid" style={{ height: 24 * HOUR_HEIGHT }}>
          <div className="time-gutter">
            {HOURS.map((hour) => (
              <span key={hour} className="hour-label" style={{ top: hour * HOUR_HEIGHT }}>
                {hour === 0 ? '' : `${String(hour).padStart(2, '0')}:00`}
              </span>
            ))}
          </div>
          {days.map(({ label, start }) => (
            // 마우스로 빈 시간을 눌러 등록한다. 키보드 사용자는 도구 막대의 "새 약속"으로 같은 대화상자를 연다.
            <div
              key={label}
              className="day-column"
              style={{ backgroundSize: `100% ${HOUR_HEIGHT}px` }}
              onClick={(clickEvent) => handleColumnClick(clickEvent, start)}
            >
              {assignLanes(piecesForDay(events, start)).map((piece) => (
                <EventBlock
                  key={piece.event.id}
                  piece={piece}
                  onOpen={() => setDialog({ event: piece.event })}
                />
              ))}
            </div>
          ))}
        </div>
      </div>

      {dialog && (
        <EventDialog
          event={dialog.event}
          startsAt={dialog.startsAt}
          endsAt={dialog.endsAt}
          onClose={() => setDialog(null)}
          onSaved={handleSaved}
          onConflictReload={() => {
            setDialog(null);
            loadEvents();
          }}
        />
      )}
    </section>
  );
}

function EventBlock({ piece, onOpen }) {
  const { event, startMinute, endMinute, lane, laneCount } = piece;
  const isTask = event.kind === 'task';
  const kindClass = isTask ? (event.completed ? 'event-task is-done' : 'event-task') : 'event-appointment';
  const height = Math.max(((endMinute - startMinute) / 60) * HOUR_HEIGHT - 2, 18);
  const timeText = `${formatTime(event.starts_at)}–${formatTime(event.ends_at)}`;
  const kindText = isTask ? `준비 구간${event.completed ? '(완료)' : ''}, 목표 ${event.goal_title}` : '일반 약속';
  const minutes = endMinute - startMinute;
  // 짧은 블록은 줄 수를 줄이고, 잘린 내용은 title 툴팁으로 보여 준다.
  // 한 줄 약 17px: 45분(40px)부터 두 줄, 60분(54px)부터 세 줄이 들어간다.
  const lines = minutes < 45 ? 1 : minutes < 60 ? 2 : 3;
  const tooltip = [event.title, timeText, isTask && `목표: ${event.goal_title}`].filter(Boolean).join('\n');

  return (
    <button
      type="button"
      className={`event-block ${kindClass}${lines === 1 ? ' is-short' : ''}`}
      style={{
        top: (startMinute / 60) * HOUR_HEIGHT,
        height,
        left: `calc(${(lane / laneCount) * 100}% + 2px)`,
        width: `calc(${100 / laneCount}% - 4px)`,
      }}
      title={tooltip}
      aria-label={`${formatDateTime(event.starts_at)}부터 ${formatDateTime(event.ends_at)}까지 ${event.title}, ${kindText}`}
      onClick={onOpen}
    >
      <span className="event-title">
        {isTask && event.completed && <span aria-hidden="true">✓ </span>}
        {event.title}
        {lines === 1 && ` · ${formatTime(event.starts_at)}`}
      </span>
      {lines >= 2 && <span className="event-meta">{timeText}</span>}
      {lines === 3 && isTask && <span className="event-goal">준비 · {event.goal_title}</span>}
    </button>
  );
}

function OverlapNotice({ warning, onClose }) {
  return (
    <div className="alert alert-warning" role="status">
      <p>{warning.message}</p>
      <ul>
        {warning.overlaps.map((overlap) => (
          <li key={overlap.event_id}>
            {overlap.title} ({overlap.kind === 'task' ? '준비 구간' : '일반 약속'}, {formatTime(overlap.starts_at)}–{formatTime(overlap.ends_at)})
          </li>
        ))}
      </ul>
      <button type="button" className="btn btn-small" onClick={onClose}>닫기</button>
    </div>
  );
}
