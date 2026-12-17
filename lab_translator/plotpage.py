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
 var sorted=true;for(j=1;j<p.length;j++)if(p[j][0]<p[j-1][0]){sorted=false;break}
 return{name:s.name,p:p,raw:s,on:true,c:C[i%C.length],sorted:sorted}});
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
function nearest(s,x){var p=s.p,n=p.length;if(!n)return null;if(s.sorted){var lo=0,hi=n-1;while(hi-lo>1){var m=(lo+hi)>>1;if(p[m][0]<x)lo=m;else hi=m}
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
function peaks(){var t=parseFloat(el("thr").value);if(!isFinite(t))return[];var o=[];S.forEach(function(s){if(!s.on||!s.sorted)return;var p=s.p;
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
