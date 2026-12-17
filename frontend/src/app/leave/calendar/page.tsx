'use client';

import { useState, useEffect, useCallback } from 'react';
import { Button } from '@/components/ui/button';
import PageHeader from '@/components/ui/page-header';
const API_URL = process.env.NEXT_PUBLIC_API_URL || 'http://localhost:8000';

interface CalendarLeaver {
  request_id: number;
  user_id: number;
  nickname: string;
  department: string;
  position: string;
  leave_type: string;
  hours: number;
  status: 'approved' | 'pending' | 'cancel_requested';
  start_date: string;
  end_date: string;
}

interface LeaveStaff {
  user_id: number;
  nickname: string;
  department: string;
}

interface CalendarData {
  year: number;
  month: number;
  is_admin?: boolean;
  days: Record<string, CalendarLeaver[]>;
  holidays: Record<string, string>;
  staff?: LeaveStaff[];
}

const LEAVE_TYPES = ['연차', '반차(오전)', '반차(오후)'];

const DEPT_COLORS: Record<string, string> = {
  '패션팀': '#0d6efd',
  '뷰티팀': '#9c27b0',
  '인사': '#198754',
};

function LeaveCalendar({
  year, month, calendarData, isAdmin,   confirmingId, hoverDate, onConfirm, onPickDay, onEdit, setHoverDate,
}: {
  year: number;
  month: number;
  calendarData: CalendarData | null;
  isAdmin: boolean;
  confirmingId: number | null;
  hoverDate: string;
  onConfirm: (requestId: number) => void;
  onPickDay: (date: string, userId?: number) => void;
  onEdit: (leaver: CalendarLeaver) => void;
  setHoverDate: (date: string) => void;
}) {

  if (!calendarData) return <div style={{ padding: '2rem', textAlign: 'center', color: '#6c757d' }}>달력 데이터를 불러오는 중...</div>;

  const firstDay = new Date(year, month - 1, 1).getDay();
  const daysInMonth = new Date(year, month, 0).getDate();
  const WEEKDAYS = ['일', '월', '화', '수', '목', '금', '토'];

  const cells: (number | null)[] = [
    ...Array(firstDay).fill(null),
    ...Array.from({ length: daysInMonth }, (_, i) => i + 1),
  ];
  while (cells.length % 7 !== 0) cells.push(null);

  const today = new Date();
  const isCurrentMonth = today.getFullYear() === year && today.getMonth() + 1 === month;

  return (
    <div>
      {/* 범례 */}
      <div style={{ display: 'flex', gap: '1rem', flexWrap: 'wrap', marginBottom: '1rem', fontSize: '0.8rem', alignItems: 'center' }}>
        {Object.entries(DEPT_COLORS).map(([dept, color]) => (
          <div key={dept} style={{ display: 'flex', alignItems: 'center', gap: '4px' }}>
            <div style={{ width: 10, height: 10, borderRadius: '50%', backgroundColor: color }} />
            <span>{dept}</span>
          </div>
        ))}
        <div style={{ display: 'flex', alignItems: 'center', gap: '4px' }}>
          <div style={{ width: 10, height: 10, borderRadius: '50%', backgroundColor: '#fd7e14' }} />
          <span>기타</span>
        </div>
        <div style={{ display: 'flex', alignItems: 'center', gap: '4px' }}>
          <div style={{ width: 10, height: 10, borderRadius: 2, backgroundColor: '#fff3cd', border: '1px solid #ffc107' }} />
          <span>공휴일</span>
        </div>
        <div style={{ display: 'flex', alignItems: 'center', gap: '4px' }}>
          <div style={{ width: 26, height: 10, borderRadius: 2, border: '1.5px dashed #adb5bd', backgroundColor: '#f8f9fa' }} />
          <span style={{ color: '#6c757d' }}>결재중</span>
        </div>
      </div>

      {/* 달력 그리드 */}
      <div style={{ border: '1px solid #dee2e6', borderRadius: '8px', overflow: 'hidden' }}>
        <div style={{ display: 'grid', gridTemplateColumns: 'repeat(7, 1fr)', backgroundColor: '#f8f9fa' }}>
          {WEEKDAYS.map((w, i) => (
            <div key={w} style={{
              padding: '0.5rem', textAlign: 'center', fontWeight: 600, fontSize: '0.8rem',
              color: i === 0 ? '#dc3545' : i === 6 ? '#0d6efd' : '#495057',
              borderRight: i < 6 ? '1px solid #dee2e6' : 'none',
              borderBottom: '1px solid #dee2e6',
            }}>
              {w}
            </div>
          ))}
        </div>

        <div style={{ display: 'grid', gridTemplateColumns: 'repeat(7, 1fr)' }}>
          {cells.map((day, idx) => {
            const col = idx % 7;
            const dateStr = day ? `${year}-${String(month).padStart(2, '0')}-${String(day).padStart(2, '0')}` : '';
            const leavers = day && calendarData.days[dateStr] ? calendarData.days[dateStr] : [];
            const holidayName = day && calendarData.holidays[dateStr];
            const isToday = isCurrentMonth && day === today.getDate();
            const isWeekend = col === 0 || col === 6;

            const pendingLeavers = leavers.filter((leaver) => leaver.status === 'pending');
            const otherLeavers = leavers.filter((leaver) => leaver.status !== 'pending');
            const visibleOthers = otherLeavers.slice(0, 3);
            const hiddenCount = otherLeavers.length - visibleOthers.length;

            return (
              <div key={idx}
                data-date={dateStr || undefined}
                onClick={() => { if (day && isAdmin && !holidayName && !isWeekend) onPickDay(dateStr); }}
                onDragOver={(event) => { if (day && isAdmin) { event.preventDefault(); if (hoverDate !== dateStr) setHoverDate(dateStr); } }}
                onDrop={(event) => {
                  if (!day || !isAdmin || holidayName || isWeekend) return;
                  event.preventDefault();
                  const userId = Number(event.dataTransfer.getData('user-id') || 0);
                  onPickDay(dateStr, userId || undefined);
                }}
                style={{
                  minHeight: '90px',
                  padding: '0.4rem',
                  borderRight: col < 6 ? '1px solid #dee2e6' : 'none',
                  borderBottom: idx < cells.length - 7 ? '1px solid #dee2e6' : 'none',
                  backgroundColor: !day ? '#fafafa' : holidayName ? '#fff9e6' : isWeekend ? '#fafafa' : 'white',
                  outline: day && hoverDate === dateStr ? '2px solid #0d6efd' : undefined,
                  position: 'relative',
                  cursor: day && isAdmin && !holidayName && !isWeekend ? 'pointer' : 'default',
                }}>
                {day && (
                  <>
                    <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'flex-start', marginBottom: '0.25rem' }}>
                      <span style={{
                        fontSize: '0.8rem', fontWeight: isToday ? 700 : 400,
                        color: isToday ? 'white' : col === 0 ? '#dc3545' : col === 6 ? '#0d6efd' : '#212529',
                        backgroundColor: isToday ? '#0d6efd' : 'transparent',
                        borderRadius: isToday ? '50%' : 0,
                        width: isToday ? '22px' : 'auto',
                        height: isToday ? '22px' : 'auto',
                        display: 'flex', alignItems: 'center', justifyContent: 'center',
                        lineHeight: 1,
                      } as React.CSSProperties}>
                        {day}
                      </span>
                      {isAdmin && !holidayName && !isWeekend && (
                        <button
                          type="button"
                          onClick={(event) => {
                            event.stopPropagation();
                            onPickDay(dateStr);
                          }}
                          style={{
                            border: 0,
                            background: 'transparent',
                            padding: 0,
                            fontSize: '0.75rem',
                            fontWeight: 700,
                            color: '#2563eb',
                            cursor: 'pointer',
                          }}
                        >
                          추가
                        </button>
                      )}
                      {leavers.length > 0 && (
                        <span style={{
                          fontSize: '0.7rem', fontWeight: 700,
                          backgroundColor: '#dc3545', color: 'white',
                          borderRadius: '10px', padding: '1px 5px', minWidth: '18px', textAlign: 'center',
                        }}>
                          {leavers.length}
                        </span>
                      )}
                    </div>

                    {holidayName && (
                      <div style={{ fontSize: '0.68rem', color: '#856404', marginBottom: '0.2rem', fontWeight: 700, lineHeight: 1.2 }}>
                        {holidayName}
                      </div>
                    )}

                    {pendingLeavers.map((leaver) => {
                      const isHalf = leaver.leave_type.includes('반차');
                      const label = `${leaver.nickname}${isHalf ? '(반)' : ''}`;
                      if (!isAdmin) {
                        return (
                          <div key={leaver.request_id} style={{
                            fontSize: '0.68rem',
                            padding: '1px 5px',
                            marginBottom: '2px',
                            borderRadius: '3px',
                            backgroundColor: '#f8f9fa',
                            color: '#6c757d',
                            borderLeft: '3px dashed #adb5bd',
                            fontWeight: 500,
                            whiteSpace: 'nowrap',
                            overflow: 'hidden',
                            textOverflow: 'ellipsis',
                          }}>
                            {label}?
                          </div>
                        );
                      }
                      return (
                        <button
                          key={leaver.request_id}
                          type="button"
                          disabled={confirmingId === leaver.request_id}
                          onClick={(event) => { event.stopPropagation(); onConfirm(leaver.request_id); }}
                          style={{
                            display: 'block',
                            width: '100%',
                            textAlign: 'left',
                            fontSize: '0.68rem',
                            padding: '2px 5px',
                            marginBottom: '2px',
                            borderRadius: '3px',
                            backgroundColor: '#fff3e0',
                            color: '#9a3412',
                            border: '1px solid #fd7e14',
                            fontWeight: 600,
                            cursor: confirmingId === leaver.request_id ? 'wait' : 'pointer',
                            whiteSpace: 'nowrap',
                            overflow: 'hidden',
                            textOverflow: 'ellipsis',
                          }}
                        >
                          {confirmingId === leaver.request_id ? '확정 중' : `${label} 확정`}
                        </button>
                      );
                    })}
                    {visibleOthers.map((leaver, i) => {
                      const color = DEPT_COLORS[leaver.department] || '#fd7e14';
                      const isHalf = leaver.leave_type.includes('반차');
                      const label = `${leaver.nickname}${isHalf ? `(${leaver.leave_type.replace('반차', '')})` : ''}`;
                      return (
                        <button
                          key={`${leaver.request_id}-${i}`}
                          type="button"
                          onClick={(event) => {
                            event.stopPropagation();
                            if (isAdmin) onEdit(leaver);
                          }}
                          style={{
                            display: 'block',
                            width: '100%',
                            textAlign: 'left',
                            fontSize: '0.68rem',
                            padding: '1px 5px',
                            marginBottom: '2px',
                            borderRadius: '3px',
                            backgroundColor: color + '20',
                            color,
                            borderLeft: `3px solid ${color}`,
                            borderTop: 0,
                            borderRight: 0,
                            borderBottom: 0,
                            fontWeight: 500,
                            whiteSpace: 'nowrap',
                            overflow: 'hidden',
                            textOverflow: 'ellipsis',
                            opacity: isHalf ? 0.7 : 1,
                            cursor: isAdmin ? 'pointer' : 'default',
                          }}
                        >
                          {label}
                        </button>
                      );
                    })}
                    {hiddenCount > 0 && (
                      <div style={{ fontSize: '0.65rem', color: '#6c757d' }}>+{hiddenCount}명 더</div>
                    )}
                  </>
                )}
              </div>
            );
          })}
        </div>
      </div>

    </div>
  );
}

export default function LeaveCalendarPage() {
  const [year, setYear] = useState(new Date().getFullYear());
  const [month, setMonth] = useState(new Date().getMonth() + 1);
  const [calendarData, setCalendarData] = useState<CalendarData | null>(null);
  const [token, setToken] = useState('');
  const [sessionAdmin, setSessionAdmin] = useState(false);
  const [confirmingId, setConfirmingId] = useState<number | null>(null);
  const [notice, setNotice] = useState('');
  const [noticeError, setNoticeError] = useState(false);
  const [busy, setBusy] = useState(false);
  const [hoverDate, setHoverDate] = useState('');
  const [dayAdd, setDayAdd] = useState<{ date: string; userId: string; leaveType: string } | null>(null);
  const [editing, setEditing] = useState<{ leaver: CalendarLeaver; leaveType: string } | null>(null);

  useEffect(() => {
    const t = localStorage.getItem('token') || '';
    setToken(t);
    try {
      setSessionAdmin(!!JSON.parse(localStorage.getItem('user') || '{}').is_admin);
    } catch {
      setSessionAdmin(false);
    }
  }, []);

  const fetchCalendarData = useCallback(async () => {
    if (!token) return;
    try {
      const res = await fetch(`${API_URL}/leave/calendar?token=${token}&year=${year}&month=${month}`);
      if (res.ok) setCalendarData(await res.json());
    } catch {}
  }, [token, year, month]);

  useEffect(() => {
    if (token) fetchCalendarData();
  }, [token, fetchCalendarData]);

  async function confirmRequest(requestId: number) {
    setNotice('');
    setNoticeError(false);
    setConfirmingId(requestId);
    try {
      const res = await fetch(`${API_URL}/leave/calendar/${requestId}/confirm?token=${token}`, { method: 'POST' });
      const data = await res.json().catch(() => ({}));
      if (!res.ok) throw new Error(data.detail || '확정 실패');
      setNotice(data.message || '연차 신청을 확정했습니다.');
      await fetchCalendarData();
    } catch (err) {
      setNoticeError(true);
      setNotice(err instanceof Error ? err.message : '확정 실패');
    } finally {
      setConfirmingId(null);
    }
  }

  const canEdit = !!(sessionAdmin || calendarData?.is_admin);

  function openDay(date: string, userId?: number) {
    if (!canEdit || !calendarData) return;
    const taken = new Set((calendarData.days[date] || []).map((item) => item.user_id));
    const available = (calendarData.staff || []).filter((person) => !taken.has(person.user_id));
    const chosen = userId && available.some((person) => person.user_id === userId) ? userId : available[0]?.user_id;
    setEditing(null);
    setDayAdd({ date, userId: chosen ? String(chosen) : '', leaveType: '연차' });
  }

  async function saveDay() {
    if (!dayAdd || !dayAdd.userId) return;
    setBusy(true);
    setNotice('');
    setNoticeError(false);
    try {
      const res = await fetch(`${API_URL}/leave/admin/day?token=${token}`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ user_id: Number(dayAdd.userId), work_date: dayAdd.date, leave_type: dayAdd.leaveType }),
      });
      const data = await res.json().catch(() => ({}));
      if (!res.ok) throw new Error(data.detail || '연차를 넣지 못했습니다.');
      setDayAdd(null);
      setNotice(data.message || '연차를 넣었습니다.');
      await fetchCalendarData();
    } catch (err) {
      setNoticeError(true);
      setNotice(err instanceof Error ? err.message : '연차를 넣지 못했습니다.');
    } finally {
      setBusy(false);
    }
  }

  async function saveType() {
    if (!editing) return;
    setBusy(true);
    setNotice('');
    setNoticeError(false);
    try {
      const res = await fetch(`${API_URL}/leave/admin/requests/${editing.leaver.request_id}?token=${token}`, {
        method: 'PUT',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ leave_type: editing.leaveType }),
      });
      const data = await res.json().catch(() => ({}));
      if (!res.ok) throw new Error(data.detail || '종류를 바꾸지 못했습니다.');
      setEditing(null);
      setNotice(data.message || '연차 종류를 바꿨습니다.');
      await fetchCalendarData();
    } catch (err) {
      setNoticeError(true);
      setNotice(err instanceof Error ? err.message : '종류를 바꾸지 못했습니다.');
    } finally {
      setBusy(false);
    }
  }

  async function removeLeave(requestId: number) {
    setBusy(true);
    setNotice('');
    setNoticeError(false);
    try {
      const res = await fetch(`${API_URL}/leave/admin/requests/${requestId}?token=${token}`, { method: 'DELETE' });
      const data = await res.json().catch(() => ({}));
      if (!res.ok) throw new Error(data.detail || '연차를 빼지 못했습니다.');
      setEditing(null);
      setNotice(data.message || '연차를 뺐습니다.');
      await fetchCalendarData();
    } catch (err) {
      setNoticeError(true);
      setNotice(err instanceof Error ? err.message : '연차를 빼지 못했습니다.');
    } finally {
      setBusy(false);
    }
  }

  const card: React.CSSProperties = {
    backgroundColor: 'white', borderRadius: '8px', padding: '1.5rem',
    boxShadow: '0 1px 3px rgba(0,0,0,0.1)',
  };

  return (
    <div>
      <PageHeader
        title="연차 달력"
        subtitle={canEdit
          ? '날짜나 추가를 누르면 그 날 연월차를 넣습니다. 들어간 이름을 누르면 종류를 바꾸거나 뺄 수 있습니다.'
          : '결재중 이름은 달력 칸에서 바로 확정할 수 있습니다.'}
      />
      {notice && <div style={{ marginBottom: '0.75rem', color: noticeError ? '#dc3545' : '#198754' }}>{notice}</div>}

      <div style={card}>
        <div style={{ display: 'flex', alignItems: 'center', gap: 8, marginBottom: '1.25rem', flexWrap: 'nowrap' }}>
          <Button type="button" variant="secondary" aria-label="이전 달" style={{ flex: '0 0 auto', minWidth: 36 }} onClick={() => { const d = new Date(year, month - 2); setYear(d.getFullYear()); setMonth(d.getMonth() + 1); }}>‹</Button>
          <select className="ui-control" aria-label="연도" value={year} onChange={e => setYear(Number(e.target.value))} style={{ width: 92, flex: '0 0 auto' }}>
            {[2024, 2025, 2026, 2027].map(y => <option key={y} value={y}>{y}년</option>)}
          </select>
          <select className="ui-control" aria-label="월" value={month} onChange={e => setMonth(Number(e.target.value))} style={{ width: 72, flex: '0 0 auto' }}>
            {Array.from({ length: 12 }, (_, i) => i + 1).map(m => (
              <option key={m} value={m}>{m}월</option>
            ))}
          </select>
          <Button type="button" variant="secondary" aria-label="다음 달" style={{ flex: '0 0 auto', minWidth: 36 }} onClick={() => { const d = new Date(year, month); setYear(d.getFullYear()); setMonth(d.getMonth() + 1); }}>›</Button>
        </div>

        {canEdit && (
          <div style={{ marginBottom: '1rem' }}>
            <div style={{ fontSize: '0.85rem', fontWeight: 700, marginBottom: '0.45rem' }}>직원</div>
            <div style={{ display: 'flex', flexWrap: 'wrap', gap: '0.4rem' }}>
              {(calendarData?.staff || []).map((person) => (
                <div
                  key={person.user_id}
                  draggable
                  onDragStart={(event) => {
                    event.dataTransfer.setData('user-id', String(person.user_id));
                    event.dataTransfer.effectAllowed = 'copy';
                  }}
                  style={{
                    padding: '0.35rem 0.65rem',
                    borderRadius: 8,
                    background: '#f3f4f6',
                    border: '1px solid #e5e7eb',
                    fontSize: '0.85rem',
                    cursor: 'grab',
                  }}
                >
                  <strong>{person.nickname}</strong>
                  {person.department ? <span style={{ marginLeft: 6, color: '#6b7280', fontSize: '0.75rem' }}>{person.department}</span> : null}
                </div>
              ))}
            </div>
            <p style={{ margin: '0.5rem 0 0', color: '#6b7280', fontSize: '0.8rem' }}>이름을 날짜로 끌어다 놓거나, 날짜의 추가를 누릅니다. 주말과 공휴일에는 넣지 않습니다.</p>
          </div>
        )}

        <LeaveCalendar
          year={year}
          month={month}
          calendarData={calendarData}
          isAdmin={canEdit}
          confirmingId={confirmingId}
          hoverDate={hoverDate}
          onConfirm={confirmRequest}
          onPickDay={openDay}
          onEdit={(leaver) => setEditing({ leaver, leaveType: leaver.leave_type })}
          setHoverDate={setHoverDate}
        />

        {/* 이번달 휴가자 요약 */}
        {calendarData && Object.keys(calendarData.days).length > 0 && (
          <div style={{ marginTop: '1.5rem', paddingTop: '1rem', borderTop: '1px solid #dee2e6' }}>
            <h5 style={{ margin: '0 0 0.75rem 0', color: '#495057' }}>{month}월 연차 신청자</h5>
            <div style={{ display: 'flex', flexWrap: 'wrap', gap: '0.5rem' }}>
              {(() => {
                const personMap: Record<number, { name: string; days: string[]; dept: string; status: string }> = {};
                Object.entries(calendarData.days).forEach(([date, leavers]) => {
                  leavers.forEach(l => {
                    if (!personMap[l.request_id]) personMap[l.request_id] = { name: l.nickname, days: [], dept: l.department, status: l.status };
                    if (!personMap[l.request_id].days.includes(date)) personMap[l.request_id].days.push(date);
                  });
                });
                return Object.entries(personMap).map(([requestId, info]) => {
                  const color = DEPT_COLORS[info.dept] || '#fd7e14';
                  const isPending = info.status === 'pending';
                  return (
                    <div key={requestId} style={{
                      padding: '0.4rem 0.75rem', borderRadius: '6px',
                      backgroundColor: color + '15', border: `1px solid ${isPending ? '#adb5bd' : color}40`,
                      fontSize: '0.8rem',
                      opacity: isPending ? 0.8 : 1,
                      display: 'flex', alignItems: 'center', gap: '0.35rem',
                    }}>
                      <span style={{ fontWeight: 600, color }}>{info.name}</span>
                      <span style={{ color: '#6c757d' }}>{info.dept}</span>
                      <span style={{ color: '#495057' }}>{info.days.length}일</span>
                      {isPending && <span style={{ fontSize: '0.7rem', color: '#fd7e14' }}>결재중</span>}
                      {canEdit && isPending && (
                        <Button type="button" variant="primary" disabled={confirmingId === Number(requestId)} onClick={() => confirmRequest(Number(requestId))}>
                          {confirmingId === Number(requestId) ? '확정 중' : '확정'}
                        </Button>
                      )}
                    </div>
                  );
                });
              })()}
            </div>
          </div>
        )}
      </div>
      {dayAdd && (
        <div className="data-modal-backdrop" onClick={() => setDayAdd(null)}>
          <div className="data-modal" style={{ maxWidth: 420 }} role="dialog" aria-modal="true" onClick={(event) => event.stopPropagation()}>
            <div className="data-modal-head">
              <h2>{dayAdd.date} 연차 넣기</h2>
              <Button type="button" variant="ghost" onClick={() => setDayAdd(null)}>닫기</Button>
            </div>
            <div className="data-modal-body">
              {(calendarData?.staff || []).filter((person) => !(calendarData?.days[dayAdd.date] || []).some((item) => item.user_id === person.user_id)).length === 0 ? (
                <p style={{ margin: 0, color: '#6b7280' }}>이 날짜에 넣을 직원이 없습니다.</p>
              ) : (
                <>
                  <label className="ops-label">
                    직원
                    <select className="ui-control" value={dayAdd.userId} onChange={(event) => setDayAdd({ ...dayAdd, userId: event.target.value })}>
                      {(calendarData?.staff || []).filter((person) => !(calendarData?.days[dayAdd.date] || []).some((item) => item.user_id === person.user_id)).map((person) => (
                        <option key={person.user_id} value={person.user_id}>{person.nickname}</option>
                      ))}
                    </select>
                  </label>
                  <div style={{ display: 'flex', gap: '0.4rem', flexWrap: 'wrap', marginTop: '0.75rem' }}>
                    {LEAVE_TYPES.map((kind) => (
                      <button key={kind} type="button" onClick={() => setDayAdd({ ...dayAdd, leaveType: kind })} style={{
                        padding: '0.4rem 0.75rem', borderRadius: 16, cursor: 'pointer',
                        border: dayAdd.leaveType === kind ? '2px solid #0d6efd' : '1px solid #dee2e6',
                        background: dayAdd.leaveType === kind ? '#e8f0fe' : 'white',
                      }}>{kind}</button>
                    ))}
                  </div>
                </>
              )}
            </div>
            <div className="data-modal-foot">
              <Button type="button" variant="primary" disabled={busy || !dayAdd.userId} onClick={saveDay}>넣기</Button>
            </div>
          </div>
        </div>
      )}
      {editing && (
        <div className="data-modal-backdrop" onClick={() => setEditing(null)}>
          <div className="data-modal" style={{ maxWidth: 420 }} role="dialog" aria-modal="true" onClick={(event) => event.stopPropagation()}>
            <div className="data-modal-head">
              <h2>{editing.leaver.nickname} {editing.leaver.start_date === editing.leaver.end_date ? editing.leaver.start_date : `${editing.leaver.start_date}~${editing.leaver.end_date}`}</h2>
              <Button type="button" variant="ghost" onClick={() => setEditing(null)}>닫기</Button>
            </div>
            <div className="data-modal-body">
              {editing.leaver.start_date === editing.leaver.end_date ? (
                <div style={{ display: 'flex', gap: '0.4rem', flexWrap: 'wrap' }}>
                  {LEAVE_TYPES.map((kind) => (
                    <button key={kind} type="button" onClick={() => setEditing({ ...editing, leaveType: kind })} style={{
                      padding: '0.4rem 0.75rem', borderRadius: 16, cursor: 'pointer',
                      border: editing.leaveType === kind ? '2px solid #0d6efd' : '1px solid #dee2e6',
                      background: editing.leaveType === kind ? '#e8f0fe' : 'white',
                    }}>{kind}</button>
                  ))}
                </div>
              ) : (
                <p style={{ margin: 0, color: '#6b7280' }}>여러 날에 걸친 신청입니다. 달력에서는 이 신청 전체를 뺄 수 있습니다.</p>
              )}
            </div>
            <div className="data-modal-foot">
              <Button type="button" variant="danger" disabled={busy} onClick={() => removeLeave(editing.leaver.request_id)}>빼기</Button>
              {editing.leaver.start_date === editing.leaver.end_date && (
                <Button type="button" variant="primary" disabled={busy} onClick={saveType}>저장</Button>
              )}
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
