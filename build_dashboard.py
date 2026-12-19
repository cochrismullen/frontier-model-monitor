#!/usr/bin/env python3
"""Build docs/index.html (static, self-contained) from the files in data/."""
import json, os, sys
from pathlib import Path

DATA = Path(os.environ.get("MONITOR_DATA_DIR", "data"))
OUT = Path("docs/index.html")


def read_jsonl(p):
    return [json.loads(l) for l in p.read_text().splitlines() if l.strip()] if p.exists() else []


def build(data=DATA, out=OUT):
    snap = json.loads((data / "snapshots.json").read_text()) if (data / "snapshots.json").exists() else {}
    payload = {"snapshots": {k: len(v) for k, v in snap.items()},
               "probes": read_jsonl(data / "probe_log.jsonl"),
               "events": read_jsonl(data / "events.jsonl")[-200:]}
    blob = json.dumps(payload).replace("</", "<\\/")
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(TEMPLATE.replace("__DATA__", blob))
    return out


TEMPLATE = """<!doctype html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>Frontier Model Monitor</title>
<style>
:root{--bg:#fff;--fg:#1a1a1a;--mut:#666;--card:#f5f5f4;--bd:#e2e2df;--ok:#1d7a46;--bad:#b3261e;--info:#1f5fbf}
@media(prefers-color-scheme:dark){:root{--bg:#161616;--fg:#eee;--mut:#9a9a9a;--card:#222;--bd:#333;--ok:#4cc380;--bad:#ff7b72;--info:#6ea8ff}}
*{box-sizing:border-box}body{font:15px/1.5 system-ui,sans-serif;background:var(--bg);color:var(--fg);margin:0;padding:24px;max-width:960px;margin:auto}
h1{margin:0 0 4px}h2{margin:32px 0 10px;font-size:17px}.mut{color:var(--mut)}
.cards{display:grid;grid-template-columns:repeat(auto-fit,minmax(150px,1fr));gap:10px}
.card{background:var(--card);border:1px solid var(--bd);border-radius:8px;padding:12px}.card b{display:block;font-size:24px}
.wrap{overflow-x:auto}table{width:100%;border-collapse:collapse}th,td{text-align:left;padding:7px 8px;border-bottom:1px solid var(--bd);white-space:nowrap}
.ev{border-left:3px solid var(--info);padding:6px 10px;margin:6px 0;background:var(--card);border-radius:0 6px 6px 0}
.ev.regression,.ev.outage,.ev.error,.ev.removed_model{border-color:var(--bad)}.ev.new_model{border-color:var(--ok)}
.tag{font-size:12px;color:var(--mut)}svg{vertical-align:middle}
</style></head><body>
<h1>Frontier Model Monitor</h1>
<div class="mut" id="sub"></div>
<div class="cards" id="cards"></div>
<h2>Issues and responses</h2><div id="events"></div>
<h2>Probe health</h2><div class="wrap"><table id="probes"></table></div>
<h2>Model inventory</h2><div class="wrap"><table id="inv"></table></div>
<script type="application/json" id="d">__DATA__</script>
<script>
const D=JSON.parse(document.getElementById('d').textContent);
const esc=s=>String(s).replace(/[&<>"]/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'}[c]));
const LABEL={new_model:'New model',removed_model:'Model removed',regression:'Regression',outage:'Provider outage',error:'Provider error'};
const evs=[...D.events].reverse(), last=D.probes.at(-1)?.ts||D.events.at(-1)?.ts;
const open=evs.filter(e=>e.kind==='regression'||e.kind==='error').length;
const total=Object.values(D.snapshots).reduce((a,b)=>a+b,0);
document.getElementById('sub').textContent='Automated daily checks of 10 frontier model providers'+(last?' · last activity '+last.replace('T',' ')+' UTC':'');
document.getElementById('cards').innerHTML=[[Object.keys(D.snapshots).length,'providers tracked'],[total,'models tracked'],[D.probes.length,'probe runs logged'],[open,'issues detected']]
 .map(([n,l])=>`<div class="card"><b>${n}</b><span class="mut">${l}</span></div>`).join('');
document.getElementById('events').innerHTML=evs.length?evs.slice(0,25).map(e=>`<div class="ev ${e.kind}"><b>${LABEL[e.kind]||e.kind}</b> · ${esc(e.provider)}<br>${esc(e.detail)}<div class="tag">${e.ts.replace('T',' ')} UTC · ${e.alerted?'alert dispatched':'logged (no alert channel configured)'}</div></div>`).join(''):'<p class="mut">No issues or changes recorded yet.</p>';
const series={};D.probes.forEach(r=>(series[r.provider+' / '+r.model]??=[]).push(r));
const spark=a=>{const w=90,h=22,n=a.length;if(n<2)return '';const pts=a.map((r,i)=>`${(i/(n-1)*w).toFixed(1)},${(h-2-(r.passed/r.total)*(h-4)).toFixed(1)}`).join(' ');return `<svg width="${w}" height="${h}"><polyline points="${pts}" fill="none" stroke="var(--info)" stroke-width="1.5"/></svg>`};
document.getElementById('probes').innerHTML='<tr><th>Model</th><th>Latest</th><th>Trend</th><th>Avg latency</th><th>Runs</th></tr>'+(Object.entries(series).map(([k,a])=>{const r=a.at(-1),ok=r.passed===r.total;return `<tr><td>${esc(k)}</td><td style="color:var(--${ok?'ok':'bad'})">${r.passed}/${r.total}</td><td>${spark(a)}</td><td>${r.avg_latency_s??'–'}s</td><td>${a.length}</td></tr>`}).join('')||'<tr><td colspan=5 class="mut">No probe runs yet.</td></tr>');
document.getElementById('inv').innerHTML='<tr><th>Provider</th><th>Models</th></tr>'+Object.entries(D.snapshots).map(([k,n])=>`<tr><td>${esc(k)}</td><td>${n}</td></tr>`).join('');
</script></body></html>"""

if __name__ == "__main__":
    print(f"Wrote {build()}")
