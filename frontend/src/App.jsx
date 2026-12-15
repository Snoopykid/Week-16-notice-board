import { useState } from 'react';
import WeekCalendar from './WeekCalendar.jsx';
import AiPanel from './AiPanel.jsx';
import GoalList from './GoalList.jsx';
import GoalDetail from './GoalDetail.jsx';
import GoalForm from './GoalForm.jsx';
import AvailabilitySettings from './AvailabilitySettings.jsx';
import SandboxPage from './sandbox/SandboxPage.jsx';

// 화면 전환 상태는 App이 소유한다. 화면이 다섯 개뿐이라 라우터를 추가하지 않았다.
// view: {name:'calendar'} | {name:'goals', offset} | {name:'goal', id, offset} | {name:'goal-new'} | {name:'goal-edit', id, offset} | {name:'settings'} | {name:'sandbox'}
// 상세·수정 화면도 목록 offset을 들고 다녀, 목록으로 돌아갈 때 원래 페이지로 복귀한다.
const NAV_ITEMS = [
  { name: 'calendar', label: '캘린더' },
  { name: 'goals', label: '목표' },
  { name: 'settings', label: '활동 시간' },
];

function navSection(viewName) {
  if (viewName.startsWith('goal')) return 'goals';
  return viewName;
}

export default function App() {
  const [view, setView] = useState({ name: 'calendar' });
  const current = navSection(view.name);
  // AI 패널에서 약속을 저장하면 올려서 캘린더가 다시 불러오게 한다.
  const [calendarRefresh, setCalendarRefresh] = useState(0);

  return (
    <div className="app">
      <a className="skip-link" href="#main">본문으로 건너뛰기</a>
      <header className="app-header">
        <span className="app-title">일정 관리</span>
        <nav aria-label="주 메뉴">
          <ul className="nav-list">
            {NAV_ITEMS.map((item) => (
              <li key={item.name}>
                <button
                  type="button"
                  className="nav-item"
                  aria-current={current === item.name ? 'page' : undefined}
                  onClick={() => setView({ name: item.name, offset: 0 })}
                >
                  {item.label}
                </button>
              </li>
            ))}
          </ul>
        </nav>
        {/* 개발자 모드는 서비스 메뉴와 구분해 오른쪽에 둔다. */}
        <button
          type="button"
          className="nav-item header-dev"
          aria-current={current === 'sandbox' ? 'page' : undefined}
          onClick={() => setView({ name: 'sandbox' })}
        >
          개발자 모드
        </button>
      </header>

      <main id="main" className={view.name === 'calendar' ? 'layout-calendar' : 'layout-page'}>
        {view.name === 'calendar' && (
          <>
            <WeekCalendar refreshKey={calendarRefresh} />
            <AiPanel onEventSaved={() => setCalendarRefresh((n) => n + 1)} />
          </>
        )}
        {view.name === 'goals' && (
          <GoalList
            offset={view.offset ?? 0}
            onChangeOffset={(offset) => setView({ name: 'goals', offset })}
            onOpen={(id) => setView({ name: 'goal', id, offset: view.offset ?? 0 })}
            onCreate={() => setView({ name: 'goal-new' })}
          />
        )}
        {view.name === 'goal' && (
          <GoalDetail
            key={view.id}
            goalId={view.id}
            onEdit={() => setView({ name: 'goal-edit', id: view.id, offset: view.offset })}
            onDeleted={() => setView({ name: 'goals', offset: 0 })}
            onBack={() => setView({ name: 'goals', offset: view.offset ?? 0 })}
          />
        )}
        {view.name === 'goal-new' && (
          <GoalForm
            onSaved={(goal) => setView({ name: 'goal', id: goal.id })}
            onCancel={() => setView({ name: 'goals', offset: 0 })}
          />
        )}
        {view.name === 'goal-edit' && (
          <GoalForm
            key={view.id}
            goalId={view.id}
            onSaved={(goal) => setView({ name: 'goal', id: goal.id, offset: view.offset })}
            onCancel={() => setView({ name: 'goal', id: view.id, offset: view.offset })}
          />
        )}
        {view.name === 'settings' && <AvailabilitySettings />}
        {view.name === 'sandbox' && <SandboxPage />}
      </main>
    </div>
  );
}
