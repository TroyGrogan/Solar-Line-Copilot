import { useState } from 'react';
import { useApi } from '../api.js';
import { Button, Loading, StatusPill } from '../components/controls.jsx';
import { SpecTable, TraceTimeline } from '../components/data.jsx';

function Field({ label, children }) {
  return <div><div className="sl-label">{label}</div>{children}</div>;
}

export default function Trace() {
  const [draft, setDraft] = useState('SN-000123');
  const [serial, setSerial] = useState('SN-000123');
  const { data: m, error } = useApi(serial ? `/modules/${encodeURIComponent(serial)}/trace` : null);

  return (
    <div className="sl-stack" style={{ gap: 20 }}>
      <form style={{ display: 'flex', gap: 8, maxWidth: 520 }} onSubmit={(e) => { e.preventDefault(); setSerial(draft.trim()); }}>
        <input className="sl-input sl-mono" style={{ flex: 1 }} value={draft} onChange={(e) => setDraft(e.target.value)} aria-label="Serial number" />
        <Button variant="primary" type="submit">Trace</Button>
      </form>

      {error && error.message.startsWith('404') ? (
        <div className="sl-panel sl-empty">No module with serial <span className="sl-mono">{serial}</span>.</div>
      ) : !m || m.serial !== serial.toUpperCase() ? (
        <Loading error={error} />
      ) : (
        <>
          <div className="sl-panel" style={{ display: 'flex', gap: 32, alignItems: 'center', flexWrap: 'wrap' }}>
            <Field label="Serial"><div className="sl-mono" style={{ fontSize: 20, lineHeight: '28px' }}>{m.serial}</div></Field>
            <Field label="Result"><StatusPill state={m.result} /></Field>
            <Field label="Pmax"><div className="sl-num-md">{m.pmax_w ?? '—'} <span className="sl-small sl-muted">W</span></div></Field>
            <Field label="Product"><div className="sl-body-strong">{m.product}</div></Field>
            <Field label="Work order"><div className="sl-mono">{m.work_order}</div></Field>
            <Field label="Line · shift"><div>Line {m.line} · shift {m.shift}</div></Field>
            <a className="sl-btn sl-btn-secondary sl-btn-sm" style={{ marginLeft: 'auto' }}
              href={`#/ask?q=${encodeURIComponent(`Trace module ${m.serial} through every station.`)}`}>Ask Copilot about this module</a>
          </div>
          <div className="sl-grid">
            <div className="sl-span-7 sl-panel">
              <div className="sl-section-head">
                <span className="sl-title">Path through the line</span>
                <span className="sl-small sl-muted">{m.steps.length} stations</span>
              </div>
              <TraceTimeline steps={m.steps} />
            </div>
            <div className="sl-span-5">
              <SpecTable title="Measured vs nameplate" source={`${m.product} datasheet`}
                columns={['Parameter', 'Measured', 'Nameplate']} rows={m.vs_nameplate} />
            </div>
          </div>
        </>
      )}
    </div>
  );
}
