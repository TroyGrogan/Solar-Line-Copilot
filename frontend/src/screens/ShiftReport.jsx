import { useState } from 'react';
import { post, useApi } from '../api.js';
import { Button, StatusPill } from '../components/controls.jsx';
import { Markdown } from '../components/copilot.jsx';
import { KpiTile, OeeBreakdown } from '../components/data.jsx';

export default function ShiftReport({ shift }) {
  const [report, setReport] = useState(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState(null);
  const erp = useApi('/erp/status', 10000);

  async function generate() {
    setBusy(true);
    setError(null);
    try {
      setReport(await post(`/reports/shift?line=1&shift=${shift}`));
    } catch (e) {
      setError(e);
    } finally {
      setBusy(false);
    }
  }

  const o = report?.oee;
  const e = erp.data;
  return (
    <div className="sl-grid">
      <div className="sl-span-8 sl-panel sl-stack" style={{ gap: 16, padding: 24 }}>
        {!report ? (
          <div className="sl-stack" style={{ gap: 12, justifyItems: 'start' }}>
            <div className="sl-title">Daily shift report</div>
            <div className="sl-muted">One click: the copilot reads the shift's OEE, alerts and traces and writes the summary for the next shift.</div>
            <Button variant="primary" onClick={generate} disabled={busy}>{busy ? 'Generating…' : 'Generate shift report'}</Button>
            {error && <div className="sl-small sl-fg-crit">{error.message}</div>}
          </div>
        ) : (
          <>
            <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'baseline' }}>
              <div className="sl-title" style={{ fontSize: 18 }}>{report.title}</div>
              <span className="sl-small sl-faint">Generated {report.generated}</span>
            </div>
            <div className="sl-grid" style={{ gap: 12 }}>
              <KpiTile className="sl-span-3" label="OEE" value={(o.oee * 100).toFixed(1)} unit="%" sub={`target ${o.target * 100}%`} tone={o.oee < o.target ? 'sun' : undefined} />
              <KpiTile className="sl-span-3" label="Good" value={o.good.toLocaleString('en-US')} />
              <KpiTile className="sl-span-3" label="Rejected" value={String(o.reject)} tone="crit" />
              <KpiTile className="sl-span-3" label="Downtime" value={String(o.downtime_min)} unit="min" />
            </div>
            <div className="sl-msg-bubble sl-stack" style={{ gap: 12 }}>
              {report.sections.map((s) => (
                <div key={s.heading}>
                  <div className="sl-label" style={{ marginBottom: 4 }}>{s.heading}</div>
                  <Markdown text={s.body} />
                </div>
              ))}
            </div>
            <div style={{ display: 'flex', gap: 8 }}>
              <Button onClick={() => navigator.clipboard?.writeText(report.sections.map((s) => `${s.heading}\n${s.body}`).join('\n\n'))}>Copy as text</Button>
              <Button variant="ghost" onClick={generate} disabled={busy}>Regenerate</Button>
            </div>
          </>
        )}
      </div>

      <aside className="sl-span-4 sl-stack">
        {o && <OeeBreakdown title="OEE · A × P × Q" availability={o.availability} performance={o.performance} quality={o.quality} target={o.target} />}
        {e && (
          <div className="sl-panel sl-stack" style={{ gap: 12 }}>
            <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
              <span className="sl-title">ERP sync</span><StatusPill state={e.state} label={e.label} />
            </div>
            <div className="sl-small sl-muted">{e.system} · behind an ERP interface · synced {e.last_sync}</div>
            {e.error && <div className="sl-small sl-fg-crit">{e.error}</div>}
            {e.work_order ? (
              <div style={{ display: 'grid', gridTemplateColumns: 'auto 1fr', gap: '6px 12px' }}>
                <span className="sl-small sl-muted">Pulled</span><span className="sl-mono-sm">{e.work_order} · {e.ordered.toLocaleString('en-US')} × {e.product}</span>
                <span className="sl-small sl-muted">Finished</span><span className="sl-mono-sm">{e.finished.toLocaleString('en-US')} on the line</span>
                <span className="sl-small sl-muted">Pushed</span><span className="sl-mono-sm">{e.pushed_finished.toLocaleString('en-US')} in the ERP</span>
                <span className="sl-small sl-muted">Remaining</span><span className="sl-mono-sm">{Math.max(0, e.ordered - e.pushed_finished).toLocaleString('en-US')}</span>
              </div>
            ) : <div className="sl-small sl-muted">No open work order.</div>}
          </div>
        )}
      </aside>
    </div>
  );
}
