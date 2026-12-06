import { useState } from 'react';
import { post, useApi } from '../api.js';
import { Loading, Segmented } from '../components/controls.jsx';
import { AlertRow, Sparkline } from '../components/data.jsx';

const FILTERS = {
  all: () => true,
  crit: (a) => a.severity === 'crit' && !a.acknowledged,
  warn: (a) => a.severity === 'warn' && !a.acknowledged,
  ack: (a) => a.acknowledged,
};

export default function Alerts({ onAlertsChanged }) {
  const alerts = useApi('/alerts', 5000);
  const trend = useApi('/stations/LAM-01/trend');
  const [filter, setFilter] = useState('all');

  async function ack(id) {
    await post(`/alerts/${id}/ack`);
    alerts.reload();
    onAlertsChanged();
  }

  if (!alerts.data) return <Loading error={alerts.error} />;
  const rows = alerts.data;
  const count = (f) => rows.filter(FILTERS[f]).length;
  const t = trend.data;

  return (
    <div className="sl-grid">
      <div className="sl-span-8 sl-stack" style={{ gap: 12 }}>
        <Segmented label="Severity" value={filter} onChange={setFilter} options={[
          { value: 'all', label: 'All', count: rows.length },
          { value: 'crit', label: 'Critical', count: count('crit') },
          { value: 'warn', label: 'Warning', count: count('warn') },
          { value: 'ack', label: 'Acknowledged', count: count('ack') },
        ]} />
        <div className="sl-panel sl-list">
          {rows.filter(FILTERS[filter]).map((a) => <AlertRow key={a.id} {...a} onAck={() => ack(a.id)} />)}
          {count(filter) === 0 && <div className="sl-empty sl-muted">Nothing here.</div>}
        </div>
      </div>

      <aside className="sl-span-4 sl-stack">
        {t && (
          <div className="sl-panel sl-stack" style={{ gap: 12 }}>
            <div>
              <div className="sl-title">Laminator platen temp</div>
              <div className="sl-small sl-muted">{t.station} · last 4 h · spec {t.band[0]}–{t.band[1]} °C</div>
            </div>
            <Sparkline data={t.values} band={t.band} tone="sun" width={320} height={96} fluid label="Platen temperature trend" />
            <div style={{ display: 'flex', justifyContent: 'space-between' }}>
              <span className="sl-mono-sm sl-faint">{t.from}</span><span className="sl-mono-sm sl-faint">{t.to}</span>
            </div>
            <div>
              <div className="sl-label">Highest 5-min average</div>
              <div className={`sl-num-md ${Math.max(...t.values) > t.band[1] ? 'sl-fg-crit' : ''}`}>{t.values.length ? Math.max(...t.values).toFixed(1) : '—'} °C</div>
            </div>
          </div>
        )}
        <div className="sl-panel sl-stack" style={{ gap: 8 }}>
          <span className="sl-title">How alerts fire</span>
          <div className="sl-small sl-muted"><strong className="sl-body-strong" style={{ color: 'var(--ink)' }}>Rules: </strong>
            platen outside its 145–150 °C SOP limit for over a minute; a station rejecting 5% or more over 30 min (at least 3); a station faulted for over 5 min.</div>
          <div className="sl-small sl-muted"><strong className="sl-body-strong" style={{ color: 'var(--ink)' }}>Anomaly: </strong>
            rolling z-score of 4 or more against the signal's own last 8 h (median and MAD). Flags unusual readings early; it does not predict failures.</div>
        </div>
      </aside>
    </div>
  );
}
