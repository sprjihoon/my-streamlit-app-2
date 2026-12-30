'use client';

import { useCallback, useEffect, useState } from 'react';
import { useRouter } from 'next/navigation';
import { Alert } from '@/components/Alert';
import { Loading } from '@/components/Loading';
import PageHeader from '@/components/ui/page-header';
import { Button } from '@/components/ui/button';

const API = process.env.NEXT_PUBLIC_API_URL || 'http://localhost:8000';

interface BackupItem {
  key: string;
  day: string;
  size: number;
  modified_at: string | null;
}

function formatSize(bytes: number) {
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
  return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
}

function backupLabel(item: BackupItem) {
  const stamp = item.key.split('/').pop() || item.key;
  const match = stamp.match(/tillion-backup-(\d{8})-(\d{6,12})\.zip$/);
  if (!match) return item.key;
  const day = `${match[1].slice(0, 4)}-${match[1].slice(4, 6)}-${match[1].slice(6, 8)}`;
  const time = `${match[2].slice(0, 2)}:${match[2].slice(2, 4)}:${match[2].slice(4, 6)}`;
  return `${day} ${time}`;
}

export default function BackupPage() {
  const router = useRouter();
  const [loading, setLoading] = useState(true);
  const [restoring, setRestoring] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [success, setSuccess] = useState<string | null>(null);
  const [items, setItems] = useState<BackupItem[]>([]);
  const [configured, setConfigured] = useState(true);
  const [selected, setSelected] = useState<string>('');
  const [confirmOpen, setConfirmOpen] = useState(false);
  const [confirmText, setConfirmText] = useState('');

  const token = typeof window !== 'undefined' ? localStorage.getItem('token') : null;

  const loadList = useCallback(async () => {
    if (!token) return;
    setLoading(true);
    setError(null);
    try {
      const me = await fetch(`${API}/auth/me?token=${token}`);
      if (!me.ok) {
        router.push('/login');
        return;
      }
      const user = await me.json();
      if (!user.is_admin) {
        setError('관리자만 백업 복원을 할 수 있습니다.');
        setItems([]);
        return;
      }
      const res = await fetch(`${API}/backup/list?token=${token}`);
      const data = await res.json();
      if (!res.ok) throw new Error(data.detail || '백업 목록을 불러오지 못했습니다.');
      setConfigured(Boolean(data.configured));
      setItems(data.items || []);
    } catch (e) {
      setError(e instanceof Error ? e.message : '백업 목록을 불러오지 못했습니다.');
    } finally {
      setLoading(false);
    }
  }, [router, token]);

  useEffect(() => {
    loadList();
  }, [loadList]);

  async function handleRestore() {
    if (!token || !selected) return;
    if (confirmText.trim() !== '복원') {
      setError("확인 칸에 '복원'을 입력해 주세요.");
      return;
    }
    setRestoring(true);
    setError(null);
    setSuccess(null);
    try {
      const res = await fetch(`${API}/backup/restore?token=${token}`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ key: selected, confirm: true, confirm_text: confirmText.trim() }),
      });
      const data = await res.json().catch(() => ({}));
      if (!res.ok) throw new Error(data.detail || '복원에 실패했습니다.');
      setConfirmOpen(false);
      setSuccess('복원이 끝났습니다. 다시 로그인해 주세요.');
      localStorage.removeItem('token');
      localStorage.removeItem('user');
      localStorage.removeItem('isAdmin');
      setTimeout(() => router.push('/login'), 1200);
    } catch (e) {
      setError(e instanceof Error ? e.message : '복원에 실패했습니다.');
    } finally {
      setRestoring(false);
    }
  }

  if (loading) return <Loading />;

  return (
    <div>
      <PageHeader
        title="데이터 백업 복원"
        subtitle="관리자가 날짜를 고르고 확인한 뒤에만 되돌립니다. 고른 시점 이후 데이터는 사라집니다."
      />
      {error && <Alert type="error" message={error} onClose={() => setError(null)} />}
      {success && <Alert type="success" message={success} />}
      {!configured && (
        <Alert type="warning" message="백업 저장소가 설정되지 않아 목록을 불러올 수 없습니다." />
      )}
      <div className="tw-mb-4 tw-text-sm" style={{ color: 'var(--text-secondary)' }}>
        복원 직전에 현재 상태를 한 번 더 백업합니다. 복원 중에는 저장과 업로드가 잠시 멈춥니다.
      </div>
      <div className="tw-overflow-x-auto">
        <table className="tw-w-full tw-text-sm">
          <thead>
            <tr>
              <th className="tw-p-2 tw-text-left">선택</th>
              <th className="tw-p-2 tw-text-left">백업 시각</th>
              <th className="tw-p-2 tw-text-left">크기</th>
              <th className="tw-p-2 tw-text-left">파일</th>
            </tr>
          </thead>
          <tbody>
            {items.length === 0 ? (
              <tr>
                <td className="tw-p-2" colSpan={4}>보관 중인 백업이 없습니다.</td>
              </tr>
            ) : (
              items.map((item) => (
                <tr key={item.key}>
                  <td className="tw-p-2">
                    <input
                      type="radio"
                      name="backup-key"
                      checked={selected === item.key}
                      onChange={() => setSelected(item.key)}
                    />
                  </td>
                  <td className="tw-p-2">{backupLabel(item)}</td>
                  <td className="tw-p-2">{formatSize(item.size)}</td>
                  <td className="tw-p-2">{item.key}</td>
                </tr>
              ))
            )}
          </tbody>
        </table>
      </div>
      <div className="tw-mt-4">
        <Button
          type="button"
          disabled={!selected || restoring}
          onClick={() => {
            setConfirmText('');
            setConfirmOpen(true);
          }}
        >
          선택한 백업으로 복원
        </Button>
      </div>
      {confirmOpen && (
        <div className="tw-mt-4 tw-rounded tw-border tw-p-4">
          <p className="tw-mb-2">
            이 날짜로 되돌리면 이후 데이터는 사라집니다. 계속하려면 아래 칸에 <strong>복원</strong>을 입력하세요.
          </p>
          <input
            className="tw-mb-3 tw-w-full tw-rounded tw-border tw-p-2"
            value={confirmText}
            onChange={(e) => setConfirmText(e.target.value)}
            placeholder="복원"
          />
          <div className="tw-flex tw-gap-2">
            <Button type="button" disabled={restoring} onClick={handleRestore}>
              {restoring ? '복원 중...' : '복원 실행'}
            </Button>
            <Button type="button" disabled={restoring} onClick={() => setConfirmOpen(false)}>
              취소
            </Button>
          </div>
        </div>
      )}
    </div>
  );
}
