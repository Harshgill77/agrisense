// usage: node encode.mjs <outWithMusic.mp4> <outSilent.mp4>
import { spawn } from 'node:child_process';
import fs from 'node:fs';
import path from 'node:path';
const [, , outA, outB] = process.argv;
const here = path.dirname(new URL(import.meta.url).pathname);
const port = 9877;
const chrome = spawn('/Applications/Google Chrome.app/Contents/MacOS/Google Chrome', ['--headless', '--allow-file-access-from-files',
  `--remote-debugging-port=${port}`, `--user-data-dir=${process.env.TMPDIR}/enc_profile`, 'about:blank'], { stdio: 'ignore' });
const sleep = ms => new Promise(r => setTimeout(r, ms));
let ws;
for (let i = 0; i < 80; i++) { try { const l = await (await fetch(`http://127.0.0.1:${port}/json/list`)).json(); const p = l.find(t => t.type === 'page'); if (p) { ws = p.webSocketDebuggerUrl; break; } } catch {} await sleep(150); }
const sock = new WebSocket(ws); let id = 0; const pending = {};
sock.onmessage = e => { const m = JSON.parse(e.data); if (m.id && pending[m.id]) { pending[m.id](m); delete pending[m.id]; }
  if (m.method === 'Runtime.exceptionThrown') console.log('PAGE ERROR', JSON.stringify(m.params.exceptionDetails).slice(0, 300)); };
await new Promise(r => sock.onopen = r);
const send = (method, params = {}) => new Promise(r => { const i = ++id; pending[i] = r; sock.send(JSON.stringify({ id: i, method, params })); });
const evalv = async (expression) => { const r = await send('Runtime.evaluate', { expression, awaitPromise: true, returnByValue: true });
  if (r.result?.exceptionDetails) throw new Error(JSON.stringify(r.result.exceptionDetails).slice(0, 600)); return r.result?.result?.value; };
await send('Runtime.enable'); await send('Page.enable');
await send('Page.navigate', { url: 'file://' + path.join(here, 'encode.html') });
for (let i = 0; i < 100; i++) { await sleep(100); if (await evalv('document.readyState') === 'complete' && await evalv('typeof window.run')) break; }
const tin = [5.8, 19.4, 28.4, 40.6, 50.2, 59.2, 66.8];
const cues = {
  sections: [
    { t: 0, pad: 1, arp: 0, drums: 0, bass: 0, cutoff: 700 },
    { t: 5.8, pad: 1, arp: 0.07, drums: 0, bass: 0, cutoff: 1100 },
    { t: 13.8, pad: 1, arp: 0.08, drums: 0, bass: 0.16, cutoff: 1500 },
    { t: 19.4, pad: 1, arp: 0.09, drums: 0.5, bass: 0.18, cutoff: 1800 },
    { t: 59.2, pad: 1, arp: 0.08, drums: 0.42, bass: 0.18, cutoff: 1600 },
    { t: 66.8, pad: 1, arp: 0.09, drums: 0.5, bass: 0.18, cutoff: 2000 },
    { t: 73.0, pad: 1, arp: 0.05, drums: 0, bass: 0.14, cutoff: 1200 },
  ],
  whoosh: tin.map(t => t + 0.45),
  risers: [[12.4, 13.85], [71.6, 73.05]],
  impacts: [14.2, 73.4],
  clicks: [22.9, 23.6, 24.3, 25.0, 25.55, 36.3],
  chimes: [[26.4, 84], [33.6, 79], [61.0, 76], [62.2, 79]],
};
const nFrames = fs.readdirSync(path.join(here, 'frames')).filter(f => f.endsWith('.jpg')).length;
console.log('frames found:', nFrames);
const res = await evalv(`run(${JSON.stringify({ framesDir: 'frames', nFrames, fps: 30, dur: 80, cues })})`);
console.log('encoded:', JSON.stringify(res));
// Let Chrome download the finished files straight to disk (sending 150 MB through DevTools stalled).
for (const [which, out] of [['outA', outA], ['outB', outB]]) {
  const dir = path.dirname(out), name = path.basename(out);
  try { fs.unlinkSync(out); } catch {}
  await send('Browser.setDownloadBehavior', { behavior: 'allow', downloadPath: dir });
  const total = await evalv(`save('${which}', '${name}')`);
  for (let i = 0; i < 600; i++) { await sleep(500); if (fs.existsSync(out) && fs.statSync(out).size === total) break; }
  console.log('wrote', out, (fs.statSync(out).size / 1e6).toFixed(1), 'MB', fs.statSync(out).size === total ? 'complete' : 'INCOMPLETE');
}
sock.close(); chrome.kill();
