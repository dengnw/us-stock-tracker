# -*- coding: utf-8 -*-
"""光量美股跟踪页生成器。
每天收盘后运行一次：拉行情 -> 按规则判断异动 -> 生成 index.html。
新闻、时间点、判断、同事看法都在 data.json 里维护；异动记录累积在 alerts.json。
用法: python build.py
"""
import json, html, sys, datetime as dt
from pathlib import Path
import yfinance as yf

HERE = Path(__file__).parent
DATA = json.loads((HERE / "data.json").read_text(encoding="utf-8"))
ALERTS_FILE = HERE / "alerts.json"
RULES = DATA["rules"]
TICKERS = [s["ticker"] for s in DATA["stocks"]]
BENCH = "^GSPC"


def pct(a, b):
    return (a / b - 1) * 100 if b else 0.0


def fetch():
    df = yf.download(TICKERS + [BENCH], period="2y", auto_adjust=True, progress=False)
    return df["Close"], df["Volume"]


def metrics(close, vol, t):
    c = close[t].dropna()
    v = vol[t].dropna()
    last, prev = c.iloc[-1], c.iloc[-2]
    ma = c.rolling(RULES["ma_cross_days"]).mean()
    v20 = v.iloc[-21:-1].mean()
    yr = c.iloc[-252:]
    return {
        "date": c.index[-1].strftime("%Y-%m-%d"),
        "price": float(last),
        "d1": pct(last, prev),
        "d5": pct(last, c.iloc[-6]),
        "m1": pct(last, c.iloc[-22]),
        "m3": pct(last, c.iloc[-64]) if len(c) > 64 else None,
        "from_high": pct(last, yr.max()),
        "vol_ratio": float(v.iloc[-1] / v20) if v20 else 0.0,
        "ma": float(ma.iloc[-1]),
        "above_ma": bool(last > ma.iloc[-1]),
        "was_above_ma": bool(prev > ma.iloc[-2]),
        "series": {
            "d": [x.strftime("%Y-%m-%d") for x in yr.index],
            "c": [round(float(x), 2) for x in yr],
            "m": [None if x != x else round(float(x), 2) for x in ma.iloc[-len(yr):]],
        },
    }


def check_alerts(t, m):
    out = []
    if abs(m["d1"]) >= RULES["day_move_pct"]:
        out.append(f"单日{'涨' if m['d1'] > 0 else '跌'} {abs(m['d1']):.1f}%")
    if abs(m["d5"]) >= RULES["five_day_move_pct"]:
        out.append(f"5 个交易日累计{'涨' if m['d5'] > 0 else '跌'} {abs(m['d5']):.1f}%")
    if m["vol_ratio"] >= RULES["volume_ratio"]:
        out.append(f"成交量是 20 日均量的 {m['vol_ratio']:.1f} 倍")
    if m["above_ma"] != m["was_above_ma"]:
        out.append(f"{'站上' if m['above_ma'] else '跌破'} {RULES['ma_cross_days']} 日均线（{m['ma']:.2f}）")
    return out


def fmt(x):
    if x is None:
        return "—"
    cls = "up" if x > 0 else "down" if x < 0 else ""
    return f'<span class="{cls}">{x:+.1f}%</span>'


def esc(s):
    return html.escape(str(s), quote=True)


CSS = """
:root{--navy:#17233b;--gold:#d8ab3c;--ink:#2a3038;--mute:#6b7585;--line:#e3e7ee;--bg:#eef0f4;--card:#fff;--soft:#f4f6f9;--up:#b02a2a;--down:#1e7a46;--blue:#3d6db5}
*{box-sizing:border-box}
html{scroll-behavior:smooth}
body{margin:0;background:var(--bg);color:var(--ink);font:16px/1.7 "PingFang SC","Microsoft YaHei","Noto Sans SC",sans-serif;-webkit-text-size-adjust:100%}
.wrap{max-width:900px;margin:0 auto;padding:0 14px}
.mast{background:var(--navy);color:#fff;padding:22px 0 18px;border-bottom:3px solid var(--gold)}
.brand{font-size:12px;letter-spacing:.18em;color:var(--gold);font-weight:700}
.mast h1{margin:6px 0 4px;font-size:24px;letter-spacing:.02em}
.mast p{margin:0;font-size:13px;color:#c5cddc}
nav.chips{position:sticky;top:0;z-index:5;background:var(--navy);padding:8px 0;box-shadow:0 1px 6px rgba(0,0,0,.18)}
nav.chips .wrap{display:flex;gap:8px;overflow-x:auto}
nav.chips a{color:#fff;text-decoration:none;font-size:14px;font-weight:600;padding:3px 12px;border:1px solid rgba(255,255,255,.28);border-radius:14px;white-space:nowrap}
nav.chips a:hover{border-color:var(--gold);color:var(--gold)}
.sec{display:flex;align-items:center;font-size:18px;font-weight:800;color:var(--navy);margin:28px 0 12px}
.sec::before{content:"";width:4px;height:18px;background:var(--gold);margin-right:9px}
.card{background:var(--card);border:1px solid var(--line);border-radius:4px;padding:16px;margin-bottom:16px}
.stock{border-top:3px solid var(--navy);scroll-margin-top:56px}
.alertbox{background:#fdf6e3;border-color:#ecd9a0}
.alertbox ul,.log ul,.rules ul{margin:0;padding-left:20px}
.scroll{overflow-x:auto}
table{border-collapse:collapse;width:100%}
.ov{font-size:15px}
.ov th,.ov td{padding:9px 8px;text-align:right;border-bottom:1px solid var(--line);white-space:nowrap;font-variant-numeric:tabular-nums}
.ov th:first-child,.ov td:first-child{text-align:left}
.ov th{font-weight:600;color:var(--mute);font-size:13px;background:var(--soft)}
.ov td:first-child a{font-weight:700;color:var(--navy)}
.ov tr.bench td{color:var(--mute)}
.up{color:var(--up)}.down{color:var(--down)}
.head{display:flex;justify-content:space-between;align-items:flex-end;flex-wrap:wrap;gap:4px 12px}
.head h3{margin:0;font-size:24px;color:var(--navy);line-height:1.2}
.head h3 small{font-size:14px;color:var(--mute);font-weight:400;margin-left:8px}
.px{font-size:26px;font-weight:700;font-variant-numeric:tabular-nums;line-height:1.2}
.px span{font-size:16px;margin-left:6px}
.meta{margin:8px 0 0;font-size:13px;color:var(--mute)}
.tag{display:inline-block;font-size:12px;font-weight:600;color:var(--navy);background:#e9eef6;border-radius:3px;padding:1px 8px;margin-right:6px}
.kpis{display:grid;grid-template-columns:repeat(4,1fr);gap:8px;margin:14px 0 4px}
.kpi{background:var(--soft);border-radius:3px;padding:7px 9px}
.kpi b{display:block;font-size:16px;font-variant-numeric:tabular-nums}
.kpi i{font-style:normal;font-size:12px;color:var(--mute)}
.chartbar{display:flex;justify-content:space-between;align-items:center;flex-wrap:wrap;gap:6px;margin-top:14px}
.legend{font-size:12px;color:var(--mute);display:flex;gap:14px;align-items:center;flex-wrap:wrap}
.legend span{display:inline-flex;align-items:center;gap:5px}
.lg-line{width:18px;height:0;border-top:2px solid var(--navy)}
.lg-ma{width:18px;height:0;border-top:2px dashed #9aa3b2}
.lg-news{width:9px;height:9px;border-radius:50%;background:var(--gold)}
.seg{display:inline-flex;border:1px solid var(--line);border-radius:4px;overflow:hidden}
.seg button{font:inherit;font-size:13px;padding:3px 12px;border:0;background:#fff;color:var(--mute);cursor:pointer}
.seg button+button{border-left:1px solid var(--line)}
.seg button[aria-pressed=true]{background:var(--navy);color:#fff;font-weight:600}
.chart{position:relative;margin-top:6px;touch-action:pan-y}
.chart svg{display:block;width:100%;height:240px}
.chart text{font:11px "PingFang SC","Microsoft YaHei",sans-serif;fill:var(--mute);font-variant-numeric:tabular-nums}
.tip{position:absolute;top:4px;pointer-events:none;background:var(--navy);color:#fff;font-size:12px;line-height:1.5;padding:6px 9px;border-radius:4px;max-width:230px;display:none;z-index:2}
.tip b{font-size:14px}
.tip .n{color:#f0d488;margin-top:3px;display:block}
.rangeinfo{font-size:13px;color:var(--mute);margin-top:2px}
h4{font-size:15px;margin:20px 0 8px;color:var(--navy);font-weight:800}
.view{background:#eef3f9;border-left:3px solid var(--blue);padding:9px 12px;font-size:15px;color:#33415c}
.two{display:grid;grid-template-columns:1fr 1fr;gap:12px;margin-top:10px}
.box{border:1px solid var(--line);border-radius:3px;padding:10px 12px}
.box h5{margin:0 0 4px;font-size:14px;display:flex;align-items:center}
.box h5::before{content:"";width:8px;height:8px;border-radius:50%;margin-right:7px}
.box.dr h5::before{background:var(--gold)}
.box.rk h5::before{background:var(--up)}
.box ul{margin:0;padding-left:18px;font-size:14.5px}
.box li{margin:4px 0}
.note{font-size:12px;color:var(--mute);margin:6px 0 0}
ul.news,ul.events{list-style:none;margin:0;padding:0}
ul.news li,ul.events li{padding:9px 0;border-top:1px solid var(--line);font-size:15px;display:grid;grid-template-columns:118px 1fr;gap:8px}
ul.news li{grid-template-columns:52px 1fr}
ul.news li:first-child,ul.events li:first-child{border-top:0}
.d{color:var(--navy);font-size:13px;font-weight:700;font-variant-numeric:tabular-nums;padding-top:2px}
.est{font-size:11px;color:#7a5e12;background:#fbf1d6;border-radius:3px;padding:0 6px;margin-left:6px;white-space:nowrap}
a{color:#1f5fa8}
.views{font-size:14px}
.views th,.views td{padding:7px 6px;border-bottom:1px solid var(--line);text-align:left;vertical-align:top}
.views th{color:var(--mute);font-weight:600;font-size:13px;background:var(--soft)}
.empty{color:var(--mute);font-size:14px;margin:0}
.btn{display:inline-block;margin-top:10px;background:var(--navy);color:#fff;text-decoration:none;font-size:14px;font-weight:600;padding:7px 16px;border-radius:4px}
footer{color:var(--mute);font-size:12px;padding:14px 0 36px;text-align:center}
@media(max-width:600px){.two{grid-template-columns:1fr}.kpis{grid-template-columns:repeat(2,1fr)}.head h3{font-size:22px}.px{font-size:24px}ul.events li{grid-template-columns:1fr;gap:0}}
"""

JS = r"""
(function(){
var NS='http://www.w3.org/2000/svg',RANGES={m1:22,m3:64,y1:9999},NAMES={m1:'近 1 个月',m3:'近 3 个月',y1:'近 1 年'};
function el(n,a,p){var e=document.createElementNS(NS,n);for(var k in a)e.setAttribute(k,a[k]);if(p)p.appendChild(e);return e}
function nice(lo,hi,n){var raw=(hi-lo)/n,mag=Math.pow(10,Math.floor(Math.log10(raw))),f=raw/mag,st=(f<1.5?1:f<3?2:f<7?5:10)*mag,o=[];for(var v=Math.ceil(lo/st)*st;v<=hi+1e-9;v+=st)o.push(v);return o}
function fp(v){return v>=1000?v.toFixed(0):v.toFixed(2)}
function draw(box,range){
  var S=CH[box.dataset.t],n=Math.min(RANGES[range],S.d.length),o=S.d.length-n;
  var d=S.d.slice(o),c=S.c.slice(o),m=S.m.slice(o);
  var svg=box.querySelector('svg'),tip=box.querySelector('.tip');svg.innerHTML='';
  var W=box.clientWidth,H=240,L=6,R=54,T=14,B=24;svg.setAttribute('viewBox','0 0 '+W+' '+H);
  var all=c.concat(m.filter(function(x){return x!=null})),lo=Math.min.apply(0,all),hi=Math.max.apply(0,all),pad=(hi-lo)*0.08||1;lo-=pad;hi+=pad;
  var X=function(i){return L+i*(W-L-R)/(n-1)},Y=function(v){return T+(hi-v)/(hi-lo)*(H-T-B)};
  var lyy=Y(c[n-1]);nice(lo,hi,6).forEach(function(v){el('line',{x1:L,x2:W-R,y1:Y(v),y2:Y(v),stroke:'#e3e7ee','stroke-width':1},svg);if(Math.abs(Y(v)-lyy)>14)el('text',{x:W-R+6,y:Y(v)+4},svg).textContent=fp(v)});
  var lastLab=-99;
  for(var i=0;i<n;i++){var lab=null;
    if(range==='m1'){if(i%5===0)lab=d[i].slice(5).replace('-','/')}
    else if(i>0&&d[i].slice(5,7)!==d[i-1].slice(5,7)){var mo=+d[i].slice(5,7);lab=(mo===1?d[i].slice(2,4)+'年':'')+mo+'月'}
    if(lab&&X(i)-lastLab>(range==='y1'?34:44)&&X(i)<W-R-16){el('text',{x:X(i),y:H-7,'text-anchor':'middle'},svg).textContent=lab;lastLab=X(i)}}
  var p='',a='';c.forEach(function(v,i){p+=(i?'L':'M')+X(i).toFixed(1)+','+Y(v).toFixed(1)});
  a=p+'L'+X(n-1).toFixed(1)+','+(H-B)+'L'+L+','+(H-B)+'Z';
  el('path',{d:a,fill:'#17233b','fill-opacity':.06},svg);
  var mp='',pen=false;m.forEach(function(v,i){if(v==null){pen=false;return}mp+=(pen?'L':'M')+X(i).toFixed(1)+','+Y(v).toFixed(1);pen=true});
  if(mp)el('path',{d:mp,fill:'none',stroke:'#9aa3b2','stroke-width':1.5,'stroke-dasharray':'5 4'},svg);
  el('path',{d:p,fill:'none',stroke:'#17233b','stroke-width':2,'stroke-linejoin':'round','stroke-linecap':'round'},svg);
  var newsAt={};S.n.forEach(function(x){for(var i=0;i<n;i++){if(d[i]>=x.date){(newsAt[i]=newsAt[i]||[]).push(x.text);break}}});
  Object.keys(newsAt).forEach(function(i){el('circle',{cx:X(+i),cy:Y(c[i]),r:5,fill:'#d8ab3c',stroke:'#fff','stroke-width':2},svg)});
  var lx=X(n-1),ly=Y(c[n-1]);el('circle',{cx:lx,cy:ly,r:4,fill:'#17233b',stroke:'#fff','stroke-width':2},svg);
  el('rect',{x:W-R+3,y:ly-9,width:R-4,height:18,rx:3,fill:'#17233b'},svg);var lt=el('text',{x:W-R+6,y:ly+4,style:'fill:#fff;font-weight:700'},svg);lt.textContent=fp(c[n-1]);
  var ch=el('line',{y1:T,y2:H-B,stroke:'#6b7585','stroke-width':1,visibility:'hidden'},svg),dot=el('circle',{r:4.5,fill:'#fff',stroke:'#17233b','stroke-width':2,visibility:'hidden'},svg);
  var chg=(c[n-1]/c[0]-1)*100,hiI=c.indexOf(Math.max.apply(0,c)),loI=c.indexOf(Math.min.apply(0,c));
  box.parentNode.querySelector('.rangeinfo').innerHTML=NAMES[range]+'涨跌 <span class="'+(chg>=0?'up':'down')+'">'+(chg>=0?'+':'')+chg.toFixed(1)+'%</span> · 最高 '+fp(c[hiI])+'（'+d[hiI].slice(5).replace('-','/')+'）· 最低 '+fp(c[loI])+'（'+d[loI].slice(5).replace('-','/')+'）';
  function move(ev){var r=svg.getBoundingClientRect(),x=ev.clientX-r.left,i=Math.max(0,Math.min(n-1,Math.round((x-L)/((W-L-R)/(n-1)))));
    ch.setAttribute('x1',X(i));ch.setAttribute('x2',X(i));ch.setAttribute('visibility','visible');dot.setAttribute('cx',X(i));dot.setAttribute('cy',Y(c[i]));dot.setAttribute('visibility','visible');
    var dc=i?((c[i]/c[i-1]-1)*100):0,h='<b>'+fp(c[i])+'</b> <span style="color:'+(dc>=0?'#ff9c8f':'#8fdcab')+'">'+(dc>=0?'+':'')+dc.toFixed(1)+'%</span><br>'+d[i]+(m[i]!=null?'<br>50 日均线 '+fp(m[i]):'');
    if(newsAt[i])h+='<span class="n">'+newsAt[i].join('<br>')+'</span>';
    tip.innerHTML=h;tip.style.display='block';var tw=tip.offsetWidth;tip.style.left=Math.max(0,Math.min(W-tw,X(i)<W/2?X(i)+12:X(i)-tw-12))+'px'}
  function leave(){ch.setAttribute('visibility','hidden');dot.setAttribute('visibility','hidden');tip.style.display='none'}
  svg.onpointermove=move;svg.onpointerdown=move;svg.onpointerleave=leave;
}
var boxes=[].slice.call(document.querySelectorAll('.chart'));
boxes.forEach(function(b){b.dataset.r='m3';draw(b,'m3');
  [].forEach.call(b.parentNode.querySelectorAll('.seg button'),function(btn){btn.onclick=function(){
    [].forEach.call(btn.parentNode.children,function(x){x.setAttribute('aria-pressed',x===btn)});b.dataset.r=btn.dataset.r;draw(b,btn.dataset.r)}})});
var t;window.addEventListener('resize',function(){clearTimeout(t);t=setTimeout(function(){boxes.forEach(function(b){draw(b,b.dataset.r)})},150)});
})();
"""


def render(ms, bench, alerts_log, today_alerts):
    asof = bench["date"]
    now = dt.datetime.now().strftime("%Y-%m-%d %H:%M")
    brand = DATA.get("brand", "光量资本 PHOTON FUND")
    P = [f"""<!doctype html><html lang="zh-CN"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<meta name="robots" content="noindex,nofollow">
<title>{esc(DATA['title'])}</title><style>{CSS}</style></head><body>
<div class="mast"><div class="wrap"><div class="brand">{esc(brand)}</div>
<h1>{esc(DATA['title'])}</h1>
<p>行情截至 {asof} 美股收盘 · 每个交易日收盘后更新 · 内部参考，不构成投资建议</p></div></div>
<nav class="chips"><div class="wrap">"""]
    for s in DATA["stocks"]:
        P.append(f'<a href="#{esc(s["ticker"])}">{esc(s["ticker"])}</a>')
    P.append('</div></nav><div class="wrap">')

    P.append('<div class="sec">今日异动</div>')
    if today_alerts:
        P.append('<div class="card alertbox"><ul>')
        for t, items in today_alerts.items():
            P.append(f"<li><b>{esc(t)}</b>：{esc('；'.join(items))}</li>")
        P.append("</ul></div>")
    else:
        P.append('<div class="card"><p class="empty">今天没有股票触发异动规则。</p></div>')

    P.append('<div class="sec">行情一览</div><div class="card scroll"><table class="ov"><tr><th>股票</th><th>收盘价</th><th>当日</th><th>5 日</th><th>1 个月</th><th>3 个月</th><th>距一年高点</th></tr>')
    for s in DATA["stocks"]:
        m = ms[s["ticker"]]
        P.append(f"<tr><td><a href='#{esc(s['ticker'])}'>{esc(s['ticker'])}</a></td><td>{m['price']:.2f}</td><td>{fmt(m['d1'])}</td><td>{fmt(m['d5'])}</td><td>{fmt(m['m1'])}</td><td>{fmt(m['m3'])}</td><td>{fmt(m['from_high'])}</td></tr>")
    P.append(f"<tr class='bench'><td>标普 500</td><td>{bench['price']:.0f}</td><td>{fmt(bench['d1'])}</td><td>{fmt(bench['d5'])}</td><td>{fmt(bench['m1'])}</td><td>{fmt(bench['m3'])}</td><td>{fmt(bench['from_high'])}</td></tr></table></div>")

    P.append('<div class="sec">个股</div>')
    chart_data = {}
    for s in DATA["stocks"]:
        t = s["ticker"]
        m = ms[t]
        chart_data[t] = dict(m["series"], n=[{"date": n["date"], "text": n["text"][:46] + ("…" if len(n["text"]) > 46 else "")} for n in s["news"]])
        P.append(f'<div class="card stock" id="{esc(t)}"><div class="head"><h3>{esc(t)}<small>{esc(s["name"])}</small></h3>'
                 f'<div class="px">{m["price"]:.2f}{fmt(m["d1"])}</div></div>'
                 f'<p class="meta"><span class="tag">{esc(s["layer"])}</span>{esc(s["why"])}</p>')
        P.append(f'<div class="kpis"><div class="kpi"><b>{fmt(m["d5"])}</b><i>5 日</i></div><div class="kpi"><b>{fmt(m["m1"])}</b><i>1 个月</i></div>'
                 f'<div class="kpi"><b>{fmt(m["from_high"])}</b><i>距一年高点</i></div><div class="kpi"><b>{m["vol_ratio"]:.1f} 倍</b><i>成交量 / 20 日均量</i></div></div>')
        P.append('<div class="chartbar"><div class="legend"><span><i class="lg-line"></i>收盘价（美元）</span><span><i class="lg-ma"></i>50 日均线</span><span><i class="lg-news"></i>有重要新闻</span></div>'
                 '<div class="seg" role="group" aria-label="时间范围"><button data-r="m1" aria-pressed="false">1 个月</button><button data-r="m3" aria-pressed="true">3 个月</button><button data-r="y1" aria-pressed="false">1 年</button></div></div>'
                 f'<div class="chart" data-t="{esc(t)}"><svg role="img" aria-label="{esc(t)} 股价走势"></svg><div class="tip"></div></div><div class="rangeinfo"></div>')
        th = s.get("thesis")
        if th:
            P.append(f'<h4>基本判断</h4><div class="view">{esc(th["view"])}</div><div class="two">'
                     '<div class="box dr"><h5>近期驱动点</h5><ul>' + "".join(f"<li>{esc(x)}</li>" for x in th["drivers"]) + '</ul></div>'
                     '<div class="box rk"><h5>近期风险点</h5><ul>' + "".join(f"<li>{esc(x)}</li>" for x in th["risks"]) + '</ul></div></div>'
                     '<p class="note">初步判断，根据下方公告整理，供团队讨论和修改。</p>')
        P.append("<h4>近期重要新闻</h4><ul class='news'>")
        for n in s["news"]:
            P.append(f"<li><span class='d'>{esc(n['date'][5:].replace('-', '/'))}</span><span>{esc(n['text'])} <a href='{esc(n['url'])}' target='_blank' rel='noopener'>原文</a></span></li>")
        P.append("</ul><h4>接下来的时间点</h4><ul class='events'>")
        for e in s["events"]:
            est = "" if e.get("confirmed") else "<span class='est'>预计</span>"
            P.append(f"<li><span class='d'>{esc(e['when'])}</span><span>{esc(e['text'])}{est}</span></li>")
        P.append("</ul><h4>同事看法与回检</h4>")
        if s["views"]:
            P.append("<div class='scroll'><table class='views'><tr><th>日期</th><th>同事</th><th>看法</th><th>怎么验证</th><th>到期</th><th>结果</th></tr>")
            for v in s["views"]:
                P.append("<tr>" + "".join(f"<td>{esc(v.get(k, ''))}</td>" for k in ("date", "who", "view", "check", "due", "result")) + "</tr>")
            P.append("</table></div>")
        else:
            P.append("<p class='empty'>还没有同事填写。</p>")
        if DATA.get("form_url"):
            P.append(f"<a class='btn' href='{esc(DATA['form_url'])}' target='_blank' rel='noopener'>写下我对 {esc(t)} 的看法</a>")
        P.append("</div>")

    P.append('<div class="sec">近期异动记录</div><div class="card log">')
    recent = sorted(alerts_log, key=lambda a: a["date"], reverse=True)[:30]
    if recent:
        P.append("<ul>" + "".join(f"<li><b>{esc(a['date'][5:].replace('-', '/'))} {esc(a['ticker'])}</b>：{esc(a['text'])}</li>" for a in recent) + "</ul>")
    else:
        P.append("<p class='empty'>暂无记录。</p>")
    P.append(f"""</div><div class="sec">异动规则</div><div class="card rules"><ul>
<li>单日涨跌幅达到 {RULES['day_move_pct']}%</li>
<li>5 个交易日累计涨跌幅达到 {RULES['five_day_move_pct']}%</li>
<li>成交量达到 20 日均量的 {RULES['volume_ratio']} 倍</li>
<li>股价站上或跌破 {RULES['ma_cross_days']} 日均线</li></ul></div>
<footer>光量资本 Photon Fund · 内部参考，不构成投资建议<br>行情来自 Yahoo Finance · 新闻来自公司公告 · 页面生成于 {now}（美西时间）</footer>
</div><script>var CH={json.dumps(chart_data, ensure_ascii=False, separators=(',', ':'))};{JS}</script></body></html>""")
    return "\n".join(P)


def main():
    close, vol = fetch()
    ms = {t: metrics(close, vol, t) for t in TICKERS}
    bench = metrics(close, vol, BENCH)
    log = json.loads(ALERTS_FILE.read_text(encoding="utf-8")) if ALERTS_FILE.exists() else []
    seen = {(a["date"], a["ticker"], a["text"]) for a in log}
    today = {}
    for t in TICKERS:
        items = check_alerts(t, ms[t])
        if items:
            today[t] = items
        for it in items:
            if (ms[t]["date"], t, it) not in seen:
                log.append({"date": ms[t]["date"], "ticker": t, "text": it})
    ALERTS_FILE.write_text(json.dumps(log, ensure_ascii=False, indent=1), encoding="utf-8")
    (HERE / "index.html").write_text(render(ms, bench, log, today), encoding="utf-8")
    sys.stdout.reconfigure(encoding="utf-8")
    print("asof", bench["date"])
    for t, items in today.items():
        print("ALERT", t, "；".join(items))
    if not today:
        print("no alerts")


if __name__ == "__main__":
    main()
