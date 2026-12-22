"""Listen-and-pick tool for tracks where rekordbox and Beat This! disagree on the beat grid.

  python beat_review.py            # then open http://127.0.0.1:8765

Plays the song with a click track from grid A (rekordbox) or grid B (Beat This!), downbeats accented.
Keys: 1 / 2 switch the clicks to A / B, 0 clicks off, space play/pause, left/right seek 10 s,
A / B / N / S answer (A right, B right, neither, skip), H = right tempo but downbeats wrong.
Answers go to DATA/groundtruth/beat_review.json, which beat_data.py rekordbox reads.
"""
import glob
import json
import os
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import unquote

import numpy as np

DATA = os.environ.get("LJ_DATA", "C:/Users/Anhad/Documents-Unsynced/LEDJacket_music_data")
RB = os.path.join(DATA, "groundtruth", "rekordbox_grids")
OUT = os.path.join(DATA, "groundtruth", "beat_review.json")
RB_SHIFT = 0.012  # same convention as beat_data.RB_SHIFT
lock = threading.Lock()


def bt_labels(tid):
    for p in (os.path.join(DATA, "beat_data", "lib_" + tid + ".npz"), os.path.join(DATA, "beat_data", "lm_" + tid + ".npz"),
              os.path.join(DATA, "beat_data_excluded", "lm_" + tid + ".npz")):
        if os.path.exists(p):
            d = np.load(p)
            if str(d["src"]).startswith("rekordbox"):
                continue
            return d["beats"].astype(float), d["downs"].astype(float)
    return None


def items():
    fusion = json.load(open(os.path.join(DATA, "beat_data", "rekordbox_fusion.json")))
    out = []
    for tid, v in fusion.items():
        if not v.startswith("disagree") or not os.path.exists(os.path.join(RB, tid + ".json")):
            continue
        out.append({"id": tid, "why": v[len("disagree "):]})
    # library tracks first, then the rest
    out.sort(key=lambda r: (not os.path.exists(os.path.join(DATA, "beat_data", "lib_" + r["id"] + ".npz")), r["id"]))
    return out


ITEMS = items()
INFO = {}


def title(tid):
    for d in ("library", "library_more"):
        for f in glob.glob(os.path.join(DATA, d, "info", tid + ".info.json")) + glob.glob(os.path.join(DATA, d, "audio", tid + ".info.json")):
            try:
                j = json.load(open(f, encoding="utf-8"))
                return (j.get("uploader") or "") + " - " + (j.get("title") or "")
            except Exception:
                pass
    try:  # library_more has no info.json: read the file's own tags
        import mutagen
        g = json.load(open(os.path.join(RB, tid + ".json")))
        t = mutagen.File(g["path"]).tags
        return (t.get("\xa9ART", [""])[0] + " - " + t.get("\xa9nam", [tid])[0]).strip(" -")
    except Exception:
        return tid


def answers():
    return json.load(open(OUT)) if os.path.exists(OUT) else {}


PAGE = r"""<!doctype html><html><head><meta charset="utf-8"><title>Beat grid review</title>
<style>
body{font:15px system-ui;background:#16171a;color:#e6e6e6;margin:0;padding:24px;max-width:900px}
h1{font-size:18px;margin:0 0 4px} .muted{color:#9aa}
.row{display:flex;gap:10px;align-items:center;margin:14px 0;flex-wrap:wrap}
button{font:inherit;padding:8px 14px;border-radius:6px;border:1px solid #444;background:#24262b;color:#eee;cursor:pointer}
button.on{background:#2f6fde;border-color:#2f6fde} button.ans{min-width:120px}
#bar{width:100%;height:14px;background:#24262b;border-radius:7px;position:relative;cursor:pointer}
#pos{position:absolute;top:0;bottom:0;width:2px;background:#fff}
.grid{display:grid;grid-template-columns:110px 1fr 1fr;gap:4px 14px;margin:10px 0}
kbd{background:#333;border-radius:3px;padding:1px 5px;font-size:12px}
#flash{display:inline-block;width:18px;height:18px;border-radius:9px;background:#333}
</style></head><body>
<h1 id="t">loading</h1><div class="muted" id="sub"></div>
<div class="grid"><div></div><b>A: rekordbox</b><b>B: Beat This!</b>
<div class="muted">BPM</div><div id="bpmA"></div><div id="bpmB"></div>
<div class="muted">disagreement</div><div id="why" style="grid-column:span 2"></div></div>
<div class="row"><button id="play">Play <kbd>space</kbd></button>
<button id="cA" class="on">Clicks A <kbd>1</kbd></button><button id="cB">Clicks B <kbd>2</kbd></button><button id="c0">No clicks <kbd>0</kbd></button>
<span id="flash"></span><span id="time" class="muted"></span></div>
<div id="bar"><div id="pos"></div></div>
<div class="row">
<button class="ans" data-a="A">A is right <kbd>A</kbd></button>
<button class="ans" data-a="B">B is right <kbd>B</kbd></button>
<button class="ans" data-a="H">Tempo right, bars wrong <kbd>H</kbd></button>
<button class="ans" data-a="N">Neither <kbd>N</kbd></button>
<button class="ans" data-a="S">Skip <kbd>S</kbd></button>
<button id="prev">&larr; Previous</button></div>
<div class="muted" id="prog"></div>
<p class="muted">Play starts a third of the way in. Click the bar to seek, <kbd>&larr;</kbd>/<kbd>&rarr;</kbd> jump 10 s. Accented clicks are downbeats.
"H" means the grid that sounds best has the right beats but its accented click is not on the "one".</p>
<script>
let list=[],ans={},i=0,ctx=new AudioContext(),buf=null,src=null,t0=0,off=0,playing=false,mode='A',tr=null,clicks=[],raf;
const $=s=>document.querySelector(s);
async function init(){const r=await (await fetch('/api/list')).json();list=r.items;ans=r.answers;
 i=list.findIndex(x=>!ans[x.id]);if(i<0)i=0;load();}
async function load(){stop();buf=null;const it=list[i];$('#t').textContent='loading '+it.id;
 tr=await (await fetch('/api/track/'+it.id)).json();
 $('#t').textContent=tr.title;$('#sub').textContent=it.id+(ans[it.id]?'  (answered: '+ans[it.id]+')':'');
 $('#bpmA').textContent=tr.bpmA.toFixed(1);$('#bpmB').textContent=tr.bpmB.toFixed(1);$('#why').textContent=it.why;
 const done=Object.keys(ans).length;$('#prog').textContent=`${i+1} of ${list.length} · ${done} answered`;
 const ab=await (await fetch('/audio/'+it.id)).arrayBuffer();buf=await ctx.decodeAudioData(ab);off=buf.duration/3;draw();}
function grid(){return mode==='A'?[tr.beatsA,tr.downsA]:mode==='B'?[tr.beatsB,tr.downsB]:[[],[]];}
function stop(){if(src){src.stop();src=null;}clicks.forEach(c=>{try{c.stop()}catch(e){}});clicks=[];if(playing)off+=ctx.currentTime-t0;playing=false;cancelAnimationFrame(raf);}
function click(at,down){const o=ctx.createOscillator(),g=ctx.createGain();o.frequency.value=down?1760:1000;
 g.gain.setValueAtTime(down?0.6:0.35,at);g.gain.exponentialRampToValueAtTime(0.001,at+0.04);o.connect(g).connect(ctx.destination);o.start(at);o.stop(at+0.05);clicks.push(o);}
function play(){if(!buf)return;stop();ctx.resume();src=ctx.createBufferSource();src.buffer=buf;src.connect(ctx.destination);
 t0=ctx.currentTime+0.05;src.start(t0,off);playing=true;const [b,d]=grid();const ds=new Set(d.map(x=>Math.round(x*1000)));
 for(const x of b){if(x<off||x>off+90)continue;click(t0+(x-off),ds.has(Math.round(x*1000)));}tick();}
function tick(){const now=playing?off+ctx.currentTime-t0:off;$('#pos').style.left=(100*now/buf.duration)+'%';
 $('#time').textContent=fmt(now)+' / '+fmt(buf.duration);const [b]=grid();const near=b.some(x=>Math.abs(x-now)<0.03);
 $('#flash').style.background=near?'#2f6fde':'#333';if(playing)raf=requestAnimationFrame(tick);}
function draw(){if(buf)tick();}
const fmt=s=>Math.floor(s/60)+':'+String(Math.floor(s%60)).padStart(2,'0');
function setMode(m){mode=m;['A','B','0'].forEach(k=>$('#c'+k).classList.toggle('on',k===(m==='off'?'0':m)));if(playing){off+=ctx.currentTime-t0;playing=false;play();}}
function seek(s){const was=playing;if(playing){off+=ctx.currentTime-t0;playing=false;}stop();off=Math.max(0,Math.min(buf.duration-1,s));if(was)play();else draw();}
async function answer(a){const id=list[i].id;if(a!=='S'){ans[id]=a;await fetch('/api/answer',{method:'POST',body:JSON.stringify({id,answer:a})});}
 if(i<list.length-1){i++;load();}}
$('#play').onclick=()=>playing?stop():play();$('#cA').onclick=()=>setMode('A');$('#cB').onclick=()=>setMode('B');$('#c0').onclick=()=>setMode('off');
$('#prev').onclick=()=>{if(i>0){i--;load();}};document.querySelectorAll('.ans').forEach(b=>b.onclick=()=>answer(b.dataset.a));
$('#bar').onclick=e=>{const r=e.currentTarget.getBoundingClientRect();seek(buf.duration*(e.clientX-r.left)/r.width);};
document.onkeydown=e=>{const k=e.key.toLowerCase();if(k===' '){e.preventDefault();playing?stop():play();}
 else if(k==='1')setMode('A');else if(k==='2')setMode('B');else if(k==='0')setMode('off');
 else if(k==='arrowleft')seek((playing?off+ctx.currentTime-t0:off)-10);else if(k==='arrowright')seek((playing?off+ctx.currentTime-t0:off)+10);
 else if('abnhs'.includes(k)&&k.length===1)answer(k.toUpperCase());};
init();
</script></body></html>"""


class H(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def send(self, body, ctype="application/json", code=200):
        if isinstance(body, (dict, list)):
            body = json.dumps(body).encode()
        elif isinstance(body, str):
            body = body.encode()
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        p = unquote(self.path)
        if p == "/":
            return self.send(PAGE, "text/html; charset=utf-8")
        if p == "/api/list":
            return self.send({"items": ITEMS, "answers": answers()})
        if p.startswith("/api/track/"):
            tid = os.path.basename(p)
            g = json.load(open(os.path.join(RB, tid + ".json")))
            a = (np.array(g["beats"]) + RB_SHIFT).round(4).tolist()
            ad = (np.array(g["downbeats"]) + RB_SHIFT).round(4).tolist()
            bt = bt_labels(tid)
            b, bd = (bt[0].round(4).tolist(), bt[1].round(4).tolist()) if bt else ([], [])
            bpm_b = 60 / float(np.median(np.diff(b))) if len(b) > 2 else 0.0
            if tid not in INFO:
                INFO[tid] = title(tid)
            return self.send({"title": INFO[tid], "beatsA": a, "downsA": ad, "beatsB": b, "downsB": bd,
                              "bpmA": g["bpm"], "bpmB": bpm_b})
        if p.startswith("/audio/"):
            tid = os.path.basename(p)
            g = json.load(open(os.path.join(RB, tid + ".json")))
            data = open(g["path"], "rb").read()
            return self.send(data, "audio/mp4" if g["path"].endswith(".m4a") else "audio/mpeg")
        self.send({"error": "not found"}, code=404)

    def do_POST(self):
        if self.path != "/api/answer":
            return self.send({"error": "not found"}, code=404)
        r = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        with lock:
            a = answers()
            a[r["id"]] = r["answer"]
            json.dump(a, open(OUT, "w"), indent=0)
        self.send({"ok": True, "n": len(a)})


if __name__ == "__main__":
    port = int(sys.argv[1]) if len(sys.argv) > 1 else 8765
    print(f"{len(ITEMS)} disputed tracks; open http://127.0.0.1:{port}", flush=True)
    ThreadingHTTPServer(("127.0.0.1", port), H).serve_forever()
