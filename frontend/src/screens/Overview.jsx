import { useApi } from '../api.js';
import { Loading } from '../components/controls.jsx';
import { AlertRow, KpiTile, OeeBreakdown, StationCard } from '../components/data.jsx';

export const DEMO_QUESTIONS = [
  'Why did Line 1’s OEE drop on second shift?',
  'What’s the temperature coefficient on our 400W panel?',
  'Trace module SN-000123 through every station.',
];

export default function Overview({ shift }) {
  const oee = useApi(`/oee?line=1&shift=${shift}`, 5000);
  const stations = useApi(`/stations?line=1&shift=${shift}`, 5000);
  const alerts = useApi('/alerts?acknowledged=false', 5000);

  if (oee.error?.message.startsWith('404')) {
    return <div className="sl-panel sl-empty sl-muted">No line data for shift {shift} yet. Start the simulator and collector, or pick another shift.</div>;
  }
  if (!oee.data || !stations.data) return <Loading error={oee.error || stations.error} />;
  const o = oee.data;
  const rejectRate = o.good + o.reject ? o.reject / (o.good + o.reject) : 0;
  const open = alerts.data || [];
  const crit = open.filter((a) => a.severity === 'crit').length;
  const delta = o.previous_shift_oee == null ? null : (o.oee - o.previous_shift_oee) * 100;

  return (
    <div className="sl-grid">
      <KpiTile className="sl-span-3" label={`OEE · shift ${o.shift}`} value={(o.oee * 100).toFixed(1)} unit="%"
        delta={delta == null ? undefined : `${delta < 0 ? '▼' : '▲'} ${Math.abs(delta).toFixed(1)} pts vs prev`} deltaGood={delta == null ? undefined : delta >= 0}
        sub={`target ${o.target * 100}%`} tone={o.oee < o.target ? 'sun' : undefined} />
      <KpiTile className="sl-span-3" label="Good modules" value={o.good.toLocaleString('en-US')} sub="this shift" />
      <KpiTile className="sl-span-3" label="Reject rate" value={(rejectRate * 100).toFixed(1)} unit="%"
        sub="limit 2.5%" tone={rejectRate > 0.025 ? 'crit' : undefined} />
      <KpiTile className="sl-span-3" label="Open alerts" value={String(open.length)}
        sub={`${crit} critical · ${open.length - crit} warning`} />

      <OeeBreakdown className="sl-span-4" title="OEE · A × P × Q" availability={o.availability}
        performance={o.performance} quality={o.quality} target={o.target} hints={o.hints} />
      <div className="sl-span-8 sl-grid" style={{ alignContent: 'start' }}>
        {stations.data.map((s) => (
          <StationCard key={s.id} className="sl-span-4" {...s} rejectLimit={s.id === 'IVT-01' ? 0.025 : 0.03} />
        ))}
      </div>

      <div className="sl-span-8">
        <div className="sl-section-head">
          <span className="sl-title">Open alerts</span>
          <a className="sl-btn sl-btn-ghost sl-btn-sm" href="#/alerts">View all</a>
        </div>
        <div className="sl-panel sl-list">
          {open.length === 0 && <div className="sl-empty sl-muted">No unacknowledged alerts.</div>}
          {open.slice(0, 3).map((a) => <AlertRow key={a.id} {...a} />)}
        </div>
      </div>
      <div className="sl-span-4 sl-panel sl-stack" style={{ gap: 12 }}>
        <div style={{ display: 'flex', gap: 10, alignItems: 'center' }}>
          <div className="sl-avatar">C</div><span className="sl-title">Ask Copilot</span>
        </div>
        <span className="sl-small sl-muted">Answers from live line data and the datasheets and SOPs.</span>
        {DEMO_QUESTIONS.map((q) => (
          <a key={q} className="sl-chip sl-small" href={`#/ask?q=${encodeURIComponent(q)}`}>{q}</a>
        ))}
      </div>
    </div>
  );
}
