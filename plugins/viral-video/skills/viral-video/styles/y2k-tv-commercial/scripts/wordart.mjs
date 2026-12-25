#!/usr/bin/env node
/**
 * Render Y2K 3D WordArt / red-gold swallowtail ribbon / starburst stickers / marquee bulbs
 * via HTML+CSS+SVG in local headless Chrome (CDP, zero npm deps) and composite onto a clean
 * 720x1280 30fps master MP4 using FFmpeg.
 *
 * Usage:
 *   node scripts/wordart.mjs <clean_master.mp4> <cues.json> <output.mp4> [--marquee on|off] [--scanlines on|off]
 */
import { spawn, execFileSync } from "node:child_process";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import { fileURLToPath, pathToFileURL } from "node:url";

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const HTML_PATH = path.resolve(__dirname, "../templates/wordart.html");

function usage() {
  console.error("Usage: node wordart.mjs <clean_master.mp4> <cues.json> <output.mp4> [--marquee on|off] [--scanlines on|off]");
  process.exit(2);
}

const pos = [];
let marquee = true;
let scanlines = true;
for (let i = 2; i < process.argv.length; i++) {
  const a = process.argv[i];
  if (a === "--marquee") { marquee = process.argv[++i] !== "off"; }
  else if (a === "--scanlines") { scanlines = process.argv[++i] !== "off"; }
  else if (a === "-h" || a === "--help") { usage(); }
  else pos.push(a);
}
if (pos.length < 3) usage();

const cleanSrc = path.resolve(pos[0]);
const cuesPath = path.resolve(pos[1]);
const outMp4 = path.resolve(pos[2]);

if (!fs.existsSync(cleanSrc)) throw new Error(`Missing clean master: ${cleanSrc}`);
if (!fs.existsSync(cuesPath)) throw new Error(`Missing cues JSON: ${cuesPath}`);
if (!fs.existsSync(HTML_PATH)) throw new Error(`Missing HTML template: ${HTML_PATH}`);

const cues = JSON.parse(fs.readFileSync(cuesPath, "utf8"));
if (!Array.isArray(cues) || cues.length === 0) throw new Error("cues.json must be a non-empty JSON array");
for (const c of cues) {
  if (typeof c.s !== "number" || typeof c.e !== "number" || !(c.s < c.e) || !c.text) {
    throw new Error(`Invalid cue entry: ${JSON.stringify(c)}`);
  }
}

function findChrome() {
  const candidates = [
    process.env.CHROME_PATH,
    "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
    "/Applications/Chromium.app/Contents/MacOS/Chromium",
    "/usr/bin/google-chrome",
    "/usr/bin/chromium",
    "/usr/bin/chromium-browser",
  ].filter(Boolean);
  for (const p of candidates) {
    if (fs.existsSync(p)) return p;
  }
  throw new Error("Chrome/Chromium not found. Set CHROME_PATH env var.");
}

const FPS = 30;
const CHROME = findChrome();
const USER_DATA = fs.mkdtempSync(path.join(os.tmpdir(), "y2k-wordart-cdp-"));

const probeOut = execFileSync("ffprobe", [
  "-v", "error", "-select_streams", "v:0",
  "-show_entries", "stream=width,height,duration", "-of", "json", cleanSrc,
], { encoding: "utf8" });
const vStream = JSON.parse(probeOut).streams[0];
const W = Number(vStream.width), H = Number(vStream.height);
const dur = parseFloat(vStream.duration);
const dpr = Math.min(W, H) / 720;
const CW = Math.round(W / dpr), CH = Math.round(H / dpr);
const bitrate = W * H >= 1920 * 1080 ? "10M" : "6M";
const totalFrames = Math.round(dur * FPS);
fs.mkdirSync(path.dirname(outMp4), { recursive: true });

const t0 = performance.now();
const chrome = spawn(CHROME, [
  "--headless=new",
  "--disable-dev-shm-usage",
  "--hide-scrollbars",
  `--window-size=${CW},${CH}`,
  "--remote-debugging-port=0",
  `--user-data-dir=${USER_DATA}`,
  "about:blank",
], { stdio: ["ignore", "pipe", "pipe"] });

const wsUrl = await new Promise((resolve, reject) => {
  let buf = "";
  const timer = setTimeout(() => reject(new Error("Chrome CDP timeout: " + buf)), 15000);
  chrome.stderr.on("data", (d) => {
    buf += d.toString();
    const m = buf.match(/DevTools listening on (ws:\/\/[^\s]+)/);
    if (m) { clearTimeout(timer); resolve(m[1]); }
  });
  chrome.on("exit", (code) => { clearTimeout(timer); reject(new Error(`Chrome exited ${code}: ${buf}`)); });
});

class CDP {
  constructor(url) {
    this.ws = new WebSocket(url);
    this.id = 0;
    this.pending = new Map();
    this.ready = new Promise((res, rej) => {
      this.ws.onopen = res;
      this.ws.onerror = rej;
    });
    this.ws.onmessage = (ev) => {
      const msg = JSON.parse(ev.data.toString());
      if (msg.id && this.pending.has(msg.id)) {
        const { res, rej } = this.pending.get(msg.id);
        this.pending.delete(msg.id);
        if (msg.error) rej(new Error(JSON.stringify(msg.error)));
        else res(msg.result);
      }
    };
  }
  async send(method, params = {}, sessionId = undefined) {
    await this.ready;
    const id = ++this.id;
    const payload = { id, method, params };
    if (sessionId) payload.sessionId = sessionId;
    return new Promise((res, rej) => {
      this.pending.set(id, { res, rej });
      this.ws.send(JSON.stringify(payload));
    });
  }
  close() { try { this.ws.close(); } catch {} }
}

let cdp;
try {
  cdp = new CDP(wsUrl);
  const { targetId } = await cdp.send("Target.createTarget", { url: pathToFileURL(HTML_PATH).href });
  const { sessionId } = await cdp.send("Target.attachToTarget", { targetId, flatten: true });
  await cdp.send("Page.enable", {}, sessionId);
  await cdp.send("Emulation.setDeviceMetricsOverride", { width: CW, height: CH, deviceScaleFactor: dpr, mobile: false }, sessionId);
  await cdp.send("Emulation.setDefaultBackgroundColorOverride", { color: { r: 0, g: 0, b: 0, a: 0 } }, sessionId);
  await new Promise((r) => setTimeout(r, 500));
  await cdp.send("Runtime.evaluate", { expression: "document.fonts.ready", awaitPromise: true }, sessionId);

  const cfgExpr = `window.configure(${JSON.stringify(cues)}, ${JSON.stringify({ marquee, scanlines, width: CW, height: CH })})`;
  await cdp.send("Runtime.evaluate", { expression: cfgExpr }, sessionId);

  await cdp.send("Runtime.evaluate", { expression: "window.renderFrame(-1, 30)" }, sessionId);
  const blankPng = Buffer.from(
    (await cdp.send("Page.captureScreenshot", { format: "png", omitBackground: true }, sessionId)).data,
    "base64"
  );

  const ff = spawn("ffmpeg", [
    "-loglevel", "error", "-y",
    "-i", cleanSrc,
    "-f", "image2pipe", "-vcodec", "png", "-r", String(FPS), "-i", "pipe:0",
    "-filter_complex", `[0:v]scale=${W}:${H},setsar=1,fps=${FPS}[base];[1:v]scale=${W}:${H}[ov];[base][ov]overlay=0:0:eof_action=pass:repeatlast=0[v]`,
    "-map", "[v]", "-map", "0:a:0",
    "-c:v", "libx264", "-pix_fmt", "yuv420p", "-b:v", bitrate,
    "-c:a", "copy",
    "-movflags", "+faststart",
    outMp4,
  ], { stdio: ["pipe", "inherit", "inherit"] });

  const writeFrame = (buf) => ff.stdin.write(buf)
    ? Promise.resolve()
    : new Promise((r) => ff.stdin.once("drain", r));

  let captured = 0;
  for (let f = 0; f < totalFrames; f++) {
    const t = f / FPS;
    const isActive = cues.some((c) => t >= c.s && t < c.e);
    if (!isActive) {
      await writeFrame(blankPng);
      continue;
    }
    await cdp.send("Runtime.evaluate", { expression: `window.renderFrame(${f}, ${FPS})` }, sessionId);
    const { data } = await cdp.send("Page.captureScreenshot", { format: "png", omitBackground: true }, sessionId);
    await writeFrame(Buffer.from(data, "base64"));
    captured++;
  }

  ff.stdin.end();
  const ffCode = await new Promise((res) => ff.on("close", res));
  if (ffCode !== 0) throw new Error(`FFmpeg exited with code ${ffCode}`);

  const elapsed = ((performance.now() - t0) / 1000).toFixed(2);
  console.log(JSON.stringify({ ok: true, output: outMp4, total_frames: totalFrames, captured_frames: captured, elapsed_s: Number(elapsed) }));
} finally {
  if (cdp) cdp.close();
  const exited = new Promise((res) => chrome.once("exit", res));
  try { chrome.kill("SIGTERM"); } catch {}
  await Promise.race([exited, new Promise((r) => setTimeout(r, 1500))]);
  try { chrome.kill("SIGKILL"); } catch {}
  try { fs.rmSync(USER_DATA, { recursive: true, force: true, maxRetries: 5, retryDelay: 100 }); } catch {}
}
