import { Segmented, StatusPill, cx } from './controls.jsx';

export const NAV = [
  { id: 'overview', label: 'Overview', icon: 'M2 2h5v5H2zM9 2h5v3H9zM9 7h5v7H9zM2 9h5v5H2z' },
  { id: 'ask', label: 'Ask Copilot', icon: 'M2 3h12v8H7l-3 3v-3H2z' },
  { id: 'trace', label: 'Module trace', icon: 'M3 3a1.5 1.5 0 1 0 0 .01M3 4.5v7M13 8a1.5 1.5 0 1 0 0 .01M3 8h8.5M3 13a1.5 1.5 0 1 0 0 .01' },
  { id: 'alerts', label: 'Alerts', icon: 'M8 2 14.5 13.5h-13zM8 6.5v3.5M8 12v.01' },
  { id: 'docs', label: 'Documents', icon: 'M4 1.5h5.5L12.5 4.5v10H4zM9.5 1.5v3h3M6 8h4.5M6 10.5h4.5' },
  { id: 'report', label: 'Shift report', icon: 'M2.5 13.5h11M4 11V7M7 11V4M10 11V8M13 11V5.5' },
];

function NavIcon({ d }) {
  return (
    <svg width="16" height="16" viewBox="0 0 16 16" fill="none" stroke="currentColor" strokeWidth="1.5"
      strokeLinecap="round" strokeLinejoin="round" aria-hidden="true"><path d={d} /></svg>
  );
}

export function AppShell({
  active, title, subtitle, counts = {}, shift, onShift, showShift = true, showLine = true,
  live, erp, theme, onTheme, actions, children,
}) {
  return (
    <div className="sl-shell">
      <nav className="sl-rail" aria-label="Main">
        <div className="sl-brand"><span className="sl-brand-name">Solar Line Copilot</span></div>
        <ul className="sl-nav">
          {NAV.map((n) => (
            <li key={n.id}>
              <a href={`#/${n.id}`} className={cx('sl-nav-item', n.id === active && 'is-on')} aria-current={n.id === active ? 'page' : undefined}>
                <NavIcon d={n.icon} /><span>{n.label}</span>
                {counts[n.id] > 0 && <span className="sl-nav-count">{counts[n.id]}</span>}
              </a>
            </li>
          ))}
        </ul>
        <div className="sl-rail-foot">
          <div className="sl-label">ERP sync</div>
          {erp ? (
            <>
              <div className="sl-small"><StatusPill state={erp.state} label={erp.label} /></div>
              <div className="sl-small sl-faint" title={erp.error || undefined}>{erp.system} · {erp.last_sync}</div>
            </>
          ) : <div className="sl-small sl-faint">Not connected</div>}
        </div>
      </nav>
      <div className="sl-main">
        <header className="sl-top">
          <div className="sl-top-title">
            <h1 className="sl-title-lg">{title}</h1>
            {subtitle && <span className="sl-small sl-muted">{subtitle}</span>}
          </div>
          <div className="sl-top-ctrl">
            {showLine && <select className="sl-select" defaultValue="1" aria-label="Line"><option value="1">Line 1</option></select>}
            {showShift && <Segmented size="sm" label="Shift" value={String(shift)} onChange={(v) => onShift(Number(v))}
              options={[{ value: '1', label: '1st' }, { value: '2', label: '2nd' }, { value: '3', label: '3rd' }]} />}
            <span className={cx('sl-live', !live && 'is-stale')}><span className="sl-live-dot" />{live ? 'Live' : 'API offline'}</span>
            <button type="button" className="sl-btn sl-btn-ghost sl-btn-sm" onClick={onTheme}>
              {theme === 'dark' ? 'Day shift' : 'Control room'}
            </button>
            {actions}
          </div>
        </header>
        <div className="sl-content">{children}</div>
      </div>
    </div>
  );
}
