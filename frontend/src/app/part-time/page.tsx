'use client';

import { useCallback, useEffect, useRef, useState, type PointerEvent as ReactPointerEvent } from 'react';
import { Alert } from '@/components/Alert';
import { Card } from '@/components/Card';
import { Loading } from '@/components/Loading';
import PageHeader from '@/components/ui/page-header';
import { Button } from '@/components/ui/button';
import { DEFAULT_START, dateFromPointTarget, dropWorkerOntoDate, shiftTimes, workersAvailableOnDate } from './calendar-actions';
import { API, CalendarData, DayEntry, Worker, apiError, canManagePartTime, downloadPartTimeExcel, downloadPartTimeWageLedger, hoursText, won } from './model';

const WEEKDAYS = ['월', '화', '수', '목', '금', '토', '일'];

interface WorkerDraft {
  id: number | null;
  name: string;
  residentId: string;
  phone: string;
  bankName: string;
  accountNumber: string;
  wage: string;
  leaving: boolean;
  excludeFromExcel: boolean;
  savedResidentId: string;
}

interface HourDraft {
  date: string;
  workerId: number;
  name: string;
  startTime: string;
  hours: string;
  existing: boolean;
}

interface DayAdd {
  date: string;
  workerId: string;
  startTime: string;
  hours: string;
}

interface DragSession {
  pointerId: number;
  workerId: number;
  name: string;
  startX: number;
  startY: number;
  x: number;
  y: number;
  moved: boolean;
}

export default function PartTimePage() {
  const now = new Date();
  const [allowed, setAllowed] = useState<boolean | null>(null);
  const [year, setYear] = useState(now.getFullYear());
  const [month, setMonth] = useState(now.getMonth() + 1);
  const [calendar, setCalendar] = useState<CalendarData | null>(null);
  const [workerDraft, setWorkerDraft] = useState<WorkerDraft | null>(null);
  const [recallOpen, setRecallOpen] = useState(false);
  const [hourDraft, setHourDraft] = useState<HourDraft | null>(null);
  const [dayAdd, setDayAdd] = useState<DayAdd | null>(null);
  const [hoverDate, setHoverDate] = useState<string | null>(null);
  const [dragName, setDragName] = useState<string | null>(null);
  const calendarRef = useRef<CalendarData | null>(null);
  const dragSession = useRef<DragSession | null>(null);
  const ghostRef = useRef<HTMLDivElement | null>(null);
  const hoverDateRef = useRef<string | null>(null);
  const dropWorkerRef = useRef<(date: string, workerId: number) => void>(() => {});
  const skipClickRef = useRef(false);
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [success, setSuccess] = useState<string | null>(null);

  const load = useCallback(async (nextYear: number, nextMonth: number) => {
    const token = localStorage.getItem('token') || '';
    setLoading(true);
    setError(null);
    const res = await fetch(`${API}/part-time/calendar?token=${encodeURIComponent(token)}&year=${nextYear}&month=${nextMonth}`);
    setLoading(false);
    if (!res.ok) {
      setError(await apiError(res));
      return;
    }
    setCalendar(await res.json());
  }, []);

  useEffect(() => {
    const allowedNow = canManagePartTime();
    setAllowed(allowedNow);
    if (allowedNow) load(year, month);
    else setLoading(false);
  }, [load, year, month]);

  useEffect(() => {
    function dateUnder(event: PointerEvent) {
      return dateFromPointTarget(document.elementFromPoint(event.clientX, event.clientY));
    }
    function move(event: PointerEvent) {
      const session = dragSession.current;
      if (!session || session.pointerId !== event.pointerId) return;
      const dx = event.clientX - session.startX;
      const dy = event.clientY - session.startY;
      if (!session.moved && dx * dx + dy * dy < 25) return;
      event.preventDefault();
      session.x = event.clientX;
      session.y = event.clientY;
      if (!session.moved) {
        session.moved = true;
        setDragName(session.name);
      }
      if (ghostRef.current) {
        ghostRef.current.style.transform = `translate(${event.clientX + 14}px, ${event.clientY + 14}px)`;
      }
      const date = dateUnder(event);
      if (date !== hoverDateRef.current) {
        hoverDateRef.current = date;
        setHoverDate(date);
      }
    }
    function end(event: PointerEvent) {
      const session = dragSession.current;
      if (!session || session.pointerId !== event.pointerId) return;
      const moved = session.moved;
      const workerId = session.workerId;
      dragSession.current = null;
      hoverDateRef.current = null;
      setHoverDate(null);
      setDragName(null);
      if (!moved) return;
      skipClickRef.current = true;
      const date = dateUnder(event);
      if (date) dropWorkerRef.current(date, workerId);
    }
    function swallowClick(event: MouseEvent) {
      if (!skipClickRef.current) return;
      skipClickRef.current = false;
      event.preventDefault();
      event.stopPropagation();
    }
    window.addEventListener('pointermove', move, { capture: true, passive: false });
    window.addEventListener('pointerup', end, { capture: true });
    window.addEventListener('pointercancel', end, { capture: true });
    window.addEventListener('click', swallowClick, true);
    return () => {
      window.removeEventListener('pointermove', move, { capture: true } as EventListenerOptions);
      window.removeEventListener('pointerup', end, { capture: true } as EventListenerOptions);
      window.removeEventListener('pointercancel', end, { capture: true } as EventListenerOptions);
      window.removeEventListener('click', swallowClick, true);
    };
  }, []);

  function shiftMonth(delta: number) {
    const next = new Date(year, month - 1 + delta, 1);
    setYear(next.getFullYear());
    setMonth(next.getMonth() + 1);
  }

  function openRegister() {
    setWorkerDraft({
      id: null,
      name: '',
      residentId: '',
      phone: '',
      bankName: '',
      accountNumber: '',
      wage: String(calendar?.minimum_wage || ''),
      leaving: false,
      excludeFromExcel: false,
      savedResidentId: '',
    });
  }

  function openEdit(worker: Worker) {
    setWorkerDraft({
      id: worker.id,
      name: worker.name,
      residentId: '',
      phone: worker.phone || '',
      bankName: worker.bank_name || '',
      accountNumber: worker.account_number || '',
      wage: String(worker.hourly_wage),
      leaving: false,
      excludeFromExcel: Boolean(worker.exclude_from_excel),
      savedResidentId: worker.resident_id || '',
    });
  }

  async function saveWorker() {
    if (!workerDraft) return;
    const token = localStorage.getItem('token') || '';
    setBusy(true);
    setError(null);
    setSuccess(null);
    const creating = workerDraft.id === null;
    const body: Record<string, string | number | boolean> = {
      name: workerDraft.name,
      hourly_wage: Number(workerDraft.wage || 0),
      phone: workerDraft.phone.trim(),
      bank_name: workerDraft.bankName.trim(),
      account_number: workerDraft.accountNumber.trim(),
      exclude_from_excel: workerDraft.excludeFromExcel,
    };
    if (creating || workerDraft.residentId.trim()) body.resident_id = workerDraft.residentId.trim();
    const res = await fetch(
      `${API}/part-time/workers${creating ? '' : `/${workerDraft.id}`}?token=${encodeURIComponent(token)}`,
      { method: creating ? 'POST' : 'PUT', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) },
    );
    setBusy(false);
    if (!res.ok) {
      setError(await apiError(res));
      return;
    }
    setWorkerDraft(null);
    setSuccess(creating ? '알바를 등록했습니다.' : '알바 정보를 저장했습니다.');
    await load(year, month);
  }

  async function setActive(workerId: number, active: boolean, name: string) {
    const token = localStorage.getItem('token') || '';
    setBusy(true);
    setError(null);
    setSuccess(null);
    const res = await fetch(`${API}/part-time/workers/${workerId}?token=${encodeURIComponent(token)}`, {
      method: 'PUT',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ active }),
    });
    setBusy(false);
    if (!res.ok) {
      setError(await apiError(res));
      return;
    }
    setWorkerDraft(null);
    setSuccess(active ? `${name} 님을 다시 불러왔습니다.` : `${name} 님을 그만둔 알바로 옮겼습니다. 다시 불러오기에서 되돌릴 수 있습니다.`);
    await load(year, month);
  }

  async function setExcelExcluded(workerId: number, excluded: boolean, name: string) {
    const token = localStorage.getItem('token') || '';
    setBusy(true);
    setError(null);
    setSuccess(null);
    const res = await fetch(`${API}/part-time/workers/${workerId}?token=${encodeURIComponent(token)}`, {
      method: 'PUT',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ exclude_from_excel: excluded }),
    });
    setBusy(false);
    if (!res.ok) {
      setError(await apiError(res));
      return;
    }
    setSuccess(excluded ? `${name} 님을 노무사 엑셀에서 뺐고 주휴수당은 없습니다.` : `${name} 님을 노무사 엑셀에 다시 넣었습니다. 주휴수당이 다시 계산됩니다.`);
    await load(year, month);
  }

  function dropWorker(date: string, workerId: number) {
    const data = calendarRef.current;
    if (!data) return;
    const outcome = dropWorkerOntoDate(data.workers, data.days[date] || [], workerId);
    if (outcome.kind === 'ignore') return;
    if (outcome.kind === 'duplicate') {
      setSuccess(null);
      setError(`${outcome.name} 님은 이 날짜에 이미 들어가 있습니다.`);
      return;
    }
    setError(null);
    setDayAdd(null);
    setHourDraft({ date, workerId: outcome.workerId, name: outcome.name, startTime: DEFAULT_START, hours: '', existing: false });
  }
  dropWorkerRef.current = dropWorker;

  function beginDrag(event: ReactPointerEvent<HTMLDivElement>, worker: Worker) {
    if (event.button !== 0) return;
    event.preventDefault();
    event.stopPropagation();
    try {
      event.currentTarget.setPointerCapture(event.pointerId);
    } catch {
      /* capture는 브라우저가 막으면 창 리스너로 이어 간다 */
    }
    dragSession.current = {
      pointerId: event.pointerId,
      workerId: worker.id,
      name: worker.name,
      startX: event.clientX,
      startY: event.clientY,
      x: event.clientX,
      y: event.clientY,
      moved: false,
    };
  }

  function openDayAdd(date: string) {
    const data = calendarRef.current;
    if (!data) return;
    const available = workersAvailableOnDate(data.workers, data.days[date] || []);
    setHourDraft(null);
    setDayAdd({ date, workerId: available[0] ? String(available[0].id) : '', startTime: DEFAULT_START, hours: '' });
  }

  function editHours(date: string, entry: DayEntry) {
    setHourDraft({
      date,
      workerId: entry.worker_id,
      name: entry.name,
      startTime: entry.start_time || DEFAULT_START,
      hours: hoursText(entry.hours),
      existing: true,
    });
  }

  async function saveHours(remove: boolean) {
    if (!hourDraft) return;
    const hours = remove ? 0 : Number(hourDraft.hours || 0);
    if (!remove && hours <= 0) {
      setError('근무시간을 입력하세요.');
      return;
    }
    if (!remove && !hourDraft.startTime) {
      setError('시작시간을 입력하세요.');
      return;
    }
    const token = localStorage.getItem('token') || '';
    setBusy(true);
    setError(null);
    setSuccess(null);
    const res = await fetch(`${API}/part-time/days?token=${encodeURIComponent(token)}`, {
      method: 'PUT',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        work_date: hourDraft.date,
        entries: [{ worker_id: hourDraft.workerId, hours, start_time: hourDraft.startTime }],
      }),
    });
    setBusy(false);
    if (!res.ok) {
      setError(await apiError(res));
      return;
    }
    setCalendar(await res.json());
    setHourDraft(null);
    setDayAdd(null);
    const shift = !remove ? shiftTimes(hourDraft.startTime, hours) : null;
    setSuccess(remove ? `${hourDraft.date}에서 ${hourDraft.name}을 뺐습니다.` : `${hourDraft.date} ${hourDraft.name} ${shift?.label || ''} ${hoursText(hours)}시간을 기록했습니다.`);
  }

  async function saveDayAdd() {
    if (!dayAdd) return;
    const data = calendarRef.current;
    const worker = data?.workers.find((item) => item.id === Number(dayAdd.workerId));
    if (!worker) {
      setError('알바를 선택하세요.');
      return;
    }
    const hours = Number(dayAdd.hours || 0);
    if (hours <= 0) {
      setError('근무시간을 입력하세요.');
      return;
    }
    if (!dayAdd.startTime) {
      setError('시작시간을 입력하세요.');
      return;
    }
    const exists = (data?.days[dayAdd.date] || []).some((item) => item.worker_id === worker.id);
    if (exists) {
      setError(`${worker.name} 님은 이 날짜에 이미 들어가 있습니다.`);
      return;
    }
    const token = localStorage.getItem('token') || '';
    setBusy(true);
    setError(null);
    setSuccess(null);
    const res = await fetch(`${API}/part-time/days?token=${encodeURIComponent(token)}`, {
      method: 'PUT',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        work_date: dayAdd.date,
        entries: [{ worker_id: worker.id, hours, start_time: dayAdd.startTime }],
      }),
    });
    setBusy(false);
    if (!res.ok) {
      setError(await apiError(res));
      return;
    }
    setCalendar(await res.json());
    setDayAdd(null);
    const shift = shiftTimes(dayAdd.startTime, hours);
    setSuccess(`${dayAdd.date} ${worker.name} ${shift?.label || ''} ${hoursText(hours)}시간을 기록했습니다.`);
  }

  if (allowed === null) return <Loading text="불러오는 중..." />;
  if (!allowed) {
    return (
      <div>
        <PageHeader title="관리대장" subtitle="아르바이트" />
        <Alert type="error" message="아르바이트 관리 권한이 필요합니다." />
      </div>
    );
  }

  const minimum = calendar?.minimum_wage || 0;
  const first = new Date(year, month - 1, 1);
  const daysInMonth = new Date(year, month, 0).getDate();
  const leading = (first.getDay() + 6) % 7;
  const cells: (number | null)[] = [...Array(leading).fill(null), ...Array.from({ length: daysInMonth }, (_, index) => index + 1)];
  while (cells.length % 7 !== 0) cells.push(null);
  const today = new Date();
  const holidayBySunday = new Map((calendar?.weeks || []).map((week) => [week.sunday, week.workers.filter((person) => person.weekly_holiday_pay > 0)]));
  calendarRef.current = calendar;
  const activeWorkers = (calendar?.workers || []).filter((worker) => worker.active);
  const inactiveWorkers = (calendar?.workers || []).filter((worker) => !worker.active);
  const dayAddWorkers = dayAdd
    ? workersAvailableOnDate(calendar?.workers || [], calendar?.days[dayAdd.date] || [])
    : [];

  return (
    <div>
      <PageHeader
        title="관리대장"
        subtitle="알바 이름을 날짜로 끌어다 놓거나, 날짜를 눌러 알바를 추가합니다. 같은 알바는 같은 날에 한 번만 들어갑니다."
        actions={(
          <div style={{ display: 'flex', gap: '0.5rem' }}>
            <Button type="button" variant="secondary" onClick={() => setRecallOpen(true)}>
              그만둔 알바 다시 불러오기{inactiveWorkers.length > 0 ? ` (${inactiveWorkers.length})` : ''}
            </Button>
            <Button type="button" variant="primary" onClick={openRegister}>알바 등록</Button>
          </div>
        )}
      />
      {error && <Alert type="error" message={error} onClose={() => setError(null)} />}
      {success && <Alert type="success" message={success} onClose={() => setSuccess(null)} />}

      <Card title="등록된 알바" style={{ marginBottom: '1rem' }}>
        {loading && !calendar ? <Loading text="불러오는 중..." /> : activeWorkers.length === 0 ? (
          <p style={{ margin: 0, color: '#6b7280' }}>근무 중인 알바가 없습니다. 알바 등록으로 추가하세요.</p>
        ) : (
          <div style={{ display: 'flex', gap: '0.5rem', flexWrap: 'wrap' }}>
            {activeWorkers.map((worker) => (
              <div key={worker.id} style={{ display: 'flex', alignItems: 'center', gap: '0.35rem', border: '1px solid #d1d5db', borderRadius: 8, padding: '0.35rem 0.45rem', background: 'white' }}>
                <div
                  onPointerDown={(event) => beginDrag(event, worker)}
                  style={{ cursor: 'grab', touchAction: 'none', userSelect: 'none', fontSize: '0.9rem' }}
                  title="달력 날짜로 끌어다 놓으세요"
                >
                  <strong>{worker.name}</strong>
                  <span style={{ marginLeft: 6, color: '#374151', fontSize: '0.75rem' }}>{won(worker.hourly_wage)}</span>
                </div>
                <Button type="button" variant="ghost" onClick={() => openEdit(worker)}>수정</Button>
                {worker.exclude_from_excel && (
                  <Button type="button" variant="secondary" disabled={busy} onClick={() => setExcelExcluded(worker.id, false, worker.name)}>엑셀에 다시 넣기</Button>
                )}
              </div>
            ))}
          </div>
        )}
      </Card>

      <Card title="근무 달력">
        <div style={{ display: 'flex', gap: '0.5rem', alignItems: 'center', marginBottom: '0.75rem', flexWrap: 'wrap' }}>
          <Button type="button" variant="secondary" onClick={() => shiftMonth(-1)}>이전 달</Button>
          <strong>{year}년 {month}월</strong>
          <Button type="button" variant="secondary" onClick={() => shiftMonth(1)}>다음 달</Button>
          <Button type="button" variant="secondary" disabled={busy} onClick={async () => {
            setBusy(true);
            setError(null);
            try {
              await downloadPartTimeExcel(year, month);
            } catch (caught) {
              setError(caught instanceof Error ? caught.message : '엑셀을 받지 못했습니다.');
            }
            setBusy(false);
          }}>노무사 근무시간</Button>
          <Button type="button" variant="secondary" disabled={busy} onClick={async () => {
            setBusy(true);
            setError(null);
            try {
              await downloadPartTimeWageLedger(year, month);
            } catch (caught) {
              setError(caught instanceof Error ? caught.message : '엑셀을 받지 못했습니다.');
            }
            setBusy(false);
          }}>노무사 잡급대장</Button>
        </div>
        <p style={{ margin: '0 0 0.75rem', color: '#6b7280', fontSize: '0.85rem' }}>
          날짜를 누르면 그 날 알바를 추가합니다. 등록된 알바 이름을 끌어다 놓아도 됩니다. 이미 들어간 이름을 누르면 시간을 고치거나 뺄 수 있습니다. 세금은 근무 기간과 한 주 시간으로 계산합니다. 근무시간 엑셀은 이름, 주민번호, 근무일, 근무시간, 주휴시간, 시급, 총지급액만 담습니다. 잡급대장은 날짜칸에 근무를 표시하는 기존 양식입니다.
        </p>
        {loading || !calendar ? <Loading text="불러오는 중..." /> : (
          <div style={{ border: '1px solid #dee2e6', borderRadius: 8, overflow: 'hidden' }}>
            <div style={{ display: 'grid', gridTemplateColumns: 'repeat(7, 1fr)', background: '#f8f9fa' }}>
              {WEEKDAYS.map((label, index) => (
                <div key={label} style={{
                  padding: '0.45rem', textAlign: 'center', fontWeight: 600, fontSize: '0.8rem',
                  color: index === 6 ? '#dc3545' : '#495057',
                  borderRight: index < 6 ? '1px solid #dee2e6' : 'none',
                }}>{label}</div>
              ))}
            </div>
            <div style={{ display: 'grid', gridTemplateColumns: 'repeat(7, 1fr)' }}>
              {cells.map((day, index) => {
                const date = day ? `${year}-${String(month).padStart(2, '0')}-${String(day).padStart(2, '0')}` : '';
                const entries = day && calendar.days[date] ? calendar.days[date] : [];
                const holidays = day ? holidayBySunday.get(date) || [] : [];
                const publicHoliday = day ? calendar.holidays?.[date] || '' : '';
                const dayPay = entries.reduce((sum, entry) => sum + entry.pay, 0) + holidays.reduce((sum, person) => sum + person.weekly_holiday_pay, 0);
                const isToday = day === today.getDate() && month === today.getMonth() + 1 && year === today.getFullYear();
                return (
                  <div
                    key={index}
                    data-date={date || undefined}
                    onClick={() => { if (day) openDayAdd(date); }}
                    style={{
                      minHeight: 124,
                      padding: '0.35rem',
                      borderTop: '1px solid #dee2e6',
                      borderRight: index % 7 < 6 ? '1px solid #dee2e6' : 'none',
                      background: !day ? '#fafafa' : publicHoliday ? '#fff9e6' : index % 7 === 6 ? '#fff8f8' : 'white',
                      outline: day && hoverDate === date ? '2px solid #0d6efd' : undefined,
                      cursor: day ? 'pointer' : 'default',
                    }}
                  >
                    {day && (
                      <>
                        <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
                          <div style={{
                            fontSize: '0.8rem', fontWeight: isToday ? 700 : 500,
                            color: isToday ? 'white' : index % 7 === 6 ? '#dc3545' : '#212529',
                            background: isToday ? '#0d6efd' : 'transparent',
                            borderRadius: 11, width: 22, height: 22,
                            display: 'flex', alignItems: 'center', justifyContent: 'center',
                          }}>{day}</div>
                          <span style={{ fontSize: '0.68rem', color: '#2563eb' }}>추가</span>
                        </div>
                        {publicHoliday && (
                          <div style={{ fontSize: '0.68rem', color: '#856404', fontWeight: 700, marginTop: 2, lineHeight: 1.2 }}>
                            {publicHoliday}
                          </div>
                        )}
                        {entries.map((entry) => (
                          <button
                            key={entry.worker_id}
                            type="button"
                            onClick={(event) => { event.stopPropagation(); editHours(date, entry); }}
                            style={{
                              display: 'block', width: '100%', textAlign: 'left', marginTop: 3,
                              border: 0, background: '#e7f1ff',
                              color: '#1e3a8a',
                              borderRadius: 4, padding: '2px 4px', font: 'inherit', fontSize: '0.72rem', cursor: 'pointer',
                            }}
                          >
                            {entry.name} {hoursText(entry.hours)}시간
                            {entry.shift_label ? <div>{entry.shift_label}</div> : null}
                            <div>{won(entry.pay)}</div>
                          </button>
                        ))}
                        {holidays.map((person) => (
                          <div key={`h-${person.worker_id}`} style={{ fontSize: '0.68rem', marginTop: 3, color: '#9a3412' }}>
                            {person.name} 주휴 {won(person.weekly_holiday_pay)}
                          </div>
                        ))}
                        {dayPay > 0 && <div style={{ marginTop: 4, fontSize: '0.72rem', fontWeight: 700 }}>일계 {won(dayPay)}</div>}
                      </>
                    )}
                  </div>
                );
              })}
            </div>
          </div>
        )}
      </Card>

      {workerDraft && (
        <div className="data-modal-backdrop" onClick={() => setWorkerDraft(null)}>
          <div className="data-modal" style={{ maxWidth: 480 }} role="dialog" aria-modal="true" onClick={(event) => event.stopPropagation()}>
            <div className="data-modal-head">
              <h2>{workerDraft.id === null ? '알바 등록' : '알바 수정'}</h2>
              <Button type="button" variant="ghost" onClick={() => setWorkerDraft(null)}>닫기</Button>
            </div>
            <div className="data-modal-body">
              <div className="data-form-grid">
                <label className="ops-label">
                  이름
                  <input className="ui-control" value={workerDraft.name} onChange={(event) => setWorkerDraft({ ...workerDraft, name: event.target.value })} />
                </label>
                <label className="ops-label">
                  전화번호
                  <input
                    className="ui-control"
                    placeholder="010-0000-0000"
                    value={workerDraft.phone}
                    onChange={(event) => setWorkerDraft({ ...workerDraft, phone: event.target.value })}
                  />
                </label>
                <label className="ops-label">
                  주민번호
                  <input
                    className="ui-control"
                    placeholder={workerDraft.id === null ? '900101-1234567' : '바꿀 때만 입력'}
                    value={workerDraft.residentId}
                    onChange={(event) => setWorkerDraft({ ...workerDraft, residentId: event.target.value })}
                  />
                </label>
                {workerDraft.id !== null && !workerDraft.residentId && (
                  <p style={{ margin: 0, color: '#6b7280', fontSize: '0.8rem' }}>
                    저장된 주민번호 {workerDraft.savedResidentId || '없음'}. 바꿀 때만 13자리를 다시 적습니다.
                  </p>
                )}
                <label className="ops-label">
                  시급
                  <input className="ui-control" type="number" min={1} value={workerDraft.wage} onChange={(event) => setWorkerDraft({ ...workerDraft, wage: event.target.value })} />
                </label>
                <label className="ops-label">
                  은행
                  <input
                    className="ui-control"
                    placeholder="농협"
                    value={workerDraft.bankName}
                    onChange={(event) => setWorkerDraft({ ...workerDraft, bankName: event.target.value })}
                  />
                </label>
                <label className="ops-label">
                  계좌번호
                  <input
                    className="ui-control"
                    placeholder="000-0000-0000"
                    value={workerDraft.accountNumber}
                    onChange={(event) => setWorkerDraft({ ...workerDraft, accountNumber: event.target.value })}
                  />
                </label>
              </div>
              <p style={{ margin: '0.75rem 0 0', color: '#6b7280', fontSize: '0.85rem' }}>
                {year}년 최저시급은 {won(minimum)}입니다. 주 14시간 이상이면 주휴수당이 있습니다. 주 15시간 미만이고 3개월 미만이면 회사는 산재보험만 내고, 3개월이 넘으면 고용보험이 붙습니다. 주 15시간 이상이면 일용근로 또는 일반 근로로 계산합니다.
              </p>
              {Number(workerDraft.wage || 0) > 0 && Number(workerDraft.wage) < minimum && (
                <p style={{ margin: '0.35rem 0 0', color: '#92400e', fontSize: '0.85rem' }}>입력한 시급이 {year}년 최저시급보다 낮습니다.</p>
              )}
              <label style={{ display: 'flex', alignItems: 'center', gap: 8, marginTop: '0.85rem', fontSize: '0.92rem' }}>
                <input
                  type="checkbox"
                  checked={workerDraft.excludeFromExcel}
                  onChange={(event) => setWorkerDraft({ ...workerDraft, excludeFromExcel: event.target.checked })}
                />
                엑셀파일 저장에서 빼기
              </label>
              <p style={{ margin: '0.35rem 0 0', color: '#6b7280', fontSize: '0.85rem' }}>
                체크한 알바는 노무사 전달용 엑셀에서 빠지고 주휴수당도 없습니다. 근무한 시간 수당은 그대로입니다.
              </p>
              {workerDraft.leaving && (
                <p style={{ margin: '0.75rem 0 0', color: '#92400e' }}>그만둔 알바는 달력에 새로 올릴 수 없습니다. 그달에 일한 기록은 노무사 엑셀에 남고, 다시 불러오기에서 되돌릴 수 있습니다.</p>
              )}
            </div>
            <div className="data-modal-foot">
              {workerDraft.id !== null && !workerDraft.leaving && (
                <Button type="button" variant="ghost" disabled={busy} onClick={() => setWorkerDraft({ ...workerDraft, leaving: true })}>그만둠</Button>
              )}
              {workerDraft.leaving && (
                <Button type="button" variant="danger" disabled={busy} onClick={() => workerDraft.id !== null && setActive(workerDraft.id, false, workerDraft.name)}>그만둠 확인</Button>
              )}
              <Button type="button" variant="primary" disabled={busy} onClick={saveWorker}>저장</Button>
            </div>
          </div>
        </div>
      )}

      {recallOpen && (
        <div className="data-modal-backdrop" onClick={() => setRecallOpen(false)}>
          <div className="data-modal" style={{ maxWidth: 520 }} role="dialog" aria-modal="true" onClick={(event) => event.stopPropagation()}>
            <div className="data-modal-head">
              <h2>그만둔 알바 다시 불러오기</h2>
              <Button type="button" variant="ghost" onClick={() => setRecallOpen(false)}>닫기</Button>
            </div>
            <div className="data-modal-body">
              {inactiveWorkers.length === 0 ? (
                <p style={{ margin: 0, color: '#6b7280' }}>그만둔 알바가 없습니다.</p>
              ) : (
                <div style={{ display: 'flex', flexDirection: 'column', gap: '0.5rem' }}>
                  {inactiveWorkers.map((worker) => (
                    <div key={worker.id} style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', gap: '0.75rem', border: '1px solid #e5e7eb', borderRadius: 8, padding: '0.6rem 0.75rem' }}>
                      <div>
                        <strong>{worker.name}</strong>
                        <div style={{ color: '#6b7280', fontSize: '0.8rem' }}>시급 {won(worker.hourly_wage)}</div>
                      </div>
                      <Button type="button" variant="primary" disabled={busy} onClick={() => setActive(worker.id, true, worker.name)}>다시 불러오기</Button>
                    </div>
                  ))}
                </div>
              )}
              <p style={{ margin: '0.75rem 0 0', color: '#6b7280', fontSize: '0.85rem' }}>다시 불러오면 달력에 근무를 올릴 수 있습니다. 지난 근무 기록은 그대로입니다.</p>
            </div>
          </div>
        </div>
      )}

      {dayAdd && (
        <div className="data-modal-backdrop" onClick={() => setDayAdd(null)}>
          <div className="data-modal" style={{ maxWidth: 420 }} role="dialog" aria-modal="true" onClick={(event) => event.stopPropagation()}>
            <div className="data-modal-head">
              <h2>{dayAdd.date} 알바 추가</h2>
              <Button type="button" variant="ghost" onClick={() => setDayAdd(null)}>닫기</Button>
            </div>
            <div className="data-modal-body">
              {dayAddWorkers.length === 0 ? (
                <p style={{ margin: 0, color: '#6b7280' }}>이 날짜에 추가할 알바가 없습니다.</p>
              ) : (
                <>
                  <label className="ops-label">
                    알바
                    <select className="ui-control" value={dayAdd.workerId} onChange={(event) => setDayAdd({ ...dayAdd, workerId: event.target.value })}>
                      {dayAddWorkers.map((worker) => (
                        <option key={worker.id} value={worker.id}>{worker.name} · {won(worker.hourly_wage)}</option>
                      ))}
                    </select>
                  </label>
                  <label className="ops-label" style={{ marginTop: '0.75rem' }}>
                    시작시간
                    <input
                      className="ui-control"
                      type="time"
                      value={dayAdd.startTime}
                      onChange={(event) => setDayAdd({ ...dayAdd, startTime: event.target.value })}
                    />
                  </label>
                  <label className="ops-label" style={{ marginTop: '0.75rem' }}>
                    근무시간
                    <input
                      className="ui-control"
                      type="number"
                      min={0.5}
                      max={24}
                      step={0.5}
                      autoFocus
                      value={dayAdd.hours}
                      onChange={(event) => setDayAdd({ ...dayAdd, hours: event.target.value })}
                    />
                  </label>
                  <p style={{ margin: '0.7rem 0 0', color: '#6b7280', fontSize: '0.85rem' }}>
                    마감시간 {Number(dayAdd.hours || 0) > 0 ? (shiftTimes(dayAdd.startTime, Number(dayAdd.hours))?.label.split('~')[1] || '—') : '—'} · 근무시간을 적으면 자동입니다.
                  </p>
                </>
              )}
            </div>
            <div className="data-modal-foot">
              <Button type="button" variant="primary" disabled={busy || dayAddWorkers.length === 0} onClick={saveDayAdd}>기록</Button>
            </div>
          </div>
        </div>
      )}

      {dragName && (
        <div
          ref={(node) => {
            ghostRef.current = node;
            const session = dragSession.current;
            if (node && session) node.style.transform = `translate(${session.x + 14}px, ${session.y + 14}px)`;
          }}
          style={{
            position: 'fixed', left: 0, top: 0, zIndex: 3000, pointerEvents: 'none',
            background: '#111827', color: 'white', borderRadius: 8, padding: '0.35rem 0.6rem', fontSize: '0.85rem',
          }}
        >{dragName}</div>
      )}

      {hourDraft && (
        <div className="data-modal-backdrop" onClick={() => setHourDraft(null)}>
          <div className="data-modal" style={{ maxWidth: 420 }} role="dialog" aria-modal="true" onClick={(event) => event.stopPropagation()}>
            <div className="data-modal-head">
              <h2>{hourDraft.date} {hourDraft.name}</h2>
              <Button type="button" variant="ghost" onClick={() => setHourDraft(null)}>닫기</Button>
            </div>
            <div className="data-modal-body">
              <label className="ops-label">
                시작시간
                <input
                  className="ui-control"
                  type="time"
                  value={hourDraft.startTime}
                  onChange={(event) => setHourDraft({ ...hourDraft, startTime: event.target.value })}
                />
              </label>
              <label className="ops-label" style={{ marginTop: '0.75rem' }}>
                근무시간
                <input
                  className="ui-control"
                  type="number"
                  min={0.5}
                  max={24}
                  step={0.5}
                  autoFocus
                  value={hourDraft.hours}
                  onChange={(event) => setHourDraft({ ...hourDraft, hours: event.target.value })}
                />
              </label>
              <p style={{ margin: '0.7rem 0 0', color: '#6b7280', fontSize: '0.85rem' }}>
                마감시간 {Number(hourDraft.hours || 0) > 0 ? (shiftTimes(hourDraft.startTime, Number(hourDraft.hours))?.label.split('~')[1] || '—') : '—'} · 근무시간을 적으면 자동입니다. 같은 알바를 같은 날에 다시 올리면 추가되지 않습니다.
              </p>
            </div>
            <div className="data-modal-foot">
              {hourDraft.existing && (
                <Button type="button" variant="danger" disabled={busy} onClick={() => saveHours(true)}>이 날에서 빼기</Button>
              )}
              <Button type="button" variant="primary" disabled={busy} onClick={() => saveHours(false)}>기록</Button>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
