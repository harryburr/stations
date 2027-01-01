#!/usr/bin/env python3
"""Build the station site from Notion (or a CSV export: python build.py --csv file.csv)."""
import argparse, csv, json, os, re, shutil, time, unicodedata, urllib.request, urllib.error
from datetime import datetime
from html import escape
from pathlib import Path
from zoneinfo import ZoneInfo

OUT = Path("dist")
API = "https://api.notion.com/v1/"
CODES = {"United Kingdom": "uk", "Ireland": "ie", "Netherlands": "nl", "Slovenia": "si", "Liechtenstein": "li"}
titles = {}
LABEL = {"PLAT": "Got off at", "CALL": "Called at", "": "Not yet visited"}
COLOUR = {"PLAT": "#5CBF83", "CALL": "#F29A38", "": "#E97C7C"}
LEAFLET = """<link rel="stylesheet" href="https://cdnjs.cloudflare.com/ajax/libs/leaflet/1.9.4/leaflet.min.css">
<script src="https://cdnjs.cloudflare.com/ajax/libs/leaflet/1.9.4/leaflet.min.js"></script>"""
TILES = "L.tileLayer('https://tile.openstreetmap.org/{z}/{x}/{y}.png',{attribution:'© OpenStreetMap contributors'})"

INTRO = """<p>I am on a mission to call at every railway station from countries around the world. My first mission was the United Kingdom, first completed was Liechtenstein and I am now attempting the same feat in Ireland, the Netherlands and Slovenia.</p>
<p>My ambition is to eventually step off a train at each one, but for now I’m concentrating on calling at every station across all networks. You can explore my progress across every country on the map below, or you can view individual station information, completion dates and progress for each country using the links above.</p>"""
FAQS = [
("When did the mission start?", "The official project began on 2 April 2021, when I made my first independent rail journey between Faversham and Shepherdswell. Visits before this date are generally not included."),
("Where am I visiting every station?", "I’m working my way through every passenger railway station across the United Kingdom, Ireland, Liechtenstein and the Netherlands and Slovenia with the project expanding as I travel."),
("What counts as completing a station?", "There are two levels of completion: “Called at” and “Got off at”. “Called at” means the train has made a scheduled call at the station, while “Got off at” means I have physically stood on the station platform, after getting on or off a train."),
("Does changing trains count as “Got off at”?", "Yes. If I leave one train and board another service at the station, it automatically counts as both “Called at” and “Got off at”."),
("Does getting off a train during a normal stop count?", "Not necessarily. If I step off during a normal dwell and then re-board the same service, it does not count as “Got off at”."),
("Does visiting a station without taking a train count?", "No. Visiting a station by walking, car, bus, Underground, tram or another non-rail mode does not count as “Got off at”."),
("What about rail replacement buses?", "A station served by a scheduled rail replacement bus can count as “Called at”, but not “Got off at” unless I got off the replacement bus at the station."),
("Do request stops count?", "Yes. A request stop counts as “Called at” if the train was scheduled to call there, even if it does not stop because nobody requested it."),
("Do empty trains count?", "No. Trains not operating in passenger service, such as empty coaching stock, do not count towards either “Called at” or “Got off at”."),
("What date is recorded for a station?", "I aim to record the first date on which the station met the relevant “Called at” or “Got off at” criteria. Where this cannot be established reliably, I use the earliest later date that can be verified."),
]
NAV = []

def flag(code):
    code = "gb" if code == "uk" else code
    return f'<span class="fi fi-{code}" aria-hidden="true"></span>' if len(code) == 2 else ""

def call(path, body=None):
    req = urllib.request.Request(API + path, data=None if body is None else json.dumps(body).encode(),
        headers={"Authorization": "Bearer " + os.environ["NOTION_TOKEN"],
                 "Notion-Version": "2025-09-03", "Content-Type": "application/json"})
    for attempt in range(6):
        time.sleep(0.35)  # stay under Notion's rate limit
        try:
            with urllib.request.urlopen(req, timeout=60) as r:
                return json.load(r)
        except urllib.error.HTTPError as e:
            if e.code not in (429, 500, 502, 503, 504) or attempt == 5:
                raise SystemExit(f"Notion {e.code}: {e.read().decode()}")
            time.sleep(2 ** attempt)

def title_of(page_id):
    if page_id not in titles:
        props = call("pages/" + page_id)["properties"].values()
        titles[page_id] = next("".join(t["plain_text"] for t in p["title"]) for p in props if p["type"] == "title")
    return titles[page_id]

def value(p):
    if not p: return ""
    t = p["type"]; v = p[t]
    if v is None: return ""
    if t in ("title", "rich_text"): return "".join(x["plain_text"] for x in v)
    if t in ("select", "status"): return v["name"]
    if t == "date": return v["start"]
    if t == "relation": return ", ".join(title_of(x["id"]) for x in v)
    if t in ("formula", "rollup"): return value(v)
    if t == "array": return ", ".join(str(value(x)) for x in v)
    if t == "multi_select": return ", ".join(x["name"] for x in v)
    return str(v)

def from_notion():
    db = call("databases/" + os.environ["NOTION_DATABASE_ID"])
    found = db["data_sources"]
    source = os.environ.get("NOTION_DATA_SOURCE_ID") or next(
        (d["id"] for d in found if d["name"].strip() == "All Stations"), found[0]["id"])
    rows, body = [], {"page_size": 100}
    while True:
        res = call(f"data_sources/{source}/query", body)
        rows += [{k: value(p) for k, p in page["properties"].items()} for page in res["results"]]
        if not res["has_more"]: return rows
        body["start_cursor"] = res["next_cursor"]

def date(s):
    s = (s or "").strip()
    for fmt in ("%d %B %Y", "%Y-%m-%d"):
        try: return datetime.strptime(s[:10] if fmt == "%Y-%m-%d" else s, fmt).strftime("%-d %B %Y")
        except ValueError: pass
    return ""

def slug(s):
    s = unicodedata.normalize("NFKD", s).encode("ascii", "ignore").decode().lower()
    return re.sub(r"[^a-z0-9]+", "-", s).strip("-") or "station"

def clean(rows):
    """Keep only the fields that are safe to publish."""
    out, used = [], set()
    for r in sorted(rows, key=lambda r: (r.get("Name", ""), r.get("Region", ""))):
        name = r.get("Name", "").strip()
        country = re.sub(r" \(https://.*?\)", "", r.get("Country", "")).strip()
        if not name or not country: continue
        code = CODES.get(country, slug(country))
        base = s = slug(name); n = 2
        while (code, s) in used: s = f"{base}-{n}"; n += 1
        used.add((code, s))
        status = r.get("Visited?", "").strip().upper()
        try: pos = [round(float(r["Lat"]), 5), round(float(r["Lon"]), 5)]
        except (KeyError, ValueError): pos = None
        out.append(dict(name=name, country=country, code=code, slug=s,
            status=status if status in ("CALL", "PLAT") else "",
            region=r.get("Region", ""), county=r.get("County/Country", ""),
            operator=re.sub(r" \(https://.*?\)", "", r.get("Station facility operator", "")),
            call=date(r.get("CALL completion date")), plat=date(r.get("PLAT completion date")), pos=pos))
    return out

def page(path, title, body, updated):
    root = "../" * path.count("/")
    f = OUT / path; f.parent.mkdir(parents=True, exist_ok=True)
    f.write_text(f"""<!doctype html><html lang="en-GB"><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>{"" if path == "index.html" else escape(title) + " | "}Harry Burr’s stations</title>
<link href="https://fonts.googleapis.com/css2?family=Figtree:wght@400;600&family=Space+Grotesk:wght@600&display=swap" rel="stylesheet">
<link rel="stylesheet" href="https://cdnjs.cloudflare.com/ajax/libs/flag-icons/7.2.3/css/flag-icons.min.css">
<link rel="stylesheet" href="{root}style.css">
<header><a href="{root}index.html">Harry Burr’s stations</a><nav>{"".join(f'<a href="{root}{c}/index.html">{flag(c)}{escape(n)}</a>' for n, c in NAV)}<span class="break"></span><a href="{root}calendar/index.html">Calendar</a><a href="{root}faqs/index.html">FAQs</a></nav></header><main>{body}</main>
<footer>Last updated {updated}</footer></html>""", encoding="utf-8")

def stats(st):
    n = len(st); call_ = sum(1 for s in st if s["status"]); plat = sum(1 for s in st if s["status"] == "PLAT")
    pc = lambda x: 100 * x / n
    return (f'<div class="bar" aria-hidden="true"><i style="width:{pc(call_)}%"></i><b style="width:{pc(plat)}%"></b></div>'
            f'<p><strong>{call_:,}</strong> of {n:,} called at ({pc(call_):.2f}%), '
            f'including <strong>{plat:,}</strong> got off at ({pc(plat):.2f}%)</p>'
            f'<p class="key"><span class="PLAT">Got off at {plat:,}</span><span class="CALL">Called at {call_-plat:,}</span>'
            f'<span class="NONE">Not yet visited {n-call_:,}</span></p>')

def calendar_page(st, countries, updated):
    days = {}
    for s in st:
        iso = lambda d: datetime.strptime(d, "%d %B %Y").strftime("%Y-%m-%d")
        found = {}
        if s["call"] and s["status"]: found.setdefault(iso(s["call"]), [0, 0])[0] = 1
        if s["plat"] and s["status"] == "PLAT": found.setdefault(iso(s["plat"]), [0, 0])[1] = 1
        for day, kinds in found.items():
            days.setdefault(day, []).append([s["name"], s["code"], s["slug"], *kinds])
    data = json.dumps(days, ensure_ascii=False).replace("<", "\\u003c")
    opts = "".join(f'<label><input type="radio" name="c" value="{v}"{"" if v else " checked"}><span>{escape(t)}</span></label>'
                   for v, t in [("", "All countries")] + [(code, name) for name, code in countries])
    kinds = "".join(f'<label><input type="radio" name="t" value="{v}"{"" if v else " checked"}><span>{t}</span></label>'
                    for v, t in [("", "All visits"), ("PLAT", "Got off at"), ("CALL", "Called at")])
    page("calendar/index.html", "Calendar", f"""<h1>Calendar</h1>
<p>Choose a date to see the stations first called at or got off at that day.</p>
<details class="drop" id="d"><summary>All countries</summary><div role="radiogroup" aria-label="Country">{opts}</div></details>
<details class="drop" id="k"><summary>All visits</summary><div role="radiogroup" aria-label="Type of visit">{kinds}</div></details>
<div class="month"><button data-m="-12" aria-label="Previous year">«</button><button data-m="-1" aria-label="Previous month">‹</button>
<h2 id="title" aria-live="polite"></h2>
<button data-m="1" aria-label="Next month">›</button><button data-m="12" aria-label="Next year">»</button></div>
<div class="cal" id="cal"></div>
<h2 id="day"></h2><ul id="list"></ul>
<script>
const D={data};
const $=id=>document.getElementById(id), pad=n=>String(n).padStart(2,'0');
const esc=s=>s.replace(/&/g,'&amp;').replace(/</g,'&lt;');
const val=e=>e.querySelector(':checked').value;
const on=key=>(D[key]||[]).filter(x=>(!val(d)||x[1]==val(d))&&(!val(k)||x[val(k)=='CALL'?3:4]));
const fmt=(k,o)=>new Date(k+'T12:00:00Z').toLocaleDateString('en-GB',{{timeZone:'UTC',...o}});
const now=new Date(), today=`${{now.getFullYear()}}-${{pad(now.getMonth()+1)}}-${{pad(now.getDate())}}`;
const hash=location.hash.slice(1), start=/^\\d{{4}}-\\d\\d-\\d\\d$/.test(hash)?hash:today;
let y=+start.slice(0,4), m=+start.slice(5,7)-1, sel=start;
function draw(){{
 $('title').textContent=fmt(`${{y}}-${{pad(m+1)}}-01`,{{month:'long',year:'numeric'}});
 let h=['Mon','Tue','Wed','Thu','Fri','Sat','Sun'].map(x=>`<b>${{x}}</b>`).join('');
 h+='<i></i>'.repeat((new Date(Date.UTC(y,m,1)).getUTCDay()+6)%7);
 for(let i=1;i<=new Date(Date.UTC(y,m+1,0)).getUTCDate();i++){{
  const k=`${{y}}-${{pad(m+1)}}-${{pad(i)}}`, n=on(k).length;
  h+=`<button data-k="${{k}}" class="${{n?'has':''}}" aria-pressed="${{k==sel}}" aria-label="${{i}}, ${{n}} stations">${{i}}${{n?`<small>${{n}}</small>`:''}}</button>`;
 }}
 $('cal').innerHTML=h;
 const items=on(sel).sort((a,b)=>a[0].localeCompare(b[0]));
 $('day').textContent=fmt(sel,{{day:'numeric',month:'long',year:'numeric'}});
 $('list').innerHTML=items.map(([n,c,u,call,plat])=>{{const t=plat&&val(k)!='CALL'?'PLAT':'CALL';return `<li><a href="../${{c}}/${{u}}/index.html"><span class="fi fi-${{c=='uk'?'gb':c}}"></span>${{esc(n)}}</a><span class="tag ${{t}}">${{t=='PLAT'?'Got off at':'Called at'}}</span></li>`}}).join('')||'<li>No stations on this date.</li>';
}}
$('cal').onclick=e=>{{const b=e.target.closest('button');if(b){{sel=b.dataset.k;draw()}}}};
document.querySelectorAll('[data-m]').forEach(b=>b.onclick=()=>{{
 const t=new Date(Date.UTC(y,m+ +b.dataset.m,1));y=t.getUTCFullYear();m=t.getUTCMonth();
 const p=`${{y}}-${{pad(m+1)}}`;sel=Object.keys(D).sort().find(k=>k.startsWith(p)&&on(k).length)||p+'-01';draw()}});
for(const e of [d,k]){{
 e.onchange=()=>{{e.querySelector('summary').textContent=e.querySelector(':checked+span').textContent;draw()}};
 e.onclick=ev=>{{if(ev.target.matches('input'))e.open=false}};
 document.addEventListener('click',ev=>{{if(!e.contains(ev.target))e.open=false}});
}}
draw();
</script>""", updated)

def build(st):
    shutil.rmtree(OUT, ignore_errors=True); OUT.mkdir()
    shutil.copy("style.css", OUT)
    now = datetime.now(ZoneInfo("Europe/London")).strftime("%-d %B %Y at %H:%M")
    countries = sorted({s["country"] for s in st}, key=lambda c: -sum(s["country"] == c for s in st))
    NAV[:] = [(c, next(s["code"] for s in st if s["country"] == c)) for c in countries]
    pts = json.dumps([[*s["pos"], s["status"], escape(s["name"]), s["code"] + "/" + s["slug"]] for s in st if s["pos"]]).replace("<", "\\u003c")
    overview = (f'<div id="map"></div>{LEAFLET}<script>const m=L.map("map",{{preferCanvas:true}}),P={pts},C={json.dumps(COLOUR)};'
                f'{TILES}.addTo(m);P.forEach(([a,o,s,n,u])=>L.circleMarker([a,o],{{radius:3,weight:.5,color:"#14293F",fillColor:C[s],fillOpacity:1}})'
                '.bindPopup(`<a href="${u}/index.html">${n}</a>`).addTo(m));m.fitBounds(P.map(p=>[p[0],p[1]]))</script>')
    calendar_page(st, NAV, now)
    page("faqs/index.html", "FAQs", '<h1>Frequently asked questions</h1><div class="faq">'
         + "".join(f"<details><summary>{q}</summary><p>{a}</p></details>" for q, a in FAQS) + "</div>", now)
    home = "<h1>Visiting every station</h1>" + INTRO + overview + "<h2>All countries</h2>" + stats(st)
    for c in countries:
        group = [s for s in st if s["country"] == c]; code = group[0]["code"]
        home += f'<section><h2><a href="{code}/index.html">{flag(code)}{escape(c)}</a></h2>{stats(group)}</section>'
        items = "".join(f'<li data-s="{s["status"] or "NONE"}"><a href="{s["slug"]}/index.html">{escape(s["name"])}</a>'
                        f'<span class="tag {s["status"] or "NONE"}">{LABEL[s["status"]]}</span></li>' for s in group)
        pts = json.dumps([[*s["pos"], s["status"], escape(s["name"]), s["slug"]] for s in group if s["pos"]]).replace("<", "\\u003c")
        missing = sum(not s["pos"] for s in group)
        note = f"<p>{missing} stations have no coordinates yet, so they are not on the map.</p>" if missing else ""
        page(f"{code}/index.html", c, f"""<h1>{flag(code)}{escape(c)}</h1>{stats(group)}
<div id="map"></div>{note}
<input id="q" type="search" placeholder="Search stations" aria-label="Search stations">
<details class="drop" id="d"><summary>All stations</summary><div role="radiogroup" aria-label="Status"><label><input type="radio" name="f" value="" checked><span>All stations</span></label><label><input type="radio" name="f" value="PLAT"><span>Got off at</span></label><label><input type="radio" name="f" value="CALL"><span>Called at</span></label><label><input type="radio" name="f" value="NONE"><span>Not yet visited</span></label></div></details>
<ul>{items}</ul>
{LEAFLET}

<script>
const P={pts};
const v=()=>d.querySelector(':checked').value;
let m, markers;

if(P.length){{
 m=L.map('map',{{preferCanvas:true}});
 {TILES}.addTo(m);
 markers=L.layerGroup().addTo(m);
}}

const go=()=>{{
 const term=q.value.trim().toLowerCase();
 const status=v();

 // Filter the station list
 document.querySelectorAll('li').forEach(l=>{{
  const name=l.querySelector('a').textContent.toLowerCase();
  l.hidden=!(name.includes(term)&&(!status||l.dataset.s==status));
 }});

 // Filter the map markers
 if(markers){{
  markers.clearLayers();

  const visible=P.filter(([a,o,s,n,u])=>
   (!status||s==status)&&n.toLowerCase().includes(term)
  );

  visible.forEach(([a,o,s,n,u])=>
   L.circleMarker([a,o],{{
    radius:4,
    weight:1,
    fillOpacity:.9,
    color:'#14293F',
    fillColor:s=='PLAT'?'#5CBF83':s?'#F29A38':'#E97C7C'
   }})
   .bindPopup(`<a href="${{u}}/index.html">${{n}}</a>`)
   .addTo(markers)
  );

  if(visible.length){{
   m.fitBounds(
    visible.map(p=>[p[0],p[1]]),
    {{padding:[20,20]}}
   );
  }}
 }}
}};

q.oninput=go;

d.onchange=()=>{{
 d.querySelector('summary').textContent=
  d.querySelector(':checked+span').textContent;
 go();
}};

d.onclick=e=>{{
 if(e.target.matches('input'))d.open=false;
}};

d.onkeydown=e=>{{
 if(e.key=='Escape'||e.key=='Enter'&&e.target.matches('input')){{
  d.open=false;
  d.querySelector('summary').focus();
 }}
}};

document.addEventListener('click',e=>{{
 if(!d.contains(e.target))d.open=false;
}});

go();
</script>

        for i, s in enumerate(group):
            key = s["status"] or "NONE"
            details = (("First called at", s["call"] or ("Date not recorded" if s["status"] else "Not yet")),
                       ("First got off at", s["plat"] or ("Date not recorded" if s["status"] == "PLAT" else "Not yet")),
                       ("Region", s["region"]), ("Station operator", s["operator"]))
            linked = {d: f'<a href="../../calendar/index.html#{datetime.strptime(d, "%d %B %Y"):%Y-%m-%d}">{d}</a>'
                      for d in (s["call"], s["plat"]) if d}
            facts = "".join(f"<div><dt>{k}</dt><dd>{linked.get(v) or escape(v)}</dd></div>" for k, v in details if v)
            extra = ""
            if s["pos"]:
                extra = (f'<div id="map"></div>{LEAFLET}<script>const p={json.dumps(s["pos"])},m=L.map("map").setView(p,15);'
                         f'{TILES}.addTo(m);L.circleMarker(p,{{radius:9,weight:2,color:"#14293F",fillColor:"{COLOUR[s["status"]]}",fillOpacity:1}}).addTo(m)</script>')
            links = "".join(f'<a href="../{n["slug"]}/index.html"><small>{t}</small>{escape(n["name"])}</a>'
                            for t, n in (("Previous", group[i - 1]), ("Next", group[(i + 1) % len(group)])))
            page(f"{code}/{s['slug']}/index.html", s["name"],
                 f'<p><a href="../index.html">{flag(code)}{escape(c)}</a></p>'
                 f'<div class="station"><h1>{escape(s["name"])}</h1><span class="tag {key}">{LABEL[s["status"]]}</span></div>'
                 f'<dl class="facts">{facts}</dl>{extra}'
                 f'<nav class="pager" aria-label="Stations in alphabetical order">{links}</nav>', now)
    page("index.html", "Stations", home, now)
    for c in countries:
        g = [s for s in st if s["country"] == c]
        print(c, len(g), "CALL", sum(bool(s["status"]) for s in g), "PLAT", sum(s["status"] == "PLAT" for s in g))

if __name__ == "__main__":
    ap = argparse.ArgumentParser(); ap.add_argument("--csv"); a = ap.parse_args()
    if a.csv:
        with open(a.csv, encoding="utf-8-sig") as fh: rows = list(csv.DictReader(fh))
    else: rows = from_notion()
    st = clean(rows)
    if len(st) < 3000 or not any(s["status"] for s in st):
        raise SystemExit("Data looks incomplete, so the live site has been left as it is.")
    build(st)
    for f in OUT.rglob("*.html"):
        f.write_text(f.read_text(encoding="utf-8").replace('index.html"', '"').replace('index.html#', '#'), encoding="utf-8")
