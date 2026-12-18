// usage:
//   node render.mjs preview <html> <outDir> t1 t2 ...      -> PNG per time
//   node render.mjs frames  <html> <outDir> <from> <to>      -> JPEG for frame numbers [from, to)
import { spawn } from 'node:child_process';
import fs from 'node:fs';
import path from 'node:path';
const [, , mode, html, outDir, ...rest] = process.argv;
fs.mkdirSync(outDir, { recursive: true });
const port = 9400 + Math.floor(Math.random() * 400);
const chrome = spawn('/Applications/Google Chrome.app/Contents/MacOS/Google Chrome', [
  '--headless', '--hide-scrollbars', '--allow-file-access-from-files', '--force-color-profile=srgb', '--font-render-hinting=none',
  '--window-size=1920,1080', `--remote-debugging-port=${port}`, `--user-data-dir=${process.env.TMPDIR}/vid_profile_${port}`, 'about:blank'], { stdio: 'ignore' });
const sleep = ms => new Promise(r => setTimeout(r, ms));
let ws;
for (let i = 0; i < 80; i++) { try { const l = await (await fetch(`http://127.0.0.1:${port}/json/list`)).json(); const p = l.find(t => t.type === 'page'); if (p) { ws = p.webSocketDebuggerUrl; break; } } catch {} await sleep(150); }
const sock = new WebSocket(ws); let id = 0; const pending = {}; const errors = [];
sock.onmessage = e => { const m = JSON.parse(e.data);
  if (m.id && pending[m.id]) { pending[m.id](m); delete pending[m.id]; }
  if (m.method === 'Runtime.exceptionThrown') errors.push(m.params.exceptionDetails?.exception?.description || m.params.exceptionDetails?.text);
  if (m.method === 'Runtime.consoleAPICalled' && m.params.type === 'error') errors.push(m.params.args.map(a => a.value || a.description).join(' ')); };
await new Promise(r => sock.onopen = r);
const send = (method, params = {}) => new Promise(r => { const i = ++id; pending[i] = r; sock.send(JSON.stringify({ id: i, method, params })); });
const evalv = async (expression, awaitPromise = false) => { const r = await send('Runtime.evaluate', { expression, awaitPromise, returnByValue: true }); if (r.result?.exceptionDetails) throw new Error(JSON.stringify(r.result.exceptionDetails).slice(0, 400)); return r.result?.result?.value; };
await send('Page.enable'); await send('Runtime.enable');
await send('Emulation.setDeviceMetricsOverride', { width: 1920, height: 1080, deviceScaleFactor: 1, mobile: false });
await send('Page.navigate', { url: 'file://' + path.resolve(html) });
for (let i = 0; i < 100; i++) { await sleep(100); if (await evalv('document.readyState') === 'complete') break; }
await evalv('window.ready', true);
if (errors.length) console.log('PAGE ERRORS:', errors.slice(0, 5));
const frame = async (t, file, fmt) => {
  await evalv(`(seek(${t}), new Promise(r => requestAnimationFrame(() => requestAnimationFrame(r))))`, true);
  const r = await send('Page.captureScreenshot', fmt === 'png' ? { format: 'png' } : { format: 'jpeg', quality: 93 });
  fs.writeFileSync(file, Buffer.from(r.result.data, 'base64'));
};
const t0 = Date.now();
if (mode === 'preview') {
  for (const t of rest.map(Number)) await frame(t, path.join(outDir, `t${t.toFixed(2).padStart(6, '0')}.png`), 'png');
} else {
  const fps = await evalv('window.FPS'), [from, to] = rest.map(Number);
  for (let f = from; f < to; f++) {
    await frame(f / fps, path.join(outDir, `f${String(f).padStart(5, '0')}.jpg`), 'jpeg');
    if ((f - from) % 150 === 0) console.log(`frame ${f} (${((Date.now() - t0) / 1000).toFixed(0)} s)`);
  }
}
console.log(`done in ${((Date.now() - t0) / 1000).toFixed(1)} s`, errors.length ? `errors: ${errors.length}` : '');
sock.close(); chrome.kill();
