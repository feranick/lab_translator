"""plotpage.py: an interactive plot page per result, one self-contained HTML file (duettat's request, 2026-12-17, for
every translator; Nicola: "not just a static plot, but an interactive one (html file) where the user can measure peak
position, heights... formalized so that duettat produces it"). ls6t's Raman spectra, duettat's absorbance, ftirt's IR
spectra, instront's load curves, phnt's line profiles: the translator writes the page beside the result's data and
names it in the result (`plot_file`), and the chat shows it as it is (get_file, then the page unchanged) instead of
drawing a static plot of its own.

    from lab_translator import plotpage
    plotpage.write(folder / "spectrum.html", "sample 1", "A", "nm",
                   [{"name": "A", "x": [...], "y": [...]}], meta={"instrument": "...", "time": "...", "file": "..."})

The series are the view window's (lab_translator.viewer: name, x, y), so a translator gives both the same data.

The page: inline SVG and a short script, **nothing fetched from the network** (the instrument PCs may be offline, and
the chat's page may block other hosts). A hover readout (the nearest point's x and y, per series, on a crosshair);
zoom (drag a box; the mouse wheel on an axis zooms that axis, in the plot both) and Reset (or a double click); marks (a
click marks the nearest point, x and y by it; the last two give Δx, Δy and y2/y1; Clear); peaks (the local maxima
above a threshold the person sets, in the shown range, listed with x and y: a peak list, not a fit); the series
toggled from the legend; the CSV of what is shown; the meta under the plot. The data are written whole (every point,
every digit; any "<" in a text escaped), with a CRC-32 of their text: the page says, in red, when its data differ from what the translator wrote
(a copy that changed a number).

**A map** (2026.12.17.8: duettat's EEMs, ls6t's maps): `write_map(path, title, unit, x_label, y_label, x, y, z, meta)`,
z[i][j] at x[j], y[i] (None: no value), a heat map (viridis) with optional contours; hover gives x, y and z; zoom as
above; the colour scale's range (typed, or Auto: what is shown) and a log scale; the CSV of what is shown; the same
checksum. `write_plot(path, plot, meta)` writes either, from a result's "plot" ({"kind": "map", ...} or series): the
template's runner calls it.

`problems(path)` is what a test asks: the page parses, holds its data and their checksum, and refers to no other host.
"""
from __future__ import annotations

import html
import json
import math
import re
import zlib
from html.parser import HTMLParser
from pathlib import Path

from . import __version__

MAX_POINTS_HINT = 200_000            # beyond this a page grows past what a chat can carry: thin the data first


def _clean(v):
    try:
        f = float(v)
    except (TypeError, ValueError):
        return None
    return f if math.isfinite(f) else None           # NaN, inf, a missing reading: null (a gap)


def data_of_args(title: str, unit: str, x_label: str, series: list, meta: dict | None = None,
                 y_label: str = "", tool: str = "") -> dict:
    ser = []
    for i, s in enumerate(series or []):
        xs, ys = list(s.get("x") or []), list(s.get("y") or [])
        n = min(len(xs), len(ys))
        ser.append({"name": str(s.get("name") or f"series {i + 1}"), "x": [_clean(v) for v in xs[:n]],
                    "y": [_clean(v) for v in ys[:n]]})
    return {"title": str(title or ""), "unit": str(unit or ""), "x_label": str(x_label or ""),
            "y_label": str(y_label or ""), "series": ser,
            "meta": {str(k): ("" if v is None else str(v)) for k, v in (meta or {}).items()},
            "made_by": f"{tool + ' · ' if tool else ''}labt {__version__} plotpage"}


def _data_text(data: dict) -> str:
    """The data as the page holds them: ASCII JSON, every "<" escaped (no text in them closes the script or starts
    another)."""
    return json.dumps(data, ensure_ascii=True, separators=(",", ":"), allow_nan=False).replace("<", "\\u003c")


def html_of(title: str, unit: str, x_label: str, series: list, meta: dict | None = None, y_label: str = "",
            tool: str = "") -> str:
    data = data_of_args(title, unit, x_label, series, meta, y_label, tool)
    text = _data_text(data)
    crc = f"{zlib.crc32(text.encode('ascii')) & 0xFFFFFFFF:08x}"
    return (PAGE.replace("__TITLE__", html.escape(data["title"] or "plot"))
                .replace("__CRC__", crc)
                .replace("__DATA__", text))


def write(path, title: str, unit: str, x_label: str, series: list, meta: dict | None = None, y_label: str = "",
          tool: str = "") -> Path:
    """The page at path (its folder made), written atomically; returns path."""
    from . import store
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    store.write_text(p, html_of(title, unit, x_label, series, meta, y_label, tool))
    return p


# ==================================================================== checks (tests, a translator's own)
class _Parse(HTMLParser):
    VOID = {"meta", "br", "input", "img", "hr", "link", "col", "area", "base", "wbr", "source", "track", "embed",
            "path", "line", "rect", "circle", "polyline", "polygon"}

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.stack, self.errors, self.data, self.crc, self._in = [], [], None, None, None

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if tag == "script" and a.get("id") == "plotdata":
            self._in, self.crc = "", a.get("data-crc")
        if tag not in self.VOID:
            self.stack.append(tag)

    def handle_startendtag(self, tag, attrs):
        pass

    def handle_endtag(self, tag):
        if tag in self.VOID:
            return
        if not self.stack or self.stack[-1] != tag:
            self.errors.append(f"</{tag}> closes {self.stack[-1] if self.stack else 'nothing'}")
            if tag in self.stack:
                while self.stack and self.stack.pop() != tag:
                    pass
            return
        self.stack.pop()
        if tag == "script" and self._in is not None:
            self.data, self._in = self._in, None

    def handle_data(self, d):
        if self._in is not None:
            self._in += d


NETWORK = re.compile(r"""(https?:)?//[a-z0-9.-]+\.[a-z]{2,}|\bsrc\s*=|@import|\burl\s*\(\s*['"]?(?!#)|\bfetch\s*\(|"""
                     r"""XMLHttpRequest|WebSocket|EventSource|\bimport\s*\(|sendBeacon""", re.I)
SVG_NS = "http://www.w3.org/2000/svg"          # a name, never fetched


def data_of(text: str) -> dict:
    """The data a page holds (raises ValueError when it has none)."""
    p = _Parse()
    p.feed(text)
    if p.data is None:
        raise ValueError("no plot data in the page")
    return json.loads(p.data)


def problems(page) -> list[str]:
    """What is wrong with a plot page (a path or its text): empty when it parses, holds its data with a matching
    checksum and finite-or-null numbers, and refers to no other host."""
    text = Path(page).read_text(encoding="utf-8") if not str(page).lstrip().startswith("<") else str(page)
    p = _Parse()
    try:
        p.feed(text)
        p.close()
    except Exception as e:  # noqa: BLE001
        return [f"does not parse: {e}"]
    out = list(p.errors)
    if [t for t in p.stack if t not in ("html", "body", "head")]:
        out.append(f"left open: {p.stack}")
    if p.data is None:
        return out + ["no plot data (script#plotdata)"]
    if p.crc != f"{zlib.crc32(p.data.encode('utf-8')) & 0xFFFFFFFF:08x}":
        out.append("the data's checksum does not match")
    try:
        d = json.loads(p.data)
    except ValueError as e:
        return out + [f"the data are not JSON: {e}"]
    for i, s in enumerate(d.get("series") or []):
        if len(s.get("x") or []) != len(s.get("y") or []):
            out.append(f"series {i}: x and y differ in length")
    if d.get("kind") == "map":
        x, y, z = d.get("x") or [], d.get("y") or [], d.get("z") or []
        if not x or not y or len(z) != len(y) or any(len(r) != len(x) for r in z):
            out.append(f"the map's z is not {len(y)} rows of {len(x)} (one per y, one value per x)")
    code = text.replace(p.data, "").replace(SVG_NS, "")
    m = NETWORK.search(code)
    if m:
        out.append(f"refers to the network: {m.group(0)!r}")
    return out


PAGE = r"""<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>__TITLE__</title>
<style>
:root{--ink:#222;--mute:#666;--line:#ccc;--bg:#fff;--warn:#b00020}
body{font:14px/1.4 -apple-system,"Segoe UI",system-ui,sans-serif;color:var(--ink);background:var(--bg);margin:0;padding:12px 16px}
h1{font-size:18px;margin:0 0 2px}#sub{color:var(--mute);font-size:12px;margin-bottom:6px}
#bad{display:none;background:var(--warn);color:#fff;padding:6px 10px;margin:6px 0;border-radius:4px}
#bar{display:flex;flex-wrap:wrap;gap:6px;align-items:center;margin:4px 0}
button{font:inherit;padding:2px 10px;border:1px solid #aaa;border-radius:4px;background:#f6f6f6;cursor:pointer}
button:hover{background:#eee}input{font:inherit;width:7em;padding:1px 4px}
#legend span{cursor:pointer;margin-right:12px;user-select:none;white-space:nowrap}#legend span.off{opacity:.35;text-decoration:line-through}
#legend i{display:inline-block;width:14px;height:3px;vertical-align:middle;margin-right:4px}
svg{width:100%;height:auto;display:block;touch-action:none;user-select:none}
.ax{font-size:12px;fill:#444}.grid{stroke:#eee}.frame{fill:none;stroke:#bbb}
#read{position:absolute;pointer-events:none;background:rgba(255,255,255,.93);border:1px solid #bbb;border-radius:4px;padding:3px 7px;font-size:12px;display:none;white-space:nowrap}
#wrap{position:relative}
.cols{display:flex;flex-wrap:wrap;gap:24px;margin-top:8px}.cols>div{min-width:240px}
table{border-collapse:collapse;font-size:12px}td,th{padding:1px 8px 1px 0;text-align:left;vertical-align:top}th{color:var(--mute);font-weight:normal}
h2{font-size:13px;margin:6px 0 3px}.mute{color:var(--mute);font-size:12px}
textarea{width:100%;height:8em;font:11px monospace}
</style></head><body>
<h1 id="title"></h1><div id="sub"></div><div id="bad"></div>
<div id="bar"><span id="legend"></span>
<button id="reset" title="the whole data (or double-click the plot)">Reset zoom</button>
<button id="clear" title="remove the marks">Clear marks</button>
<button id="csv" title="the shown series in the shown range">CSV</button></div>
<div id="wrap"><svg id="plot" viewBox="0 0 900 470" role="img"></svg><div id="read"></div></div>
<div class="mute">Hover: the nearest point of each series. Click: mark the nearest point. Drag: zoom to a box. Wheel on an axis: zoom it.</div>
<div class="cols">
<div><h2>Marks</h2><table id="marks"></table><div id="delta" class="mute"></div></div>
<div><h2>Peaks</h2><div class="mute">Local maxima above <input id="thr" type="number" step="any"> in the shown range: a list, not a fit.</div><table id="peaks"></table></div>
<div><h2>About</h2><table id="meta"></table></div></div>
<textarea id="csvtext" style="display:none" readonly></textarea>
<script id="plotdata" type="application/json" data-crc="__CRC__">__DATA__</script>
<script>
(function(){
"use strict";
var NS="http://www.w3.org/2000/svg",el=function(i){return document.getElementById(i)};
var raw=el("plotdata").textContent,D=JSON.parse(raw),C=["#1f5fbf","#c62828","#2e7d32","#8e24aa","#ef6c00","#00838f","#6d4c41","#455a64"];
var W=900,H=470,L=78,R=18,T=16,B=50,svg=el("plot");
function crc32(s){var t=crc32.t;if(!t){t=crc32.t=[];for(var n=0;n<256;n++){var c=n;for(var k=0;k<8;k++)c=c&1?0xEDB88320^(c>>>1):c>>>1;t[n]=c>>>0}}
 var c=-1;for(var i=0;i<s.length;i++)c=(c>>>8)^t[(c^s.charCodeAt(i))&255];return((c^-1)>>>0).toString(16).padStart(8,"0")}
if(crc32(raw)!==el("plotdata").getAttribute("data-crc")){el("bad").style.display="block";
 el("bad").textContent="These data differ from what "+(D.made_by||"the translator")+" wrote (checksum): do not use this page's numbers; open the file on the instrument PC."}
el("title").textContent=D.title||"plot";
var S=(D.series||[]).map(function(s,i){var p=[];for(var j=0;j<s.x.length;j++)if(s.x[j]!==null&&s.y[j]!==null)p.push([s.x[j],s.y[j]]);
 var asc=true,desc=true;for(j=1;j<p.length;j++){if(p[j][0]<p[j-1][0])asc=false;if(p[j][0]>p[j-1][0])desc=false;if(!asc&&!desc)break}
 return{name:s.name,p:p,raw:s,on:true,c:C[i%C.length],order:asc?1:desc?-1:0}});
var unit=D.unit||"",xl=D.x_label||"";
el("sub").textContent=S.map(function(s){return s.name+": "+s.p.length+" points"}).join(" · ")+(unit?" · y in "+unit:"");
function full(){var x0=1/0,x1=-1/0,y0=1/0,y1=-1/0;S.forEach(function(s){if(!s.on)return;s.p.forEach(function(q){if(q[0]<x0)x0=q[0];if(q[0]>x1)x1=q[0];if(q[1]<y0)y0=q[1];if(q[1]>y1)y1=q[1]})});
 if(x0>x1){x0=0;x1=1;y0=0;y1=1}if(x1===x0){x0-=.5;x1+=.5}if(y1===y0){var d=Math.abs(y0)*.05||.5;y0-=d;y1+=d}var m=(y1-y0)*.04;return[x0,x1,y0-m,y1+m]}
var V=full(),marks=[],drag=null;
function X(v){return L+(v-V[0])/(V[1]-V[0])*(W-L-R)}function Y(v){return H-B-(v-V[2])/(V[3]-V[2])*(H-T-B)}
function iX(px){return V[0]+(px-L)/(W-L-R)*(V[1]-V[0])}function iY(py){return V[2]+(H-B-py)/(H-T-B)*(V[3]-V[2])}
function nice(lo,hi,n){var st=Math.pow(10,Math.floor(Math.log10((hi-lo)/n))),e=(hi-lo)/n/st;st*=e>=5?10:e>=2?5:e>=1?2:1;
 var o=[];for(var v=Math.ceil(lo/st)*st;v<=hi+st*1e-9;v+=st)o.push(Math.abs(v)<st*1e-9?0:v);return{v:o,st:st}}
function fmt(v,st){var d=Math.max(0,Math.min(8,-Math.floor(Math.log10(st))));return v.toFixed(d)}
function xs(v){return/^\S{1,4}$/.test(xl)?sig(v)+" "+xl:(xl?xl+" ":"")+sig(v)}
function sig(v){if(v===0)return"0";var a=Math.abs(v);return a>=1e5||a<1e-3?v.toExponential(4):String(+v.toPrecision(6))}
function mk(t,a,p){var e=document.createElementNS(NS,t);for(var k in a)e.setAttribute(k,a[k]);(p||svg).appendChild(e);return e}
function txt(x,y,s,a,cls){var e=mk("text",{x:x,y:y,"text-anchor":a||"middle","class":cls||"ax"});e.textContent=s;return e}
function shown(s){return s.p.filter(function(q){return q[0]>=V[0]&&q[0]<=V[1]})}
function draw(){while(svg.firstChild)svg.removeChild(svg.firstChild);
 var tx=nice(V[0],V[1],6),ty=nice(V[2],V[3],5);
 tx.v.forEach(function(v){var x=X(v);mk("line",{x1:x,x2:x,y1:T,y2:H-B,"class":"grid"});txt(x,H-B+16,fmt(v,tx.st))});
 ty.v.forEach(function(v){var y=Y(v);mk("line",{x1:L,x2:W-R,y1:y,y2:y,"class":"grid"});txt(L-6,y+4,fmt(v,ty.st),"end")});
 mk("rect",{x:L,y:T,width:W-L-R,height:H-T-B,"class":"frame"});
 txt((L+W-R)/2,H-12,xl);var u=txt(16,(T+H-B)/2,(D.y_label?D.y_label+" ":"")+(unit?"("+unit+")":""));u.setAttribute("transform","rotate(-90 16 "+(T+H-B)/2+")");
 var g=mk("g",{"clip-path":"url(#clip)"});var cp=mk("clipPath",{id:"clip"});mk("rect",{x:L,y:T,width:W-L-R,height:H-T-B},cp);
 S.forEach(function(s){if(!s.on)return;var pts=[],seg=[];s.raw.x.forEach(function(x,j){var y=s.raw.y[j];
  if(x===null||y===null){if(seg.length)pts.push(seg),seg=[];return}seg.push(X(x).toFixed(1)+","+Y(y).toFixed(1))});if(seg.length)pts.push(seg);
  pts.forEach(function(sg){if(sg.length===1){var q=sg[0].split(",");mk("circle",{cx:q[0],cy:q[1],r:2.5,fill:s.c},g)}
  else mk("polyline",{points:sg.join(" "),fill:"none",stroke:s.c,"stroke-width":1.4,"stroke-linejoin":"round"},g)})});
 peaks().forEach(function(k){mk("path",{d:"M"+X(k.x)+" "+(Y(k.y)-4)+"l-4 -7h8z",fill:k.s.c},g)});
 marks.forEach(function(m,i){var x=X(m.x),y=Y(m.y);mk("circle",{cx:x,cy:y,r:4.5,fill:"none",stroke:"#000","stroke-width":1.5},g);
  txt(x+7,y-7,"#"+(i+1)+" "+sig(m.x)+", "+sig(m.y),"start").setAttribute("style","font-size:11px;fill:#000")});
 legend();table();}
function legend(){var lg=el("legend");lg.textContent="";S.forEach(function(s){var sp=document.createElement("span");if(!s.on)sp.className="off";
 var i=document.createElement("i");i.style.background=s.c;sp.appendChild(i);sp.appendChild(document.createTextNode(s.name));
 sp.title="show or hide";sp.onclick=function(){s.on=!s.on;draw()};lg.appendChild(sp)})}
function nearest(s,x){var p=s.p,n=p.length;if(!n)return null;if(s.order){var lo=0,hi=n-1;while(hi-lo>1){var m=(lo+hi)>>1;if((p[m][0]-x)*s.order<0)lo=m;else hi=m}
 return Math.abs(p[lo][0]-x)<=Math.abs(p[hi][0]-x)?p[lo]:p[hi]}var b=p[0];p.forEach(function(q){if(Math.abs(q[0]-x)<Math.abs(b[0]-x))b=q});return b}
function at(ev){var r=svg.getBoundingClientRect();return[(ev.clientX-r.left)*W/r.width,(ev.clientY-r.top)*H/r.height]}
function inPlot(q){return q[0]>=L&&q[0]<=W-R&&q[1]>=T&&q[1]<=H-B}
var cross=null,box=null,rd=el("read");
function hover(q){if(cross){cross.remove();cross=null}if(!inPlot(q)||drag){rd.style.display="none";return}
 cross=mk("g",{});mk("line",{x1:q[0],x2:q[0],y1:T,y2:H-B,stroke:"#999","stroke-dasharray":"3 3"},cross);
 var x=iX(q[0]),lines=[];S.forEach(function(s){if(!s.on)return;var p=nearest(s,x);if(!p)return;
  mk("circle",{cx:X(p[0]),cy:Y(p[1]),r:3.5,fill:s.c},cross);lines.push([s,p])});
 rd.textContent="";lines.forEach(function(l){var d=document.createElement("div");d.style.color=l[0].c;
  d.textContent=(S.length>1?l[0].name+": ":"")+xs(l[1][0])+"  ·  "+sig(l[1][1])+(unit?" "+unit:"");rd.appendChild(d)});
 var r=svg.getBoundingClientRect();rd.style.display=lines.length?"block":"none";
 var px=q[0]*r.width/W,py=q[1]*r.height/H;rd.style.left=(px+14+rd.offsetWidth>r.width?px-14-rd.offsetWidth:px+14)+"px";rd.style.top=Math.max(0,py-10-rd.offsetHeight)+"px"}
svg.addEventListener("mousemove",function(ev){var q=at(ev);if(drag){if(box)box.remove();
 box=mk("rect",{x:Math.min(drag[0],q[0]),y:Math.min(drag[1],q[1]),width:Math.abs(q[0]-drag[0]),height:Math.abs(q[1]-drag[1]),fill:"rgba(31,95,191,.08)",stroke:"#1f5fbf","stroke-dasharray":"4 3"});return}hover(q)});
svg.addEventListener("mouseleave",function(){if(cross){cross.remove();cross=null}rd.style.display="none"});
svg.addEventListener("mousedown",function(ev){var q=at(ev);if(inPlot(q)){drag=q;ev.preventDefault()}});
window.addEventListener("mouseup",function(ev){if(!drag)return;var q=at(ev),d=drag;drag=null;if(box){box.remove();box=null}
 if(Math.abs(q[0]-d[0])>6&&Math.abs(q[1]-d[1])>6){var a=[iX(Math.min(d[0],q[0])),iX(Math.max(d[0],q[0])),iY(Math.max(d[1],q[1])),iY(Math.min(d[1],q[1]))];V=a;draw();return}
 if(Math.abs(q[0]-d[0])<=6&&Math.abs(q[1]-d[1])<=6){var now=Date.now(),lc=last;last={t:now,q:d};
  if(lc&&now-lc.t<400&&Math.abs(lc.q[0]-d[0])<6&&Math.abs(lc.q[1]-d[1])<6){if(lc.marked)marks.pop();last=null;V=full();draw();return}
  last.marked=mark(d)}});
var last=null;   // a double click resets: told apart here (the first click's redraw replaces what a dblclick needs)
function mark(q){var best=null;S.forEach(function(s){if(!s.on)return;s.p.forEach(function(p){if(p[0]<V[0]||p[0]>V[1])return;
 var dx=X(p[0])-q[0],dy=Y(p[1])-q[1],d=dx*dx+dy*dy;if(!best||d<best.d)best={d:d,s:s,x:p[0],y:p[1]}})});
 if(best){marks.push({s:best.s,x:best.x,y:best.y});draw();return true}return false}
svg.addEventListener("wheel",function(ev){var q=at(ev);ev.preventDefault();var f=ev.deltaY>0?1.25:0.8,cx=iX(Math.min(Math.max(q[0],L),W-R)),cy=iY(Math.min(Math.max(q[1],T),H-B));
 var onX=q[1]>H-B,onY=q[0]<L;if(!onY){V[0]=cx-(cx-V[0])*f;V[1]=cx+(V[1]-cx)*f}if(!onX){V[2]=cy-(cy-V[2])*f;V[3]=cy+(V[3]-cy)*f}draw()},{passive:false});
el("reset").onclick=function(){V=full();draw()};el("clear").onclick=function(){marks=[];draw()};
el("thr").oninput=function(){draw()};
function peaks(){var t=parseFloat(el("thr").value);if(!isFinite(t))return[];var o=[];S.forEach(function(s){if(!s.on||!s.order)return;var p=s.p;
 for(var j=1;j<p.length-1;j++)if(p[j][1]>=t&&p[j][1]>p[j-1][1]&&p[j][1]>=p[j+1][1]&&p[j][0]>=V[0]&&p[j][0]<=V[1])o.push({s:s,x:p[j][0],y:p[j][1]})});
 o.sort(function(a,b){return b.y-a.y});return o.slice(0,50)}
function row(tb,cells,head){var tr=document.createElement("tr");cells.forEach(function(c){var td=document.createElement(head?"th":"td");
 if(c&&c.color){td.style.color=c.color;td.textContent=c.t}else td.textContent=c;tr.appendChild(td)});tb.appendChild(tr)}
function table(){var mt=el("marks");mt.textContent="";if(marks.length)row(mt,["#",S.length>1?"series":"",xl||"x",unit||"y"],true);
 marks.forEach(function(m,i){row(mt,["#"+(i+1),S.length>1?{t:m.s.name,color:m.s.c}:"",sig(m.x),sig(m.y)])});
 var dl=el("delta");if(marks.length>=2){var a=marks[marks.length-2],b=marks[marks.length-1];
  dl.textContent="#"+(marks.length-1)+" → #"+marks.length+":  Δx "+sig(b.x-a.x)+(xl?" "+xl:"")+"  ·  Δy "+sig(b.y-a.y)+(unit?" "+unit:"")+(a.y!==0?"  ·  y2/y1 "+sig(b.y/a.y):"")}
 else dl.textContent=marks.length?"one more mark gives Δx, Δy and y2/y1":"none: click the plot";
 var pk=el("peaks"),ps=peaks();pk.textContent="";if(ps.length)row(pk,[S.length>1?"series":"",xl||"x",unit||"y"],true);
 ps.forEach(function(k){row(pk,[S.length>1?{t:k.s.name,color:k.s.c}:"",sig(k.x),sig(k.y)])});
 if(!ps.length&&el("thr").value!=="")row(pk,["none above it here"])}
var mt=el("meta");Object.keys(D.meta||{}).forEach(function(k){row(mt,[k,D.meta[k]])});row(mt,["made by",D.made_by||""]);
function csvText(){var o=["series,"+(xl||"x")+","+(unit||"y")];S.forEach(function(s){if(!s.on)return;shown(s).forEach(function(p){o.push('"'+s.name.replace(/"/g,'""')+'",'+p[0]+","+p[1])})});return o.join("\n")+"\n"}
el("csv").onclick=function(){var t=csvText();try{var a=document.createElement("a");a.download=(D.title||"plot").replace(/[^\w.-]+/g,"_")+".csv";
 a.href="data:text/csv;charset=utf-8,"+encodeURIComponent(t);document.body.appendChild(a);a.click();a.remove()}catch(e){}
 var ta=el("csvtext");ta.style.display="block";ta.value=t};
draw();
window.plotpage={view:function(){return V.slice()},marks:function(){return marks.map(function(m){return[m.s.name,m.x,m.y]})},csv:csvText,peaks:function(){return peaks().map(function(k){return[k.s.name,k.x,k.y]})}};
})();
</script></body></html>
"""


# ==================================================================== a map: z over x and y (labt 2026.12.17.8)
# duettat's EEMs (excitation x emission, ~36 x 743 values) and ls6t's maps: a heat map (viridis) with optional
# contours; hover gives x, y and z; zoom as the line page (a box, the wheel on an axis, Reset zoom or a double
# click); the colour scale's range (typed, or Auto: what is shown) and a log scale; the CSV of what is shown; the meta;
# the same checksum. The cells are drawn on a canvas; nothing is fetched.
def map_data_of_args(title: str, unit: str, x_label: str, y_label: str, x, y, z, meta: dict | None = None,
                     tool: str = "") -> dict:
    from . import mapdata
    m = mapdata.clean(x, y, z)
    return {"kind": "map", "title": str(title or ""), "unit": str(unit or ""), "x_label": str(x_label or ""),
            "y_label": str(y_label or ""), **m,
            "meta": {str(k): ("" if v is None else str(v)) for k, v in (meta or {}).items()},
            "made_by": f"{tool + ' · ' if tool else ''}labt {__version__} plotpage"}


def map_html_of(title: str, unit: str, x_label: str, y_label: str, x, y, z, meta: dict | None = None,
                tool: str = "") -> str:
    data = map_data_of_args(title, unit, x_label, y_label, x, y, z, meta, tool)
    text = _data_text(data)
    crc = f"{zlib.crc32(text.encode('ascii')) & 0xFFFFFFFF:08x}"
    return (PAGE_MAP.replace("__TITLE__", html.escape(data["title"] or "map"))
                    .replace("__CRC__", crc)
                    .replace("__DATA__", text))


def write_map(path, title: str, unit: str, x_label: str, y_label: str, x, y, z, meta: dict | None = None,
              tool: str = "") -> Path:
    """A map's page at path: z[i][j] at x[j], y[i] (None: no value); x and y in any order. ValueError when the shapes
    do not agree."""
    from . import store
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    store.write_text(p, map_html_of(title, unit, x_label, y_label, x, y, z, meta, tool))
    return p


def write_plot(path, plot: dict, meta: dict | None = None, tool: str = "") -> Path:
    """A result's "plot" (the runner's hook) as its page: {"kind": "map", "x", "y", "z", ...} a map, else series
    ({"series": [...]}). meta: added to the plot's own."""
    m = {**(meta or {}), **(plot.get("meta") or {})}
    t = plot.get("title") or ""
    if plot.get("kind") == "map":
        return write_map(path, t, plot.get("unit") or "", plot.get("x_label") or "", plot.get("y_label") or "",
                         plot.get("x"), plot.get("y"), plot.get("z"), m, tool)
    return write(path, t, plot.get("unit") or "", plot.get("x_label") or "", plot.get("series") or [], m,
                 y_label=plot.get("y_label") or "", tool=tool)


PAGE_MAP = r"""<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>__TITLE__</title>
<style>
body{font:14px/1.4 -apple-system,"Segoe UI",system-ui,sans-serif;color:#222;background:#fff;margin:0;padding:12px 16px}
h1{font-size:18px;margin:0 0 2px}#sub{color:#666;font-size:12px;margin-bottom:6px}
#bad{display:none;background:#b00020;color:#fff;padding:6px 10px;margin:6px 0;border-radius:4px}
#bar{display:flex;flex-wrap:wrap;gap:6px 10px;align-items:center;margin:4px 0}
button{font:inherit;padding:2px 10px;border:1px solid #aaa;border-radius:4px;background:#f6f6f6;cursor:pointer}
button:hover{background:#eee}input[type=number]{font:inherit;width:7em;padding:1px 4px}label{white-space:nowrap}
#wrap{position:relative}canvas{width:100%;height:auto;display:block;cursor:crosshair;touch-action:none}
#read{position:absolute;pointer-events:none;background:rgba(255,255,255,.93);border:1px solid #bbb;border-radius:4px;padding:3px 7px;font-size:12px;display:none;white-space:nowrap}
.mute{color:#666;font-size:12px}h2{font-size:13px;margin:8px 0 3px}
table{border-collapse:collapse;font-size:12px}td{padding:1px 8px 1px 0;vertical-align:top}td:first-child{color:#666}
textarea{width:100%;height:8em;font:11px monospace}
</style></head><body>
<h1 id="title"></h1><div id="sub"></div><div id="bad"></div>
<div id="bar"><span>Colour scale <input id="lo" type="number" step="any" title="the lowest colour"> to
<input id="hi" type="number" step="any" title="the highest colour"></span>
<button id="auto" title="the range of what is shown">Auto</button>
<label><input id="log" type="checkbox"> Log</label>
<label><input id="con" type="checkbox"> Contours</label> <input id="nlev" type="number" min="1" max="50" value="8" style="width:4em" title="how many levels">
<button id="reset" title="the whole map (or double-click it)">Reset zoom</button>
<button id="csv" title="the values in the shown range">CSV</button></div>
<div id="wrap"><canvas id="plot" width="900" height="520"></canvas><div id="read"></div></div>
<div class="mute">Hover: x, y and the value. Drag: zoom to a box. Wheel on an axis: zoom it. Double-click: the whole map. Grey: no value.</div>
<h2>About</h2><table id="meta"></table>
<textarea id="csvtext" style="display:none" readonly></textarea>
<script id="plotdata" type="application/json" data-crc="__CRC__">__DATA__</script>
<script>
(function(){
"use strict";
var el=function(i){return document.getElementById(i)},raw=el("plotdata").textContent,D=JSON.parse(raw);
var VIR=["#440154","#472d7b","#3b528b","#2c728e","#21918c","#28ae80","#5ec962","#addc30","#fde725"],NOV="#eeeeee";
var W=900,H=520,L=84,R=112,T=32,B=52,cv=el("plot"),cx=cv.getContext("2d"),dpr=window.devicePixelRatio||1;
cv.width=W*dpr;cv.height=H*dpr;cx.scale(dpr,dpr);
function crc32(s){var t=crc32.t;if(!t){t=crc32.t=[];for(var n=0;n<256;n++){var c=n;for(var k=0;k<8;k++)c=c&1?0xEDB88320^(c>>>1):c>>>1;t[n]=c>>>0}}
 var c=-1;for(var i=0;i<s.length;i++)c=(c>>>8)^t[(c^s.charCodeAt(i))&255];return((c^-1)>>>0).toString(16).padStart(8,"0")}
if(crc32(raw)!==el("plotdata").getAttribute("data-crc")){el("bad").style.display="block";
 el("bad").textContent="These data differ from what "+(D.made_by||"the translator")+" wrote (checksum): do not use this page's numbers; open the file on the instrument PC."}
var X=D.x,Y=D.y,Z=D.z,unit=D.unit||"",xl=D.x_label||"x",yl=D.y_label||"y";
el("title").textContent=D.title||"map";
var nv=0;Z.forEach(function(r){r.forEach(function(v){if(v!==null)nv++})});
el("sub").textContent=X.length+" "+xl+" × "+Y.length+" "+yl+" ("+nv+" values)"+(unit?" · in "+unit:"");
function edges(c){if(c.length===1)return[c[0]-.5,c[0]+.5];var e=[c[0]-(c[1]-c[0])/2];for(var i=1;i<c.length;i++)e.push((c[i-1]+c[i])/2);e.push(c[c.length-1]+(c[c.length-1]-c[c.length-2])/2);return e}
var EX=edges(X),EY=edges(Y);
function full(){return[EX[0],EX[EX.length-1],EY[0],EY[EY.length-1]]}
var V=full();
function px(v){return L+(v-V[0])/(V[1]-V[0])*(W-L-R)}function py(v){return H-B-(v-V[2])/(V[3]-V[2])*(H-T-B)}
function ix(p){return V[0]+(p-L)/(W-L-R)*(V[1]-V[0])}function iy(p){return V[2]+(H-B-p)/(H-T-B)*(V[3]-V[2])}
function vals(view,log){var o=[];for(var i=0;i<Y.length;i++){if(view&&(Y[i]<view[2]||Y[i]>view[3]))continue;
 for(var j=0;j<X.length;j++){var v=Z[i][j];if(v===null||(log&&v<=0)||(view&&(X[j]<view[0]||X[j]>view[1])))continue;o.push(v)}}return o}
function autoRange(view,log){var v=vals(view,log);if(!v.length)return null;var lo=Infinity,hi=-Infinity;v.forEach(function(a){if(a<lo)lo=a;if(a>hi)hi=a});
 if(hi===lo)hi=log?lo*10:lo+(Math.abs(lo)||1);return[lo,hi]}
function isLog(){return el("log").checked}
function range(){var a=parseFloat(el("lo").value),b=parseFloat(el("hi").value);if(isFinite(a)&&isFinite(b)&&b>a&&(!isLog()||a>0))return[a,b];
 var r=autoRange(null,isLog());return r||[0,1]}
function setAuto(view){var r=autoRange(view,isLog());if(r){el("lo").value=+r[0].toPrecision(6);el("hi").value=+r[1].toPrecision(6)}draw()}
function norm(v,lo,hi,log){if(v===null||(log&&(v<=0||lo<=0)))return null;if(log){v=Math.log10(v);lo=Math.log10(lo);hi=Math.log10(hi)}
 var t=hi!==lo?(v-lo)/(hi-lo):.5;return Math.min(1,Math.max(0,t))}
function hex(h){return[parseInt(h.substr(1,2),16),parseInt(h.substr(3,2),16),parseInt(h.substr(5,2),16)]}
var VR=VIR.map(hex);
function rgb(t){var p=t*(VR.length-1),k=Math.min(Math.floor(p),VR.length-2),f=p-k,a=VR[k],b=VR[k+1];
 return[0,1,2].map(function(c){return Math.round(a[c]*(1-f)+b[c]*f)})}
function colour(t){if(t===null)return NOV;return"#"+rgb(t).map(function(c){return("0"+c.toString(16)).slice(-2)}).join("")}
function even(c){if(c.length<3)return true;var s=c[1]-c[0];for(var i=2;i<c.length;i++)if(Math.abs(c[i]-c[i-1]-s)>Math.abs(s)*0.01)return false;return true}
var EVEN=even(X)&&even(Y),off=document.createElement("canvas");off.width=X.length;off.height=Y.length;
var base=document.createElement("canvas");base.width=cv.width;base.height=cv.height;var bcx=base.getContext("2d"),offKey=null,segKey=null;
function levels(lo,hi,n,log){n=Math.max(1,Math.min(50,n|0));var o=[];if(log){if(lo<=0||hi<=0)return o;var a=Math.log10(lo),b=Math.log10(hi);
 for(var k=1;k<=n;k++)o.push(Math.pow(10,a+(b-a)*k/(n+1)));return o}for(k=1;k<=n;k++)o.push(lo+(hi-lo)*k/(n+1));return o}
function contours(lv){var o=[];for(var i=0;i<Y.length-1;i++)for(var j=0;j<X.length-1;j++){
 var a=Z[i][j],b=Z[i][j+1],c=Z[i+1][j+1],d=Z[i+1][j];if(a===null||b===null||c===null||d===null)continue;
 var lo=Math.min(a,b,c,d),hi=Math.max(a,b,c,d);
 lv.forEach(function(Lv){if(lo===hi||Lv<lo||Lv>hi)return;var P=[],E=[[X[j],Y[i],X[j+1],Y[i],a,b],[X[j+1],Y[i],X[j+1],Y[i+1],b,c],[X[j+1],Y[i+1],X[j],Y[i+1],c,d],[X[j],Y[i+1],X[j],Y[i],d,a]];
  E.forEach(function(e){if((e[4]<Lv)!==(e[5]<Lv)){var f=(Lv-e[4])/(e[5]-e[4]);P.push([e[0]+(e[2]-e[0])*f,e[1]+(e[3]-e[1])*f])}});
  if(P.length===2)o.push([Lv,P[0],P[1]]);else if(P.length===4){if(((a+b+c+d)/4>=Lv)===(a>=Lv)){o.push([Lv,P[0],P[1]]);o.push([Lv,P[2],P[3]])}
  else{o.push([Lv,P[3],P[0]]);o.push([Lv,P[1],P[2]])}}})}return o}
function nice(lo,hi,n){var st=Math.pow(10,Math.floor(Math.log10((hi-lo)/n))),e=(hi-lo)/n/st;st*=e>=5?10:e>=2?5:e>=1?2:1;
 var o=[];for(var v=Math.ceil(lo/st)*st;v<=hi+st*1e-9;v+=st)o.push(Math.abs(v)<st*1e-9?0:v);return{v:o,st:st}}
function fmt(v,st){var d=Math.max(0,Math.min(8,-Math.floor(Math.log10(st))));return v.toFixed(d)}
function sig(v){if(v===0)return"0";var a=Math.abs(v);return a>=1e5||a<1e-3?v.toExponential(4):String(+v.toPrecision(6))}
function lab(s,v){return/^\S{1,4}$/.test(s)?sig(v)+" "+s:s+" "+sig(v)}
var segs=[];
function blit(){cx.save();cx.setTransform(1,0,0,1,0,0);cx.clearRect(0,0,cv.width,cv.height);cx.drawImage(base,0,0);cx.restore()}
function draw(){var r=range(),lo=r[0],hi=r[1],log=isLog(),rk=lo+"|"+hi+"|"+log;cx.clearRect(0,0,W,H);
 cx.fillStyle=NOV;cx.fillRect(L,T,W-L-R,H-T-B);cx.save();cx.beginPath();cx.rect(L,T,W-L-R,H-T-B);cx.clip();
 if(EVEN){var ni=Y.length,nj=X.length;if(rk!==offKey){var img=off.getContext("2d").createImageData(nj,ni),d=img.data;   // one pixel a cell, stretched: no seams
  for(var i=0;i<ni;i++)for(var j=0;j<nj;j++){var t=norm(Z[i][j],lo,hi,log),q=4*((ni-1-i)*nj+j);if(t===null){d[q+3]=0;continue}
   var c=rgb(t);d[q]=c[0];d[q+1]=c[1];d[q+2]=c[2];d[q+3]=255}
  off.getContext("2d").putImageData(img,0,0);offKey=rk}cx.imageSmoothingEnabled=false;
  cx.drawImage(off,px(EX[0]),py(EY[ni]),px(EX[nj])-px(EX[0]),py(EY[0])-py(EY[ni]))}
 else for(var i=0;i<Y.length;i++){if(EY[i+1]<V[2]||EY[i]>V[3])continue;var y0=Math.floor(py(EY[i+1])),y1=Math.ceil(py(EY[i]));
  for(var j=0;j<X.length;j++){if(EX[j+1]<V[0]||EX[j]>V[1])continue;var t=norm(Z[i][j],lo,hi,log);if(t===null)continue;
   cx.fillStyle=colour(t);var x0=Math.floor(px(EX[j]));cx.fillRect(x0,y0,Math.ceil(px(EX[j+1]))-x0,y1-y0)}}
 var con=el("con").checked,nl=+el("nlev").value||8,ck=con?rk+"|"+nl:"";
 if(ck!==segKey){segs=con?contours(levels(lo,hi,nl,log)):[];segKey=ck}
 if(segs.length){cx.strokeStyle="rgba(255,255,255,.85)";cx.lineWidth=1.1;cx.beginPath();segs.forEach(function(s){cx.moveTo(px(s[1][0]),py(s[1][1]));cx.lineTo(px(s[2][0]),py(s[2][1]))});cx.stroke()}
 cx.restore();cx.strokeStyle="#bbb";cx.lineWidth=1;cx.strokeRect(L+.5,T+.5,W-L-R-1,H-T-B-1);
 cx.fillStyle="#444";cx.font="12px -apple-system,Segoe UI,sans-serif";
 var tx=nice(V[0],V[1],6),ty=nice(V[2],V[3],5);cx.textAlign="center";cx.textBaseline="top";
 tx.v.forEach(function(v){cx.fillText(fmt(v,tx.st),px(v),H-B+6)});cx.fillText(xl,(L+W-R)/2,H-18);
 cx.textAlign="right";cx.textBaseline="middle";ty.v.forEach(function(v){cx.fillText(fmt(v,ty.st),L-6,py(v))});
 cx.save();cx.translate(16,(T+H-B)/2);cx.rotate(-Math.PI/2);cx.textAlign="center";cx.fillText(yl,0,0);cx.restore();
 var bx=W-R+22,bw=16,n=120;for(var k=0;k<n;k++){cx.fillStyle=colour(k/(n-1));var ya=H-B-(k+1)*(H-T-B)/n;cx.fillRect(bx,ya,bw,(H-T-B)/n+.6)}
 cx.strokeStyle="#bbb";cx.strokeRect(bx+.5,T+.5,bw,H-T-B-1);cx.fillStyle="#444";cx.textAlign="left";
 function by(v){var t=norm(v,lo,hi,log);return H-B-t*(H-T-B)}
 var bt=[];if(log){for(var e=Math.ceil(Math.log10(lo));e<=Math.floor(Math.log10(hi));e++)bt.push(Math.pow(10,e));if(bt.length<2)bt=[lo,hi]}else bt=nice(lo,hi,5).v.filter(function(v){return v>=lo&&v<=hi});
 bt.forEach(function(v){var yy=by(v);cx.fillRect(bx+bw,yy,4,1);cx.fillText(sig(v),bx+bw+6,yy)});
 if(segs.length)levels(lo,hi,nl,log).forEach(function(v){var yy=by(v);cx.fillStyle="#fff";cx.fillRect(bx,yy,bw,1)});
 cx.fillStyle="#444";cx.textAlign="center";cx.textBaseline="bottom";cx.fillText(unit,bx+bw/2,T-12);   // above the top number (centred on T), not on it
 bcx.clearRect(0,0,base.width,base.height);bcx.drawImage(cv,0,0)}
function at(ev){var r=cv.getBoundingClientRect();return[(ev.clientX-r.left)*W/r.width,(ev.clientY-r.top)*H/r.height]}
function inPlot(q){return q[0]>=L&&q[0]<=W-R&&q[1]>=T&&q[1]<=H-B}
function near(c,v){var lo=0,hi=c.length-1;if(v<=c[0])return 0;if(v>=c[hi])return hi;while(hi-lo>1){var m=(lo+hi)>>1;if(c[m]<v)lo=m;else hi=m}return v-c[lo]<=c[hi]-v?lo:hi}
function readAt(xv,yv){var i=near(Y,yv),j=near(X,xv),v=Z[i][j];return{i:i,j:j,text:lab(xl,X[j])+" · "+lab(yl,Y[i])+" · "+(v===null?"no value":sig(v)+(unit?" "+unit:""))}}
var rd=el("read"),drag=null;
function hover(q){blit();if(drag){cx.strokeStyle="#fff";cx.setLineDash([4,3]);cx.strokeRect(Math.min(drag[0],q[0]),Math.min(drag[1],q[1]),Math.abs(q[0]-drag[0]),Math.abs(q[1]-drag[1]));cx.setLineDash([]);rd.style.display="none";return}
 if(!inPlot(q)){rd.style.display="none";return}var a=readAt(ix(q[0]),iy(q[1]));
 cx.strokeStyle="rgba(0,0,0,.55)";cx.setLineDash([3,3]);cx.beginPath();cx.moveTo(q[0],T);cx.lineTo(q[0],H-B);cx.moveTo(L,q[1]);cx.lineTo(W-R,q[1]);cx.stroke();cx.setLineDash([]);
 rd.textContent=a.text;rd.style.display="block";var r=cv.getBoundingClientRect(),sx=q[0]*r.width/W,sy=q[1]*r.height/H;
 rd.style.left=(sx+14+rd.offsetWidth>r.width?sx-14-rd.offsetWidth:sx+14)+"px";rd.style.top=Math.max(0,sy-12-rd.offsetHeight)+"px"}
cv.addEventListener("mousemove",function(ev){hover(at(ev))});
cv.addEventListener("mouseleave",function(){rd.style.display="none";if(!drag)blit()});
cv.addEventListener("mousedown",function(ev){var q=at(ev);if(inPlot(q)){drag=q;ev.preventDefault()}});
window.addEventListener("mouseup",function(ev){if(!drag)return;var q=at(ev),d=drag;drag=null;
 if(Math.abs(q[0]-d[0])>6&&Math.abs(q[1]-d[1])>6){V=[ix(Math.min(d[0],q[0])),ix(Math.max(d[0],q[0])),iy(Math.max(d[1],q[1])),iy(Math.min(d[1],q[1]))];draw()}else blit()});
cv.addEventListener("dblclick",function(){V=full();draw()});
cv.addEventListener("wheel",function(ev){var q=at(ev);ev.preventDefault();var f=ev.deltaY>0?1.25:0.8,cxv=ix(Math.min(Math.max(q[0],L),W-R)),cyv=iy(Math.min(Math.max(q[1],T),H-B));
 var onX=q[1]>H-B,onY=q[0]<L;if(!onY){V[0]=cxv-(cxv-V[0])*f;V[1]=cxv+(V[1]-cxv)*f}if(!onX){V[2]=cyv-(cyv-V[2])*f;V[3]=cyv+(V[3]-cyv)*f}draw()},{passive:false});
el("reset").onclick=function(){V=full();draw()};el("auto").onclick=function(){setAuto(V)};
["lo","hi","nlev"].forEach(function(k){el(k).oninput=draw});["log","con"].forEach(function(k){el(k).onchange=function(){if(k==="log")setAuto(null);else draw()}});
var mt=el("meta");function row(a,b){var tr=document.createElement("tr"),t1=document.createElement("td"),t2=document.createElement("td");t1.textContent=a;t2.textContent=b;tr.appendChild(t1);tr.appendChild(t2);mt.appendChild(tr)}
Object.keys(D.meta||{}).forEach(function(k){row(k,D.meta[k])});row("made by",D.made_by||"");
function csvText(){var js=[],o;for(var j=0;j<X.length;j++)if(X[j]>=V[0]&&X[j]<=V[1])js.push(j);
 o=['"'+(yl+" \\ "+xl).replace(/"/g,'""')+'",'+js.map(function(j){return X[j]}).join(",")];
 for(var i=0;i<Y.length;i++){if(Y[i]<V[2]||Y[i]>V[3])continue;o.push(Y[i]+","+js.map(function(j){return Z[i][j]===null?"":Z[i][j]}).join(","))}return o.join("\n")+"\n"}
el("csv").onclick=function(){var t=csvText();try{var a=document.createElement("a");a.download=(D.title||"map").replace(/[^\w.-]+/g,"_")+".csv";
 a.href="data:text/csv;charset=utf-8,"+encodeURIComponent(t);document.body.appendChild(a);a.click();a.remove()}catch(e){}
 var ta=el("csvtext");ta.style.display="block";ta.value=t};
setAuto(null);
window.plotpage={kind:"map",view:function(){return V.slice()},range:function(){return range()},csv:csvText,read:function(x,y){return readAt(x,y).text},
 segments:function(){return segs.length},colour:function(t){return colour(t)},pixel:function(x,y){var p=cx.getImageData(Math.round(px(x)*dpr),Math.round(py(y)*dpr),1,1).data;return"#"+[p[0],p[1],p[2]].map(function(c){return("0"+c.toString(16)).slice(-2)}).join("")}};
})();
</script></body></html>
"""
