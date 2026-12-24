/** 터치/스캔 피드백(진동·소리). 작업자가 끌 수 있고 기본은 켜짐. */

const KEY = 'wp_feedback_on';

export type FeedbackKind = 'scan_ok' | 'touch' | 'done' | 'warn' | 'error';

export function loadFeedbackPref(): boolean {
  if (typeof window === 'undefined') return true;
  return window.localStorage.getItem(KEY) !== 'off';
}

export function saveFeedbackPref(on: boolean) {
  window.localStorage.setItem(KEY, on ? 'on' : 'off');
}

let ctx: AudioContext | null = null;

function audio(): AudioContext | null {
  if (typeof window === 'undefined') return null;
  const Ctor =
    window.AudioContext ||
    (window as unknown as { webkitAudioContext?: typeof AudioContext }).webkitAudioContext;
  if (!Ctor) return null;
  if (!ctx) ctx = new Ctor();
  if (ctx.state === 'suspended') void ctx.resume();
  return ctx;
}

function tone(freq: number, startAt: number, duration: number, volume = 0.08) {
  const c = audio();
  if (!c) return;
  const osc = c.createOscillator();
  const gain = c.createGain();
  osc.type = 'sine';
  osc.frequency.value = freq;
  gain.gain.setValueAtTime(volume, c.currentTime + startAt);
  gain.gain.exponentialRampToValueAtTime(0.0001, c.currentTime + startAt + duration);
  osc.connect(gain).connect(c.destination);
  osc.start(c.currentTime + startAt);
  osc.stop(c.currentTime + startAt + duration + 0.02);
}

const PATTERN: Record<FeedbackKind, { vibrate: number | number[]; tones: [number, number, number][] }> = {
  scan_ok: { vibrate: 30, tones: [[880, 0, 0.09]] },
  touch: { vibrate: 20, tones: [[660, 0, 0.06]] },
  done: { vibrate: [30, 40, 30], tones: [[660, 0, 0.08], [990, 0.09, 0.12]] },
  warn: { vibrate: [60, 40, 60], tones: [[330, 0, 0.15]] },
  error: { vibrate: [120, 60, 120], tones: [[220, 0, 0.2], [180, 0.2, 0.2]] },
};

export function feedback(kind: FeedbackKind, enabled: boolean) {
  if (!enabled || typeof window === 'undefined') return;
  const pattern = PATTERN[kind];
  try {
    if (typeof navigator.vibrate === 'function') navigator.vibrate(pattern.vibrate);
  } catch {
    /* 진동 미지원 기기 */
  }
  try {
    pattern.tones.forEach(([f, at, d]) => tone(f, at, d));
  } catch {
    /* 오디오 미지원/차단 */
  }
}
