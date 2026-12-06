import { useState } from 'react';

const cx = (...c) => c.filter(Boolean).join(' ');
export { cx };

// Status shapes: the shape carries the meaning so color is never alone.
const SHAPES = {
  circle: <circle cx="5" cy="5" r="4" />,
  ring: <circle cx="5" cy="5" r="3.25" fill="none" stroke="currentColor" strokeWidth="1.5" />,
  triangle: <path d="M5 .8 9.6 9.2H.4z" />,
  square: <rect x="1" y="1" width="8" height="8" />,
  check: <path d="M1.4 5.3 4 7.8 8.7 2.4" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" />,
  cross: <path d="M2 2l6 6M8 2 2 8" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" />,
  info: <path d="M5 .5 9.5 5 5 9.5.5 5z" />,
};

export function Glyph({ shape }) {
  return (
    <svg className="sl-glyph" viewBox="0 0 10 10" width="10" height="10" fill="currentColor" aria-hidden="true">
      {SHAPES[shape] || SHAPES.circle}
    </svg>
  );
}

export const STATES = {
  run: { tone: 'ok', shape: 'circle', label: 'Running' },
  idle: { tone: 'idle', shape: 'ring', label: 'Idle' },
  warn: { tone: 'sun', shape: 'triangle', label: 'Warning' },
  fault: { tone: 'crit', shape: 'square', label: 'Fault' },
  pass: { tone: 'ok', shape: 'check', label: 'Pass' },
  reject: { tone: 'crit', shape: 'cross', label: 'Reject' },
  info: { tone: 'cell', shape: 'info', label: 'Info' },
  crit: { tone: 'crit', shape: 'square', label: 'Critical' },
};

export function StatusPill({ state, label, quiet, children, className }) {
  const s = STATES[state] || STATES.idle;
  return (
    <span className={cx('sl-pill', `sl-tone-${s.tone}`, quiet && 'sl-pill-quiet', className)}>
      <Glyph shape={s.shape} />
      <span>{children || label || s.label}</span>
    </span>
  );
}

export function Button({ variant = 'secondary', size = 'md', icon, className, children, ...rest }) {
  return (
    <button type="button" {...rest} className={cx('sl-btn', `sl-btn-${variant}`, `sl-btn-${size}`, className)}>
      {icon && <span className="sl-btn-icon" aria-hidden="true">{icon}</span>}
      {children}
    </button>
  );
}

export function Segmented({ options, value, defaultValue, onChange, size, label, className }) {
  const opts = options.map((o) => (typeof o === 'string' ? { value: o, label: o } : o));
  const [inner, setInner] = useState(defaultValue ?? opts[0]?.value);
  const current = value ?? inner;
  return (
    <div className={cx('sl-seg', size === 'sm' && 'sl-seg-sm', className)} role="radiogroup" aria-label={label}>
      {opts.map((o) => (
        <button
          key={o.value}
          type="button"
          role="radio"
          aria-checked={o.value === current}
          className={cx('sl-seg-item', o.value === current && 'is-on')}
          onClick={() => { setInner(o.value); onChange?.(o.value); }}
        >
          {o.label}
          {o.count != null && <span className="sl-seg-count">{o.count}</span>}
        </button>
      ))}
    </div>
  );
}

// Loading and error states shared by every screen.
export function Loading({ error, children = 'Loading…' }) {
  return (
    <div className="sl-panel sl-empty">
      {error ? <span className="sl-fg-crit">Couldn't reach the API: {error.message}</span> : <span className="sl-muted">{children}</span>}
    </div>
  );
}
