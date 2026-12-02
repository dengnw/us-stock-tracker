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
    return df


def metrics(df, t):
    c = df["Close"][t].dropna()
    v = df["Volume"][t].dropna()
    ma20 = c.rolling(20).mean()
    N = min(252, len(c))
    r2 = lambda ser: [None if x != x else round(float(x), 2) for x in ser.iloc[-N:]]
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
            "o": r2(df["Open"][t].dropna()), "h": r2(df["High"][t].dropna()), "l": r2(df["Low"][t].dropna()),
            "c": r2(c), "v": [int(x) for x in v.iloc[-N:]], "m20": r2(ma20), "m50": r2(ma),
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
.wrap{max-width:1040px;margin:0 auto;padding:0 14px}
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
.chart .ec{width:100%;height:400px}
.cols{display:grid;grid-template-columns:1fr 1fr;gap:0 28px}
.cols>div{min-width:0}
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
@media(max-width:760px){.cols{grid-template-columns:1fr}}
@media(max-width:600px){.chart .ec{height:340px}.two{grid-template-columns:1fr}.kpis{grid-template-columns:repeat(2,1fr)}.head h3{font-size:22px}.px{font-size:24px}ul.events li{grid-template-columns:1fr;gap:0}}
"""

JS = r"""
(function(){
if(!window.echarts)return;
var UP='#c0392b',DN='#1e8a4c',NAVY='#17233b',RANGES={m1:22,m3:64,y1:9999},NAMES={m1:'近 1 个月',m3:'近 3 个月',y1:'近 1 年'},charts=[];
function fp(v){return v==null?'—':v>=1000?v.toFixed(0):v.toFixed(2)}
function fv(v){return v>=1e8?(v/1e8).toFixed(2)+' 亿股':(v/1e4).toFixed(0)+' 万股'}
[].forEach.call(document.querySelectorAll('.chart'),function(box){
  var S=CH[box.dataset.t],n=S.d.length,k=[],vol=[],marks=[],newsAt={},i;
  for(i=0;i<n;i++){k.push([S.o[i],S.c[i],S.l[i],S.h[i]]);vol.push({value:S.v[i],itemStyle:{color:S.c[i]>=S.o[i]?UP:DN,opacity:.5}})}
  S.n.forEach(function(x){for(var i=0;i<n;i++){if(S.d[i]>=x.date){(newsAt[i]=newsAt[i]||[]).push(x.text);break}}});
  Object.keys(newsAt).forEach(function(i){marks.push({coord:[S.d[i],S.h[i]]})});
  var ch=echarts.init(box.querySelector('.ec')),info=box.parentNode.querySelector('.rangeinfo');
  var ax={lineStyle:{color:'#cfd5df'}},lab={color:'#6b7585',fontSize:11};
  ch.setOption({animation:false,textStyle:{fontFamily:'"PingFang SC","Microsoft YaHei",sans-serif'},
    legend:{top:0,left:0,itemWidth:16,itemHeight:8,itemGap:14,textStyle:{color:'#6b7585',fontSize:12},data:['日K','20日均线','50日均线']},
    axisPointer:{link:[{xAxisIndex:'all'}],label:{backgroundColor:NAVY}},
    tooltip:{trigger:'axis',axisPointer:{type:'cross',lineStyle:{color:'#8a93a3'}},backgroundColor:'rgba(23,35,59,.96)',borderWidth:0,padding:[8,11],confine:true,textStyle:{color:'#fff',fontSize:12},
      formatter:function(ps){var i=ps[0].dataIndex,pc=i?S.c[i-1]:S.o[i],dc=(S.c[i]/pc-1)*100,col=dc>=0?'#ff9c8f':'#8fdcab';
        var h='<b style="font-size:13px">'+S.d[i]+'</b><br>收盘 <b>'+fp(S.c[i])+'</b> <span style="color:'+col+'">'+(dc>=0?'+':'')+dc.toFixed(2)+'%</span><br>开 '+fp(S.o[i])+'　高 '+fp(S.h[i])+'　低 '+fp(S.l[i])+'<br>成交量 '+fv(S.v[i])+'<br>20 日均线 '+fp(S.m20[i])+'　50 日均线 '+fp(S.m50[i]);
        if(newsAt[i])h+='<div style="color:#f0d488;margin-top:5px;max-width:260px;white-space:normal">'+newsAt[i].join('<br>')+'</div>';return h}},
    grid:[{left:10,right:60,top:32,height:'58%'},{left:10,right:60,top:'75%',height:'15%'}],
    xAxis:[{type:'category',data:S.d,axisLine:ax,axisTick:{show:false},axisLabel:{show:false},axisPointer:{label:{show:false}}},
           {type:'category',gridIndex:1,data:S.d,axisLine:ax,axisTick:{show:false},axisLabel:Object.assign({formatter:function(v){return v.slice(5).replace('-','/')}},lab)}],
    yAxis:[{scale:true,position:'right',axisLine:{show:false},axisTick:{show:false},axisLabel:lab,splitLine:{lineStyle:{color:'#eceff4'}}},
           {scale:true,gridIndex:1,position:'right',splitNumber:2,axisLine:{show:false},axisTick:{show:false},splitLine:{show:false},axisPointer:{label:{show:false}},axisLabel:Object.assign({},lab,{fontSize:10,formatter:function(v){return v>=1e8?(v/1e8).toFixed(1)+'亿':(v/1e4).toFixed(0)+'万'}})}],
    dataZoom:[{type:'inside',xAxisIndex:[0,1],startValue:Math.max(0,n-64),endValue:n-1}],
    series:[{name:'日K',type:'candlestick',data:k,itemStyle:{color:UP,color0:DN,borderColor:UP,borderColor0:DN},
        markPoint:{symbol:'circle',symbolSize:11,symbolOffset:[0,-11],silent:true,itemStyle:{color:'#d8ab3c',borderColor:'#fff',borderWidth:2},label:{show:false},data:marks},
        markLine:{symbol:'none',silent:true,lineStyle:{color:NAVY,type:'dashed',width:1},label:{position:'end',backgroundColor:NAVY,color:'#fff',padding:[3,5],borderRadius:3,fontWeight:700,formatter:function(){return fp(S.c[n-1])}},data:[{yAxis:S.c[n-1]}]}},
      {name:'20日均线',type:'line',data:S.m20,showSymbol:false,smooth:true,lineStyle:{width:1.4,color:'#3d6db5'},itemStyle:{color:'#3d6db5'}},
      {name:'50日均线',type:'line',data:S.m50,showSymbol:false,smooth:true,lineStyle:{width:1.4,color:'#9a7bb5'},itemStyle:{color:'#9a7bb5'}},
      {name:'成交量',type:'bar',xAxisIndex:1,yAxisIndex:1,data:vol,barWidth:'60%'}]});
  function setRange(r){var a=Math.max(0,n-RANGES[r]),hi=a,lo=a,i;
    ch.dispatchAction({type:'dataZoom',startValue:a,endValue:n-1});
    for(i=a;i<n;i++){if(S.h[i]>S.h[hi])hi=i;if(S.l[i]<S.l[lo])lo=i}
    var chg=(S.c[n-1]/S.c[a]-1)*100;
    info.innerHTML=NAMES[r]+'涨跌 <span class="'+(chg>=0?'up':'down')+'">'+(chg>=0?'+':'')+chg.toFixed(1)+'%</span> · 最高 '+fp(S.h[hi])+'（'+S.d[hi].slice(5).replace('-','/')+'）· 最低 '+fp(S.l[lo])+'（'+S.d[lo].slice(5).replace('-','/')+'）'}
  setRange('m3');charts.push(ch);
  [].forEach.call(box.parentNode.querySelectorAll('.seg button'),function(btn){btn.onclick=function(){
    [].forEach.call(btn.parentNode.children,function(x){x.setAttribute('aria-pressed',x===btn)});setRange(btn.dataset.r)}});
});
var t;window.addEventListener('resize',function(){clearTimeout(t);t=setTimeout(function(){charts.forEach(function(c){c.resize()})},150)});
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
        P.append('<div class="chartbar"><div class="legend"><span>日 K 线（美元，红涨绿跌）</span><span><i class="lg-news"></i>有重要新闻的交易日</span></div>'
                 '<div class="seg" role="group" aria-label="时间范围"><button data-r="m1" aria-pressed="false">1 个月</button><button data-r="m3" aria-pressed="true">3 个月</button><button data-r="y1" aria-pressed="false">1 年</button></div></div>'
                 f'<div class="chart" data-t="{esc(t)}"><div class="ec" role="img" aria-label="{esc(t)} 日 K 线图"></div></div><div class="rangeinfo"></div>')
        th = s.get("thesis")
        if th:
            P.append(f'<h4>基本判断</h4><div class="view">{esc(th["view"])}</div><div class="two">'
                     '<div class="box dr"><h5>近期驱动点</h5><ul>' + "".join(f"<li>{esc(x)}</li>" for x in th["drivers"]) + '</ul></div>'
                     '<div class="box rk"><h5>近期风险点</h5><ul>' + "".join(f"<li>{esc(x)}</li>" for x in th["risks"]) + '</ul></div></div>'
                     '<p class="note">初步判断，根据下方公告整理，供团队讨论和修改。</p>')
        P.append("<div class='cols'><div><h4>近期重要新闻</h4><ul class='news'>")
        for n in s["news"]:
            P.append(f"<li><span class='d'>{esc(n['date'][5:].replace('-', '/'))}</span><span>{esc(n['text'])} <a href='{esc(n['url'])}' target='_blank' rel='noopener'>原文</a></span></li>")
        P.append("</ul></div><div><h4>接下来的时间点</h4><ul class='events'>")
        for e in s["events"]:
            est = "" if e.get("confirmed") else "<span class='est'>预计</span>"
            P.append(f"<li><span class='d'>{esc(e['when'])}</span><span>{esc(e['text'])}{est}</span></li>")
        P.append("</ul></div></div><h4>同事看法与回检</h4>")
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
</div><script src="echarts.min.js"></script><script>var CH={json.dumps(chart_data, ensure_ascii=False, separators=(',', ':'))};{JS}</script></body></html>""")
    return "\n".join(P)


def main():
    df = fetch()
    ms = {t: metrics(df, t) for t in TICKERS}
    bench = metrics(df, BENCH)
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
