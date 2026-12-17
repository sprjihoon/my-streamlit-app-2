'use client';

import { useCallback, useEffect, useState } from 'react';
import { Bar, BarChart, CartesianGrid, ResponsiveContainer, Tooltip, XAxis, YAxis } from 'recharts';
import { Alert } from '@/components/Alert';
import { Card } from '@/components/Card';
import { Loading } from '@/components/Loading';
import PageHeader from '@/components/ui/page-header';
import { Button } from '@/components/ui/button';

const API = process.env.NEXT_PUBLIC_API_URL || 'http://localhost:8000';

interface MonthStat {
  month: number;
  days: number;
  count: number;
}

interface PersonStat {
  user_id: number;
  nickname: string;
  department?: string;
  position?: string;
  total_days: number;
  used_days: number;
  remaining_days: number;
  months: number[];
  quarters: number[];
  year_days: number;
}

interface StatsData {
  year: number;
  months: MonthStat[];
  quarters: { quarter: number; days: number }[];
  types: { leave_type: string; days: number }[];
  people: PersonStat[];
}

type Unit = 'month' | 'quarter' | 'year';

function daysText(value: number) {
  if (!value) return '';
  return Number.isInteger(value) ? String(value) : value.toFixed(1);
}

function heat(value: number, max: number) {
  if (!value || !max) return 'transparent';
  const strength = 0.12 + 0.72 * (value / max);
  return `rgba(37, 99, 235, ${strength})`;
}

export default function LeaveStatsPage() {
  const now = new Date();
  const [allowed, setAllowed] = useState<boolean | null>(null);
  const [year, setYear] = useState(now.getFullYear());
  const [unit, setUnit] = useState<Unit>('month');
  const [stats, setStats] = useState<StatsData | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(async (nextYear: number) => {
    const token = localStorage.getItem('token') || '';
    setLoading(true);
    setError(null);
    const res = await fetch(`${API}/leave/admin/stats?token=${encodeURIComponent(token)}&year=${nextYear}`);
    setLoading(false);
    if (!res.ok) {
      const data = await res.json().catch(() => ({}));
      setError(data.detail || '통계를 불러오지 못했습니다.');
      return;
    }
    setStats(await res.json());
  }, []);

  useEffect(() => {
    let admin = false;
    try {
      admin = !!JSON.parse(localStorage.getItem('user') || '{}').is_admin;
    } catch {
      admin = false;
    }
    setAllowed(admin);
    if (admin) load(year);
    else setLoading(false);
  }, [load, year]);

  if (allowed === null) return <Loading text="불러오는 중..." />;
  if (!allowed) {
    return (
      <div>
        <PageHeader title="연월차 통계" subtitle="관리자" />
        <Alert type="error" message="관리자만 연월차 통계를 볼 수 있습니다." />
      </div>
    );
  }

  const months = stats?.months || [];
  const yearDays = months.reduce((sum, row) => sum + row.days, 0);

  return (
    <div>
      <PageHeader title="연월차 통계" subtitle="누가 월, 분기, 연 단위로 며칠 쉬었는지 봅니다. 주말과 공휴일은 빼서 셉니다." />
      {error && <Alert type="error" message={error} onClose={() => setError(null)} />}
      <Card style={{ marginBottom: '1rem' }}>
        <div style={{ display: 'flex', gap: '0.5rem', alignItems: 'center', flexWrap: 'wrap' }}>
          <Button type="button" variant="secondary" onClick={() => setYear((value) => value - 1)}>이전 해</Button>
          <strong>{year}년</strong>
          <Button type="button" variant="secondary" onClick={() => setYear((value) => value + 1)}>다음 해</Button>
          <div style={{ marginLeft: 'auto', display: 'flex', gap: '0.35rem' }}>
            {([['month', '월'], ['quarter', '분기'], ['year', '연']] as const).map(([key, label]) => (
              <Button key={key} type="button" variant={unit === key ? 'primary' : 'secondary'} onClick={() => setUnit(key)}>{label}</Button>
            ))}
          </div>
        </div>
      </Card>
      {loading || !stats ? <Loading text="불러오는 중..." /> : (
        <>
          <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(140px, 1fr))', gap: '0.5rem', marginBottom: '1rem' }}>
            <div style={{ background: '#f8f9fc', borderRadius: 8, padding: '0.7rem 0.8rem' }}>
              <div style={{ fontSize: '0.75rem', color: '#6b7280' }}>사용 일수</div>
              <div style={{ fontWeight: 700 }}>{yearDays}일</div>
            </div>
            {stats.types.map((item) => (
              <div key={item.leave_type} style={{ background: '#f8f9fc', borderRadius: 8, padding: '0.7rem 0.8rem' }}>
                <div style={{ fontSize: '0.75rem', color: '#6b7280' }}>{item.leave_type}</div>
                <div style={{ fontWeight: 700 }}>{item.days}일</div>
              </div>
            ))}
          </div>
          <UsageBoard year={year} unit={unit} stats={stats} />
        </>
      )}
    </div>
  );
}

function UsageBoard({ year, unit, stats }: { year: number; unit: Unit; stats: StatsData }) {
  const people = stats.people || [];
  const columns = unit === 'month'
    ? Array.from({ length: 12 }, (_, index) => `${index + 1}월`)
    : unit === 'quarter'
      ? ['1분기', '2분기', '3분기', '4분기']
      : ['올해 사용', '부여', '잔여'];
  const chart = unit === 'quarter'
    ? (stats.quarters || []).map((row) => ({ label: `${row.quarter}분기`, days: row.days }))
    : unit === 'year'
      ? people.filter((person) => person.year_days > 0).map((person) => ({ label: person.nickname, days: person.year_days }))
      : (stats.months || []).map((row) => ({ label: `${row.month}월`, days: row.days }));
  const values = people.flatMap((person) => (
    unit === 'month' ? person.months : unit === 'quarter' ? person.quarters : [person.year_days]
  ));
  const max = Math.max(0, ...values);
  const title = unit === 'month' ? `${year}년 월별` : unit === 'quarter' ? `${year}년 분기별` : `${year}년 연간`;

  return (
    <>
      <Card title={title} style={{ marginBottom: '1rem' }}>
        <div style={{ width: '100%', height: unit === 'year' ? Math.max(220, chart.length * 36) : 260 }}>
          <ResponsiveContainer width="100%" height="100%">
            <BarChart data={chart} layout={unit === 'year' ? 'vertical' : 'horizontal'} margin={{ top: 8, right: 8, left: unit === 'year' ? 24 : 0, bottom: 0 }}>
              <CartesianGrid strokeDasharray="3 3" stroke="#e5e7eb" vertical={unit === 'year'} horizontal={unit !== 'year'} />
              {unit === 'year' ? (
                <>
                  <XAxis type="number" allowDecimals={false} tick={{ fontSize: 12 }} />
                  <YAxis type="category" dataKey="label" width={72} tick={{ fontSize: 12 }} />
                </>
              ) : (
                <>
                  <XAxis dataKey="label" tick={{ fontSize: 12 }} />
                  <YAxis allowDecimals={false} tick={{ fontSize: 12 }} width={36} />
                </>
              )}
              <Tooltip formatter={(value) => [`${value}일`, '사용']} />
              <Bar dataKey="days" name="사용 일수" fill="#2563eb" radius={unit === 'year' ? [0, 4, 4, 0] : [4, 4, 0, 0]} />
            </BarChart>
          </ResponsiveContainer>
        </div>
      </Card>
      <Card title="누가 얼마나 쉬었나">
        <div style={{ overflowX: 'auto' }}>
          <table style={{ minWidth: unit === 'month' ? 980 : 640 }}>
            <thead>
              <tr>
                <th style={{ position: 'sticky', left: 0, background: '#fff', zIndex: 1 }}>이름</th>
                {columns.map((head) => <th key={head} style={{ textAlign: 'center' }}>{head}</th>)}
                {unit !== 'year' && <th style={{ textAlign: 'center' }}>합계</th>}
              </tr>
            </thead>
            <tbody>
              {people.map((person) => {
                const cells = unit === 'month'
                  ? person.months
                  : unit === 'quarter'
                    ? person.quarters
                    : [person.year_days, person.total_days, person.remaining_days];
                return (
                  <tr key={person.user_id}>
                    <td style={{ position: 'sticky', left: 0, background: '#fff' }}>
                      <strong>{person.nickname}</strong>
                      {person.department ? <div style={{ color: '#6b7280', fontSize: '0.75rem' }}>{person.department}</div> : null}
                    </td>
                    {cells.map((value, index) => (
                      <td key={columns[index]} style={{
                        textAlign: 'center',
                        fontWeight: value ? 700 : 400,
                        color: unit === 'year' && index === 2 && value < 0 ? '#dc3545' : '#111827',
                        background: unit === 'year' && index > 0 ? 'transparent' : heat(value, max),
                      }}>
                        {unit === 'year' ? `${value}일` : daysText(value)}
                      </td>
                    ))}
                    {unit !== 'year' && <td style={{ textAlign: 'center', fontWeight: 700 }}>{daysText(person.year_days) || '0'}</td>}
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
        <p style={{ margin: '0.7rem 0 0', color: '#6b7280', fontSize: '0.8rem' }}>숫자는 사용 일수입니다. 반차는 0.5일입니다. 많이 쉰 칸일수록 색이 진합니다.</p>
      </Card>
    </>
  );
}
