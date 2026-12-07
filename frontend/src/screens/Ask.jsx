import { useEffect, useRef, useState } from 'react';
import { post, useApi } from '../api.js';
import { Button } from '../components/controls.jsx';
import { ChatMessage, Markdown, ModelPicker } from '../components/copilot.jsx';
import { DEMO_QUESTIONS } from './Overview.jsx';

export default function Ask({ query, chat, setChat }) {
  const [draft, setDraft] = useState('');
  const [busy, setBusy] = useState(false);
  // Until you pick one, the API's default applies: the provider that has a key in .env.
  const defaults = useApi('/providers', 10000);  // re-checked: the API may still be starting when the page loads
  const [picked, setModel] = useState(null);
  const model = picked ?? defaults.data?.default ?? { provider: 'anthropic', model: 'claude-haiku-5-5', effort: 'low' };
  const asked = useRef(false);
  const end = useRef(null);

  async function send(question) {
    const q = question.trim();
    if (!q || busy) return;
    setDraft('');
    setBusy(true);
    setChat((c) => [...c, { role: 'user', text: q }]);
    try {
      const res = await post('/ask', { question: q, ...picked });
      setChat((c) => [...c, { role: 'agent', ...res }]);
    } catch (e) {
      setChat((c) => [...c, { role: 'agent', answer: `The request failed: ${e.message}`, tool_calls: [], citations: [], error: true }]);
    } finally {
      setBusy(false);
    }
  }

  // Arriving from an Overview chip (#/ask?q=...) sends that question once.
  useEffect(() => {
    if (query.q && !asked.current) {
      asked.current = true;
      window.history.replaceState(null, '', '#/ask');
      send(query.q);
    }
  }, [query.q]); // eslint-disable-line react-hooks/exhaustive-deps

  useEffect(() => { end.current?.scrollIntoView({ block: 'end' }); }, [chat, busy]);

  return (
    <div style={{ display: 'grid', gridTemplateColumns: '1fr 280px', gap: 24, height: '100%' }}>
      <div style={{ display: 'grid', gridTemplateRows: '1fr auto', gap: 16, minHeight: 0 }}>
        <div className="sl-stack" style={{ gap: 24, overflow: 'auto', alignContent: 'start' }}>
          {chat.length === 0 && (
            <div className="sl-empty sl-muted">Ask about the line, a module, or a document. Every answer shows the tools it called and its sources.</div>
          )}
          {chat.map((m, i) =>
            m.role === 'user' ? (
              <ChatMessage key={i} role="user">{m.text}</ChatMessage>
            ) : (
              <ChatMessage key={i} role="agent" tools={m.tool_calls} citations={m.citations}
                meta={m.error ? 'error' : `${m.provider} · ${m.model} · effort ${m.effort}`}>
                <Markdown text={m.answer} />
              </ChatMessage>
            ),
          )}
          {busy && (
            <ChatMessage role="agent" meta={`${model.provider} · ${model.model}`}
              tools={[{ name: 'working', args: {}, status: 'running' }]}>
              <span className="sl-muted">Working on it…</span>
            </ChatMessage>
          )}
          <div ref={end} />
        </div>

        <form className="sl-panel" style={{ padding: 12, display: 'grid', gap: 10 }}
          onSubmit={(e) => { e.preventDefault(); send(draft); }}>
          <div style={{ display: 'flex', gap: 8, flexWrap: 'wrap' }}>
            {DEMO_QUESTIONS.map((q) => (
              <button key={q} type="button" className="sl-chip sl-small" onClick={() => send(q)}>{q}</button>
            ))}
          </div>
          <div style={{ display: 'flex', gap: 8 }}>
            <input className="sl-input" style={{ flex: 1 }} value={draft} onChange={(e) => setDraft(e.target.value)}
              placeholder="Ask about the line, a module, or a document…" aria-label="Question" />
            <Button variant="primary" type="submit" disabled={busy}>Ask</Button>
          </div>
        </form>
      </div>

      <aside className="sl-stack" style={{ gap: 16 }}>
        <div className="sl-panel sl-stack" style={{ gap: 12 }}>
          <span className="sl-title">Model</span>
          <ModelPicker value={model} onChange={setModel} />
        </div>
        <div className="sl-panel sl-stack" style={{ gap: 8 }}>
          <span className="sl-title">Tools available</span>
          {['get_oee', 'trace_module', 'list_alerts', 'search_docs'].map((t) => (
            <div key={t} className="sl-mono sl-fg-cell">{t}</div>
          ))}
        </div>
      </aside>
    </div>
  );
}
