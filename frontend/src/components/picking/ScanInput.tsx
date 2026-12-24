'use client';

import { useEffect, useRef } from 'react';

/**
 * 키보드 웨지 방식 스캐너용 입력. 항상 포커스를 유지하고 Enter에서 한 번에 넘긴다.
 * 화면 키보드는 띄우지 않는다(inputMode="none").
 */
export function ScanInput({
  enabled,
  onScan,
  onFocusChange,
}: {
  enabled: boolean;
  onScan: (code: string) => void;
  onFocusChange: (focused: boolean) => void;
}) {
  const ref = useRef<HTMLInputElement>(null);

  useEffect(() => {
    if (!enabled) return;
    const focus = () => ref.current?.focus({ preventScroll: true });
    focus();
    const onDown = () => setTimeout(focus, 0);
    document.addEventListener('pointerdown', onDown, true);
    const keep = setInterval(() => {
      if (document.activeElement !== ref.current) focus();
    }, 1500);
    return () => {
      document.removeEventListener('pointerdown', onDown, true);
      clearInterval(keep);
    };
  }, [enabled]);

  return (
    <input
      ref={ref}
      className="wp-scan-input"
      data-testid="scan-input"
      aria-label="바코드 스캔 입력"
      inputMode="none"
      autoComplete="off"
      autoCorrect="off"
      autoCapitalize="off"
      spellCheck={false}
      tabIndex={-1}
      onFocus={() => onFocusChange(true)}
      onBlur={() => {
        onFocusChange(false);
        if (enabled) setTimeout(() => ref.current?.focus({ preventScroll: true }), 50);
      }}
      onKeyDown={(e) => {
        if (e.key !== 'Enter' && e.key !== 'Tab') return;
        e.preventDefault();
        const value = e.currentTarget.value;
        e.currentTarget.value = '';
        if (value.trim()) onScan(value);
      }}
    />
  );
}
