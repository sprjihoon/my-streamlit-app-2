'use client';

import { useLayoutEffect, useRef, useState, type ReactNode } from 'react';
import './picking.css';

const BASE_W = 1024;
const BASE_H = 600;

/**
 * 1024×600 기준 좌표계를 화면에 맞춰 확대/축소한다.
 * 화면 비율이 달라도 가로·세로를 모두 채우도록 스테이지 크기를 늘려 레터박스가 생기지 않는다.
 */
export function Stage({ children }: { children: ReactNode }) {
  const hostRef = useRef<HTMLDivElement>(null);
  const [dim, setDim] = useState({ scale: 1, w: BASE_W, h: BASE_H });

  useLayoutEffect(() => {
    const host = hostRef.current;
    if (!host) return;
    const update = () => {
      const w = host.clientWidth || BASE_W;
      const h = host.clientHeight || BASE_H;
      const scale = Math.min(w / BASE_W, h / BASE_H);
      setDim({ scale, w: w / scale, h: h / scale });
    };
    update();
    const observer = new ResizeObserver(update);
    observer.observe(host);
    return () => observer.disconnect();
  }, []);

  return (
    <div ref={hostRef} className="wp-root" data-testid="picking-root" onContextMenu={(e) => e.preventDefault()}>
      <div
        className="wp-stage"
        style={{ width: dim.w, height: dim.h, transform: `scale(${dim.scale})` }}
        data-scale={dim.scale.toFixed(3)}
      >
        {children}
      </div>
    </div>
  );
}
