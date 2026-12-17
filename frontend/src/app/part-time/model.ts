export const API = process.env.NEXT_PUBLIC_API_URL || 'http://localhost:8000';

export interface Worker {
  id: number;
  name: string;
  resident_id: string;
  reported: boolean;
  hourly_wage: number;
  active: boolean;
  phone?: string;
  bank_name?: string;
  account_number?: string;
  exclude_from_excel?: boolean;
}

export interface DayEntry {
  worker_id: number;
  name: string;
  hours: number;
  start_time?: string;
  end_time?: string;
  next_day?: boolean;
  shift_label?: string;
  reported: boolean;
  hourly_wage: number;
  pay: number;
}

export interface WeekPerson {
  worker_id: number;
  name: string;
  reported: boolean;
  basic_hours: number;
  weekly_holiday_hours: number;
  weekly_holiday_pay: number;
}

export interface PersonTotal {
  worker_id: number;
  name: string;
  reported: boolean;
  hourly_wage: number;
  active: boolean;
  basic_hours: number;
  base_pay: number;
  weekly_holiday_hours: number;
  weekly_holiday_pay: number;
  total_pay: number;
}

export interface CalendarData {
  year: number;
  month: number;
  minimum_wage: number;
  workers: Worker[];
  days: Record<string, DayEntry[]>;
  holidays?: Record<string, string>;
  weeks: { monday: string; sunday: string; workers: WeekPerson[] }[];
  totals: PersonTotal[];
}

export function won(value: number) {
  return `${Math.round(value).toLocaleString('ko-KR')}원`;
}

export function hoursText(value: number) {
  const rounded = Math.round(value * 100) / 100;
  return Number.isInteger(rounded) ? String(rounded) : String(rounded);
}

export async function apiError(res: Response) {
  try {
    const data = await res.json();
    return data.detail || '요청을 처리하지 못했습니다.';
  } catch {
    return '요청을 처리하지 못했습니다.';
  }
}

export async function downloadPartTimeSlipPdf(year: number, month: number, worker?: { id: number; name: string }) {
  const token = localStorage.getItem('token') || '';
  const person = worker ? `&worker_id=${worker.id}` : '';
  const res = await fetch(`${API}/part-time/slips/pdf?token=${encodeURIComponent(token)}&year=${year}&month=${month}${person}`);
  if (!res.ok) throw new Error(await apiError(res));
  const blob = await res.blob();
  const url = URL.createObjectURL(blob);
  const link = document.createElement('a');
  const stamp = `${year}년 ${String(month).padStart(2, '0')}월`;
  link.href = url;
  link.download = worker ? `급여명세서 ${stamp} ${worker.name}.pdf` : `알바 급여명세서 ${stamp}.pdf`;
  link.click();
  URL.revokeObjectURL(url);
}

async function downloadPartTimeFile(path: string, filename: string, year: number, month: number) {
  const token = localStorage.getItem('token') || '';
  const res = await fetch(`${API}${path}?token=${encodeURIComponent(token)}&year=${year}&month=${month}`);
  if (!res.ok) throw new Error(await apiError(res));
  const blob = await res.blob();
  const url = URL.createObjectURL(blob);
  const link = document.createElement('a');
  link.href = url;
  link.download = filename;
  link.click();
  URL.revokeObjectURL(url);
}

export async function downloadPartTimeExcel(year: number, month: number) {
  const stamp = `${year}년 ${String(month).padStart(2, '0')}월`;
  await downloadPartTimeFile('/part-time/xlsx', `틸리언 ${stamp} 알바 근무시간.xlsx`, year, month);
}

export async function downloadPartTimeWageLedger(year: number, month: number) {
  const stamp = `${year}년 ${String(month).padStart(2, '0')}월`;
  await downloadPartTimeFile('/part-time/wage-ledger', `틸리언 ${stamp} 잡급대장.xlsx`, year, month);
}

export function canManagePartTime() {
  try {
    const user = JSON.parse(localStorage.getItem('user') || '{}');
    return !!(user.is_admin || user.can_manage_part_time);
  } catch {
    return false;
  }
}
