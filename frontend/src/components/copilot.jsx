import { useState } from 'react';
import { Glyph, Segmented, cx } from './controls.jsx';

const fmtArgs = (a = {}) =>
  Object.entries(a).map(([k, v]) => `${k}=${typeof v === 'string' ? `"${v}"` : v}`).join(', ');

export function ToolCall({ name, args, status = 'done', ms, summary, result, defaultOpen = false }) {
  const [open, setOpen] = useState(defaultOpen);
  return (
    <div className={cx('sl-tool', `is-${status}`)}>
      <button type="button" className="sl-tool-head" aria-expanded={open} onClick={() => setOpen(!open)}>
        <span className="sl-tool-status">
          {status === 'running' ? <span className="sl-spin" /> : <Glyph shape={status === 'error' ? 'cross' : 'check'} />}
        </span>
        <span className="sl-mono sl-tool-sig"><span className="sl-tool-name">{name}</span>({fmtArgs(args)})</span>
        {ms != null && <span className="sl-mono-sm sl-faint">{ms} ms</span>}
        <span className="sl-tool-caret" aria-hidden="true">{open ? '−' : '+'}</span>
      </button>
      {summary && !open && <div className="sl-tool-summary sl-small sl-muted">{summary}</div>}
      {open && <pre className="sl-tool-result sl-mono-sm">{result || JSON.stringify({ name, args, summary }, null, 2)}</pre>}
    </div>
  );
}

// Just enough markdown for agent answers: paragraphs, "- " lists, **bold**, and [n] citation refs.
function inline(text) {
  return text.split(/(\*\*[^*]+\*\*|\[\d+\])/g).map((part, i) => {
    if (part.startsWith('**')) return <strong key={i}>{part.slice(2, -2)}</strong>;
    if (/^\[\d+\]$/.test(part)) return <span key={i} className="sl-ref">{part.slice(1, -1)}</span>;
    return part;
  });
}

export function Markdown({ text = '' }) {
  return text.split(/\n{2,}/).map((block, i) => {
    const lines = block.split('\n');
    if (lines.every((l) => l.startsWith('- '))) {
      return <ul key={i}>{lines.map((l, j) => <li key={j}>{inline(l.slice(2))}</li>)}</ul>;
    }
    return <p key={i}>{inline(block)}</p>;
  });
}

export function ChatMessage({ role, meta, tools = [], citations = [], children }) {
  const agent = role !== 'user';
  return (
    <div className={cx('sl-msg', agent ? 'sl-msg-agent' : 'sl-msg-user')}>
      {agent && <div className="sl-avatar" aria-hidden="true">C</div>}
      <div className="sl-msg-col">
        {agent && meta && <div className="sl-msg-meta sl-small sl-faint">Copilot · {meta}</div>}
        {tools.length > 0 && <div className="sl-msg-tools">{tools.map((t, i) => <ToolCall key={i} {...t} />)}</div>}
        <div className="sl-msg-bubble">{children}</div>
        {citations.length > 0 && (
          <div className="sl-msg-cites">
            {citations.map((c, i) => <span key={i} className="sl-cite sl-small"><span className="sl-cite-n">{i + 1}</span>{c}</span>)}
          </div>
        )}
      </div>
    </div>
  );
}

export const MODELS = {
  // The first model is the default when switching provider.
  anthropic: ['claude-haiku-5-5', 'claude-sonnet-5-5', 'claude-opus-5-5'],
  openai: ['gpt-5.6-luna', 'gpt-5.5', 'gpt-5', 'gpt-5-mini'],
};

// Controlled: value = { provider, model, effort }. Effort sets how much the model reasons before
// answering: Claude's effort (its thinking is adaptive), OpenAI's reasoning effort.
export function ModelPicker({ value, onChange, compact }) {
  const { provider, model, effort } = value;
  const set = (patch) => onChange({ ...value, ...patch });
  const effortLabel = provider === 'openai' ? 'Reasoning effort' : 'Effort';
  return (
    <div className={cx('sl-picker', compact && 'sl-picker-compact')}>
      <div className="sl-field">
        <span className="sl-label">Provider</span>
        <Segmented size="sm" label="Provider" value={provider}
          options={[{ value: 'anthropic', label: 'Anthropic' }, { value: 'openai', label: 'OpenAI' }]}
          onChange={(p) => set({ provider: p, model: MODELS[p][0] })} />
      </div>
      <label className="sl-field">
        <span className="sl-label">Model</span>
        <select className="sl-select sl-mono-sm" value={model} onChange={(e) => set({ model: e.target.value })}>
          {MODELS[provider].map((m) => <option key={m} value={m}>{m}</option>)}
        </select>
      </label>
      <div className="sl-field">
        <span className="sl-label">{effortLabel}</span>
        <Segmented size="sm" label={effortLabel} value={effort}
          options={[{ value: 'low', label: 'Low' }, { value: 'medium', label: 'Med' }, { value: 'high', label: 'High' }]}
          onChange={(e) => set({ effort: e })} />
      </div>
    </div>
  );
}
