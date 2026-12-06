import { useCallback, useEffect, useRef, useState } from 'react';

// Vite proxies /api/* to the FastAPI server (see vite.config.js).
async function request(path, options) {
  const res = await fetch(`/api${path}`, options);
  if (!res.ok) {
    // FastAPI puts the reason in `detail`, a string for errors the API raises itself.
    const detail = await res.json().then((b) => b.detail, () => null);
    throw new Error(typeof detail === 'string' ? detail : `${res.status} ${res.statusText}`);
  }
  return res.json();
}

export const get = (path) => request(path);

export const post = (path, body) =>
  request(path, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: body === undefined ? undefined : JSON.stringify(body),
  });

// Fetch a path (and optionally re-fetch every `interval` ms). path = null skips the fetch.
export function useApi(path, interval) {
  const [state, setState] = useState({ data: null, error: null });
  const latest = useRef(path);
  latest.current = path;
  const load = useCallback(() => {
    if (!path) return;
    // A slow response for a path we've since left (e.g. the shift changed) must not overwrite the new one.
    get(path)
      .then((data) => latest.current === path && setState({ data, error: null }))
      .catch((error) => latest.current === path && setState((s) => ({ ...s, error })));
  }, [path]);

  useEffect(() => {
    load();
    if (!interval) return undefined;
    const id = setInterval(load, interval);
    return () => clearInterval(id);
  }, [load, interval]);

  return { ...state, reload: load };
}
