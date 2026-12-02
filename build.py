# -*- coding: utf-8 -*-
"""光量美股跟踪页生成器。
每天收盘后运行一次：拉行情 -> 按规则判断异动 -> 生成 index.html。
新闻、时间点、同事看法都在 data.json 里维护；异动记录累积在 alerts.json。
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
    df = yf.download(TICKERS + [BENCH], period="1y", auto_adjust=True, progress=False)
    return df["Close"], df["Volume"]


def metrics(close, vol, t):
    c = close[t].dropna()
    v = vol[t].dropna()
    last, prev = c.iloc[-1], c.iloc[-2]
    ma = c.rolling(RULES["ma_cross_days"]).mean()
    v20 = v.iloc[-21:-1].mean()
    return {
        "date": c.index[-1].strftime("%Y-%m-%d"),
        "price": float(last),
        "d1": pct(last, prev),
        "d5": pct(last, c.iloc[-6]),
        "m1": pct(last, c.iloc[-22]),
        "m3": pct(last, c.iloc[-64]) if len(c) > 64 else None,
        "from_high": pct(last, c.max()),
        "vol_ratio": float(v.iloc[-1] / v20) if v20 else 0.0,
        "ma": float(ma.iloc[-1]),
        "above_ma": bool(last > ma.iloc[-1]),
        "was_above_ma": bool(prev > ma.iloc[-2]),
        "spark": [float(x) for x in c.iloc[-64:]],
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


def spark_svg(vals, up):
    w, h = 300, 56
    lo, hi = min(vals), max(vals)
    rng = (hi - lo) or 1
    pts = " ".join(f"{i * w / (len(vals) - 1):.1f},{h - 4 - (v - lo) / rng * (h - 8):.1f}" for i, v in enumerate(vals))
    color = "#c0392b" if up else "#1e8449"
    return (f'<svg viewBox="0 0 {w} {h}" preserveAspectRatio="none" class="spark" role="img" '
            f'aria-label="近 3 个月股价走势"><polyline points="{pts}" fill="none" stroke="{color}" stroke-width="1.8"/></svg>')


def fmt(x):
    if x is None:
        return "—"
    cls = "up" if x > 0 else "down" if x < 0 else ""
    return f'<span class="{cls}">{x:+.1f}%</span>'


def esc(s):
    return html.escape(str(s), quote=True)


def render(ms, bench, alerts_log, today_alerts):
    asof = bench["date"]
    now = dt.datetime.now().strftime("%Y-%m-%d %H:%M")
    P = []
    P.append(f"""<!doctype html><html lang="zh-CN"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<meta name="robots" content="noindex,nofollow">
<title>{esc(DATA['title'])}</title>
<style>
:root{{--ink:#1c2430;--mute:#6b7685;--line:#e3e7ec;--bg:#f5f6f8;--card:#fff;--navy:#16324f;--up:#c0392b;--down:#1e8449;--warn:#fff4e0;--warnline:#e0a030}}
*{{box-sizing:border-box}}
body{{margin:0;background:var(--bg);color:var(--ink);font:16px/1.65 -apple-system,"PingFang SC","Microsoft YaHei",sans-serif}}
.wrap{{max-width:860px;margin:0 auto;padding:16px}}
header{{background:var(--navy);color:#fff;padding:20px 16px}}
header h1{{margin:0;font-size:22px}}
header p{{margin:6px 0 0;font-size:13px;opacity:.8}}
h2{{font-size:17px;margin:26px 0 10px}}
.card{{background:var(--card);border:1px solid var(--line);border-radius:10px;padding:16px;margin-bottom:16px}}
.alertbox{{background:var(--warn);border-color:var(--warnline)}}
.alertbox ul,.log ul{{margin:0;padding-left:20px}}
.overview{{width:100%;border-collapse:collapse;font-size:15px}}
.overview th,.overview td{{padding:8px 6px;text-align:right;border-bottom:1px solid var(--line);white-space:nowrap;font-variant-numeric:tabular-nums}}
.overview th:first-child,.overview td:first-child{{text-align:left}}
.overview th{{font-weight:600;color:var(--mute);font-size:13px}}
.scroll{{overflow-x:auto}}
.up{{color:var(--up)}}.down{{color:var(--down)}}
.head{{display:flex;justify-content:space-between;align-items:baseline;flex-wrap:wrap;gap:6px}}
.head h3{{margin:0;font-size:20px}}
.head h3 small{{font-size:14px;color:var(--mute);font-weight:400;margin-left:6px}}
.px{{font-size:20px;font-weight:600;font-variant-numeric:tabular-nums}}
.tag{{display:inline-block;font-size:12px;color:var(--navy);background:#e8eef5;border-radius:4px;padding:1px 8px}}
.why{{color:var(--mute);font-size:14px;margin:6px 0 0}}
.spark{{width:100%;height:56px;display:block;margin:10px 0 2px}}
.stats{{display:flex;flex-wrap:wrap;gap:4px 18px;font-size:14px;color:var(--mute)}}
h4{{font-size:15px;margin:18px 0 6px;color:var(--navy)}}
.news,.events{{list-style:none;margin:0;padding:0}}
.news li,.events li{{padding:8px 0;border-top:1px solid var(--line);font-size:15px}}
.news li:first-child,.events li:first-child{{border-top:0}}
.d{{color:var(--mute);font-size:13px;margin-right:6px;white-space:nowrap}}
.est{{font-size:12px;color:#8a6d1a;background:#fbf1d6;border-radius:4px;padding:0 6px;margin-left:4px}}
a{{color:#1f5fa8}}
.views{{width:100%;border-collapse:collapse;font-size:14px}}
.views th,.views td{{padding:6px;border-bottom:1px solid var(--line);text-align:left;vertical-align:top}}
.views th{{color:var(--mute);font-weight:600;font-size:13px}}
.empty{{color:var(--mute);font-size:14px}}
footer{{color:var(--mute);font-size:12px;padding:10px 0 30px}}
</style></head><body>
<header><div class="wrap" style="padding:0 16px">
<h1>{esc(DATA['title'])}</h1>
<p>行情截至 {asof} 美股收盘 · 页面生成于 {now}（美西时间）· 内部参考，不构成投资建议</p>
</div></header><div class="wrap">""")

    # today's alerts
    P.append('<h2>今日异动</h2>')
    if today_alerts:
        P.append('<div class="card alertbox"><ul>')
        for t, items in today_alerts.items():
            P.append(f"<li><b>{esc(t)}</b>：{esc('；'.join(items))}</li>")
        P.append("</ul></div>")
    else:
        P.append('<div class="card"><span class="empty">今天没有股票触发异动规则。</span></div>')

    # overview
    P.append('<h2>行情一览</h2><div class="card scroll"><table class="overview"><tr><th>股票</th><th>收盘价</th><th>当日</th><th>5 日</th><th>1 个月</th><th>3 个月</th><th>距一年高点</th></tr>')
    for s in DATA["stocks"]:
        m = ms[s["ticker"]]
        P.append(f"<tr><td><a href='#{esc(s['ticker'])}'>{esc(s['ticker'])}</a></td><td>{m['price']:.2f}</td><td>{fmt(m['d1'])}</td><td>{fmt(m['d5'])}</td><td>{fmt(m['m1'])}</td><td>{fmt(m['m3'])}</td><td>{fmt(m['from_high'])}</td></tr>")
    P.append(f"<tr><td>标普 500</td><td>{bench['price']:.0f}</td><td>{fmt(bench['d1'])}</td><td>{fmt(bench['d5'])}</td><td>{fmt(bench['m1'])}</td><td>{fmt(bench['m3'])}</td><td>{fmt(bench['from_high'])}</td></tr>")
    P.append("</table></div>")

    # per stock
    P.append("<h2>个股</h2>")
    for s in DATA["stocks"]:
        t = s["ticker"]
        m = ms[t]
        P.append(f'<div class="card" id="{esc(t)}"><div class="head"><h3>{esc(t)}<small>{esc(s["name"])}</small></h3>'
                 f'<div class="px">{m["price"]:.2f} {fmt(m["d1"])}</div></div>'
                 f'<span class="tag">{esc(s["layer"])}</span><p class="why">{esc(s["why"])}</p>')
        P.append(spark_svg(m["spark"], m["spark"][-1] >= m["spark"][0]))
        P.append(f'<div class="stats"><span>近 3 个月走势</span><span>{RULES["ma_cross_days"]} 日均线 {m["ma"]:.2f}（现价在其{"上" if m["above_ma"] else "下"}方）</span><span>成交量为 20 日均量的 {m["vol_ratio"]:.1f} 倍</span></div>')
        P.append("<h4>近期重要新闻</h4><ul class='news'>")
        for n in s["news"]:
            P.append(f"<li><span class='d'>{esc(n['date'][5:])}</span>{esc(n['text'])} <a href='{esc(n['url'])}' target='_blank' rel='noopener'>原文</a></li>")
        P.append("</ul><h4>接下来的时间点</h4><ul class='events'>")
        for e in s["events"]:
            est = "" if e.get("confirmed") else "<span class='est'>预计</span>"
            P.append(f"<li><span class='d'>{esc(e['when'])}</span>{esc(e['text'])}{est}</li>")
        P.append("</ul><h4>同事看法与回检</h4>")
        if s["views"]:
            P.append("<div class='scroll'><table class='views'><tr><th>日期</th><th>同事</th><th>看法</th><th>怎么验证</th><th>到期</th><th>结果</th></tr>")
            for v in s["views"]:
                P.append("<tr>" + "".join(f"<td>{esc(v.get(k, ''))}</td>" for k in ("date", "who", "view", "check", "due", "result")) + "</tr>")
            P.append("</table></div>")
        else:
            P.append("<p class='empty'>还没有同事填写。</p>")
        if DATA.get("form_url"):
            P.append(f"<p><a href='{esc(DATA['form_url'])}' target='_blank' rel='noopener'>补充我的看法</a></p>")
        P.append("</div>")

    # alert log + rules
    P.append('<h2>近期异动记录</h2><div class="card log">')
    recent = sorted(alerts_log, key=lambda a: a["date"], reverse=True)[:30]
    if recent:
        P.append("<ul>" + "".join(f"<li><span class='d'>{esc(a['date'][5:])}</span><b>{esc(a['ticker'])}</b>：{esc(a['text'])}</li>" for a in recent) + "</ul>")
    else:
        P.append("<span class='empty'>暂无记录。</span>")
    P.append(f"""</div><h2>异动规则</h2><div class="card"><ul style="margin:0;padding-left:20px">
<li>单日涨跌幅达到 {RULES['day_move_pct']}%</li>
<li>5 个交易日累计涨跌幅达到 {RULES['five_day_move_pct']}%</li>
<li>成交量达到 20 日均量的 {RULES['volume_ratio']} 倍</li>
<li>股价站上或跌破 {RULES['ma_cross_days']} 日均线</li></ul></div>
<footer>光量资本 Photon Fund · 内部参考，不构成投资建议 · 行情来自 Yahoo Finance，新闻来自公司公告</footer>
</div></body></html>""")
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
            key = (ms[t]["date"], t, it)
            if key not in seen:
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
