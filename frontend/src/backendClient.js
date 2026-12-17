// Same-origin requests use the Docker service or Vite's existing API proxy.
export async function requestApi(path, data, method = 'POST', options = {}) {
 const response = await fetch(path, {
  ...options, method, cache: 'no-store',
  headers: {'Content-Type': 'application/json', ...options.headers},
  ...(data !== undefined ? {body: JSON.stringify(data)} : {})
 });
 let result;
 try { result = await response.json(); }
 catch { throw new Error(`Backend returned an invalid response (${response.status})`); }
 if (!response.ok) throw new Error(result.error || `Request failed (${response.status})`);
 return result;
}

// Snapshot timestamps prevent a slow HTTP reply replacing newer socket telemetry.
// Commands are never retried: only the read-only state endpoint is polled.
export function subscribeState(socket, {onState, onConnected, onError}, {
 read = signal => requestApi('/api/state', undefined, 'GET', {signal}),
 intervalMs = 3000, timeoutMs = 5000
} = {}) {
 let stopped = false, latest = -Infinity, pending = null, freshAt = 0;
 const accept = state => {
  if (stopped || !Array.isArray(state?.drones) || !Number.isFinite(state.server_time)) return;
  if (state.server_time < latest) return;
  latest = state.server_time;
  freshAt = Date.now();
  onState(state);
  onConnected(Boolean(socket.connected));
 };
 const refresh = async () => {
  if (stopped || pending) return;
  const controller = new AbortController();
  pending = controller;
  const timer = setTimeout(() => controller.abort(), timeoutMs);
  try { accept(await read(controller.signal)); }
  catch (error) {
   if (!stopped && Date.now() - freshAt >= timeoutMs) {
    onConnected(false);
    onError(error.name === 'AbortError' ? new Error('Mission control connection timed out') : error);
   }
  } finally { clearTimeout(timer); if (pending === controller) pending = null; }
 };
 const connect = () => { onConnected(false); refresh(); };
 const disconnect = () => { if (!stopped) onConnected(false); };
 socket.on('state', accept);
 socket.on('connect', connect);
 socket.on('disconnect', disconnect);
 socket.on('connect_error', disconnect);
 const timer = setInterval(() => {
  if (Date.now() - freshAt >= timeoutMs) onConnected(false);
  if (!socket.connected || Date.now() - freshAt >= intervalMs) refresh();
 }, intervalMs);
 refresh();
 return () => {
  stopped = true;
  clearInterval(timer);
  pending?.abort();
  socket.off('state', accept);
  socket.off('connect', connect);
  socket.off('disconnect', disconnect);
  socket.off('connect_error', disconnect);
  socket.disconnect();
 };
}
