// Page weight and load timing through headless Chrome (DevTools protocol, no packages).
// usage: node scripts/weigh_pages.mjs <out.json> <profile: full|2g|3g|nojs> <url> [url...]
import { spawn } from 'node:child_process';
import { mkdtempSync, writeFileSync, rmSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';

const [out, profile, ...urls] = process.argv.slice(2);
const CHROME = '/Applications/Google Chrome.app/Contents/MacOS/Google Chrome';
const NET = {
  '2g': { latency: 800, downloadThroughput: 50_000 / 8, uploadThroughput: 20_000 / 8 },
  '3g': { latency: 400, downloadThroughput: 400_000 / 8, uploadThroughput: 400_000 / 8 },
};
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
const dir = mkdtempSync(join(tmpdir(), 'weigh-'));
const chrome = spawn(CHROME, ['--headless=new', '--remote-debugging-port=0', `--user-data-dir=${dir}`,
  '--no-first-run', '--ignore-certificate-errors', '--no-default-browser-check', '--disable-extensions', 'about:blank'], { stdio: ['ignore', 'ignore', 'pipe'] });
const wsUrl = await new Promise((res, rej) => {
  let buf = '';
  chrome.stderr.on('data', (d) => { buf += d; const m = buf.match(/DevTools listening on (ws:\S+)/); if (m) res(m[1]); });
  setTimeout(() => rej(new Error('chrome did not start')), 20000);
});
const ws = new WebSocket(wsUrl);
await new Promise((r) => (ws.onopen = r));
let id = 0; const pending = new Map(); const listeners = [];
ws.onmessage = (e) => {
  const m = JSON.parse(e.data);
  if (m.id) { const p = pending.get(m.id); pending.delete(m.id); m.error ? p.rej(new Error(m.error.message)) : p.res(m.result); }
  else listeners.forEach((f) => f(m));
};
const send = (method, params = {}, sessionId) => new Promise((res, rej) => {
  const i = ++id; pending.set(i, { res, rej }); ws.send(JSON.stringify({ id: i, method, params, sessionId }));
});

const results = [];
for (const url of urls) {
  const { browserContextId } = await send('Target.createBrowserContext');
  const { targetId } = await send('Target.createTarget', { url: 'about:blank', browserContextId });
  const { sessionId: s } = await send('Target.attachToTarget', { targetId, flatten: true });
  const reqs = new Map(); let inflight = 0, lastNet = Date.now(), t0 = null;
  const on = (m) => {
    if (m.sessionId !== s) return;
    const p = m.params;
    if (m.method === 'Network.requestWillBeSent') {
      if (p.request.url.startsWith('data:')) return;
      if (!reqs.has(p.requestId)) inflight++;
      if (t0 === null) t0 = p.timestamp;
      reqs.set(p.requestId, { url: p.request.url, type: p.type, bytes: 0, start: p.timestamp - t0, prio: p.request.initialPriority });
      lastNet = Date.now();
    }
    if (m.method === 'Network.responseReceived') { const r = reqs.get(p.requestId); if (r) { r.type = p.type; r.status = p.response.status; r.enc = p.response.headers['content-encoding'] || ''; } }
    if (m.method === 'Network.dataReceived') lastNet = Date.now();
    if (m.method === 'Network.loadingFinished' || m.method === 'Network.loadingFailed') {
      const r = reqs.get(p.requestId); if (r && !r.done) { r.done = true; r.end = p.timestamp - t0; r.bytes = p.encodedDataLength || 0; r.failed = m.method === 'Network.loadingFailed'; inflight--; lastNet = Date.now(); }
    }
  };
  listeners.push(on);
  await send('Page.enable', {}, s); await send('Network.enable', {}, s);
  await send('Network.setCacheDisabled', { cacheDisabled: true }, s);
  await send('Emulation.setDeviceMetricsOverride', { width: 390, height: 844, deviceScaleFactor: 3, mobile: true }, s);
  if (NET[profile]) await send('Network.emulateNetworkConditions', { offline: false, ...NET[profile] }, s);
  if (profile === 'nojs') await send('Emulation.setScriptExecutionDisabled', { value: true }, s);
  else await send('Page.addScriptToEvaluateOnNewDocument', { source: `document.addEventListener('nav:loaded',()=>{window.__navAt=performance.now()})` }, s);
  await send('Page.navigate', { url }, s);
  const settle = async (quiet, cap) => { const st = Date.now(); await sleep(1500); while (Date.now() - st < cap) { if (inflight <= 0 && Date.now() - lastNet > quiet) return true; await sleep(250); } return false; };
  const settled = await settle(NET[profile] ? 5000 : 2500, NET[profile] ? 240000 : 40000);
  const ev = async (expression) => (await send('Runtime.evaluate', { expression, returnByValue: true }, s)).result.value;
  const sum = () => { const a = [...reqs.values()]; const byType = {}; let bytes = 0; for (const r of a) { bytes += r.bytes; byType[r.type] ??= { n: 0, bytes: 0 }; byType[r.type].n++; byType[r.type].bytes += r.bytes; } return { requests: a.length, bytes, byType }; };
  const first = sum();
  const timing = await ev(`(()=>{const f=performance.getEntriesByName('first-contentful-paint')[0];const n=performance.getEntriesByType('navigation')[0];return {fcpMs:f?Math.round(f.startTime):null,lcpMs:(()=>{const l=performance.getEntriesByType('largest-contentful-paint');return l.length?Math.round(l[l.length-1].startTime):null})(),domContentLoadedMs:n?Math.round(n.domContentLoadedEventEnd):null,loadMs:n?Math.round(n.loadEventEnd):null,navMenuMs:window.__navAt?Math.round(window.__navAt):null}})()`);
  const page = await ev(`(()=>({textChars:document.body.innerText.length,menuLinks:document.querySelectorAll('#nav-container a, #mobile-menu-container a').length,links:document.querySelectorAll('a[href]').length,lang:document.documentElement.lang,height:document.documentElement.scrollHeight}))()`);
  let scrolled = null;
  if (profile === 'full') {
    const h = page.height; for (let y = 0; y <= h + 844; y += 500) { await ev(`window.scrollTo({top:${y},behavior:'instant'})`); await sleep(200); }
    await settle(2500, 30000); scrolled = sum();
  }
  const all = [...reqs.values()].map((r) => ({ url: r.url, type: r.type, prio: r.prio, startS: +(r.start || 0).toFixed(2), endS: +(r.end || 0).toFixed(2), bytes: r.bytes, status: r.status, enc: r.enc, failed: !!r.failed, done: !!r.done }));
  results.push({ url, profile, settled, timing, page, first, scrolled, all });
  console.log(url, profile, JSON.stringify({ settled, ...timing, req: first.requests, kB: Math.round(first.bytes / 1000), scrolledKB: scrolled && Math.round(scrolled.bytes / 1000), scrolledReq: scrolled && scrolled.requests, menuLinks: page.menuLinks, chars: page.textChars }));
  listeners.splice(listeners.indexOf(on), 1);
  await send('Target.disposeBrowserContext', { browserContextId });
}
writeFileSync(out, JSON.stringify(results, null, 1));
ws.close(); chrome.kill(); await sleep(500); try { rmSync(dir, { recursive: true, force: true }); } catch {}
process.exit(0);
