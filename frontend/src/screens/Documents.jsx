import { useState } from 'react';
import { useApi } from '../api.js';
import { Loading, Segmented, cx } from '../components/controls.jsx';
import { SpecTable } from '../components/data.jsx';

export default function Documents() {
  const docs = useApi('/documents');
  const [type, setType] = useState('all');
  const [selected, setSelected] = useState('slc-400m');
  const doc = useApi(`/documents/${selected}`);
  const [draft, setDraft] = useState('temperature coefficient 400W');
  const [query, setQuery] = useState(draft);
  const search = useApi(query ? `/documents/search?q=${encodeURIComponent(query)}` : null);

  if (!docs.data) return <Loading error={docs.error} />;
  const list = docs.data.filter((d) => type === 'all' || d.type === type);
  const d = doc.data;

  return (
    <div className="sl-grid">
      <div className="sl-span-4 sl-stack" style={{ gap: 12 }}>
        <Segmented label="Type" value={type} onChange={setType} options={[
          { value: 'all', label: 'All', count: docs.data.length },
          { value: 'datasheet', label: 'Datasheets', count: docs.data.filter((x) => x.type === 'datasheet').length },
          { value: 'sop', label: 'SOPs', count: docs.data.filter((x) => x.type === 'sop').length },
        ]} />
        <div className="sl-panel sl-list">
          {list.map((x) => (
            <button key={x.id} type="button" className={cx('sl-doc-row', x.id === selected && 'is-on')} onClick={() => setSelected(x.id)}>
              <span className="sl-body-strong">{x.title}</span>
              <span className="sl-small sl-muted">{x.type === 'sop' ? 'SOP' : 'Datasheet'}{x.pages ? ` · ${x.pages} pages` : ''} · {x.chunks} chunks</span>
            </button>
          ))}
        </div>
      </div>

      <div className="sl-span-8 sl-stack">
        {d && (
          <>
            <div className="sl-panel">
              <div className="sl-title">{d.title}</div>
              <div className="sl-small sl-muted">{d.summary || `${d.chunks} chunks`}</div>
            </div>
            {d.specs.length > 0
              ? <SpecTable title="Extracted specs" source="doc_specs · ranges span the power classes" rows={d.specs} />
              : <div className="sl-panel sl-empty sl-muted">No specs extracted from this document yet.</div>}
          </>
        )}
        <form className="sl-panel sl-stack" style={{ gap: 10 }} onSubmit={(e) => { e.preventDefault(); setQuery(draft); }}>
          <div className="sl-section-head" style={{ marginBottom: 0 }}>
            <span className="sl-title">Test retrieval</span>
            {search.data && <span className="sl-small sl-muted">top {search.data.results.length} of {search.data.total_chunks} chunks</span>}
          </div>
          <input className="sl-input" value={draft} onChange={(e) => setDraft(e.target.value)} aria-label="Search query" />
          {search.data?.results.map((c) => (
            <div key={`${c.doc_id}-${c.chunk}`} className="sl-chunk">
              <div style={{ display: 'flex', justifyContent: 'space-between' }}>
                <span className="sl-small sl-body-strong">{c.doc} · {c.page ? `p.${c.page}` : c.section} · chunk {c.chunk}</span>
                <span className="sl-mono-sm sl-faint">score {c.score}</span>
              </div>
              <div className="sl-small sl-muted" style={{ whiteSpace: 'pre-line' }}>{c.text}</div>
            </div>
          ))}
          {search.data?.results.length === 0 && <div className="sl-small sl-muted">No matching chunks.</div>}
        </form>
      </div>
    </div>
  );
}
