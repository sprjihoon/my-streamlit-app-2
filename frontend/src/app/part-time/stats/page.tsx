'use client';

import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { Bar, BarChart, CartesianGrid, Cell, Tooltip, XAxis, YAxis } from 'recharts';
import { Alert } from '@/components/Alert';
import { Card } from '@/components/Card';
import { Loading } from '@/components/Loading';
import PageHeader from '@/components/ui/page-header';
import { Button } from '@/components/ui/button';
import { API, CalendarData, apiError, canManagePartTime, hoursText, won } from '../model';

interface MonthCost {
  month: number;
  headcount: number;
  hours: number;
  base_pay: number;
  holiday_pay: number;
  total_pay: number;
}

const WEEK = ['일', '월', '화', '수', '목', '금', '토'];

function YearCostChart({ months, month, onPick }: { months: MonthCost[]; month: number; onPick: (month: number) => void }) {
  const box = useRef<HTMLDivElement>(null);
  const [width, setWidth] = useState(0);

  useEffect(() => {
    const node = box.current;
    if (!node) return;
    const apply = () => {
      const next = Math.floor(node.getBoundingClientRect().width);
      if (next > 0) setWidth(next);
    };
    apply();
    const observer = new ResizeObserver(apply);
    observer.observe(node);
    return () => observer.disconnect();
  }, []);

  return (
    <div ref={box} style={{ width: '100%', height: 280, minWidth: 0 }}>
      {width > 0 && (
        <BarChart
          width={width}
          height={280}
          data={months.map((row) => ({ ...row, label: `${row.month}월` }))}
          margin={{ top: 8, right: 8, left: 0, bottom: 0 }}
          onClick={(state) => {
            const next = Number(state?.activePayload?.[0]?.payload?.month || 0);
            if (next) onPick(next);
          }}
        >
          <CartesianGrid strokeDasharray="3 3" stroke="#e5e7eb" vertical={false} />
          <XAxis dataKey="label" tick={{ fontSize: 12 }} />
          <YAxis tickFormatter={(value: number) => (value >= 10000 ? `${Math.round(value / 10000)}만` : String(value))} tick={{ fontSize: 12 }} width={48} />
          <Tooltip
            cursor={{ fill: 'rgba(37, 99, 235, 0.08)' }}
            content={({ active, payload }) => {
              const row = payload?.[0]?.payload as MonthCost | undefined;
              if (!active || !row) return null;
              return (
                <div style={{ background: '#fff', border: '1px solid #e5e7eb', borderRadius: 8, padding: '0.5rem 0.7rem', fontSize: '0.85rem' }}>
                  <div style={{ fontWeight: 700, marginBottom: 4 }}>{row.month}월</div>
                  <div>근무수당 {won(row.base_pay)}</div>
                  <div>주휴수당 {won(row.holiday_pay)}</div>
                  <div>합계 {won(row.total_pay)}</div>
                </div>
              );
            }}
          />
          <Bar dataKey="base_pay" stackId="cost" name="근무수당">
            {months.map((row) => (
              <Cell key={`base-${row.month}`} fill={row.month === month ? '#1d4ed8' : '#60a5fa'} />
            ))}
          </Bar>
          <Bar dataKey="holiday_pay" stackId="cost" name="주휴수당" radius={[4, 4, 0, 0]}>
            {months.map((row) => (
              <Cell key={`holiday-${row.month}`} fill={row.month === month ? '#1e3a8a' : '#bfdbfe'} />
            ))}
          </Bar>
        </BarChart>
      )}
    </div>
  );
}

export default function PartTimeStatsPage() {
  const now = new Date();
  const [allowed, setAllowed] = useState<boolean | null>(null);
  const [year, setYear] = useState(now.getFullYear());
  const [month, setMonth] = useState(now.getMonth() + 1);
  const [workerId, setWorkerId] = useState(0);
  const [calendar, setCalendar] = useState<CalendarData | null>(null);
  const [months, setMonths] = useState<MonthCost[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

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

  const loadYear = useCallback(async (nextYear: number, personId: number) => {
    const token = localStorage.getItem('token') || '';
    const person = personId ? `&worker_id=${personId}` : '';
    const res = await fetch(`${API}/part-time/monthly-costs?token=${encodeURIComponent(token)}&year=${nextYear}${person}`);
    if (!res.ok) {
      setError(await apiError(res));
      return;
    }
    const data = await res.json();
    setMonths(data.months || []);
  }, []);

  useEffect(() => {
    const allowedNow = canManagePartTime();
    setAllowed(allowedNow);
    if (!allowedNow) {
      setLoading(false);
      return;
    }
    load(year, month);
    loadYear(year, workerId);
  }, [load, loadYear, year, month, workerId]);

  function shiftMonth(delta: number) {
    const next = new Date(year, month - 1 + delta, 1);
    setYear(next.getFullYear());
    setMonth(next.getMonth() + 1);
  }

  const people = useMemo(() => {
    if (!calendar) return [];
    return calendar.totals.filter((row) => !workerId || row.worker_id === workerId);
  }, [calendar, workerId]);

  const days = useMemo(() => {
    if (!calendar) return [];
    const holidayBySunday = new Map(calendar.weeks.map((week) => [week.sunday, week.workers]));
    const dates = new Set<string>([...Object.keys(calendar.days), ...calendar.weeks.map((week) => week.sunday)]);
    return [...dates].sort().map((date) => {
      const entries = (calendar.days[date] || []).filter((entry) => !workerId || entry.worker_id === workerId);
      const holidayPay = (holidayBySunday.get(date) || [])
        .filter((person) => (!workerId || person.worker_id === workerId) && person.weekly_holiday_pay > 0)
        .reduce((sum, person) => sum + person.weekly_holiday_pay, 0);
      const hours = entries.reduce((sum, entry) => sum + entry.hours, 0);
      const workPay = entries.reduce((sum, entry) => sum + entry.pay, 0);
      if (entries.length === 0 && holidayPay === 0) return null;
      const parsed = new Date(`${date}T00:00:00`);
      return {
        date,
        label: `${parsed.getMonth() + 1}월 ${parsed.getDate()}일 (${WEEK[parsed.getDay()]})`,
        names: entries.map((entry) => entry.name),
        headcount: entries.length,
        hours,
        workPay,
        holidayPay,
        total: workPay + holidayPay,
      };
    }).filter((row): row is NonNullable<typeof row> => row !== null);
  }, [calendar, workerId]);

  const summary = people.reduce((sum, row) => ({
    hours: sum.hours + row.basic_hours,
    base: sum.base + row.base_pay,
    holiday: sum.holiday + row.weekly_holiday_pay,
    total: sum.total + row.total_pay,
  }), { hours: 0, base: 0, holiday: 0, total: 0 });

  if (allowed === null) return <Loading text="불러오는 중..." />;
  if (!allowed) {
    return (
      <div>
        <PageHeader title="비용 통계" subtitle="아르바이트" />
        <Alert type="error" message="아르바이트 관리 권한이 필요합니다." />
      </div>
    );
  }

  return (
    <div style={{ minWidth: 0, maxWidth: '100%' }}>
      <PageHeader title="비용 통계" subtitle="사람별, 날짜별 근무 비용입니다." />
      {error && <Alert type="error" message={error} onClose={() => setError(null)} />}
      <Card style={{ marginBottom: '1rem' }}>
        <div style={{ display: 'flex', gap: '0.75rem', flexWrap: 'wrap', alignItems: 'end' }}>
          <Button type="button" variant="secondary" onClick={() => shiftMonth(-1)}>이전 달</Button>
          <strong>{year}년 {month}월</strong>
          <Button type="button" variant="secondary" onClick={() => shiftMonth(1)}>다음 달</Button>
          <label className="ops-label">
            알바
            <select className="ui-control" value={workerId} onChange={(event) => setWorkerId(Number(event.target.value))}>
              <option value={0}>전체</option>
              {(calendar?.workers || []).map((worker) => (
                <option key={worker.id} value={worker.id}>{worker.name}{worker.active ? '' : ' (그만둠)'}</option>
              ))}
            </select>
          </label>
        </div>
      </Card>

      <Card title={`${year}년 월별 비용`} style={{ marginBottom: '1rem' }}>
        <p style={{ margin: '0 0 0.75rem', color: '#6b7280', fontSize: '0.85rem' }}>
          막대는 근무수당과 주휴수당을 더한 합계입니다. 막대를 누르면 그달 상세로 바뀝니다. 진한 색이 {month}월입니다.
        </p>
        {months.length === 0 ? <Loading text="연간 비용을 불러오는 중..." /> : <YearCostChart months={months} month={month} onPick={setMonth} />}
        <div style={{ display: 'flex', gap: '1rem', marginTop: '0.75rem', color: '#374151', fontSize: '0.8rem' }}>
          <span><span style={{ display: 'inline-block', width: 10, height: 10, background: '#60a5fa', marginRight: 6 }} />근무수당</span>
          <span><span style={{ display: 'inline-block', width: 10, height: 10, background: '#bfdbfe', marginRight: 6 }} />주휴수당</span>
          <span>올해 합계 {won(months.reduce((sum, row) => sum + row.total_pay, 0))}</span>
        </div>
      </Card>

      {loading || !calendar ? <Loading text="불러오는 중..." /> : (
        <>
          <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(140px, 1fr))', gap: '0.5rem', marginBottom: '1rem' }}>
            {[
              ['인원', `${people.length}명`],
              ['근무시간', `${hoursText(summary.hours)}시간`],
              ['근무수당', won(summary.base)],
              ['주휴수당', won(summary.holiday)],
              ['합계', won(summary.total)],
            ].map(([label, value]) => (
              <div key={label} style={{ background: '#f8f9fc', borderRadius: 8, padding: '0.7rem 0.8rem' }}>
                <div style={{ fontSize: '0.75rem', color: '#6b7280' }}>{label}</div>
                <div style={{ fontWeight: 700 }}>{value}</div>
              </div>
            ))}
          </div>

          <Card title="개인별 총계" style={{ marginBottom: '1rem' }}>
            {people.length === 0 ? <p style={{ margin: 0, color: '#6b7280' }}>이 조건의 근무가 없습니다.</p> : (
              <div style={{ overflowX: 'auto' }}>
                <table>
                  <thead>
                    <tr>{['이름', '시급', '근무시간', '근무수당', '주휴시간', '주휴수당', '합계'].map((head) => <th key={head}>{head}</th>)}</tr>
                  </thead>
                  <tbody>
                    {people.map((row) => (
                      <tr key={row.worker_id}>
                        <td>{row.name}</td>
                        <td>{won(row.hourly_wage)}</td>
                        <td>{hoursText(row.basic_hours)}</td>
                        <td>{won(row.base_pay)}</td>
                        <td>{hoursText(row.weekly_holiday_hours)}</td>
                        <td>{won(row.weekly_holiday_pay)}</td>
                        <td>{won(row.total_pay)}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </Card>

          <Card title="일별 총계">
            {days.length === 0 ? <p style={{ margin: 0, color: '#6b7280' }}>이 조건의 근무가 없습니다.</p> : (
              <div style={{ overflowX: 'auto' }}>
                <table>
                  <thead>
                    <tr>{['날짜', '인원', '일한 사람', '근무시간', '근무수당', '주휴수당', '합계'].map((head) => <th key={head}>{head}</th>)}</tr>
                  </thead>
                  <tbody>
                    {days.map((row) => (
                      <tr key={row.date}>
                        <td>{row.label}</td>
                        <td>{row.headcount}</td>
                        <td>{row.names.join(', ') || '-'}</td>
                        <td>{hoursText(row.hours)}</td>
                        <td>{won(row.workPay)}</td>
                        <td>{won(row.holidayPay)}</td>
                        <td>{won(row.total)}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </Card>
        </>
      )}
    </div>
  );
}
