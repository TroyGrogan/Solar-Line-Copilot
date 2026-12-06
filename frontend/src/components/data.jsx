import { Button, Glyph, STATES, StatusPill, cx } from './controls.jsx';

const pct = (v, dp = 1) => `${(v * 100).toFixed(dp)}%`;
const num = (n) => (n ?? 0).toLocaleString('en-US');

export function KpiTile({ label, value, unit, delta, deltaGood, sub, tone, size, className, children }) {
  const dTone = delta == null ? null : deltaGood == null ? 'muted' : deltaGood ? 'ok' : 'crit';
  return (
    <div className={cx('sl-panel sl-kpi', tone && `sl-kpi-${tone}`, className)}>
      <div className="sl-label">{label}</div>
      <div className="sl-kpi-row">
        <span className={size === 'xl' ? 'sl-num-xl' : 'sl-num'}>{value}</span>
        {unit && <span className="sl-kpi-unit">{unit}</span>}
      </div>
      <div className="sl-kpi-foot">
        {delta != null && <span className={`sl-delta sl-fg-${dTone}`}>{delta}</span>}
        {sub && <span className="sl-muted">{sub}</span>}
      </div>
      {children}
    </div>
  );
}

// A small trend line. With a spec band, the in-spec range is shaded and out-of-spec points get a dot.
export function Sparkline({ data = [], width = 160, height = 40, fluid, tone = 'cell', band, label = 'Trend', className }) {
  const pad = 3;
  const vals = band ? [...data, ...band] : data;
  let lo = Math.min(...vals), hi = Math.max(...vals);
  if (hi === lo) { hi += 1; lo -= 1; }
  const span = hi - lo;
  lo -= span * 0.08; hi += span * 0.08;
  const x = (i) => pad + (i * (width - pad * 2)) / Math.max(1, data.length - 1);
  const y = (v) => pad + ((hi - v) * (height - pad * 2)) / (hi - lo);
  const d = data.map((v, i) => `${i ? 'L' : 'M'}${x(i).toFixed(1)} ${y(v).toFixed(1)}`).join('');
  const last = data[data.length - 1];
  return (
    <svg className={cx('sl-spark', className)} width={fluid ? '100%' : width} height={height}
      viewBox={`0 0 ${width} ${height}`} preserveAspectRatio="none" role="img" aria-label={label}>
      {band && <rect className="sl-spark-band" x="0" width={width} y={y(band[1])} height={Math.max(1, y(band[0]) - y(band[1]))} />}
      <path className={`sl-spark-line sl-stroke-${tone}`} d={d} />
      {band && data.map((v, i) => (v > band[1] || v < band[0]) && <circle key={i} className="sl-spark-out" cx={x(i)} cy={y(v)} r="2.4" />)}
      {last != null && <circle className={`sl-fill-${tone}`} cx={x(data.length - 1)} cy={y(last)} r="2.6" />}
    </svg>
  );
}

export function OeeBreakdown({ availability, performance, quality, target, title = 'OEE', hints = {}, className }) {
  const oee = availability * performance * quality;
  const below = target != null && oee < target;
  const factors = [
    ['Availability', availability, 1, hints.availability],
    ['Performance', performance, 2, hints.performance],
    ['Quality', quality, 3, hints.quality],
  ];
  return (
    <div className={cx('sl-panel sl-oee', className)}>
      <div className="sl-oee-head">
        <div>
          <div className="sl-label">{title}</div>
          <div className="sl-kpi-row"><span className="sl-num-xl">{pct(oee)}</span></div>
          {target != null && (
            <div className={`sl-small ${below ? 'sl-fg-sun' : 'sl-fg-ok'}`}>
              <Glyph shape={below ? 'triangle' : 'circle'} />{' '}
              {below ? `${((target - oee) * 100).toFixed(1)} pts below ${pct(target, 0)} target` : `At or above ${pct(target, 0)} target`}
            </div>
          )}
        </div>
        <div className="sl-oee-formula sl-mono-sm sl-muted">A × P × Q</div>
      </div>
      <div className="sl-oee-factors">
        {factors.map(([label, v, n, hint]) => (
          <div className="sl-oee-factor" key={label}>
            <div className="sl-oee-flabel">
              <span className={`sl-swatch sl-bg-data-${n}`} /><span>{label}</span><span className="sl-oee-fval">{pct(v)}</span>
            </div>
            <div className="sl-oee-track"><div className={`sl-oee-fill sl-bg-data-${n}`} style={{ width: `${v * 100}%` }} /></div>
            {hint && <div className="sl-small sl-muted">{hint}</div>}
          </div>
        ))}
      </div>
    </div>
  );
}

export function StationCard({ name, id, state, cycles, good, reject, rejectLimit = 0.03, metric, trend, band, note, className }) {
  const total = (good || 0) + (reject || 0);
  const rate = total ? reject / total : 0;
  const tone = state === 'warn' ? 'sun' : state === 'fault' ? 'crit' : null;
  return (
    <div className={cx('sl-panel sl-station', state === 'fault' && 'is-fault', state === 'warn' && 'is-warn', className)}>
      <div className="sl-station-head">
        <div><div className="sl-title">{name}</div><div className="sl-mono-sm sl-muted">{id}</div></div>
        <StatusPill state={state} />
      </div>
      <div className="sl-station-stats">
        <div><div className="sl-label">Cycles</div><div className="sl-num-md">{num(cycles)}</div></div>
        <div><div className="sl-label">Good</div><div className="sl-num-md">{num(good)}</div></div>
        <div>
          <div className="sl-label">Reject</div>
          <div className={cx('sl-num-md', rate > rejectLimit && 'sl-fg-crit')}>
            {num(reject)}<span className="sl-small sl-muted"> {(rate * 100).toFixed(1)}%</span>
          </div>
        </div>
      </div>
      {metric && (
        <div className="sl-station-metric">
          <div className="sl-station-mhead">
            <span className="sl-label">{metric.label}</span>
            <span className={cx('sl-body-strong', tone && `sl-fg-${tone}`)}>{metric.value}<span className="sl-muted"> {metric.unit}</span></span>
          </div>
          {trend && <Sparkline data={trend} band={band} width={280} height={44} fluid tone={tone || 'muted'} label={`${metric.label} trend`} />}
          {band && <div className="sl-small sl-faint">Spec {band[0]}–{band[1]} {metric.unit}</div>}
        </div>
      )}
      {note && <div className="sl-station-note sl-small">{note}</div>}
    </div>
  );
}

export function AlertRow({ severity = 'warn', title, detail, station, time, acknowledged, onAck }) {
  return (
    <div className={cx('sl-alert', `sl-alert-${severity}`, acknowledged && 'is-acked')}>
      <StatusPill state={severity} quiet={acknowledged} />
      <div className="sl-alert-main">
        <div className="sl-body-strong">{title}</div>
        {detail && <div className="sl-small sl-muted">{detail}</div>}
      </div>
      <div className="sl-alert-meta">
        {station && <span className="sl-mono-sm sl-muted">{station}</span>}
        {time && <span className="sl-small sl-faint">{time}</span>}
      </div>
      {onAck && (
        <Button size="sm" variant={acknowledged ? 'ghost' : 'secondary'} disabled={acknowledged} onClick={onAck}>
          {acknowledged ? 'Acknowledged' : 'Acknowledge'}
        </Button>
      )}
    </div>
  );
}

export function TraceTimeline({ steps = [] }) {
  return (
    <ol className="sl-trace">
      {steps.map((s, i) => {
        const st = STATES[s.result] || STATES.pass;
        return (
          <li key={i} className="sl-trace-step">
            <div className="sl-trace-rail"><span className={`sl-trace-node sl-tone-${st.tone}`}><Glyph shape={st.shape} /></span></div>
            <div className="sl-trace-body">
              <div className="sl-trace-head">
                <span className="sl-body-strong">{s.station}</span>
                <span className="sl-mono-sm sl-muted">{s.tag}</span>
                <span className="sl-small sl-faint sl-trace-time">{s.time}</span>
              </div>
              {s.readings && (
                <dl className="sl-trace-readings">
                  {s.readings.map((r, j) => (
                    <div key={j} className="sl-trace-reading">
                      <dt className="sl-small sl-muted">{r.label}</dt>
                      <dd className={cx('sl-mono', r.tone && `sl-fg-${r.tone}`)}>{r.value}</dd>
                    </div>
                  ))}
                </dl>
              )}
              {s.note && <div className="sl-small sl-muted">{s.note}</div>}
            </div>
          </li>
        );
      })}
    </ol>
  );
}

export function SpecTable({ title, source, columns = ['Parameter', 'Value', 'Source'], rows = [], className }) {
  return (
    <div className={cx('sl-panel sl-table-wrap', className)}>
      {title && (
        <div className="sl-table-title">
          <span className="sl-title">{title}</span>
          {source && <span className="sl-small sl-muted">{source}</span>}
        </div>
      )}
      <table className="sl-table">
        <thead><tr>{columns.map((c) => <th key={c} className="sl-label">{c}</th>)}</tr></thead>
        <tbody>
          {rows.map((r, i) => (
            <tr key={i}>
              <td className="sl-body-strong">{r.param}{r.symbol && <span className="sl-mono-sm sl-faint"> {r.symbol}</span>}</td>
              <td className={cx('sl-mono', r.tone && `sl-fg-${r.tone}`)}>{r.value}{r.unit && <span className="sl-muted"> {r.unit}</span>}</td>
              <td className="sl-small sl-muted">{r.source}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
