import { useCallback, useEffect, useState } from 'react';
import { api } from './api.js';
import ErrorMessage from './ErrorMessage.jsx';

const WEEKDAYS = [
  { value: 1, label: '월요일' }, { value: 2, label: '화요일' }, { value: 3, label: '수요일' },
  { value: 4, label: '목요일' }, { value: 5, label: '금요일' }, { value: 6, label: '토요일' }, { value: 7, label: '일요일' },
];

// 계약 2.1: 15분 단위, 종료만 24:00 허용. 시간 입력 칸은 24:00을 표현하지 못해 select를 쓴다.
const TIME_OPTIONS = Array.from({ length: 97 }, (_, index) => {
  const minutes = index * 15;
  return `${String(Math.floor(minutes / 60)).padStart(2, '0')}:${String(minutes % 60).padStart(2, '0')}`;
});
const START_OPTIONS = TIME_OPTIONS.slice(0, -1);
const END_OPTIONS = TIME_OPTIONS.slice(1);

// 기본 활동 시간 설정. 편집 중인 windows와 서버 version을 이 화면이 소유한다.
export default function AvailabilitySettings() {
  const [windows, setWindows] = useState(null);
  const [version, setVersion] = useState(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState(null);
  const [savedMessage, setSavedMessage] = useState('');

  const load = useCallback(async () => {
    setError(null);
    try {
      const availability = await api('/availability');
      setWindows(availability.windows);
      setVersion(availability.version);
    } catch (loadError) {
      setError(loadError);
    }
  }, []);

  useEffect(() => {
    load();
  }, [load]);

  function updateWindow(index, key, value) {
    setSavedMessage('');
    setWindows(windows.map((slot, i) => (i === index ? { ...slot, [key]: value } : slot)));
  }

  function addWindow() {
    setSavedMessage('');
    setWindows([...windows, { weekday: 1, start: '09:00', end: '18:00' }]);
  }

  function removeWindow(index) {
    setSavedMessage('');
    setWindows(windows.filter((_, i) => i !== index));
  }

  async function handleSubmit(submitEvent) {
    submitEvent.preventDefault();
    setBusy(true);
    setError(null);
    try {
      const availability = await api('/availability', {
        method: 'PUT',
        body: { version, timezone: 'Asia/Seoul', windows },
      });
      setWindows(availability.windows);
      setVersion(availability.version);
      setSavedMessage('활동 시간을 저장했습니다.');
    } catch (saveError) {
      setError(saveError);
    } finally {
      setBusy(false);
    }
  }

  return (
    <section className="page page-narrow" aria-labelledby="availability-title">
      <h1 id="availability-title">기본 활동 시간</h1>
      <p className="muted">
        준비 일정을 자동 배치할 수 있는 요일·시간입니다(서울 시간). 비워 두면 자동 배치하지 않습니다.
        목표별 설정이 있으면 그 목표에는 이 설정 대신 목표별 설정이 쓰입니다.
      </p>

      {windows === null && !error && <p className="muted">불러오는 중…</p>}
      {windows !== null && (
        <form onSubmit={handleSubmit} className="form">
          {windows.length === 0 && <p className="muted">등록된 활동 시간이 없습니다.</p>}
          <ul className="slot-list">
            {windows.map((slot, index) => (
              <li key={index} className="slot-row">
                <label className="field">
                  <span>요일</span>
                  <select value={slot.weekday} onChange={(e) => updateWindow(index, 'weekday', Number(e.target.value))}>
                    {WEEKDAYS.map((day) => <option key={day.value} value={day.value}>{day.label}</option>)}
                  </select>
                </label>
                <label className="field">
                  <span>시작</span>
                  <select value={slot.start} onChange={(e) => updateWindow(index, 'start', e.target.value)}>
                    {START_OPTIONS.map((time) => <option key={time} value={time}>{time}</option>)}
                  </select>
                </label>
                <label className="field">
                  <span>종료</span>
                  <select value={slot.end} onChange={(e) => updateWindow(index, 'end', e.target.value)}>
                    {END_OPTIONS.map((time) => <option key={time} value={time}>{time}</option>)}
                  </select>
                </label>
                <button type="button" className="btn btn-small btn-danger" onClick={() => removeWindow(index)}>
                  삭제<span className="visually-hidden"> {index + 1}번째 활동 시간</span>
                </button>
              </li>
            ))}
          </ul>
          <ErrorMessage error={error} onReload={load} />
          <p className="text-success" role="status">{savedMessage}</p>
          <div className="form-actions">
            <button type="button" className="btn" onClick={addWindow}>시간대 추가</button>
            <button type="submit" className="btn btn-primary" disabled={busy}>활동 시간 저장</button>
          </div>
        </form>
      )}
      {windows === null && <ErrorMessage error={error} onReload={load} />}
    </section>
  );
}
