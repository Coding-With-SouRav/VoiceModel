#!/usr/bin/env python3
"""Web UI for Mithi TTS. Keep this file next to run.py, then:  python app.py
Open http://127.0.0.1:8000   (options: --port 8000 --device cpu|cuda)"""
import argparse, base64, io, json, threading, time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import soundfile as sf
from run import HERE, SR, Mithi

VOICES = {"female": ["charvi", "ahana", "vaidehi", "malini", "jahnavi"],
          "male": ["satvik", "anirban", "nakul", "vasant", "siddhant"]}

PAGE = r"""<!doctype html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>Mithi speech studio</title>
<style>
:root{color-scheme:light dark;--bg:#eef3f1;--card:#fff;--ink:#14302b;--line:#c5d5d0;--accent:#0b7a68;--on:#fff}
@media(prefers-color-scheme:dark){:root{--bg:#0f1c1a;--card:#172b27;--ink:#e3f0ec;--line:#31504a;--accent:#5fd0b8;--on:#082019}}
*{box-sizing:border-box}
body{margin:0;background:var(--bg);color:var(--ink);font:16px/1.5 system-ui,sans-serif}
main{max-width:720px;margin:auto;padding:24px 16px}
textarea,select,button{font:inherit;color:inherit;background:var(--card);border:1px solid var(--line);border-radius:8px;padding:10px}
textarea{width:100%;min-height:150px;font-size:1.2rem;resize:vertical}
.row{display:grid;grid-template-columns:repeat(auto-fit,minmax(160px,1fr));gap:12px;margin:12px 0}
label{display:grid;gap:4px}
button{width:100%;background:var(--accent);color:var(--on);border:0;font-weight:600;cursor:pointer}
button:disabled{opacity:.6;cursor:wait}
article{background:var(--card);border:1px solid var(--line);border-radius:8px;padding:14px;margin-top:12px}
.time{font-size:1.8rem;font-weight:700;color:var(--accent);font-variant-numeric:tabular-nums}
article p{margin:4px 0;overflow-wrap:anywhere}
audio{width:100%;margin-top:6px}
</style></head><body><main>
<h1>Mithi speech studio</h1>
<textarea id="text" aria-label="Text to speak" placeholder="Type or paste text here">नमस्ते! आप कैसे हैं?</textarea>
<div class="row">
 <label>Language<select id="lang"></select></label>
 <label>Voice type<select id="gender"><option value="female">Female</option><option value="male">Male</option></select></label>
 <label>Voice name<select id="voice"></select></label>
</div>
<button id="go">Speak</button>
<p id="status" role="status"></p>
<section id="history"></section>
</main>
<script>
const VOICES = __VOICES__;
const LANGS = {hi:"Hindi",en:"English",bn:"Bengali",gu:"Gujarati",kn:"Kannada",ml:"Malayalam",mr:"Marathi",or:"Odia",pa:"Punjabi",ta:"Tamil",te:"Telugu"};
const $ = id => document.getElementById(id);
const cap = s => s[0].toUpperCase() + s.slice(1);
for (const [k, v] of Object.entries(LANGS)) $("lang").add(new Option(v, k));
function fillVoices() {
  $("voice").replaceChildren(...VOICES[$("gender").value].map(v => new Option(cap(v), v)));
}
$("gender").onchange = fillVoices;
fillVoices();
let count = 0;

$("go").onclick = async () => {
  const text = $("text").value.trim();
  if (!text) { $("status").textContent = "Enter some text first."; return; }
  const body = {text, lang: $("lang").value, voice: $("voice").value};
  const start = performance.now();
  $("go").disabled = true;
  const tick = setInterval(() => {
    $("status").textContent = "Generating… " + ((performance.now() - start) / 1000).toFixed(1) + " s";
  }, 100);
  try {
    const res = await fetch("/speak", {method: "POST", headers: {"Content-Type": "application/json"}, body: JSON.stringify(body)});
    const d = await res.json();
    if (!res.ok) throw new Error(d.error);
    const total = (performance.now() - start) / 1000;
    const done = new Date(d.finished);
    const clock = done.toLocaleTimeString() + "." + String(done.getMilliseconds()).padStart(3, "0");
    const card = document.createElement("article");
    const add = (tag, content, cls) => {
      const el = document.createElement(tag);
      el.textContent = content;
      if (cls) el.className = cls;
      card.append(el);
      return el;
    };
    add("div", d.seconds.toFixed(3) + " s to generate", "time");
    add("p", `#${++count}, ${cap(body.voice)}, ${LANGS[body.lang]}. Completed at ${clock}`);
    add("p", `Audio length ${d.duration.toFixed(2)} s. Total wait in browser ${total.toFixed(3)} s.`);
    add("p", body.text);
    const audio = add("audio", "");
    audio.controls = true;
    audio.src = "data:audio/wav;base64," + d.audio;
    $("history").prepend(card);
    $("status").textContent = "Done.";
    document.querySelectorAll("audio").forEach(a => a.pause());
    audio.play().catch(() => $("status").textContent = "Done. Press play on the clip to hear it.");
  } catch (e) {
    $("status").textContent = "Could not generate: " + e.message;
  } finally {
    clearInterval(tick);
    $("go").disabled = false;
  }
};
</script></body></html>""".replace("__VOICES__", json.dumps(VOICES))

tts = None
lock = threading.Lock()   # one generation at a time


class Handler(BaseHTTPRequestHandler):
    def reply(self, code, data, kind="application/json"):
        self.send_response(code)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        if self.path == "/":
            self.reply(200, PAGE.encode(), "text/html; charset=utf-8")
        else:
            self.reply(404, b"not found", "text/plain")

    def do_POST(self):
        if self.path != "/speak":
            return self.reply(404, b"{}")
        try:
            req = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            with lock:
                t0 = time.perf_counter()
                audio = tts.synthesize(req["text"], lang=req["lang"], voice=req["voice"])
                seconds = time.perf_counter() - t0
                finished = int(time.time() * 1000)
            wav = io.BytesIO()
            sf.write(wav, audio, SR, format="WAV", subtype="PCM_16")
            print(f"{req['voice']} ({req['lang']}): generated in {seconds:.3f} s")
            out = {"seconds": seconds, "finished": finished, "duration": len(audio) / SR,
                   "audio": base64.b64encode(wav.getvalue()).decode()}
            self.reply(200, json.dumps(out).encode())
        except Exception as e:
            self.reply(500, json.dumps({"error": str(e)}).encode())


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=8000)
    ap.add_argument("--device", default=None)
    args = ap.parse_args()
    print("Loading model...")
    tts = Mithi(HERE, device=args.device)
    print(f"Ready: http://127.0.0.1:{args.port}")
    ThreadingHTTPServer(("127.0.0.1", args.port), Handler).serve_forever()