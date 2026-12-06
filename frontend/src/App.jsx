import { useEffect, useState } from 'react';
import { useApi } from './api.js';
import { AppShell } from './components/AppShell.jsx';
import Overview from './screens/Overview.jsx';
import Ask from './screens/Ask.jsx';
import Trace from './screens/Trace.jsx';
import Alerts from './screens/Alerts.jsx';
import Documents from './screens/Documents.jsx';
import ShiftReport from './screens/ShiftReport.jsx';

const SHIFT_NAMES = { 1: '1st shift · 06:00–14:00', 2: '2nd shift · 14:00–22:00', 3: '3rd shift · 22:00–06:00' };

const SCREENS = {
  overview: { title: 'Overview', Screen: Overview, subtitle: (s) => `Line 1 · ${SHIFT_NAMES[s]}` },
  ask: { title: 'Ask Copilot', Screen: Ask, subtitle: () => 'Line data + documents' },
  trace: { title: 'Module trace', Screen: Trace, showShift: false },
  alerts: { title: 'Alerts', Screen: Alerts, subtitle: () => 'Rules and anomaly flags' },
  docs: { title: 'Documents', Screen: Documents, subtitle: () => 'Sources for search_docs', showShift: false, showLine: false },
  report: { title: 'Shift report', Screen: ShiftReport, subtitle: (s) => `Line 1 · ${SHIFT_NAMES[s]}` },
};

// "#/ask?q=Why..." -> { page: 'ask', query: { q: 'Why...' } }
function parseHash() {
  const [path, qs] = window.location.hash.replace(/^#\/?/, '').split('?');
  return { page: SCREENS[path] ? path : 'overview', query: Object.fromEntries(new URLSearchParams(qs)) };
}

export default function App() {
  const [route, setRoute] = useState(parseHash);
  const [picked, setPicked] = useState(null); // null: follow the line's current shift
  const [theme, setTheme] = useState('dark');
  const [chat, setChat] = useState([]); // kept here so the conversation survives switching screens

  useEffect(() => {
    const onHash = () => setRoute(parseHash());
    window.addEventListener('hashchange', onHash);
    return () => window.removeEventListener('hashchange', onHash);
  }, []);

  useEffect(() => { document.documentElement.dataset.theme = theme; }, [theme]);

  const health = useApi('/health', 5000);
  const erp = useApi('/erp/status', 30000);
  const openAlerts = useApi('/alerts?acknowledged=false', 5000);
  const shift = picked ?? health.data?.shift ?? 1;

  const cfg = SCREENS[route.page];
  const { Screen } = cfg;
  return (
    <AppShell
      active={route.page}
      title={cfg.title}
      subtitle={cfg.subtitle?.(shift)}
      showShift={cfg.showShift !== false}
      showLine={cfg.showLine !== false}
      shift={shift}
      onShift={setPicked}
      live={!!health.data && !health.error}
      erp={erp.data}
      counts={{ alerts: openAlerts.data?.length }}
      theme={theme}
      onTheme={() => setTheme(theme === 'dark' ? 'light' : 'dark')}
    >
      <Screen shift={shift} query={route.query} chat={chat} setChat={setChat} onAlertsChanged={openAlerts.reload} />
    </AppShell>
  );
}
