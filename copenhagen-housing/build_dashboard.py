"""Generate a self-contained dashboard.html: a Trend view + an Explore view.

Trend view  — pre-computed weekly aggregates as inline-SVG line charts (price/m2 by
              property type and by district, asking vs. realised sold price, days on
              market, price cuts, inventory, weekly flow, months of supply).
Explore view — the CURRENT snapshot's listings embedded in the page, with client-side
              filters (district, sqm range, rooms, street search) that recompute
              summary stats live. A snapshot, not a trend.

No external dependencies, no CDN. Charts render as static SVG; the Explore filters and
chart hover use inline vanilla JS as progressive enhancement. Colours follow the
validated data-viz reference palette (slots 1-6, both light and dark).
"""

from __future__ import annotations

import csv
import html
import json
import logging
from datetime import date
from pathlib import Path
from typing import Any

import metrics as M

log = logging.getLogger("boliga.dashboard")

# Palette slots (light, dark) — data-viz reference categorical slots 1-6.
SLOTS = {
    "c1": ("#2a78d6", "#3987e5"), "c2": ("#eb6834", "#d95926"),
    "c3": ("#1baf7a", "#199e70"), "c4": ("#eda100", "#c98500"),
    "c5": ("#e87ba4", "#d55181"), "c6": ("#008300", "#008300"),
}
PTYPE = {"all": ("All", "c1"), "apartment": ("Apartments", "c2"), "house": ("Houses", "c3")}
DISTRICT_SLOTS = ["c1", "c2", "c3", "c4", "c5"]


def load_metrics(metrics_csv: Path) -> list[dict[str, Any]]:
    if not metrics_csv.exists():
        return []
    with metrics_csv.open("r", newline="", encoding="utf-8") as fh:
        return list(csv.DictReader(fh))


def _num(v: Any) -> float | None:
    try:
        f = float(v)
    except (TypeError, ValueError):
        return None
    return f if f == f else None


def _pts(rows: list[dict], segment: str, field: str) -> list[tuple[str, float]]:
    out = []
    for r in rows:
        if r.get("segment") == segment and (y := _num(r.get(field))) is not None:
            out.append((r["snapshot_date"], y))
    return sorted(out)


def _series(rows, segment, field, label, slot) -> dict | None:
    pts = _pts(rows, segment, field)
    return {"label": label, "slot": slot, "pts": pts} if pts else None


# --------------------------------------------------------------------------- #
# SVG line chart (generic, multi-series)
# --------------------------------------------------------------------------- #

W, H = 720, 300
PAD_L, PAD_R, PAD_T, PAD_B = 58, 104, 20, 40


def _fmt(v: float | None, kind: str) -> str:
    if v is None:
        return "–"
    if kind == "dkk":
        return f"{v:,.0f}".replace(",", ".")
    if kind == "pct":
        return f"{v:.1f}%"
    if kind == "months":
        return f"{v:.1f}"
    return f"{v:.0f}"


def line_chart(title, subtitle, series, kind, chart_id) -> str:
    series = [s for s in series if s and s["pts"]]
    if not series:
        return (f'<figure class="card"><figcaption><h3>{html.escape(title)}</h3></figcaption>'
                f'<p class="empty">No data yet.</p></figure>')

    dates = sorted({d for s in series for d, _ in s["pts"]})
    n = len(dates)
    idx = {d: i for i, d in enumerate(dates)}
    ys = [y for s in series for _, y in s["pts"]]
    lo, hi = min(ys), max(ys)
    span = (hi - lo) or (hi or 1)
    lo = max(0, lo - span * 0.12)
    hi = hi + span * 0.12

    def X(i):
        return PAD_L if n <= 1 else PAD_L + i * (W - PAD_L - PAD_R) / (n - 1)

    def Y(v):
        return (PAD_T + H - PAD_B) / 2 if hi == lo else H - PAD_B - (v - lo) * (H - PAD_T - PAD_B) / (hi - lo)

    p = [f'<figure class="card"><figcaption><h3>{html.escape(title)}</h3>'
         f'<span class="sub">{html.escape(subtitle)}</span></figcaption>'
         f'<svg viewBox="0 0 {W} {H}" role="img" aria-label="{html.escape(title)}" class="chart">']
    for t in range(5):
        gy = PAD_T + t * (H - PAD_T - PAD_B) / 4
        val = hi - t * (hi - lo) / 4
        p.append(f'<line x1="{PAD_L}" y1="{gy:.1f}" x2="{W-PAD_R}" y2="{gy:.1f}" class="grid"/>')
        p.append(f'<text x="{PAD_L-8}" y="{gy+4:.1f}" class="tick ty">{_fmt(val, kind)}</text>')
    for i in ((0, n // 2, n - 1) if n > 2 else range(n)):
        p.append(f'<text x="{X(i):.1f}" y="{H-PAD_B+18:.1f}" class="tick tx">{html.escape(dates[i][5:])}</text>')

    end = []
    for s in series:
        coords = [(X(idx[d]), Y(y)) for d, y in s["pts"]]
        poly = " ".join(f"{x:.1f},{y:.1f}" for x, y in coords)
        p.append(f'<polyline points="{poly}" class="line s-{s["slot"]}" fill="none"/>')
        for x, y in coords:
            p.append(f'<circle cx="{x:.1f}" cy="{y:.1f}" r="3" class="dot s-{s["slot"]}"/>')
        end.append([s["slot"], s["label"], coords[-1][1]])

    end.sort(key=lambda e: e[2])
    for i in range(1, len(end)):
        if end[i][2] - end[i-1][2] < 13:
            end[i][2] = end[i-1][2] + 13
    lx = X(n - 1) + 8
    for slot, label, y in end:
        p.append(f'<text x="{lx:.1f}" y="{y+4:.1f}" class="dlabel s-{slot}">{html.escape(label)}</text>')
    p.append('</svg></figure>')
    return "".join(p)


def bar_chart(title, subtitle, rows) -> str:
    new, delisted = _pts(rows, "all", "new_listings"), _pts(rows, "all", "delisted")
    dates = sorted({d for d, _ in new + delisted})
    if not dates:
        return (f'<figure class="card"><figcaption><h3>{html.escape(title)}</h3></figcaption>'
                f'<p class="empty">No flow data yet (needs 2+ snapshots).</p></figure>')
    nmap, dmap = dict(new), dict(delisted)
    n = len(dates)
    hi = max(list(nmap.values()) + list(dmap.values()) + [1]) * 1.15
    p = [f'<figure class="card"><figcaption><h3>{html.escape(title)}</h3>'
         f'<span class="sub">{html.escape(subtitle)}</span></figcaption>'
         f'<svg viewBox="0 0 {W} {H}" role="img" aria-label="{html.escape(title)}" class="chart">']
    for t in range(5):
        gy = PAD_T + t * (H - PAD_T - PAD_B) / 4
        p.append(f'<line x1="{PAD_L}" y1="{gy:.1f}" x2="{W-PAD_R}" y2="{gy:.1f}" class="grid"/>')
        p.append(f'<text x="{PAD_L-8}" y="{gy+4:.1f}" class="tick ty">{hi - t*hi/4:.0f}</text>')
    gw = (W - PAD_L - PAD_R) / max(n, 1)
    bw = min(gw * 0.32, 22)
    for i, d in enumerate(dates):
        cx = PAD_L + (i + 0.5) * gw
        for j, (m, cls) in enumerate(((nmap, "s-c1"), (dmap, "s-c2"))):
            if d in m:
                bh = (m[d] / hi) * (H - PAD_T - PAD_B)
                p.append(f'<rect x="{cx-bw+j*bw:.1f}" y="{H-PAD_B-bh:.1f}" width="{bw-2:.1f}" '
                         f'height="{bh:.1f}" rx="3" class="fill {cls}"/>')
        if i in (0, n // 2, n - 1) or n <= 3:
            p.append(f'<text x="{cx:.1f}" y="{H-PAD_B+18:.1f}" class="tick tx">{html.escape(d[5:])}</text>')
    p.append('</svg><div class="legend"><span><i class="sw s-c1"></i>New listings</span>'
             '<span><i class="sw s-c2"></i>Delisted (sold or withdrawn)</span></div></figure>')
    return "".join(p)


# --------------------------------------------------------------------------- #
# KPI tiles
# --------------------------------------------------------------------------- #

def kpi_tiles(rows) -> str:
    allrows = sorted([r for r in rows if r.get("segment") == "all"], key=lambda r: r["snapshot_date"])
    if not allrows:
        return '<p class="empty">No snapshots recorded yet.</p>'
    cur, prev = allrows[-1], (allrows[-2] if len(allrows) > 1 else None)
    specs = [
        ("Median asking (live)", "median_sqm_price", "dkk", " DKK/m²"),
        ("Median sold (realised)", "median_sold_sqm_price", "dkk", " DKK/m²"),
        ("Months of supply", "months_of_supply", "months", " mo"),
        ("Median days on market", "median_days_on_market", "days", " days"),
        ("Listings with a price cut", "pct_price_cut", "pct", ""),
        ("Active listings", "n_listings", "days", ""),
    ]
    tiles = []
    for label, field, kind, unit in specs:
        cv = _num(cur.get(field))
        if cv is None:
            continue
        delta = '<span class="delta flat">— first snapshot</span>'
        if prev and (pv := _num(prev.get(field))) not in (None, 0):
            pct = (cv - pv) / pv * 100
            arrow = "▲" if pct > 0 else ("▼" if pct < 0 else "▬")
            cls = "up" if pct > 0 else ("down" if pct < 0 else "flat")
            delta = f'<span class="delta {cls}">{arrow} {abs(pct):.1f}% <span class="wow">WoW</span></span>'
        tiles.append(f'<div class="kpi"><div class="kpi-label">{html.escape(label)}</div>'
                     f'<div class="kpi-value">{_fmt(cv, kind)}<span class="unit">{unit}</span></div>{delta}</div>')
    return f'<div class="kpi-row">{"".join(tiles)}</div>'


def going_rates_table(rows, cfg) -> str:
    """Per-neighbourhood 'going rate' table — realised SOLD prices first, then asking."""
    if not rows:
        return ""
    latest = max(r["snapshot_date"] for r in rows)
    by_seg = {r["segment"]: r for r in rows if r["snapshot_date"] == latest}

    order = [("all", "All Copenhagen")] + [(f"dist:{k}", v["label"]) for k, v in cfg["districts"].items()]
    body = []
    for seg, label in order:
        r = by_seg.get(seg)
        if not r:
            continue
        sold = _num(r.get("median_sold_sqm_price"))
        ask = _num(r.get("median_sqm_price"))
        gap = None
        if sold and ask:
            gap = (ask - sold) / sold * 100
        n = _num(r.get("sold_count"))
        mos = _num(r.get("months_of_supply"))
        body.append(
            f'<tr><td>{html.escape(label)}</td>'
            f'<td class="num strong">{_fmt(sold, "dkk")}</td>'
            f'<td class="num">{_fmt(ask, "dkk")}</td>'
            f'<td class="num">{("+" if gap and gap>0 else "")+format(gap, ".1f")+"%" if gap is not None else "–"}</td>'
            f'<td class="num">{int(n) if n else "–"}</td>'
            f'<td class="num">{_fmt(mos, "months") if mos is not None else "–"}</td></tr>')
    return (
        '<figure class="card wide"><figcaption><h3>Going rates by neighbourhood</h3>'
        '<span class="sub">Realised <strong>sold</strong> price/m² is the going rate; asking is what sellers '
        'currently want. Sold lags ~1–3 months.</span></figcaption>'
        '<div class="table-wrap"><table><thead><tr>'
        '<th>Neighbourhood</th><th class="num">Sold /m² (realised)</th><th class="num">Asking /m² (live)</th>'
        '<th class="num">Asking vs sold</th><th class="num">Recent sales</th><th class="num">Months supply</th>'
        f'</tr></thead><tbody>{"".join(body)}</tbody></table></div></figure>')


# --------------------------------------------------------------------------- #
# Explore view (client-side filtering over the current snapshot)
# --------------------------------------------------------------------------- #

def explore_payload(active: list[dict], cfg: dict) -> dict:
    districts = cfg["districts"]
    labels = {k: v["label"] for k, v in districts.items()}
    items = []
    for r in active:
        sp, size, price = _num(r.get("sqm_price")), _num(r.get("size_m2")), _num(r.get("price"))
        if not sp or sp <= 0:
            continue
        dk = M.district_of(r.get("zip_code"), districts)
        est = M._to_float(r.get("est_sqm"))
        la, lo = M._to_float(r.get("latitude")), M._to_float(r.get("longitude"))
        # only keep coordinates that fall in a sane Copenhagen-area box (guards against
        # stray 0/null/elsewhere values plotting in the ocean)
        geo = (54.0 < (la or 0) < 58.0 and 11.0 < (lo or 0) < 13.0)
        items.append({
            "la": round(la, 5) if geo else None,     # latitude (for the map)
            "lo": round(lo, 5) if geo else None,     # longitude
            "d": dk or "other", "z": M._to_int(r.get("zip_code")),
            "u": M._to_int(r.get("id")),             # Boliga listing id (for the link)
            "s": int(size) if size else None, "r": M._to_int(r.get("rooms")),
            "p": int(price) if price else None, "sp": int(sp),
            "dom": M._to_int(r.get("days_on_market")),
            "ld": (r.get("created_date") or "")[:10] or None,  # date the listing went live
            "oh": (r.get("open_house") or "").strip()[:10] or None,   # next public showing (date)
            "oht": ((r.get("open_house") or "").strip()[11:16] or None),  # showing clock time HH:MM
            "cut": _num(r.get("price_change_pct")) or 0,
            "st": (r.get("street") or "").strip(),
            "e": int(est) if est else None,          # comps-based expected sold DKK/m²
            "g": _num(r.get("gap_pct")),             # asking vs comps, %
            "nc": M._to_int(r.get("n_comps")) or 0,  # number of comps behind the estimate
            "en": r.get("energy"),                   # energy class A-G
            "fl": r.get("flags") or [],              # 'why cheap?' flags
            "au": r.get("estate_url"),               # agent listing url
            "ls": M._to_int(r.get("last_sold_price")) or None,  # prior sale price
            "dt": 1 if r.get("detailed") else 0,     # detail fetched yet?
        })
    labels["other"] = "Other Copenhagen"
    return {"items": items, "labels": labels}


EXPLORE_HTML = """
<section class="explore card">
  <figcaption><h3>Explore current listings</h3>
  <span class="sub">Live filter over the latest snapshot — a point-in-time view, not a trend.</span></figcaption>
  <div class="areas"><span class="areas-lbl">Areas</span>
    <div id="f-dist-chips" class="chips"></div></div>
  <div class="filters">
    <label class="chipfld">Rooms<span id="f-rooms-chips" class="chips sm"></span></label>
    <label>Min m²<input id="f-smin" type="number" min="0" step="5" placeholder="any"></label>
    <label>Max m²<input id="f-smax" type="number" min="0" step="5" placeholder="any"></label>
    <label class="grow">Street contains<input id="f-street" type="text" placeholder="e.g. Istedgade"></label>
    <label>Energy<select id="f-energy">
      <option value="">Any</option><option>A</option><option>B</option><option>C</option>
      <option>D</option><option>E</option><option>F</option><option>G</option></select></label>
    <label>Viewing day<select id="f-oh">
      <option value="">Any</option><option value="any">Has a viewing</option></select></label>
    <label>Sort by<select id="f-sort">
      <option value="new">Newest listed</option>
      <option value="oh">Showing soonest</option>
      <option value="value">Best value (asking vs comps)</option>
      <option value="sp-desc">DKK/m² (high → low)</option>
      <option value="sp-asc">DKK/m² (low → high)</option>
      <option value="dom-desc">Longest on market</option>
    </select></label>
    <label class="chk"><input type="checkbox" id="f-clean"> Hide flagged (find clean bargains)</label>
    <label class="chk"><input type="checkbox" id="f-star"> ⭐ Starred only</label>
  </div>
  <div class="viewtoggle">
    <button id="view-list-btn" class="vbtn on" type="button">☰ List</button>
    <button id="view-map-btn" class="vbtn" type="button">🗺️ Map</button>
  </div>
  <div id="ex-stats" class="kpi-row explore-stats"></div>
  <div id="ex-list">
    <div class="table-wrap"><table id="ex-table"><thead><tr>
      <th></th><th>District</th><th>Street</th><th class="num">m²</th><th class="num">Rooms</th>
      <th class="num">Asking</th><th class="num">Asking /m²</th><th class="num">Est. sold /m²</th>
      <th class="num">vs comps</th><th>Energy</th><th>Why cheap?</th><th>Viewing</th><th>Listed</th><th class="num">Days</th><th class="num">Cut</th>
    </tr></thead><tbody></tbody></table></div>
    <div id="ex-more" class="more"></div>
  </div>
  <div id="ex-map" hidden>
    <div class="map-legend">
      <span><i style="background:#eb6834"></i>Showing today</span>
      <span><i style="background:#2a78d6"></i>Upcoming showing</span>
      <span><i style="background:#9a9a94"></i>No showing date</span>
    </div>
    <div id="map-stats" class="more"></div>
    <div id="map" class="mapbox"></div>
    <p id="map-fallback" class="empty map-fallback" hidden></p>
  </div>
  <p class="methodology">“Est. sold /m²” is the median price per m² of comparable <em>sold</em> homes
  (same district, property type, ±25% size and, where possible, same rooms). “vs comps” is how far
  asking sits above (+) or below (−) that — asking is normally a few % above realised sales, so treat
  small positives as normal. Co-op (andel) listings, foreclosures and rows with an implausible price/m²
  are excluded; “n=” flags low comp counts. The <strong>“Why cheap?”</strong> column now surfaces
  visible reasons from each listing's detail page — poor <b>energy</b> class, <b>leasehold</b> land, a
  <b>ground floor</b>, or a <b>stale</b> listing. A big negative “vs comps” with a <b>✓ clean</b> tag is
  the genuinely interesting one; tick <b>“Hide flagged”</b> to hunt those. Detail is fetched a few
  hundred listings per week (candidates first), so some rows read <em>pending…</em> until enriched.
  Balcony/condition aren't in Boliga's data — they're only in the agent's description behind the link.
  <strong>“Listed”</strong> is when the listing went live (sorted newest-first by default); a
  <span class="newbadge">NEW</span> tag marks the last 7 days — though an agent re-listing a stale flat
  can reset that date, so an occasional “new” is really a re-list.
  <strong>“Open house”</strong> is the next public showing (åbent hus) straight from Boliga's feed —
  pick a date in the filter to see only flats showing that day. It refreshes every run, but only ~half
  of listings publish a showing date, and times are shown as Boliga lists them — always confirm on the
  listing before turning up. The <strong>📅</strong> next to an upcoming showing opens Google Calendar
  with the event pre-filled; pick which calendar (e.g. your shared one) from the dropdown before saving.
  Switch to <strong>🗺️ Map</strong> to see the same filtered listings as pins (coloured by showing
  status) — handy for planning a route between viewings; the map is the only part that loads anything
  from the internet, and if it can't, the list still works.
  Even clean, this is a screen to shortlist and inspect, not a valuation.</p>
</section>
"""

EXPLORE_JS = """
<script>
(function(){
  var DATA = window.__EXPLORE__ || {items:[],labels:{}};
  var items = DATA.items, labels = DATA.labels;
  var $ = function(id){return document.getElementById(id);};
  function keyOf(x){ return 'L'+(x.u || (x.st+'_'+x.z)); }
  function saveData(x){ return {t:'active', a:x.st, d:x.d, p:x.p, sp:x.sp, s:x.s, r:x.r, u:x.u, au:x.au, z:x.z}; }
  var sel = new Set();               // selected districts; empty = all
  var wrap = $('f-dist-chips');
  var allChip = document.createElement('button');
  allChip.className='chip all on'; allChip.textContent='All areas';
  allChip.onclick=function(){ sel.clear(); syncChips(); apply(); };
  wrap.appendChild(allChip);
  var chipEls={};
  Object.keys(labels).forEach(function(k){
    var c=document.createElement('button'); c.className='chip'; c.textContent=labels[k];
    c.onclick=function(){ if(sel.has(k)) sel.delete(k); else sel.add(k); syncChips(); apply(); };
    chipEls[k]=c; wrap.appendChild(c);
  });
  function syncChips(){
    allChip.classList.toggle('on', sel.size===0);
    Object.keys(chipEls).forEach(function(k){ chipEls[k].classList.toggle('on', sel.has(k)); });
  }
  // rooms filter — multi-select chips (empty = any), mirroring the area chips
  var roomsSel=new Set(), roomWrap=$('f-rooms-chips');
  var roomAny=document.createElement('button'); roomAny.className='chip all on'; roomAny.textContent='Any';
  roomAny.onclick=function(){ roomsSel.clear(); syncRooms(); apply(); }; roomWrap.appendChild(roomAny);
  var roomEls={};
  ['1','2','3','4','5+'].forEach(function(v){
    var c=document.createElement('button'); c.className='chip'; c.textContent=v;
    c.onclick=function(){ if(roomsSel.has(v)) roomsSel.delete(v); else roomsSel.add(v); syncRooms(); apply(); };
    roomEls[v]=c; roomWrap.appendChild(c);
  });
  function syncRooms(){ roomAny.classList.toggle('on', roomsSel.size===0);
    Object.keys(roomEls).forEach(function(v){ roomEls[v].classList.toggle('on', roomsSel.has(v)); }); }
  function roomsMatch(x){ if(!roomsSel.size) return true;
    var ok=false; roomsSel.forEach(function(v){ if(v==='5+'){ if(x.r>=5) ok=true; } else if(x.r==+v) ok=true; }); return ok; }
  function median(a){ if(!a.length) return null; a=a.slice().sort(function(x,y){return x-y;});
    var m=Math.floor(a.length/2); return a.length%2? a[m] : (a[m-1]+a[m])/2; }
  function fmtdkk(v){ return v==null?'–':Math.round(v).toLocaleString('da-DK'); }
  function tile(label,val,unit){ return '<div class="kpi"><div class="kpi-label">'+label+
    '</div><div class="kpi-value">'+val+'<span class="unit">'+(unit||'')+'</span></div></div>'; }
  // Build a Google Calendar "add event" link for a listing's open house. Times are the
  // clock value Boliga provides, treated as Copenhagen local (ctz); default 11:00 and a
  // 1h slot when no time is given. You pick the target calendar in Google before saving.
  function pad2(n){ return (n<10?'0':'')+n; }
  function gcalUrl(x){
    if(!x.oh) return null;
    var t=(x.oht && /^\\d{2}:\\d{2}$/.test(x.oht)) ? x.oht : '11:00';
    var hh=parseInt(t.slice(0,2),10), mm=t.slice(3,5);
    var dstr=x.oh.replace(/-/g,'');
    var start=dstr+'T'+pad2(hh)+mm+'00';
    var end = hh>=23 ? dstr+'T235900' : dstr+'T'+pad2(hh+1)+mm+'00';
    var addr=(x.st||'')+', '+(x.z||'')+' København';
    var href = x.au ? x.au : (x.u? 'https://www.boliga.dk/bolig/'+x.u : '');
    var details='Open house / åbent hus.\\n'+(href?('Listing: '+href+'\\n'):'')+
      '\\n(Time is as Boliga lists it — confirm on the listing before you go.)';
    return 'https://calendar.google.com/calendar/render?action=TEMPLATE'+
      '&text='+encodeURIComponent('Viewing: '+(x.st||'listing'))+
      '&dates='+start+'/'+end+'&ctz=Europe/Copenhagen'+
      '&location='+encodeURIComponent(addr)+
      '&details='+encodeURIComponent(details);
  }
  // populate the open-house date picker with the actual upcoming showing dates (+ counts)
  var todayStr=new Date().toISOString().slice(0,10);
  (function(){
    var counts={};
    items.forEach(function(x){ if(x.oh && x.oh>=todayStr) counts[x.oh]=(counts[x.oh]||0)+1; });
    Object.keys(counts).sort().forEach(function(d){
      var o=document.createElement('option'); o.value=d;
      var lbl=d; try{ lbl=new Date(d+'T00:00:00').toLocaleDateString('en-GB',{weekday:'short',day:'numeric',month:'short'}); }catch(e){}
      o.textContent=lbl+' ('+counts[d]+')'; $('f-oh').appendChild(o);
    });
  })();
  function apply(){
    var smin=parseFloat($('f-smin').value), smax=parseFloat($('f-smax').value),
        st=$('f-street').value.trim().toLowerCase(),
        en=$('f-energy').value, clean=$('f-clean').checked, starOnly=$('f-star').checked,
        ohf=$('f-oh').value;
    var f=items.filter(function(x){
      if(sel.size && !sel.has(x.d)) return false;
      if(!roomsMatch(x)) return false;
      if(!isNaN(smin) && (x.s==null||x.s<smin)) return false;
      if(!isNaN(smax) && (x.s==null||x.s>smax)) return false;
      if(st && x.st.toLowerCase().indexOf(st)<0) return false;
      if(en && x.en!==en) return false;
      if(clean && (x.fl&&x.fl.length)) return false;
      if(starOnly && !window.CPHStars.has(keyOf(x))) return false;
      if(ohf==='any'){ if(!x.oh) return false; }
      else if(ohf){ if(x.oh!==ohf) return false; }
      return true;
    });
    var sp=f.map(function(x){return x.sp;}),
        pr=f.filter(function(x){return x.p;}).map(function(x){return x.p;}),
        dom=f.filter(function(x){return x.dom!=null;}).map(function(x){return x.dom;}),
        cut=f.filter(function(x){return x.cut<0;}).length;
    var gaps=f.filter(function(x){return x.g!=null;}).map(function(x){return x.g;});
    $('ex-stats').innerHTML =
      tile('Matches', f.length.toLocaleString('da-DK'),'') +
      tile('Median price', fmtdkk(median(pr)),' DKK') +
      tile('Median DKK/m²', fmtdkk(median(sp)),'') +
      tile('Median vs comps', gaps.length? (median(gaps)>0?'+':'')+median(gaps).toFixed(1)+'%':'–','') +
      tile('Median days', median(dom)==null?'–':Math.round(median(dom)),' days');
    var sort=$('f-sort').value;
    var rows=f.slice();
    var BIG=1e12;
    if(sort==='new') rows.sort(function(a,b){return (b.ld||'').localeCompare(a.ld||'');});
    else if(sort==='oh') rows.sort(function(a,b){return (a.oh||'9999-99-99').localeCompare(b.oh||'9999-99-99');});
    else if(sort==='value') rows.sort(function(a,b){return (a.g==null?BIG:a.g)-(b.g==null?BIG:b.g);});
    else if(sort==='sp-asc') rows.sort(function(a,b){return a.sp-b.sp;});
    else if(sort==='dom-desc') rows.sort(function(a,b){return (b.dom||0)-(a.dom||0);});
    else rows.sort(function(a,b){return b.sp-a.sp;});
    var top=rows.map(function(x){
      var gap = x.g==null? '–' : (x.g>0?'+':'')+x.g.toFixed(1)+'%';
      var gcls = x.g==null? '' : (x.g<=-5?'gap-lo': (x.g>=10?'gap-hi':''));
      var est = x.e? fmtdkk(x.e) : '–';
      var estTitle = x.nc? (' title="'+x.nc+' comps"'):'';
      var addr = (x.st||'').replace(/</g,'');
      var gq = encodeURIComponent((x.st||'')+', '+(x.z||'')+' København');
      var glink = '<a class="glink" target="_blank" rel="noopener" href="https://www.google.com/search?q='+gq+'" title="Search this address">⌕</a>';
      var href = x.au ? x.au : (x.u? 'https://www.boliga.dk/bolig/'+x.u : null);
      var stcell = href
        ? '<a target="_blank" rel="noopener" href="'+href+'">'+(addr||'listing')+'</a> '+glink
        : (addr||'–')+' '+glink;
      var en = x.en? '<span class="energy e'+x.en+'">'+x.en+'</span>' : '–';
      var flags = !x.dt ? '<span class="pending">pending…</span>'
        : ((x.fl&&x.fl.length)
            ? x.fl.map(function(t){return '<span class="flag">'+t+'</span>';}).join(' ')
            : '<span class="ok">✓ clean</span>');
      var isNew = (x.dom!=null && x.dom<=7);
      var listed = x.ld ? (x.ld + (isNew?' <span class="newbadge">NEW</span>':'')) : '–';
      var ohSoon = (x.oh && x.oh>=todayStr);
      var cal = (x.oh && ohSoon) ? (' <a class="glink cal" target="_blank" rel="noopener" href="'+
          gcalUrl(x)+'" title="Add viewing to Google Calendar">📅</a>') : '';
      var showing = x.oh ? ('<span class="'+(ohSoon?'ohnext':'ohpast')+'">'+x.oh+
          (x.oht?' <span class="ohtime">'+x.oht+'</span>':'')+'</span>'+cal) : '–';
      var k=keyOf(x), on=window.CPHStars.has(k);
      var pinned=!!(window.CPHViewings && window.CPHViewings.has(k));
      var star='<button class="star'+(on?' on':'')+'" data-k="'+k+'" title="Save to watchlist">'+(on?'★':'☆')+'</button>';
      var pin='<button class="pin'+(pinned?' on':'')+'" data-vk="'+k+'" title="Save for viewing">📌</button>';
      return '<tr><td class="acts">'+star+pin+'</td><td>'+(labels[x.d]||'Other')+'</td><td>'+stcell+'</td><td class="num">'+
        (x.s||'–')+'</td><td class="num">'+(x.r||'–')+'</td><td class="num">'+fmtdkk(x.p)+
        '</td><td class="num">'+fmtdkk(x.sp)+'</td><td class="num"'+estTitle+'>'+est+
        (x.nc&&x.nc<8?' <span class="lowconf">n='+x.nc+'</span>':'')+
        '</td><td class="num '+gcls+'">'+gap+'</td><td>'+en+'</td><td class="flags">'+flags+
        '</td><td class="lst">'+showing+'</td><td class="lst">'+listed+'</td><td class="num">'+(x.dom==null?'–':x.dom)+
        '</td><td class="num">'+(x.cut<0? x.cut.toFixed(0)+'%':'–')+'</td></tr>';
    }).join('');
    $('ex-table').getElementsByTagName('tbody')[0].innerHTML=top;
    $('ex-more').textContent = rows.length.toLocaleString('da-DK')+' listing'+(rows.length===1?'':'s')+' shown — scroll the table to see all.';
    lastRows=rows;
    // keep the map in sync with the list when the Map view is open
    if(view==='map' && window.CPHMap) window.CPHMap.update(lastRows);
  }
  // List / Map view toggle — both views share this one filter bar.
  var view='list', lastRows=[];
  function setView(v){
    view=v;
    $('view-list-btn').classList.toggle('on', v==='list');
    $('view-map-btn').classList.toggle('on', v==='map');
    $('ex-list').hidden = (v==='map');
    $('ex-map').hidden = (v!=='map');
    if(v==='map' && window.CPHMap) window.CPHMap.show(lastRows);
  }
  $('view-list-btn').addEventListener('click', function(){ setView('list'); });
  $('view-map-btn').addEventListener('click', function(){ setView('map'); });
  function debounce(fn,ms){var t;return function(){clearTimeout(t);t=setTimeout(fn,ms);};}
  ['f-smin','f-smax','f-sort','f-energy','f-clean','f-star','f-oh'].forEach(function(id){
    $(id).addEventListener('input',apply);
  });
  $('f-street').addEventListener('input', debounce(apply,160));
  var itemByKey={}; items.forEach(function(x){ itemByKey[keyOf(x)]=x; });
  window.__EXPLORE_BY_KEY__=itemByKey;   // shared with the viewing planner
  $('ex-table').addEventListener('click', function(e){
    var b=e.target.closest && e.target.closest('button.star[data-k]');
    if(!b) return;
    var k=b.getAttribute('data-k'), x=itemByKey[k];
    window.CPHStars.toggle(k, x?saveData(x):{t:'active'});
  });
  window.CPHStars.onChange(apply);
  window.__exApply=apply;   // let the viewing planner refresh pin states after it loads
  // --- default filters on first load (areas / rooms / size) ---
  ['koebenhavn_k','vesterbro','frederiksberg_c','oesterbro','noerrebro'].forEach(function(k){ if(labels[k]) sel.add(k); });
  ['3','4','5+'].forEach(function(v){ roomsSel.add(v); });
  $('f-smin').value='85'; $('f-smax').value='130';
  syncChips(); syncRooms();
  apply();
})();
</script>
"""


# --------------------------------------------------------------------------- #
# Page
# --------------------------------------------------------------------------- #

CSS = """
:root{color-scheme:light dark;
--plane:#f5f6f8;--surface:#ffffff;--surface2:#f8fafc;--hover:#f1f4f9;
--ink:#0f172a;--ink2:#475569;--muted:#94a3b8;--border:#e6e9ef;--grid:#eef1f6;--axis:#cbd2de;
--accent:#4c6ef5;--accent2:#7048e8;--accent-weak:rgba(76,110,245,.10);
--pos:#16a34a;--neg:#e03131;--pos-weak:rgba(22,163,74,.12);--neg-weak:rgba(224,49,49,.12);
--c1:#4c6ef5;--c2:#f76707;--c3:#12b886;--c4:#f59f00;--c5:#e64980;--c6:#2f9e44;
--sh-sm:0 1px 2px rgba(15,23,42,.05);--sh:0 1px 3px rgba(15,23,42,.06),0 1px 2px rgba(15,23,42,.04);
--sh-md:0 6px 20px rgba(15,23,42,.08);--r:14px;--ri:10px;}
@media (prefers-color-scheme:dark){:root{
--plane:#0a0c11;--surface:#131720;--surface2:#171c26;--hover:#1c222e;
--ink:#e8edf5;--ink2:#9aa6ba;--muted:#64718a;--border:#232a37;--grid:#1c222d;--axis:#2b3340;
--accent:#6d8bff;--accent2:#9775fa;--accent-weak:rgba(109,139,255,.14);
--pos:#2fbf5a;--neg:#ff6b6b;--pos-weak:rgba(47,191,90,.14);--neg-weak:rgba(255,107,107,.14);
--c1:#6d8bff;--c2:#ff922b;--c3:#38d9a9;--c4:#ffc078;--c5:#f783ac;--c6:#51cf66;
--sh-sm:0 1px 2px rgba(0,0,0,.4);--sh:0 1px 3px rgba(0,0,0,.45);--sh-md:0 8px 26px rgba(0,0,0,.55);}}
*{box-sizing:border-box;}
body{margin:0;background:var(--plane);color:var(--ink);
font:14px/1.55 'Inter',system-ui,-apple-system,"Segoe UI",sans-serif;-webkit-font-smoothing:antialiased;
font-feature-settings:"cv05","ss01";}
.wrap{max-width:1200px;margin:0 auto;padding:22px 20px 72px;}
.appbar{display:flex;align-items:center;justify-content:space-between;gap:14px;flex-wrap:wrap;}
.brand{display:flex;align-items:center;gap:12px;}
.logo{width:40px;height:40px;border-radius:12px;flex:none;display:flex;align-items:center;justify-content:center;
background:linear-gradient(135deg,var(--accent),var(--accent2));box-shadow:var(--sh-md);}
.logo svg{width:22px;height:22px;display:block;}
.brand h1{margin:0;font-size:19px;font-weight:700;letter-spacing:-.02em;}
.tagline{margin:1px 0 0;font-size:12.5px;color:var(--muted);}
.updated{display:inline-flex;align-items:center;gap:8px;font-size:12px;color:var(--ink2);white-space:nowrap;
background:var(--surface);border:1px solid var(--border);border-radius:999px;padding:6px 13px;box-shadow:var(--sh-sm);}
.updated .dot{width:7px;height:7px;border-radius:50%;background:var(--pos);box-shadow:0 0 0 3px var(--pos-weak);}
h2.section{font-size:12px;font-weight:650;text-transform:uppercase;letter-spacing:.07em;color:var(--muted);margin:30px 0 14px;}
.kpi-row{display:grid;grid-template-columns:repeat(auto-fit,minmax(168px,1fr));gap:14px;margin:20px 0;}
.kpi{background:var(--surface);border:1px solid var(--border);border-radius:var(--r);padding:16px 18px;box-shadow:var(--sh-sm);transition:box-shadow .15s,transform .15s;}
.kpi:hover{box-shadow:var(--sh);}
.kpi-label{color:var(--ink2);font-size:12.5px;font-weight:500;}
.kpi-value{font-size:27px;font-weight:700;margin:7px 0 6px;letter-spacing:-.02em;font-variant-numeric:tabular-nums;}
.kpi-value .unit{font-size:13px;font-weight:500;color:var(--muted);margin-left:3px;}
.delta{display:inline-flex;align-items:center;gap:5px;font-size:12px;font-weight:600;color:var(--ink2);
background:var(--hover);border-radius:999px;padding:3px 9px;}
.delta.up{color:var(--neg);background:var(--neg-weak);} .delta.down{color:var(--pos);background:var(--pos-weak);}
.delta.flat{color:var(--muted);background:var(--hover);font-weight:500;} .delta .wow{color:inherit;opacity:.65;font-size:10px;font-weight:500;}
.grid-charts{display:grid;grid-template-columns:repeat(auto-fit,minmax(340px,1fr));gap:16px;}
.callout{background:linear-gradient(0deg,var(--surface),var(--surface));border:1px solid var(--border);
border-left:3px solid var(--accent);border-radius:var(--ri);padding:14px 16px;margin:18px 0;font-size:13px;color:var(--ink2);line-height:1.6;box-shadow:var(--sh-sm);}
.callout strong{color:var(--ink);} .callout b{color:var(--ink);font-weight:600;}
.card.wide{margin:0 0 16px;} td.strong{font-weight:600;color:var(--ink);}
.card{background:var(--surface);border:1px solid var(--border);border-radius:var(--r);padding:18px 18px 14px;margin:0;box-shadow:var(--sh-sm);}
.card figcaption h3{margin:0;font-size:15.5px;font-weight:650;letter-spacing:-.01em;} .card .sub{color:var(--muted);font-size:12px;}
.chart{width:100%;height:auto;display:block;margin-top:10px;overflow:visible;}
.grid{stroke:var(--grid);stroke-width:1;}
.tick{fill:var(--muted);font-size:11px;font-variant-numeric:tabular-nums;}
.ty{text-anchor:end;} .tx{text-anchor:middle;}
.line{stroke-width:2.25;stroke-linecap:round;stroke-linejoin:round;} .dot{stroke-width:1.5;fill:var(--surface);}
.dlabel{font-size:11px;font-weight:600;stroke:none;}
.s-c1{stroke:var(--c1);} .s-c2{stroke:var(--c2);} .s-c3{stroke:var(--c3);}
.s-c4{stroke:var(--c4);} .s-c5{stroke:var(--c5);} .s-c6{stroke:var(--c6);}
.dlabel.s-c1{fill:var(--c1);} .dlabel.s-c2{fill:var(--c2);} .dlabel.s-c3{fill:var(--c3);}
.dlabel.s-c4{fill:var(--c4);} .dlabel.s-c5{fill:var(--c5);} .dlabel.s-c6{fill:var(--c6);}
.fill.s-c1{fill:var(--c1);} .fill.s-c2{fill:var(--c2);}
.legend{display:flex;gap:18px;flex-wrap:wrap;font-size:12px;color:var(--ink2);margin-top:8px;}
.legend .sw{display:inline-block;width:11px;height:11px;border-radius:3px;margin-right:5px;vertical-align:-1px;}
.legend .sw.s-c1{background:var(--c1);} .legend .sw.s-c2{background:var(--c2);}
.empty{color:var(--muted);font-size:13px;padding:22px 2px;line-height:1.6;}
.explore{margin-top:14px;}
.areas{margin:12px 0 4px;} .areas-lbl{font-size:11px;font-weight:600;letter-spacing:.03em;text-transform:uppercase;color:var(--muted);display:block;margin-bottom:7px;}
.chips{display:flex;flex-wrap:wrap;gap:6px;}
.chips.sm{gap:5px;margin-top:3px;} .chips.sm .chip{padding:4px 11px;font-size:12px;}
.chipfld{gap:3px;}
.chip{border:1px solid var(--border);background:var(--surface);color:var(--ink2);border-radius:999px;
padding:6px 13px;font-size:13px;cursor:pointer;font-family:inherit;line-height:1.2;font-weight:500;transition:all .12s;}
.chip:hover{border-color:var(--accent);color:var(--ink);}
.chip.on{background:var(--accent);border-color:var(--accent);color:#fff;box-shadow:0 1px 4px var(--accent-weak);}
.chip.all{font-weight:600;}
.filters{display:flex;gap:13px;flex-wrap:wrap;margin:8px 0 4px;align-items:flex-end;}
.filters label{display:flex;flex-direction:column;font-size:11px;font-weight:600;letter-spacing:.02em;text-transform:uppercase;color:var(--muted);gap:5px;}
.filters .grow{flex:1;min-width:180px;}
.filters select,.filters input{font:14px 'Inter',system-ui,sans-serif;padding:8px 11px;border:1px solid var(--border);
border-radius:var(--ri);background:var(--surface);color:var(--ink);transition:border-color .12s,box-shadow .12s;}
.filters select:focus,.filters input:focus{outline:none;border-color:var(--accent);box-shadow:0 0 0 3px var(--accent-weak);}
.explore-stats{grid-template-columns:repeat(auto-fit,minmax(140px,1fr));margin:16px 0;}
.explore-stats .kpi{padding:13px 15px;} .explore-stats .kpi-value{font-size:22px;margin:5px 0 0;}
.table-wrap{overflow:auto;max-height:76vh;border:1px solid var(--border);border-radius:var(--r);margin-top:8px;background:var(--surface);box-shadow:var(--sh-sm);}
table{border-collapse:separate;border-spacing:0;width:100%;font-size:13px;}
th,td{padding:11px 14px;text-align:left;border-bottom:1px solid var(--border);white-space:nowrap;}
th{color:var(--muted);font-weight:600;font-size:11px;letter-spacing:.04em;text-transform:uppercase;
position:sticky;top:0;background:var(--surface2);z-index:1;}
td.num,th.num{text-align:right;font-variant-numeric:tabular-nums;}
tbody tr{transition:background .1s;} tbody tr:hover{background:var(--hover);}
tbody tr:last-child td{border-bottom:none;}
.more{color:var(--muted);font-size:12px;margin-top:10px;}
td.gap-lo{color:var(--pos);font-weight:600;} td.gap-hi{color:var(--ink2);}
.lowconf{color:var(--muted);font-size:11px;}
table a{color:var(--accent);text-decoration:none;font-weight:500;} table a:hover{text-decoration:underline;}
/* already-clicked listing links go muted (browser history; color-only per :visited rules) */
table a:visited{color:var(--muted);font-weight:400;}
.leaflet-popup-content a:visited{color:var(--muted);}
.glink{display:inline-block;margin-left:4px;color:var(--muted);font-size:13px;text-decoration:none;}
.glink:hover{color:var(--accent);}
.filters .chk{flex-direction:row;align-items:center;gap:7px;font-size:13px;font-weight:500;text-transform:none;letter-spacing:0;color:var(--ink2);align-self:center;padding-bottom:9px;cursor:pointer;}
.filters .chk input{width:auto;accent-color:var(--accent);}
.energy{display:inline-block;min-width:20px;text-align:center;padding:2px 6px;border-radius:5px;
font-weight:700;font-size:11px;color:#fff;background:var(--muted);}
.energy.eA,.energy.eB{background:var(--pos);} .energy.eC,.energy.eD{background:var(--c4);color:#3b2a00;}
.energy.eE,.energy.eF,.energy.eG{background:var(--neg);}
td.flags{white-space:normal;max-width:220px;}
.flag{display:inline-block;background:var(--neg-weak);color:var(--neg);border-radius:5px;
padding:2px 7px;font-size:11px;font-weight:500;margin:1px 2px 1px 0;white-space:nowrap;}
.ok{color:var(--pos);font-size:12px;font-weight:500;} .pending{color:var(--muted);font-size:11px;font-style:italic;}
td.lst{font-variant-numeric:tabular-nums;color:var(--ink2);}
.newbadge{display:inline-block;background:var(--c3);color:#fff;border-radius:5px;padding:1px 6px;font-size:10px;font-weight:700;margin-left:5px;vertical-align:1px;letter-spacing:.03em;}
.ohnext{color:var(--accent);font-weight:600;} .ohpast{color:var(--muted);}
.ohtime{color:var(--muted);font-weight:400;font-size:12px;}
.glink.cal{font-size:14px;margin-left:5px;opacity:.85;} .glink.cal:hover{opacity:1;}
.tabs{position:sticky;top:0;z-index:30;display:flex;gap:3px;overflow-x:auto;background:var(--plane);
border-bottom:1px solid var(--border);margin:18px -20px 24px;padding:5px 16px 0;-webkit-overflow-scrolling:touch;scrollbar-width:none;}
.tabs::-webkit-scrollbar{display:none;}
.tab-btn{appearance:none;background:none;border:none;border-bottom:2px solid transparent;color:var(--ink2);
font:inherit;font-size:13.5px;font-weight:600;padding:11px 13px 13px;cursor:pointer;white-space:nowrap;
display:inline-flex;align-items:center;gap:7px;transition:color .14s,border-color .14s;}
.tab-btn:hover{color:var(--ink);} .tab-btn.on{color:var(--accent);border-bottom-color:var(--accent);}
.tabcount{display:inline-flex;align-items:center;justify-content:center;min-width:18px;height:18px;padding:0 5px;
border-radius:999px;background:var(--hover);color:var(--ink2);font-size:11px;font-weight:700;}
.tabcount:empty{display:none;}
.tab-btn.on .tabcount{background:var(--accent);color:#fff;}
.tabpanel{display:none;} .tabpanel.on{display:block;animation:fade .2s ease;}
@keyframes fade{from{opacity:0;transform:translateY(3px);}to{opacity:1;transform:none;}}
.tabpanel>h2.section:first-child{margin-top:2px;}
.mapbox{height:70vh;min-height:420px;border:1px solid var(--border);border-radius:var(--r);overflow:hidden;margin-top:8px;box-shadow:var(--sh-sm);}
.leaflet-popup-content{font:13px/1.5 'Inter',system-ui,-apple-system,sans-serif;margin:11px 13px;}
.leaflet-popup-content a{color:var(--accent);text-decoration:none;} .leaflet-popup-content a:hover{text-decoration:underline;}
.map-legend{display:flex;gap:16px;flex-wrap:wrap;font-size:12px;color:var(--ink2);margin:12px 0 2px;}
.map-legend i{display:inline-block;width:11px;height:11px;border-radius:50%;margin-right:5px;vertical-align:-1px;}
.map-fallback{text-align:left;}
.viewtoggle{display:inline-flex;gap:3px;background:var(--hover);border:1px solid var(--border);border-radius:11px;padding:3px;margin:14px 0 2px;}
.vbtn{appearance:none;background:none;border:none;color:var(--ink2);font:inherit;font-size:13px;
font-weight:600;padding:6px 15px;cursor:pointer;border-radius:8px;transition:all .14s;}
.vbtn:hover{color:var(--ink);}
.vbtn.on{background:var(--surface);color:var(--accent);box-shadow:var(--sh-sm);}
td.acts{white-space:nowrap;}
.pin{background:none;border:none;cursor:pointer;font-size:14px;line-height:1;padding:0 1px;opacity:.38;transition:opacity .12s;}
.pin:hover{opacity:.8;} .pin.on{opacity:1;}
.numpin{background:var(--accent);color:#fff;border-radius:50%;width:26px;height:26px;line-height:26px;
text-align:center;font-weight:700;font-size:12px;box-shadow:0 2px 6px rgba(0,0,0,.35);border:2px solid #fff;}
.routebtn{display:inline-flex;align-items:center;gap:6px;background:var(--accent);color:#fff;text-decoration:none;font-weight:600;
font-size:13px;padding:10px 16px;border-radius:var(--ri);box-shadow:0 2px 8px var(--accent-weak);transition:transform .12s,box-shadow .12s;}
.routebtn:hover{transform:translateY(-1px);box-shadow:var(--sh-md);}
.vcard{display:flex;align-items:center;gap:11px;padding:12px 6px;border-bottom:1px solid var(--border);font-size:13px;flex-wrap:wrap;}
.vcard:hover{background:var(--hover);border-radius:8px;}
.vnum{display:inline-flex;align-items:center;justify-content:center;min-width:24px;height:24px;background:var(--accent);
color:#fff;border-radius:50%;font-weight:700;font-size:12px;}
.vtime{min-width:52px;font-variant-numeric:tabular-nums;color:var(--ink);font-weight:600;}
.vaddr{flex:1;min-width:180px;} .vmeta{color:var(--muted);font-size:12px;}
.leg{color:var(--muted);font-size:12px;margin-left:6px;} .tight{color:var(--neg);font-weight:600;}
.vdel{color:var(--muted);} .viewing-actions{margin:10px 0;}
.star{background:none;border:none;cursor:pointer;font-size:16px;line-height:1;padding:0 2px;color:var(--muted);transition:color .12s,transform .1s;}
.star:hover{color:var(--c4);transform:scale(1.12);} .star.on{color:var(--c4);}
.saved{margin:16px 0;}
.saved figcaption h3{margin:0;font-size:15.5px;font-weight:650;}
.linkbtn{background:none;border:none;color:var(--accent);cursor:pointer;font:inherit;font-size:12px;font-weight:500;padding:0;text-decoration:underline;}
.soldbadge{display:inline-flex;align-items:center;background:var(--pos-weak);color:var(--pos);border-radius:999px;padding:3px 9px;font-size:11px;font-weight:700;letter-spacing:.02em;}
.pricedrop{display:inline-flex;align-items:center;background:var(--pos-weak);color:var(--pos);border-radius:999px;padding:3px 9px;font-size:11px;font-weight:700;}
.priceup{display:inline-flex;align-items:center;background:var(--neg-weak);color:var(--neg);border-radius:999px;padding:3px 9px;font-size:11px;font-weight:700;}
.methodology{color:var(--muted);font-size:12px;line-height:1.6;margin-top:14px;}
.methodology strong{color:var(--ink2);} .methodology em{font-style:italic;}
.note{margin-top:28px;padding:16px 18px;background:var(--surface2);border:1px solid var(--border);
border-radius:var(--r);color:var(--ink2);font-size:13px;line-height:1.6;} .note strong{color:var(--ink);}
"""


def _district_series(rows, cfg, field):
    keys = cfg.get("chart_districts") or list(cfg["districts"].keys())
    out = []
    for i, key in enumerate(keys):
        spec = cfg["districts"].get(key)
        if not spec:
            continue
        out.append(_series(rows, f"dist:{key}", field, spec["label"], DISTRICT_SLOTS[i % len(DISTRICT_SLOTS)]))
    return out


def sold_payload(sold_hist, cfg) -> dict:
    districts = cfg["districts"]
    labels = {k: v["label"] for k, v in districts.items()}
    buckets = cfg["property_type_buckets"]

    def bucket(pt):
        code = M._to_int(pt)
        for name, codes in buckets.items():
            if code in codes:
                return name
        return "other"

    items = []
    for r in sold_hist:
        sp, price = _num(r.get("sqm_price")), _num(r.get("price"))
        if not sp or not price:
            continue
        ch = _num(r.get("change_pct"))
        bid = M._to_int(r.get("id"))
        la, lo = M._to_float(r.get("latitude")), M._to_float(r.get("longitude"))
        geo = (54.0 < (la or 0) < 58.0 and 11.0 < (lo or 0) < 13.0)
        items.append({
            "d": M.district_of(r.get("zip_code"), districts) or "other",
            "z": M._to_int(r.get("zip_code")), "s": M._to_int(r.get("size_m2")),
            "r": M._to_int(r.get("rooms")), "p": int(price), "sp": int(sp),
            "ch": round(ch, 1) if (ch is not None and ch < 0) else None,
            "dt": (r.get("sold_date") or "")[:10], "st": (r.get("street") or "").strip(),
            "pt": bucket(r.get("property_type")),
            "u": bid if (bid and bid > 0) else None,     # Boliga property id (has photos)
            "au": r.get("estate_url") or None,           # agent listing url
            "la": round(la, 5) if geo else None,         # latitude (for the sold map)
            "lo": round(lo, 5) if geo else None,         # longitude
        })
    labels["other"] = "Other Copenhagen"
    return {"items": items, "labels": labels}


SOLD_HTML = """
<section class="explore card">
  <figcaption><h3>Sold prices — what apartments actually went for</h3>
  <span class="sub">Every registered sale we've archived (land registry, via Boliga). Grows over time.</span></figcaption>
  <div class="areas"><span class="areas-lbl">Areas</span><div id="sf-dist-chips" class="chips"></div></div>
  <div class="filters">
    <label>Type<select id="sf-type">
      <option value="">All</option><option value="apartment">Apartments</option>
      <option value="house">Houses</option></select></label>
    <label class="chipfld">Rooms<span id="sf-rooms-chips" class="chips sm"></span></label>
    <label>Min m²<input id="sf-smin" type="number" min="0" step="5" placeholder="any"></label>
    <label>Max m²<input id="sf-smax" type="number" min="0" step="5" placeholder="any"></label>
    <label class="grow">Street contains<input id="sf-street" type="text" placeholder="e.g. Istedgade"></label>
    <label>Sort by<select id="sf-sort">
      <option value="date">Most recent</option>
      <option value="sp-desc">DKK/m² (high → low)</option>
      <option value="sp-asc">DKK/m² (low → high)</option>
    </select></label>
    <label class="chk"><input type="checkbox" id="sf-star"> ⭐ Starred only</label>
  </div>
  <div class="viewtoggle">
    <button id="sold-view-list-btn" class="vbtn on" type="button">☰ List</button>
    <button id="sold-view-map-btn" class="vbtn" type="button">🗺️ Map</button>
  </div>
  <div id="sf-stats" class="kpi-row explore-stats"></div>
  <div id="sf-list">
    <div class="table-wrap"><table id="sf-table"><thead><tr>
      <th></th><th>Sold</th><th>District</th><th>Address</th><th class="num">m²</th><th class="num">Rooms</th>
      <th class="num">Sold price</th><th class="num">Sold /m²</th><th class="num">vs ask</th>
    </tr></thead><tbody></tbody></table></div>
    <div id="sf-more" class="more"></div>
  </div>
  <div id="sf-map" hidden>
    <div class="map-legend">
      <span><i style="background:#1baf7a"></i>Sold ≥5% below ask</span>
      <span><i style="background:#2a78d6"></i>Other sales</span>
    </div>
    <div id="sold-map-stats" class="more"></div>
    <div id="sold-map" class="mapbox"></div>
    <p id="sold-map-fallback" class="empty map-fallback" hidden></p>
  </div>
  <p class="methodology">These are <strong>realised</strong> sale prices from the public land registry —
  what buyers actually paid — for a specific apartment (full address). “vs ask” shows how far below the
  original asking price it sold, when the feed provides it. Sales register ~1–3 months after closing, so
  the most recent weeks are still filling in. Search a street to see what nearby flats fetched. Switch to
  <strong>🗺️ Map</strong> to see the same sales as pins. Coordinates were only just added, so older
  archived sales fill in over the next couple of runs — a sale without coordinates yet simply isn't a pin.</p>
</section>
"""

SOLD_JS = """
<script>
(function(){
  var DATA = window.__SOLD__ || {items:[],labels:{}};
  var items=DATA.items, labels=DATA.labels;
  var $=function(id){return document.getElementById(id);};
  function keyOf(x){ return 'S'+(x.u || (x.st+'_'+x.dt+'_'+x.p)); }
  function saveData(x){ return {t:'sold', a:x.st, d:x.d, p:x.p, sp:x.sp, s:x.s, r:x.r, u:x.u, dt:x.dt, z:x.z}; }
  var sel=new Set(); var wrap=$('sf-dist-chips');
  var allChip=document.createElement('button'); allChip.className='chip all on'; allChip.textContent='All areas';
  allChip.onclick=function(){ sel.clear(); sync(); render(); }; wrap.appendChild(allChip);
  var chipEls={};
  Object.keys(labels).forEach(function(k){
    var c=document.createElement('button'); c.className='chip'; c.textContent=labels[k];
    c.onclick=function(){ if(sel.has(k)) sel.delete(k); else sel.add(k); sync(); render(); };
    chipEls[k]=c; wrap.appendChild(c);
  });
  function sync(){ allChip.classList.toggle('on', sel.size===0);
    Object.keys(chipEls).forEach(function(k){ chipEls[k].classList.toggle('on', sel.has(k)); }); }
  // rooms filter — multi-select chips (empty = any)
  var roomsSel=new Set(), roomWrap=$('sf-rooms-chips');
  var roomAny=document.createElement('button'); roomAny.className='chip all on'; roomAny.textContent='Any';
  roomAny.onclick=function(){ roomsSel.clear(); syncRooms(); render(); }; roomWrap.appendChild(roomAny);
  var roomEls={};
  ['1','2','3','4','5+'].forEach(function(v){
    var c=document.createElement('button'); c.className='chip'; c.textContent=v;
    c.onclick=function(){ if(roomsSel.has(v)) roomsSel.delete(v); else roomsSel.add(v); syncRooms(); render(); };
    roomEls[v]=c; roomWrap.appendChild(c);
  });
  function syncRooms(){ roomAny.classList.toggle('on', roomsSel.size===0);
    Object.keys(roomEls).forEach(function(v){ roomEls[v].classList.toggle('on', roomsSel.has(v)); }); }
  function roomsMatch(x){ if(!roomsSel.size) return true;
    var ok=false; roomsSel.forEach(function(v){ if(v==='5+'){ if(x.r>=5) ok=true; } else if(x.r==+v) ok=true; }); return ok; }
  function median(a){ if(!a.length) return null; a=a.slice().sort(function(x,y){return x-y;});
    var m=Math.floor(a.length/2); return a.length%2? a[m] : (a[m-1]+a[m])/2; }
  function fmt(v){ return v==null?'–':Math.round(v).toLocaleString('da-DK'); }
  function tile(l,v,u){ return '<div class="kpi"><div class="kpi-label">'+l+'</div><div class="kpi-value">'+
    v+'<span class="unit">'+(u||'')+'</span></div></div>'; }
  function render(){
    var ty=$('sf-type').value,
        smin=parseFloat($('sf-smin').value), smax=parseFloat($('sf-smax').value),
        st=$('sf-street').value.trim().toLowerCase(), sort=$('sf-sort').value,
        starOnly=$('sf-star').checked;
    var f=items.filter(function(x){
      if(sel.size && !sel.has(x.d)) return false;
      if(ty && x.pt!==ty) return false;
      if(!roomsMatch(x)) return false;
      if(!isNaN(smin) && (x.s==null||x.s<smin)) return false;
      if(!isNaN(smax) && (x.s==null||x.s>smax)) return false;
      if(st && x.st.toLowerCase().indexOf(st)<0) return false;
      if(starOnly && !window.CPHStars.has(keyOf(x))) return false;
      return true;
    });
    var sp=f.map(function(x){return x.sp;}), pr=f.map(function(x){return x.p;}),
        ch=f.filter(function(x){return x.ch!=null;}).map(function(x){return x.ch;});
    $('sf-stats').innerHTML = tile('Sales', f.length.toLocaleString('da-DK'),'') +
      tile('Median price', fmt(median(pr)),' DKK') + tile('Median DKK/m²', fmt(median(sp)),'') +
      tile('Median vs ask', ch.length? median(ch).toFixed(1)+'%':'–','');
    if(sort==='sp-desc') f.sort(function(a,b){return b.sp-a.sp;});
    else if(sort==='sp-asc') f.sort(function(a,b){return a.sp-b.sp;});
    else f.sort(function(a,b){return (b.dt||'').localeCompare(a.dt||'');});
    var top=f.map(function(x){
      var addr=(x.st||'').replace(/</g,'');
      var gq=encodeURIComponent((x.st||'')+', '+(x.z||'')+' København');
      var glink='https://www.google.com/search?q='+gq;
      var direct = x.au ? x.au : (x.u ? 'https://www.boliga.dk/bolig/'+x.u : null);
      var a = direct
        ? '<a target="_blank" rel="noopener" href="'+direct+'" title="Listing with photos">📷 '+(addr||'listing')+'</a>'
        : '<a target="_blank" rel="noopener" href="'+glink+'" title="Search this address">'+(addr||'–')+'</a>';
      var k=keyOf(x), on=window.CPHStars.has(k);
      var star='<button class="star'+(on?' on':'')+'" data-k="'+k+'" title="Save">'+(on?'★':'☆')+'</button>';
      return '<tr><td>'+star+'</td><td>'+(x.dt||'–')+'</td><td>'+(labels[x.d]||'Other')+'</td><td>'+a+
        '</td><td class="num">'+(x.s||'–')+'</td><td class="num">'+(x.r||'–')+'</td><td class="num">'+
        fmt(x.p)+'</td><td class="num">'+fmt(x.sp)+'</td><td class="num">'+(x.ch!=null? x.ch.toFixed(1)+'%':'–')+'</td></tr>';
    }).join('');
    $('sf-table').getElementsByTagName('tbody')[0].innerHTML=top;
    $('sf-more').textContent = f.length.toLocaleString('da-DK')+' sale'+(f.length===1?'':'s')+' shown — scroll the table to see all.';
    lastRows=f;
    if(view==='map' && window.CPHSoldMap) window.CPHSoldMap.update(lastRows);
  }
  // List / Map view toggle for sold — both share this filter bar.
  var view='list', lastRows=[];
  function setView(v){
    view=v;
    $('sold-view-list-btn').classList.toggle('on', v==='list');
    $('sold-view-map-btn').classList.toggle('on', v==='map');
    $('sf-list').hidden = (v==='map');
    $('sf-map').hidden = (v!=='map');
    if(v==='map' && window.CPHSoldMap) window.CPHSoldMap.show(lastRows);
  }
  $('sold-view-list-btn').addEventListener('click', function(){ setView('list'); });
  $('sold-view-map-btn').addEventListener('click', function(){ setView('map'); });
  function debounce(fn,ms){var t;return function(){clearTimeout(t);t=setTimeout(fn,ms);};}
  ['sf-type','sf-smin','sf-smax','sf-sort','sf-star'].forEach(function(id){ $(id).addEventListener('input',render); });
  $('sf-street').addEventListener('input', debounce(render,160));
  var itemByKey={}; items.forEach(function(x){ itemByKey[keyOf(x)]=x; });
  $('sf-table').addEventListener('click', function(e){
    var b=e.target.closest && e.target.closest('button.star[data-k]');
    if(!b) return;
    var k=b.getAttribute('data-k'), x=itemByKey[k];
    window.CPHStars.toggle(k, x?saveData(x):{t:'sold'});
  });
  window.CPHStars.onChange(render);
  // --- default filters on first load (areas / rooms / size), matching For sale ---
  ['koebenhavn_k','vesterbro','frederiksberg_c','oesterbro','noerrebro'].forEach(function(k){ if(labels[k]) sel.add(k); });
  ['3','4','5+'].forEach(function(v){ roomsSel.add(v); });
  $('sf-smin').value='85'; $('sf-smax').value='130';
  sync(); syncRooms();
  render();
})();
</script>
"""


SAVED_HTML = """
<section id="saved-panel" class="card saved">
  <figcaption><h3>⭐ Saved listings (<span id="saved-count">0</span>) · <span id="saved-sold">0</span> sold</h3>
  <span class="sub">Starred on this device. Each one is auto-matched against the sold archive —
  when it sells, it's flagged <strong>SOLD</strong> with the price it went for vs. the asking you
  saved. <button id="saved-clear" class="linkbtn">Clear all</button></span></figcaption>
  <p id="saved-empty" class="empty">Nothing saved yet. Tap the ☆ on any listing in
  <strong>For sale</strong> or <strong>Sold</strong> and it shows up here — then we track what it
  eventually sells for versus the asking you saved.</p>
  <div class="table-wrap"><table id="saved-table"><thead><tr>
    <th></th><th>Area</th><th>Address</th><th class="num">m²</th><th class="num">Your asking</th>
    <th class="num">Now (live)</th><th class="num">Sold for</th><th class="num">Δ</th><th>Status</th>
  </tr></thead><tbody></tbody></table></div>
  <p class="methodology">“Your asking” is the price captured the moment you starred it.
  <strong>“Now (live)”</strong> is its <em>current</em> asking from the latest scan while it is still for
  sale, so a <span class="pricedrop">▼ price cut</span> (or ▲ rise) since you saved it shows up here.
  <strong>“Sold for”</strong> fills in once it actually sells (matched by address against the weekly sold
  archive, ~1–2 weeks after it registers) with a <span class="soldbadge">SOLD</span> badge — at that point
  it is no longer live, so “Now” clears. “Δ” is the change versus what you saved (live while listed, then
  realised once sold). Stars live in <strong>this browser</strong> only.</p>
</section>
"""

# Tab navigation: show one panel at a time, remember the choice in the URL hash so a
# shared/reopened link lands on the same tab. Default tab is "For sale".
TABS_JS = """
<script>
(function(){
  var valid={'for-sale':1,'sold':1,'viewing':1,'saved':1,'market':1}, def='for-sale';
  var btns=[].slice.call(document.querySelectorAll('.tab-btn'));
  var panels=[].slice.call(document.querySelectorAll('.tabpanel'));
  function show(name){
    if(!valid[name]) name=def;
    btns.forEach(function(b){ b.classList.toggle('on', b.getAttribute('data-tab')===name); });
    panels.forEach(function(p){ p.classList.toggle('on', p.id==='tab-'+name); });
    if(name==='viewing' && window.CPHViewings) { try{ window.CPHViewings.onShow(); }catch(e){} }
  }
  btns.forEach(function(b){ b.addEventListener('click', function(){
    var n=b.getAttribute('data-tab');
    try{ history.replaceState(null,'','#'+n); }catch(e){ location.hash=n; }
    show(n); window.scrollTo(0,0);
  }); });
  window.addEventListener('hashchange', function(){ show((location.hash||'').replace('#','')); });
  show((location.hash||'').replace('#','') || def);
})();
</script>
"""

# Shared "star / save" module (browser localStorage) + the saved-panel renderer.
# Loaded before the section scripts so window.CPHStars exists when they run.
STARS_JS = """
<script>
window.CPHStars=(function(){
  var K='cphStars_v1', store={};
  try{ store=JSON.parse(localStorage.getItem(K)||'{}')||{}; }catch(e){ store={}; }
  var cbs=[];
  function persist(){ try{ localStorage.setItem(K, JSON.stringify(store)); }catch(e){} }
  function fire(){ cbs.forEach(function(c){ try{c();}catch(e){} }); }
  return {
    has:function(k){ return !!store[k]; },
    toggle:function(k,d){ if(store[k]) delete store[k]; else store[k]=Object.assign({at:Date.now()},d); persist(); fire(); },
    remove:function(k){ delete store[k]; persist(); fire(); },
    clear:function(){ store={}; persist(); fire(); },
    all:function(){ return store; },
    count:function(){ return Object.keys(store).length; },
    onChange:function(cb){ cbs.push(cb); }
  };
})();
(function(){
  var labels=(window.__EXPLORE__&&window.__EXPLORE__.labels)||{};
  var $=function(id){return document.getElementById(id);};
  function fmt(v){ return v==null?'–':Math.round(v).toLocaleString('da-DK'); }
  // strip punctuation too: the for-sale feed writes "3. th." but the sold feed writes
  // "3. th", so without this an apartment never matches its own sale.
  function norm(s){ return (s||'').toLowerCase().replace(/[.,]/g,' ').replace(/\\s+/g,' ').trim(); }
  function link(d){
    var addr=(d.a||'').replace(/</g,'');
    var href = d.au ? d.au : (d.u? 'https://www.boliga.dk/bolig/'+d.u
      : ('https://www.google.com/search?q='+encodeURIComponent((d.a||'')+', '+(d.z||'')+' København')));
    return '<a target="_blank" rel="noopener" href="'+href+'">'+(addr||'listing')+'</a>';
  }
  // index the embedded sold archive by address (and id) so a saved listing can be
  // matched to its realised sale entirely in the browser.
  var soldByAddr={}, soldById={};
  var soldItems=(window.__SOLD__&&window.__SOLD__.items)||[];
  soldItems.forEach(function(s){
    var a=norm(s.st); if(a && !soldByAddr[a]) soldByAddr[a]=s;
    if(s.u) soldById[s.u]=s;
  });
  function matchSold(d){
    if(d.u && soldById[d.u]) return soldById[d.u];
    var a=norm(d.a); return a? soldByAddr[a] : null;
  }
  // index the CURRENT for-sale snapshot so a still-listed saved listing shows its live price
  // (and any change since you saved it).
  var curByAddr={}, curById={};
  var exItems=(window.__EXPLORE__&&window.__EXPLORE__.items)||[];
  exItems.forEach(function(x){ var a=norm(x.st); if(a && !curByAddr[a]) curByAddr[a]=x; if(x.u) curById[x.u]=x; });
  function matchCurrent(d){
    if(d.u && curById[d.u]) return curById[d.u];
    var a=norm(d.a); return a? curByAddr[a] : null;
  }
  function render(){
    var panel=$('saved-panel'); if(!panel) return;
    var st=window.CPHStars.all(), keys=Object.keys(st);
    $('saved-count').textContent=keys.length;
    // Saved now lives in its own tab, so show an empty-state instead of hiding the panel.
    var empty=$('saved-empty'), wrapEl=panel.querySelector('.table-wrap');
    if(empty) empty.style.display = keys.length? 'none':'block';
    if(wrapEl) wrapEl.style.display = keys.length? '':'none';
    var badge=document.getElementById('tab-saved-count');
    if(badge) badge.textContent = keys.length? keys.length : '';
    keys.sort(function(a,b){return (st[b].at||0)-(st[a].at||0);});
    var soldN=0;
    var html=keys.map(function(k){
      var d=st[k];
      // a saved sold-record is already a realised sale; a saved listing we try to match
      var isSold = d.t==='sold', m = isSold? d : matchSold(d);
      var ask = isSold? null : d.p;              // price captured when starred
      var cur = (!isSold && !m) ? matchCurrent(d) : null;   // still-listed -> current asking
      var nowVal = m ? m.p : (cur ? cur.p : null);
      var when = m? (m.dt||'') : '';
      var delta = (nowVal!=null && ask) ? (nowVal-ask)/ask*100 : null;
      if(m) soldN++;
      var dStr = delta==null? '–' : (delta>0?'+':'')+delta.toFixed(1)+'%';
      var dCls = delta==null? '' : (delta<0?'gap-lo':'gap-hi');
      var status;
      if(m){ status='<span class="soldbadge">SOLD'+(when?' '+when:'')+'</span>'; }
      else if(cur){
        if(delta!=null && delta<=-0.5) status='<span class="pricedrop">▼ price cut '+delta.toFixed(1)+'%</span>';
        else if(delta!=null && delta>=0.5) status='<span class="priceup">▲ raised +'+delta.toFixed(1)+'%</span>';
        else status='<span class="pending">listed / watching</span>';
      }
      else status='<span class="pending">not in latest scan</span>';
      return '<tr><td><button class="star on" data-sk="'+k+'" title="Remove">★</button></td>'+
        '<td>'+(labels[d.d]||'–')+'</td><td>'+link(d)+'</td>'+
        '<td class="num">'+(d.s||'–')+'</td>'+
        '<td class="num">'+fmt(ask)+'</td>'+
        '<td class="num">'+fmt(cur?cur.p:null)+'</td>'+
        '<td class="num">'+fmt(m?m.p:null)+'</td>'+
        '<td class="num '+dCls+'">'+dStr+'</td>'+
        '<td>'+status+'</td></tr>';
    }).join('');
    $('saved-table').getElementsByTagName('tbody')[0].innerHTML=html;
    $('saved-sold').textContent=soldN;
  }
  document.addEventListener('click', function(e){
    var b=e.target.closest && e.target.closest('button[data-sk]');
    if(b){ window.CPHStars.remove(b.getAttribute('data-sk')); }
  });
  var clr=$('saved-clear'); if(clr) clr.onclick=function(){
    if(confirm('Remove all saved listings?')) window.CPHStars.clear();
  };
  window.CPHStars.onChange(render);
  render();
})();
</script>
"""


# Map views, as a factory so For-sale and Sold each get their own instance driven by their own
# filter bar — show(f)/update(f) take the already-filtered array, so list and map always agree.
# Built lazily on first switch to Map and fully isolated: if Leaflet fails to load or anything
# throws, that map shows a fallback notice and every other view keeps working. Canvas circle
# markers (no icon images) keep thousands of pins smooth.
MAP_JS = """
<script>
(function(){
  var $=function(id){return document.getElementById(id);};
  function fmt(v){ return v==null?'–':Math.round(v).toLocaleString('da-DK'); }
  function todayStr(){ return new Date().toISOString().slice(0,10); }
  function pad2(n){ return (n<10?'0':'')+n; }
  function whenLeaflet(cb,tries){
    if(typeof L!=='undefined' && L.map) return cb(true);
    if(tries<=0) return cb(false);
    setTimeout(function(){ whenLeaflet(cb,tries-1); }, 300);
  }
  // a generic lazy map bound to #<mapId>, #<statsId>, #<fallbackId>, drawing opts.popup/opts.color.
  window.CPHMakeMap=function(opts){
    var built=false, failed=false, map=null, layer=null, warned=false, pending=null;
    function fallback(msg){
      var el=$(opts.fallbackId); if(el){ el.hidden=false;
        el.innerHTML='🗺️ '+(msg||'The map could not load.')+' It needs a live connection and pulls a '+
          'map library + tiles from the internet (the only part of this app that does) — the list view '+
          'and every other tab keep working. Switch back to <b>☰ List</b> to browse.'; }
      var m=$(opts.mapId); if(m) m.style.display='none';
    }
    function draw(f){
      if(!layer) return;
      layer.clearLayers();
      if(opts.draw){ opts.draw(f||[], map, layer, $(opts.statsId)); return; }
      var pins=0, total=(f||[]).length;
      (f||[]).forEach(function(x){
        if(x.la==null||x.lo==null) return;
        var m=L.circleMarker([x.la,x.lo],{radius:6,weight:1,color:'#fff',fillColor:opts.color(x),fillOpacity:0.85});
        m.bindPopup(opts.popup(x)); layer.addLayer(m); pins++;
      });
      var miss=total-pins, s=$(opts.statsId);
      if(s) s.textContent = pins.toLocaleString('da-DK')+' pin'+(pins===1?'':'s')+' on the map'+
        (miss>0? ' ('+miss.toLocaleString('da-DK')+' without coordinates yet)':'')+'.';
    }
    function build(){
      map=L.map(opts.mapId,{preferCanvas:true,scrollWheelZoom:true}).setView(opts.center||[55.682,12.57],12);
      L.tileLayer('https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png',{
        maxZoom:19, attribution:'&copy; OpenStreetMap'
      }).addTo(map).on('tileerror', function(){
        if(!warned){ warned=true; var s=$(opts.statsId);
          if(s) s.textContent+='  (map tiles are slow or unavailable right now.)'; }
      });
      layer=L.layerGroup().addTo(map);
      // Leaflet stops clicks inside a popup from bubbling to document-level handlers, so wire
      // popup controls here when the popup opens.
      if(opts.onPopupOpen) map.on('popupopen', function(e){
        var el=e.popup && e.popup.getElement && e.popup.getElement();
        if(el) try{ opts.onPopupOpen(el); }catch(err){}
      });
    }
    function ensure(cb){
      if(built){ cb(!failed); return; }
      built=true;
      whenLeaflet(function(ok){
        if(!ok){ failed=true; fallback('The map library did not load.'); cb(false); return; }
        try{ build(); cb(true); }
        catch(e){ failed=true; fallback('Something went wrong setting up the map.'); cb(false); }
      }, 25);
    }
    return {
      show:function(f){ pending=f||pending||[];
        ensure(function(ok){ if(!ok) return; draw(pending); setTimeout(function(){ if(map) map.invalidateSize(); },60); }); },
      update:function(f){ pending=f||[]; if(built && !failed && map && layer) draw(pending); }
    };
  };

  function gcal(x){
    if(!x.oh) return null;
    var t=(x.oht && /^\\d{2}:\\d{2}$/.test(x.oht)) ? x.oht : '11:00';
    var hh=parseInt(t.slice(0,2),10), mm=t.slice(3,5), ds=x.oh.replace(/-/g,'');
    var start=ds+'T'+pad2(hh)+mm+'00', end=hh>=23?ds+'T235900':ds+'T'+pad2(hh+1)+mm+'00';
    var href=x.au?x.au:(x.u?'https://www.boliga.dk/bolig/'+x.u:'');
    return 'https://calendar.google.com/calendar/render?action=TEMPLATE'+
      '&text='+encodeURIComponent('Viewing: '+(x.st||'listing'))+
      '&dates='+start+'/'+end+'&ctz=Europe/Copenhagen'+
      '&location='+encodeURIComponent((x.st||'')+', '+(x.z||'')+' København')+
      '&details='+encodeURIComponent('Open house / åbent hus.\\n'+(href?('Listing: '+href+'\\n'):'')+
        '\\n(Time as Boliga lists it — confirm on the listing.)');
  }

  // For-sale map: pins coloured by viewing status, popups carry the showing + calendar link.
  var fsLabels=(window.__EXPLORE__&&window.__EXPLORE__.labels)||{};
  function fsKey(x){ return 'L'+(x.u||(x.st+'_'+x.z)); }
  function pinLabel(saved){ return saved? '📌 Saved for viewing ✓' : '📌 Save for viewing'; }
  window.CPHMap=window.CPHMakeMap({
    mapId:'map', statsId:'map-stats', fallbackId:'map-fallback',
    color:function(x){ if(!x.oh) return '#9a9a94';
      return x.oh===todayStr() ? '#eb6834' : (x.oh>=todayStr() ? '#2a78d6' : '#9a9a94'); },
    popup:function(x){
      var addr=(x.st||'listing').replace(/</g,'');
      var href=x.au?x.au:(x.u?'https://www.boliga.dk/bolig/'+x.u:null);
      var title=href?('<a target="_blank" rel="noopener" href="'+href+'">'+addr+'</a>'):addr;
      var oh = x.oh ? ('<br><b>Viewing:</b> '+x.oh+(x.oht?' '+x.oht:'')+
         (gcal(x)&&x.oh>=todayStr()?' <a target="_blank" rel="noopener" href="'+gcal(x)+'" title="Add to Google Calendar">📅</a>':'')) : '';
      var k=fsKey(x), saved=!!(window.CPHViewings && window.CPHViewings.has(k));
      var pin='<br><button class="linkbtn pinbtn" data-vk="'+k+'">'+pinLabel(saved)+'</button>';
      return '<b>'+title+'</b><br>'+(fsLabels[x.d]||'')+' · '+(x.z||'')+
        '<br>'+fmt(x.p)+' DKK · '+(x.s||'–')+' m² · '+(x.r||'–')+' rm · '+fmt(x.sp)+' /m²'+oh+pin;
    },
    onPopupOpen:function(el){
      var btn=el.querySelector('button.pinbtn[data-vk]');
      if(!btn || btn.__wired) return; btn.__wired=1;
      btn.addEventListener('click', function(ev){
        ev.preventDefault(); ev.stopPropagation();   // don't also trigger the document-level handler
        if(!window.CPHViewings) return;
        var k=btn.getAttribute('data-vk'), idx=window.__EXPLORE_BY_KEY__||{}, x=idx[k];
        var d = x ? {a:x.st,z:x.z,d:x.d,la:x.la,lo:x.lo,oh:x.oh,oht:x.oht,u:x.u,au:x.au} : {};
        window.CPHViewings.toggle(k, d);
        btn.textContent = pinLabel(window.CPHViewings.has(k));
      });
    }
  });

  // Sold map: realised sales; pins coloured by how far below asking they sold.
  var soLabels=(window.__SOLD__&&window.__SOLD__.labels)||{};
  window.CPHSoldMap=window.CPHMakeMap({
    mapId:'sold-map', statsId:'sold-map-stats', fallbackId:'sold-map-fallback',
    color:function(x){ return (x.ch!=null && x.ch<=-5) ? '#1baf7a' : '#2a78d6'; },
    popup:function(x){
      var addr=(x.st||'sale').replace(/</g,'');
      var href=x.au?x.au:(x.u?'https://www.boliga.dk/bolig/'+x.u:null);
      var title=href?('<a target="_blank" rel="noopener" href="'+href+'">'+addr+'</a>'):addr;
      return '<b>'+title+'</b><br>'+(soLabels[x.d]||'')+' · '+(x.z||'')+
        '<br><b>Sold '+(x.dt||'')+':</b> '+fmt(x.p)+' DKK · '+fmt(x.sp)+' /m²'+
        '<br>'+(x.s||'–')+' m² · '+(x.r||'–')+' rm'+(x.ch!=null?' · '+x.ch.toFixed(1)+'% vs ask':'');
    }
  });
})();
</script>
"""


VIEWING_HTML = """
<section class="explore card" id="viewing-panel">
  <figcaption><h3>📌 Viewing plan (<span id="viewing-count">0</span>)</h3>
  <span class="sub">Listings you saved for viewing, on this device, grouped by day. Pick a day to see the
  stops in time order on the map and open the whole route in Google Maps.
  <button id="viewing-clear" class="linkbtn">Clear all</button></span></figcaption>
  <p id="viewing-empty" class="empty">Nothing planned yet. On a <strong>For sale</strong> listing — a list
  row or a map pin — tap <strong>📌</strong> and it lands here, grouped by day with a map and a Google
  Maps route in viewing order.</p>
  <div id="viewing-days" class="chips"></div>
  <div id="viewing-stats" class="more"></div>
  <div class="viewing-actions"><a id="viewing-route" class="routebtn" target="_blank" rel="noopener" hidden>🧭 Open this day's route in Google Maps</a></div>
  <div id="viewing-list"></div>
  <div id="vmap" class="mapbox"></div>
  <p id="vmap-fallback" class="empty map-fallback" hidden></p>
  <p class="methodology">Stops are ordered by <strong>viewing time</strong> (any without a time go last,
  slotted by nearest location); distances are straight-line, so treat them as a rough guide. A
  <span class="tight">⚠ tight</span> flag means little time to cross a big gap — check it's doable. The
  route opens in Google Maps with the stops in this order; pick walking / cycling / transit there. Saved
  on <strong>this device</strong> only.</p>
</section>
"""

# Viewing planner: a second per-device save ("save for viewing") distinct from the ⭐ watchlist,
# grouped by day, ordered by viewing time, with a numbered route map and a Google Maps route link.
VIEWINGS_JS = """
<script>
window.CPHViewings=(function(){
  var K="cphViewings_v1", store={};
  try{ store=JSON.parse(localStorage.getItem(K)||"{}")||{}; }catch(e){ store={}; }
  var cbs=[];
  function persist(){ try{ localStorage.setItem(K, JSON.stringify(store)); }catch(e){} }
  function fire(){ cbs.forEach(function(c){ try{c();}catch(e){} }); }
  var $=function(id){return document.getElementById(id);};
  var labels=(window.__EXPLORE__&&window.__EXPLORE__.labels)||{};
  function fmtkm(km){ return km<1? Math.round(km*1000)+" m" : km.toFixed(1)+" km"; }
  function hav(a,b){
    if(a.la==null||b.la==null) return null;
    var R=6371, toR=Math.PI/180;
    var dLa=(b.la-a.la)*toR, dLo=(b.lo-a.lo)*toR;
    var s=Math.sin(dLa/2)*Math.sin(dLa/2)+Math.cos(a.la*toR)*Math.cos(b.la*toR)*Math.sin(dLo/2)*Math.sin(dLo/2);
    return 2*R*Math.asin(Math.sqrt(s));
  }
  function dayKey(d){ return d.oh || "No date"; }
  function order(arr){
    var timed=arr.filter(function(x){return x.oht;}).sort(function(a,b){return (a.oht||"").localeCompare(b.oht||"");});
    var rest=arr.filter(function(x){return !x.oht;});
    var out=timed.slice();
    while(rest.length){
      var from=out.length? out[out.length-1] : rest[0], bi=0, bd=Infinity;
      for(var i=0;i<rest.length;i++){ var d=hav(from,rest[i]); d=(d==null?1e9:d); if(d<bd){bd=d;bi=i;} }
      out.push(rest.splice(bi,1)[0]);
    }
    return out;
  }
  var viewMap=null, selDay=null;
  function ensureMap(){
    if(!viewMap && window.CPHMakeMap){
      viewMap=window.CPHMakeMap({ mapId:"vmap", statsId:"vmap-stats", fallbackId:"vmap-fallback",
        draw:function(f, map, layer){
          var pts=[];
          f.forEach(function(x,i){
            if(x.la==null||x.lo==null) return;
            var ic=L.divIcon({className:"numpin-wrap", html:"<div class='numpin'>"+(i+1)+"</div>", iconSize:[26,26], iconAnchor:[13,13]});
            var m=L.marker([x.la,x.lo],{icon:ic});
            m.bindPopup("<b>"+(i+1)+". "+((x.a||"stop").replace(/</g,""))+"</b>"+(x.oht?("<br>"+(x.oh||"")+" "+x.oht):""));
            layer.addLayer(m); pts.push([x.la,x.lo]);
          });
          if(pts.length>1) layer.addLayer(L.polyline(pts,{color:"#2a78d6",weight:3,opacity:0.6,dashArray:"6 6"}));
          if(pts.length && map){ try{ map.fitBounds(L.latLngBounds(pts).pad(0.25)); }catch(e){} }
        }
      });
    }
    return viewMap;
  }
  function routeUrl(stops){
    var pts=stops.filter(function(s){return s.la!=null&&s.lo!=null;}).map(function(s){return s.la+","+s.lo;});
    if(!pts.length) return null;
    if(pts.length===1) return "https://www.google.com/maps/dir/?api=1&destination="+encodeURIComponent(pts[0]);
    var dest=pts[pts.length-1], wp=pts.slice(0,-1).join("|");
    return "https://www.google.com/maps/dir/?api=1&destination="+encodeURIComponent(dest)+"&waypoints="+encodeURIComponent(wp);
  }
  function render(fromShow){
    var panel=$("viewing-panel"); if(!panel) return;
    var keys=Object.keys(store);
    $("viewing-count").textContent=keys.length;
    var badge=$("tab-viewing-count"); if(badge) badge.textContent=keys.length? keys.length : "";
    var empty=$("viewing-empty"), vm=$("vmap"), rb=$("viewing-route");
    if(!keys.length){
      if(empty) empty.style.display="block";
      $("viewing-days").innerHTML=""; $("viewing-list").innerHTML=""; $("viewing-stats").textContent="";
      if(rb) rb.hidden=true; if(vm) vm.style.display="none";
      return;
    }
    if(empty) empty.style.display="none"; if(vm) vm.style.display="";
    var groups={};
    keys.forEach(function(k){ var d=store[k]; (groups[dayKey(d)]=groups[dayKey(d)]||[]).push(Object.assign({__k:k},d)); });
    var days=Object.keys(groups).sort(function(a,b){ if(a==="No date") return 1; if(b==="No date") return -1; return a.localeCompare(b); });
    if(!selDay || days.indexOf(selDay)<0){
      var today=new Date().toISOString().slice(0,10);
      selDay=days.filter(function(d){return d!=="No date" && d>=today;})[0] || days[0];
    }
    var dc=$("viewing-days"); dc.innerHTML="";
    days.forEach(function(d){
      var b=document.createElement("button"); b.className="chip"+(d===selDay?" on":"");
      var lbl=d; if(d!=="No date"){ try{ lbl=new Date(d+"T00:00:00").toLocaleDateString("en-GB",{weekday:"short",day:"numeric",month:"short"}); }catch(e){} }
      b.textContent=lbl+" ("+groups[d].length+")";
      b.onclick=function(){ selDay=d; render(); };
      dc.appendChild(b);
    });
    var stops=order(groups[selDay]);
    var total=0;
    var listHtml=stops.map(function(x,i){
      var addr=(x.a||"stop").replace(/</g,"");
      var href=x.au?x.au:(x.u?("https://www.boliga.dk/bolig/"+x.u):("https://www.google.com/search?q="+encodeURIComponent((x.a||"")+", "+(x.z||"")+" København")));
      var leg="";
      if(i>0){ var d=hav(stops[i-1],x); if(d!=null){ total+=d;
        var tight="", t0=stops[i-1].oht, t1=x.oht;
        if(t0&&t1){ var g=(parseInt(t1.slice(0,2),10)*60+parseInt(t1.slice(3,5),10))-(parseInt(t0.slice(0,2),10)*60+parseInt(t0.slice(3,5),10));
          if(g>=0 && g<20 && d>2) tight=" <span class='tight'>⚠ tight</span>"; }
        leg="<span class='leg'>"+fmtkm(d)+" from #"+i+tight+"</span>"; } }
      return "<div class='vcard'><span class='vnum'>"+(i+1)+"</span>"+
        "<span class='vtime'>"+(x.oht? x.oht : (x.oh? "—" : "no time"))+"</span>"+
        "<span class='vaddr'><a target='_blank' rel='noopener' href='"+href+"'>"+addr+"</a>"+
        " <span class='vmeta'>"+(labels[x.d]||"")+(x.z?(" · "+x.z):"")+"</span> "+leg+"</span>"+
        "<button class='linkbtn vdel' data-vk='"+x.__k+"'>remove</button></div>";
    }).join("");
    $("viewing-list").innerHTML=listHtml;
    var withco=stops.filter(function(s){return s.la!=null;}).length;
    var first=stops.filter(function(s){return s.oht;})[0];
    $("viewing-stats").textContent=stops.length+" stop"+(stops.length===1?"":"s")+
      (first?(" · first at "+first.oht):"")+(total>0?(" · ~"+total.toFixed(1)+" km total (straight-line)"):"")+
      (withco<stops.length?(" · "+(stops.length-withco)+" without map location"):"");
    var url=routeUrl(stops);
    if(rb){ if(url){ rb.hidden=false; rb.href=url; } else { rb.hidden=true; } }
    var m=ensureMap();
    if(m){ if(fromShow) m.show(stops); else m.update(stops); }
  }
  var api={
    has:function(k){ return !!store[k]; },
    toggle:function(k,d){ if(store[k]) delete store[k]; else store[k]=Object.assign({at:Date.now()},d); persist(); fire(); },
    remove:function(k){ delete store[k]; persist(); fire(); },
    clear:function(){ store={}; persist(); fire(); },
    all:function(){ return store; },
    count:function(){ return Object.keys(store).length; },
    onChange:function(cb){ cbs.push(cb); },
    onShow:function(){ render(true); }
  };
  document.addEventListener("click", function(e){
    var del=e.target.closest && e.target.closest("button.vdel[data-vk]");
    if(del){ api.remove(del.getAttribute("data-vk")); return; }
    var b=e.target.closest && e.target.closest("button[data-vk]");
    if(!b) return;
    var k=b.getAttribute("data-vk"), idx=window.__EXPLORE_BY_KEY__||{}, x=idx[k];
    var d = x ? {a:x.st, z:x.z, d:x.d, la:x.la, lo:x.lo, oh:x.oh, oht:x.oht, u:x.u, au:x.au} : {};
    api.toggle(k, d);
    if(b.classList.contains("pin")) b.classList.toggle("on", api.has(k));
  });
  var clr=$("viewing-clear"); if(clr) clr.onclick=function(){ if(confirm("Clear the whole viewing plan?")) api.clear(); };
  api.onChange(function(){ render(); });
  render();
  if(window.__exApply) try{ window.__exApply(); }catch(e){}   // refresh pin states now that we exist
  return api;
})();
</script>
"""


def build_html(rows, active, sold_hist, cfg, generated) -> str:
    ptype_series = [_series(rows, seg, "median_sqm_price", lbl, slot) for seg, (lbl, slot) in PTYPE.items()]
    trend = [
        line_chart("Asking price per m²", "Median DKK, by property type",
                   ptype_series, "dkk", "price"),
        line_chart("Asking price per m² by district", "Median DKK — what sellers want, by area",
                   _district_series(rows, cfg, "median_sqm_price"), "dkk", "price-dist"),
        line_chart("Sold price per m² by district", "Median DKK — realised going rate, by area",
                   _district_series(rows, cfg, "median_sold_sqm_price"), "dkk", "sold-dist"),
        line_chart("Asking vs. realised sold price per m²", "Median DKK — sold lags ~1-3 months",
                   [_series(rows, "all", "median_sqm_price", "Asking", "c1"),
                    _series(rows, "all", "median_sold_sqm_price", "Sold", "c2")], "dkk", "asksold"),
        line_chart("Months of supply", "Inventory ÷ monthly sales — higher = more buyer's market",
                   [_series(rows, "all", "months_of_supply", "All", "c1")], "months", "supply"),
        line_chart("Days on market", "Median age of active listings — rising = slowing",
                   ptype_series_field(rows, "median_days_on_market"), "days", "dom"),
        line_chart("Listings with a price cut", "% of active listings below their original ask",
                   ptype_series_field(rows, "pct_price_cut"), "pct", "cut"),
        line_chart("Active inventory", "Number of listings for sale",
                   [_series(rows, "all", "n_listings", "All", "c1")], "days", "inv"),
        bar_chart("Weekly flow", "New listings vs. delisted (sold or withdrawn)", rows),
    ]
    snaps = sorted({r["snapshot_date"] for r in rows})
    span = f"{snaps[0]} → {snaps[-1]}" if snaps else "no data yet"
    payload = json.dumps(explore_payload(active, cfg)).replace("</", "<\\/")
    sold_pl = json.dumps(sold_payload(sold_hist or [], cfg)).replace("</", "<\\/")
    n_sold = len(sold_hist or [])

    return f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1,viewport-fit=cover">
<meta name="theme-color" content="#f5f6f8" media="(prefers-color-scheme: light)">
<meta name="theme-color" content="#0a0c11" media="(prefers-color-scheme: dark)">
<meta name="apple-mobile-web-app-capable" content="yes">
<meta name="mobile-web-app-capable" content="yes">
<meta name="apple-mobile-web-app-title" content="CPH Housing">
<meta name="apple-mobile-web-app-status-bar-style" content="black-translucent">
<title>Copenhagen Housing Monitor</title>
<link rel="preconnect" href="https://fonts.googleapis.com">
<link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>
<link rel="stylesheet" href="https://fonts.googleapis.com/css2?family=Inter:wght@400;500;600;700&display=swap">
<link rel="stylesheet" href="https://cdnjs.cloudflare.com/ajax/libs/leaflet/1.9.4/leaflet.css">
<script defer src="https://cdnjs.cloudflare.com/ajax/libs/leaflet/1.9.4/leaflet.js"></script>
<style>{CSS}</style></head>
<body><div class="wrap">
<header class="appbar">
  <div class="brand">
    <div class="logo"><svg viewBox="0 0 24 24" fill="none" xmlns="http://www.w3.org/2000/svg">
      <path d="M3.5 11.2 12 4.5l8.5 6.7" stroke="#fff" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round"/>
      <path d="M5.8 10.3V19.5h12.4V10.3" stroke="#fff" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round"/>
      <path d="M9.6 19.5v-4.6h4.8v4.6" stroke="#fff" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round"/>
    </svg></div>
    <div><h1>Copenhagen Housing</h1>
    <p class="tagline">Live market monitor · {html.escape(cfg['scope']['name'])} · Boliga data</p></div>
  </div>
  <div class="updated"><span class="dot"></span>Updated {generated.isoformat()} · {len(snaps)} snapshots</div>
</header>
<nav class="tabs" role="tablist">
  <button class="tab-btn" data-tab="for-sale" role="tab">For sale</button>
  <button class="tab-btn" data-tab="sold" role="tab">Sold</button>
  <button class="tab-btn" data-tab="viewing" role="tab">Viewing <span id="tab-viewing-count" class="tabcount"></span></button>
  <button class="tab-btn" data-tab="saved" role="tab">Saved <span id="tab-saved-count" class="tabcount"></span></button>
  <button class="tab-btn" data-tab="market" role="tab">Market</button>
</nav>

<section class="tabpanel" id="tab-for-sale" role="tabpanel">
{EXPLORE_HTML}
</section>

<section class="tabpanel" id="tab-sold" role="tabpanel">
<h2 class="section">Sold prices — {n_sold:,} archived sales</h2>
{SOLD_HTML}
</section>

<section class="tabpanel" id="tab-viewing" role="tabpanel">
{VIEWING_HTML}
</section>

<section class="tabpanel" id="tab-saved" role="tabpanel">
{SAVED_HTML}
</section>

<section class="tabpanel" id="tab-market" role="tabpanel">
<h2 class="section">Market snapshot</h2>
{kpi_tiles(rows)}
<div class="callout"><strong>Asking vs. sold — the key distinction.</strong>
<b>Asking</b> = what sellers list live listings at (leading, updates weekly).
<b>Sold (realised)</b> = what homes actually changed hands for, from the land registry
(lagging ~1–3 months). Asking normally sits a few % above sold. For "going rates in a
neighbourhood", read the <b>sold</b> column.</div>
{going_rates_table(rows, cfg)}
<h2 class="section">Market direction (weekly trend)</h2>
<div class="grid-charts">{''.join(trend)}</div>
<div class="note"><strong>Read this before trusting a trend.</strong> Asking prices are what sellers
<em>want</em>, not what they get; realised sold prices lag ~1-3 months. District tags are by postcode
(approximate). The source (Boliga) is an undocumented scrape that can drift. A single snapshot shows no
direction — several consistent weeks do. Cross-check quarterly against official Finans Danmark / Danmarks
Statistik figures before any decision that matters.</div>
</section>
</div>
<script>window.__EXPLORE__ = {payload};</script>
<script>window.__SOLD__ = {sold_pl};</script>
{TABS_JS}
{STARS_JS}
{EXPLORE_JS}
{SOLD_JS}
{MAP_JS}
{VIEWINGS_JS}
</body></html>
"""


def ptype_series_field(rows, field):
    return [_series(rows, seg, field, lbl, slot) for seg, (lbl, slot) in PTYPE.items()]


def write_dashboard(rows, active, sold_hist, cfg, out_path: Path, generated: date | None = None) -> Path:
    generated = generated or date.today()
    out_path.write_text(build_html(rows, active or [], sold_hist or [], cfg, generated), encoding="utf-8")
    log.info("wrote dashboard: %s", out_path)
    return out_path
