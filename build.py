# -*- coding: utf-8 -*-
"""光量美股跟踪页生成器（第二版）。
每天收盘后运行一次：拉行情 -> 算信号强度和异动 -> 生成 index.html。
新闻、时间点、判断、会上看法、关注名单、日历都在 data.json 里维护；异动记录累积在 alerts.json。
用法: python build.py
"""
import json, html, sys, time, urllib.request, datetime as dt
from pathlib import Path
from zoneinfo import ZoneInfo
import yfinance as yf

HERE = Path(__file__).parent
DATA = json.loads((HERE / "data.json").read_text(encoding="utf-8"))
ALERTS_FILE = HERE / "alerts.json"
FILINGS_FILE = HERE / "filings.json"  # SEC 文件列表的缓存，脚本自动维护
ET = ZoneInfo("America/New_York")
PT = ZoneInfo("America/Los_Angeles")
RULES = DATA["rules"]
STOCKS = DATA["stocks"]
WATCH = DATA.get("watch", [])
INDICES = DATA.get("indices", [])
TICKERS = [s["ticker"] for s in STOCKS]
WTICKERS = [s["ticker"] for s in WATCH]
BENCH = "^GSPC"
DD_LINE = -30  # 距一年高点回撤达到这个幅度就标出来


def pct(a, b):
    return (a / b - 1) * 100 if b else 0.0


def fetch():
    allt = list(dict.fromkeys(TICKERS + WTICKERS + [i["ticker"] for i in INDICES] + [BENCH]))
    # Yahoo 偶尔限流或漏掉个别代码：重试几次，还不齐就报错退出，不生成残缺的页面
    missing = allt
    for attempt in range(4):
        if attempt:
            time.sleep(30 * attempt)
        try:
            df = yf.download(allt, period="2y", auto_adjust=True, progress=False)
        except Exception as e:
            print("download failed:", e, file=sys.stderr)
            continue
        missing = [t for t in allt if t not in df["Close"].columns or df["Close"][t].dropna().shape[0] < 6]  # 新上市的股票行数少，只要求够算 5 日涨跌
        if not missing:
            return df
        print("missing data for", missing, file=sys.stderr)
    sys.exit(f"行情没拉全（{missing}），本次不更新页面")


# ---- SEC 文件列表：每次运行自动抓取，只列文件类型、事项和原文链接，不做摘要 ----
SEC_UA = "us-stock-tracker/1.0 (scheduled dashboard build)"
SEC_FORMS = {"8-K", "10-Q", "10-K", "6-K", "20-F", "40-F"}
FORM_ZH = {"10-Q": "季度报告", "10-K": "年度报告", "20-F": "年度报告（外国发行人）", "40-F": "年度报告（外国发行人）",
           "6-K": "外国发行人报告", "8-K": "临时公告"}
ITEM_ZH = {"1.01": "签订重大协议", "1.02": "终止重大协议", "1.05": "重大网络安全事件", "2.01": "完成收购或出售资产",
           "2.02": "发布业绩", "2.03": "新增债务或表外安排", "2.04": "债务加速到期", "2.05": "重组或裁员", "2.06": "资产减值",
           "3.01": "收到退市或不合规通知", "3.02": "非公开发行股票", "3.03": "股东权利变更", "4.01": "更换审计师",
           "4.02": "以往财报不可再依赖", "5.01": "控制权变更", "5.02": "董事或高管变动", "5.03": "修改章程",
           "5.07": "股东大会投票结果", "7.01": "Reg FD 披露", "8.01": "其他事项"}
FILING_DAYS, FILING_MAX = 60, 6


def sec_get(url):
    req = urllib.request.Request(url, headers={"User-Agent": SEC_UA, "Accept-Encoding": "identity"})
    with urllib.request.urlopen(req, timeout=30) as r:
        return json.loads(r.read().decode("utf-8"))


def fetch_filings():
    """返回 {ticker: [{date, form, what, url}]}。某只抓不到就沿用上次缓存的，不影响页面生成。"""
    cache = json.loads(FILINGS_FILE.read_text(encoding="utf-8")) if FILINGS_FILE.exists() else {}
    ciks, items = cache.get("ciks", {}), cache.get("items", {})
    try:
        if any(t not in ciks for t in TICKERS):
            for row in sec_get("https://www.sec.gov/files/company_tickers.json").values():
                if row["ticker"] in TICKERS:
                    ciks[row["ticker"]] = int(row["cik_str"])
    except Exception as e:
        print("SEC ticker map failed:", e, file=sys.stderr)
    cutoff = (dt.datetime.now(ET).date() - dt.timedelta(days=FILING_DAYS)).isoformat()
    ok = 0
    for t in TICKERS:
        if t not in ciks:
            continue
        try:
            r = sec_get(f"https://data.sec.gov/submissions/CIK{ciks[t]:010d}.json")["filings"]["recent"]
        except Exception as e:
            print("SEC filings failed:", t, e, file=sys.stderr)
            continue
        rows = []
        for i, form in enumerate(r["form"]):
            if form not in SEC_FORMS or r["filingDate"][i] < cutoff:
                continue
            codes = [c.strip() for c in (r["items"][i] or "").split(",") if c.strip() and c.strip() != "9.01"]
            what = "、".join(ITEM_ZH.get(c, f"Item {c}") for c in codes) or FORM_ZH.get(form, "")
            rows.append({"date": r["filingDate"][i], "form": form, "what": what,
                         "url": f"https://www.sec.gov/Archives/edgar/data/{ciks[t]}/{r['accessionNumber'][i].replace('-', '')}/{r['primaryDocument'][i]}"})
            if len(rows) >= FILING_MAX:
                break
        items[t] = rows
        ok += 1
        time.sleep(0.3)
    checked = dt.datetime.now(ET).strftime("%Y-%m-%d") if ok == len(TICKERS) else cache.get("checked", "")
    FILINGS_FILE.write_text(json.dumps({"checked": checked, "ciks": ciks, "items": items}, ensure_ascii=False, indent=1), encoding="utf-8")
    return items, checked


def metrics(df, t, base=None):
    c = df["Close"][t].dropna()
    v = df["Volume"][t].dropna()
    n = len(c)
    ma20 = c.rolling(20).mean()
    ma = c.rolling(RULES["ma_cross_days"]).mean()
    N = min(252, n)
    r2 = lambda ser: [None if x != x else round(float(x), 2) for x in ser.iloc[-N:]]
    last, prev = c.iloc[-1], c.iloc[-2]
    back = lambda k: pct(last, c.iloc[-k - 1]) if n > k else None
    v20 = v.iloc[-21:-1].mean() if len(v) > 21 else 0
    yr = c.iloc[-252:]
    has_ma = n >= RULES["ma_cross_days"] + 1
    m = {
        "date": c.index[-1].strftime("%Y-%m-%d"),
        "price": float(last), "prev": float(prev),
        "d1": pct(last, prev), "d5": back(5), "m1": back(21), "m3": back(63),
        "from_high": pct(last, yr.max()),
        "high_date": yr.idxmax().strftime("%m/%d"),
        "vol_ratio": float(v.iloc[-1] / v20) if v20 else None,
        "ma20": float(ma20.iloc[-1]) if n >= 20 else None,
        "ma": float(ma.iloc[-1]) if has_ma else None,
        "above_ma": bool(last > ma.iloc[-1]) if has_ma else None,
        "was_above_ma": bool(prev > ma.iloc[-2]) if has_ma else None,
        "since": None, "since_date": None,
        "series": {
            "d": [x.strftime("%Y-%m-%d") for x in yr.index],
            "o": r2(df["Open"][t].dropna()), "h": r2(df["High"][t].dropna()), "l": r2(df["Low"][t].dropna()),
            "c": r2(c), "v": [int(x) for x in v.iloc[-N:]], "m20": r2(ma20), "m50": r2(ma),
        },
    }
    if base:
        seg = c[c.index >= base]
        if len(seg):
            m["since"] = pct(last, seg.iloc[0])
            m["since_date"] = seg.index[0].strftime("%Y-%m-%d")
    return m


def add_relative(m, df):
    """相对标普：1 个月、入池以来。"""
    b = df["Close"][BENCH].dropna()
    m["m1_rel"] = m["m1"] - pct(b.iloc[-1], b.iloc[-22]) if m["m1"] is not None else None
    m["since_rel"] = None
    if m["since"] is not None:
        seg = b[b.index >= m["since_date"]]
        if len(seg):
            m["since_rel"] = m["since"] - pct(b.iloc[-1], seg.iloc[0])


def check_alerts(t, m):
    out = []
    if abs(m["d1"]) >= RULES["day_move_pct"]:
        out.append(f"单日{'涨' if m['d1'] > 0 else '跌'} {abs(m['d1']):.1f}%")
    if m["d5"] is not None and abs(m["d5"]) >= RULES["five_day_move_pct"]:
        out.append(f"5 个交易日累计{'涨' if m['d5'] > 0 else '跌'} {abs(m['d5']):.1f}%")
    if m["vol_ratio"] and m["vol_ratio"] >= RULES["volume_ratio"]:
        out.append(f"成交量是 20 日均量的 {m['vol_ratio']:.1f} 倍")
    if m["above_ma"] is not None and m["above_ma"] != m["was_above_ma"]:
        out.append(f"{'站上' if m['above_ma'] else '跌破'} {RULES['ma_cross_days']} 日均线（{m['ma']:.2f}）")
    return out


def signal(m, event=None):
    """中期（1–30 天）信号强度：5 项各 0–2 分，合计 0–10。只用行情和已登记的事件，规则固定，不含主观预测。"""
    parts = []
    if m["ma"] is None or m["ma20"] is None:
        parts.append(("趋势", 1, "上市时间太短，均线还算不出来，按中性计"))
    else:
        a, b = m["price"] > m["ma"], m["ma20"] > m["ma"]
        parts.append(("趋势", int(a) + int(b), f"股价在 50 日均线{'上' if a else '下'}方，20 日均线在 50 日均线{'上' if b else '下'}方"))
    r = m.get("m1_rel")
    if r is None:
        parts.append(("相对强弱", 1, "不满 1 个月，按中性计"))
    else:
        parts.append(("相对强弱", 2 if r > 5 else 0 if r < -5 else 1, f"近 1 个月比标普 500 {'多涨' if r >= 0 else '少涨'} {abs(r):.1f} 个点"))
    fh = m["from_high"]
    parts.append(("位置", 2 if fh > -20 else 1 if fh > -40 else 0, f"距一年高点 {fh:.0f}%"))
    d5 = m["d5"]
    if d5 is None:
        parts.append(("短线动量", 1, "不满 5 个交易日，按中性计"))
    else:
        parts.append(("短线动量", 2 if d5 > 3 else 0 if d5 < -3 else 1, f"近 5 个交易日 {d5:+.1f}%"))
    if event:
        parts.append(("事件", int(event["score"]), event["why"]))
    else:
        parts.append(("事件", 1, "还没有登记这只股票的事件，按中性计"))
    return sum(p[1] for p in parts), parts


def short_term(m):
    """短期（1–5 天）盘面状态。"""
    if m["ma20"] is None or m["d5"] is None:
        return "数据不足", "上市时间太短"
    up, pos = m["d5"] > 0, m["price"] > m["ma20"]
    lab = "偏强" if up and pos else "偏弱" if (not up and not pos) else "震荡"
    txt = f"5 日 {m['d5']:+.1f}%，股价在 20 日均线{'上' if pos else '下'}方"
    if m["vol_ratio"]:
        txt += f"，成交量是 20 日均量的 {m['vol_ratio']:.1f} 倍"
    return lab, txt


def fmt(x, digits=1):
    if x is None:
        return "—"
    cls = "up" if x > 0 else "down" if x < 0 else ""
    return f'<span class="{cls}">{x:+.{digits}f}%</span>'


def fpx(x):
    return f"{x:,.0f}" if x >= 1000 else f"{x:.2f}"


def num(x):
    return "" if x is None else f"{x:.2f}"


def esc(s):
    return html.escape(str(s), quote=True)


def src_label(url):
    return "SEC 文件" if "sec.gov" in url else "公司公告"


def md(d):
    return d[5:].replace("-", "/")


def sig_bar(n):
    cls = "hi" if n >= 7 else "lo" if n <= 3 else "mid"
    return f'<span class="sig {cls}" title="信号强度 {n} / 10"><b>{n}</b><i><u style="width:{n * 10}%"></u></i></span>'


def status_cls(s):
    return "st-ok" if s.startswith("对") else "st-bad" if s.startswith("错") else "st-part" if s.startswith("部分") else "st-wait"


def views_table(rows):
    out = ["<div class='scroll'><table class='views'><tr><th>会议</th><th>会上的判断</th><th>怎么验证</th><th>到期</th><th>目前的事实</th><th>状态</th></tr>"]
    for v in rows:
        out.append(f"<tr><td class='nw'>{esc(v['date'])}</td><td>{esc(v['view'])}</td><td>{esc(v['check'])}</td><td class='nw'>{esc(v['due'])}</td>"
                   f"<td>{esc(v['result'])}</td><td class='nw'><span class='st {status_cls(v['status'])}'>{esc(v['status'])}</span></td></tr>")
    out.append("</table></div>")
    return "".join(out)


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
h4 small.auto{font-size:12px;font-weight:400;color:var(--mute);margin-left:8px}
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
.ver{display:inline-block;font-size:12px;font-weight:700;color:var(--navy);background:var(--gold);border-radius:3px;padding:0 8px;margin-left:10px;vertical-align:3px;letter-spacing:.04em}
.sub{font-size:13px;color:var(--mute);margin:-6px 0 10px}
.brief{border-left:4px solid var(--gold)}
.brief ul{margin:0;padding-left:20px}
.brief li{margin:5px 0}
.tiles{display:grid;grid-template-columns:repeat(6,1fr);gap:8px;margin-bottom:16px}
.tile{background:var(--card);border:1px solid var(--line);border-radius:4px;padding:9px 10px;min-width:0}
.tile i{display:block;font-style:normal;font-size:12px;color:var(--mute);white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
.tile b{display:block;font-size:19px;font-variant-numeric:tabular-nums;line-height:1.35}
.tile span{font-size:13px;font-variant-numeric:tabular-nums}
.tile em{display:block;font-style:normal;font-size:12px;color:var(--mute)}
.ov th[data-k]{cursor:pointer;user-select:none}
.ov th[data-k]:hover{color:var(--navy)}
.ov th.sorted::after{content:" ▾";color:var(--gold)}
.ov th.sorted.asc::after{content:" ▴"}
.ov td:first-child,.ov th:first-child{position:sticky;left:0;background:var(--card);z-index:1}
.ov th:first-child{background:var(--soft)}
.ov td small{display:block;font-size:11px;color:var(--mute);font-weight:400;line-height:1.2}
.ov tr.grp td{background:var(--soft);color:var(--mute);font-size:12px;font-weight:700;text-align:left;padding:4px 8px;position:static}
.dd{display:inline-block;font-size:11px;color:#8a1f1f;background:#fbe9e7;border-radius:3px;padding:0 5px;margin-left:5px}
.sig{display:inline-flex;align-items:center;gap:6px;vertical-align:middle}
.sig b{font-size:15px;min-width:16px;text-align:right;font-variant-numeric:tabular-nums}
.sig i{display:inline-block;width:46px;height:6px;background:#e3e7ee;border-radius:3px;overflow:hidden}
.sig u{display:block;height:100%;background:#8a93a3}
.sig.hi u{background:var(--up)}.sig.lo u{background:var(--down)}
.cal{list-style:none;margin:0;padding:0}
.cal li{display:grid;grid-template-columns:108px 52px 1fr;gap:8px;padding:8px 0;border-top:1px solid var(--line);font-size:15px;align-items:baseline}
.cal li:first-child{border-top:0}
.cal .when{white-space:nowrap;font-weight:700;color:var(--navy);font-variant-numeric:tabular-nums}
.ctag{font-size:11px;font-weight:600;border-radius:3px;padding:0 6px;text-align:center;background:#e9eef6;color:var(--navy);white-space:nowrap}
.ctag.t-macro{background:#fbf1d6;color:#7a5e12}.ctag.t-check{background:#e7f1ea;color:#1e6a3c}
.hz{display:grid;grid-template-columns:repeat(3,1fr);gap:8px;margin:14px 0 4px}
.hzb{border:1px solid var(--line);border-radius:3px;padding:9px 11px;min-width:0}
.hzb h5{margin:0 0 3px;font-size:12px;color:var(--mute);font-weight:600}
.hzb .big{font-size:17px;font-weight:800;color:var(--navy);display:flex;align-items:center;gap:8px}
.hzb p{margin:3px 0 0;font-size:13px;color:#4a5361;line-height:1.55}
.hzb details{margin-top:5px;font-size:13px}
.hzb summary{cursor:pointer;color:#1f5fa8}
.hzb ol{margin:6px 0 0;padding-left:0;list-style:none}
.hzb ol li{display:grid;grid-template-columns:62px 30px 1fr;gap:4px;padding:3px 0;border-top:1px dashed var(--line);color:#4a5361}
.hzb ol li b{color:var(--navy)}
.st{display:inline-block;font-size:12px;font-weight:600;border-radius:3px;padding:0 7px}
.st-ok{background:#e7f1ea;color:#1e6a3c}.st-bad{background:#fbe9e7;color:#8a1f1f}.st-part{background:#fbf1d6;color:#7a5e12}.st-wait{background:#e9eef6;color:#33415c}
.nw{white-space:nowrap}
.src{font-size:11px;color:var(--mute);border:1px solid var(--line);border-radius:3px;padding:0 5px;margin-left:4px;white-space:nowrap}
.since{font-size:13px;color:var(--mute);margin:6px 0 0}
details.fold>summary{cursor:pointer;font-weight:700;color:var(--navy)}
details.fold ul{margin:8px 0 0;padding-left:20px;font-size:14.5px}
@media(max-width:760px){.tiles{grid-template-columns:repeat(3,1fr)}.hz{grid-template-columns:1fr}}
@media(max-width:600px){.cal li{grid-template-columns:92px 46px 1fr;font-size:14px}.cal .when{white-space:normal}.views{min-width:720px}}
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
(function(){
var tb=document.getElementById('ov');if(!tb)return;
[].forEach.call(tb.querySelectorAll('th[data-k]'),function(th){th.onclick=function(){
  var k=th.dataset.k,asc=th.classList.contains('sorted')&&!th.classList.contains('asc');
  [].forEach.call(tb.querySelectorAll('th'),function(x){x.classList.remove('sorted','asc')});
  th.classList.add('sorted');if(asc)th.classList.add('asc');
  var body=tb.tBodies[0],rows=[].filter.call(body.rows,function(r){return r.dataset.t});
  [].forEach.call(body.querySelectorAll('tr.grp'),function(r){r.style.display='none'});
  rows.sort(function(a,b){var x=parseFloat(a.dataset[k]),y=parseFloat(b.dataset[k]);if(isNaN(x))x=-1e9;if(isNaN(y))y=-1e9;return asc?x-y:y-x});
  var bench=body.querySelector('tr.bench');rows.forEach(function(r){body.insertBefore(r,bench)});
}});
})();
"""


def overview_row(t, name, m, sc, link):
    dd = "<span class='dd'>回撤超 30%</span>" if m["from_high"] <= DD_LINE else ""
    first = f"<a href='#{esc(t)}'>{esc(t)}</a>" if link else f"<b>{esc(t)}</b>"
    since = fmt(m["since"]) + (f"<small>较标普 {m['since_rel']:+.1f}</small>" if m.get("since_rel") is not None else "")
    return (f"<tr data-t='{esc(t)}' data-d1='{num(m['d1'])}' data-d5='{num(m['d5'])}' data-m1='{num(m['m1'])}' data-rel='{num(m.get('m1_rel'))}' "
            f"data-fh='{num(m['from_high'])}' data-since='{num(m['since'])}' data-sig='{sc}'>"
            f"<td>{first}<small>{esc(name)}</small></td><td>{fpx(m['price'])}</td><td>{fmt(m['d1'])}</td><td>{fmt(m['d5'])}</td><td>{fmt(m['m1'])}</td>"
            f"<td>{fmt(m.get('m1_rel'))}</td><td>{fmt(m['from_high'], 0)}{dd}</td><td>{since}</td><td>{sig_bar(sc)}</td></tr>")


def render(ms, wm, im, bench, alerts_log, today_alerts, sigs, filings=None, filings_checked=""):
    asof = bench["date"]
    filings = filings or {}
    now = dt.datetime.now(PT).strftime("%Y-%m-%d %H:%M")
    brand = DATA.get("brand", "光量资本 PHOTON FUND")
    ver = DATA.get("version", "")
    allm = {**ms, **wm}
    names = {s["ticker"]: s["name"] for s in STOCKS + WATCH}
    P = [f"""<!doctype html><html lang="zh-CN"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<meta name="robots" content="noindex,nofollow">
<title>{esc(DATA['title'])}</title><style>{CSS}</style></head><body>
<div class="mast"><div class="wrap"><div class="brand">{esc(brand)}</div>
<h1>{esc(DATA['title'])}<span class="ver">{esc(ver)}</span></h1>
<p>行情截至 {asof} 美股收盘 · 每个交易日收盘后更新 · 内部参考，不构成投资建议</p></div></div>
<nav class="chips"><div class="wrap"><a href="#top">今日要点</a><a href="#list">名单</a><a href="#cal">日历</a><a href="#ledger">判断对账</a>"""]
    for s in STOCKS:
        P.append(f'<a href="#{esc(s["ticker"])}">{esc(s["ticker"])}</a>')
    P.append('</div></nav><div class="wrap">')

    # ---- 今日要点 ----
    ndx = im.get("^NDX")
    ups = sum(1 for m in allm.values() if m["d1"] > 0)
    best = max(allm, key=lambda t: allm[t]["d1"])
    worst = min(allm, key=lambda t: allm[t]["d1"])
    dds = [t for t, m in allm.items() if m["from_high"] <= DD_LINE]
    P.append('<div class="sec" id="top">今日要点</div><div class="card brief"><ul>')
    line = f"<b>大盘</b>：标普 500 收 {fpx(bench['price'])}（{fmt(bench['d1'])}），距一年高点 {fmt(bench['from_high'])}"
    if ndx:
        line += f"；纳指 100 收 {fpx(ndx['price'])}（{fmt(ndx['d1'])}），距一年高点 {fmt(ndx['from_high'])}"
    P.append(f"<li>{line}。</li>")
    P.append(f"<li><b>名单</b>：{len(allm)} 只里 {ups} 只上涨。涨得最多的是 {esc(best)}（{fmt(allm[best]['d1'])}），跌得最多的是 {esc(worst)}（{fmt(allm[worst]['d1'])}）。</li>")
    if today_alerts:
        P.append(f"<li><b>异动</b>：{len(today_alerts)} 只触发规则——" + "、".join(f"{esc(t)}（{esc(v[0].replace(' 个交易日累计', ' 日'))}）" for t, v in today_alerts.items()) + "。</li>")
    else:
        P.append("<li><b>异动</b>：今天没有股票触发异动规则。</li>")
    P.append(f"<li><b>回撤</b>：距一年高点回撤超过 30% 的有 {len(dds)} 只" + (f"（{esc('、'.join(dds))}）" if dds else "") + "。</li>")
    today = dt.date.fromisoformat(asof)
    soon = [c for c in DATA.get("calendar", []) if 0 <= (dt.date.fromisoformat(c["date"]) - today).days <= 14]
    if soon:
        P.append("<li><b>未来两周</b>：" + "；".join(f"{md(c['date'])} {esc(c['text'])}" for c in soon) + "。</li>")
    P.append("</ul></div>")

    # ---- 大盘与环境 ----
    P.append('<div class="tiles">')
    for i in INDICES:
        m = im.get(i["ticker"])
        if not m:
            continue
        if i["kind"] == "yield":
            P.append(f"<div class='tile'><i>{esc(i['name'])}</i><b>{m['price']:.2f}%</b><span>当日 {(m['price'] - m['prev']) * 100:+.0f} 个基点</span><em>1 个月前 {m['series']['c'][-22]:.2f}%</em></div>")
        elif i["kind"] == "level":
            P.append(f"<div class='tile'><i>{esc(i['name'])}</i><b>{m['price']:.1f}</b><span>前一日 {m['prev']:.1f}</span><em>一年最高 {max(x for x in m['series']['c'] if x):.1f}</em></div>")
        else:
            P.append(f"<div class='tile'><i>{esc(i['name'])}</i><b>{fpx(m['price'])}</b><span>{fmt(m['d1'])}</span><em>距高点 {m['from_high']:+.1f}%</em></div>")
    P.append("</div>")

    # ---- 名单总览 ----
    P.append(f'<div class="sec" id="list">关注名单 · {len(allm)} 只</div><p class="sub">点表头可以排序。信号强度是按固定规则算出来的 0–10 分，算法见页面底部；它描述现状，不是买卖建议。</p>'
             '<div class="card scroll"><table class="ov" id="ov"><thead><tr><th>股票</th><th>收盘价</th><th data-k="d1">当日</th><th data-k="d5">5 日</th><th data-k="m1">1 个月</th>'
             '<th data-k="rel">1 个月较标普</th><th data-k="fh">距一年高点</th><th data-k="since">入池以来</th><th data-k="sig">信号强度</th></tr></thead><tbody>')
    P.append("<tr class='grp'><td colspan='9'>详细跟踪（下方有 K 线、新闻和判断）</td></tr>")
    for s in STOCKS:
        P.append(overview_row(s["ticker"], s["name"], ms[s["ticker"]], sigs[s["ticker"]][0], True))
    grp = None
    for s in WATCH:
        if s["group"] != grp:
            grp = s["group"]
            P.append(f"<tr class='grp'><td colspan='9'>行情跟踪 · {esc(grp)}</td></tr>")
        P.append(overview_row(s["ticker"], s["name"], wm[s["ticker"]], sigs[s["ticker"]][0], False))
    P.append(f"<tr class='bench'><td>标普 500</td><td>{fpx(bench['price'])}</td><td>{fmt(bench['d1'])}</td><td>{fmt(bench['d5'])}</td><td>{fmt(bench['m1'])}</td><td>—</td><td>{fmt(bench['from_high'], 0)}</td><td>—</td><td>—</td></tr></tbody></table></div>")

    # ---- 日历 ----
    P.append('<div class="sec" id="cal">接下来要盯的时间点</div><div class="card"><ul class="cal">')
    tagcls = {"宏观": "t-macro", "对账": "t-check"}
    for c in sorted(DATA.get("calendar", []), key=lambda c: c["date"]):
        if dt.date.fromisoformat(c["date"]) < today:
            continue
        est = "" if c.get("confirmed") else "<span class='est'>预计</span>"
        P.append(f"<li><span class='when'>{md(c['date'])}</span><span class='ctag {tagcls.get(c['tag'], '')}'>{esc(c['tag'])}</span><span>{esc(c['text'])}{est}</span></li>")
    for s in STOCKS:
        for e in s["events"]:
            if e["when"] == "未定":
                continue
            est = "" if e.get("confirmed") else "<span class='est'>预计</span>"
            P.append(f"<li><span class='when' style='font-size:13px;font-weight:600'>{esc(e['when'])}</span><span class='ctag'>{esc(s['ticker'])}</span><span>{esc(e['text'])}{est}</span></li>")
    P.append("</ul></div>")

    # ---- 大盘判断对账 ----
    if DATA.get("market_views"):
        P.append('<div class="sec" id="ledger">会上对大盘的判断 · 到期对账</div><p class="sub">每条判断在提出时就写下验证办法和到期日，到期用事实对账。个股的判断在各自的卡片里。</p><div class="card">')
        P.append(views_table(DATA["market_views"]))
        P.append("</div>")

    # ---- 个股 ----
    P.append('<div class="sec">个股</div>')
    chart_data = {}
    for s in STOCKS:
        t = s["ticker"]
        m = ms[t]
        sc, parts = sigs[t]
        st_lab, st_txt = short_term(m)
        chart_data[t] = dict(m["series"], n=[{"date": n["date"], "text": n["text"][:46] + ("…" if len(n["text"]) > 46 else "")} for n in s["news"]])
        stage = f'<span class="tag">{esc(s["stage"])}</span>' if s.get("stage") else ""
        P.append(f'<div class="card stock" id="{esc(t)}"><div class="head"><h3>{esc(t)}<small>{esc(s["name"])}</small></h3>'
                 f'<div class="px">{m["price"]:.2f}{fmt(m["d1"])}</div></div>'
                 f'<p class="meta"><span class="tag">{esc(s["layer"])}</span>{stage}{esc(s["why"])}</p>')
        if m["since"] is not None:
            rel = f"，比标普 500 {'多' if m['since_rel'] >= 0 else '少'} {abs(m['since_rel']):.1f} 个点" if m.get("since_rel") is not None else ""
            P.append(f'<p class="since">{esc(s.get("base_label", "入池"))}（{md(m["since_date"])}）以来 {fmt(m["since"])}{rel}。</p>')
        th = s.get("thesis")
        P.append('<div class="hz">'
                 f'<div class="hzb"><h5>短期 · 1–5 天 · 看盘面</h5><div class="big">{esc(st_lab)}</div><p>{esc(st_txt)}</p></div>'
                 f'<div class="hzb"><h5>中期 · 1–30 天 · 信号强度</h5><div class="big">{sig_bar(sc)}<span style="font-size:13px;color:var(--mute);font-weight:400">/ 10</span></div>'
                 '<details><summary>为什么是这个分</summary><ol>' + "".join(f"<li><b>{esc(a)}</b><span>{b} / 2</span><span>{esc(c)}</span></li>" for a, b, c in parts) + '</ol></details></div>'
                 f'<div class="hzb"><h5>长期 · 看基本面</h5><p style="font-size:14px;color:var(--ink)">{esc(th["view"]) if th else "还没有写基本判断。"}</p></div></div>')
        fh = m["from_high"]
        P.append(f'<div class="kpis"><div class="kpi"><b>{fmt(m["d5"])}</b><i>5 日</i></div><div class="kpi"><b>{fmt(m["m1"])}</b><i>1 个月</i></div>'
                 f'<div class="kpi"><b>{fmt(fh)}</b><i>距一年高点（{m["high_date"]}）</i></div><div class="kpi"><b>{(m["vol_ratio"] or 0):.1f} 倍</b><i>成交量 / 20 日均量</i></div></div>')
        P.append('<div class="chartbar"><div class="legend"><span>日 K 线（美元，红涨绿跌）</span><span><i class="lg-news"></i>有重要新闻的交易日</span></div>'
                 '<div class="seg" role="group" aria-label="时间范围"><button data-r="m1" aria-pressed="false">1 个月</button><button data-r="m3" aria-pressed="true">3 个月</button><button data-r="y1" aria-pressed="false">1 年</button></div></div>'
                 f'<div class="chart" data-t="{esc(t)}"><div class="ec" role="img" aria-label="{esc(t)} 日 K 线图"></div></div><div class="rangeinfo"></div>')
        if th:
            P.append('<h4>驱动与风险</h4><div class="two">'
                     '<div class="box dr"><h5>近期驱动点</h5><ul>' + "".join(f"<li>{esc(x)}</li>" for x in th["drivers"]) + '</ul></div>'
                     '<div class="box rk"><h5>近期风险点</h5><ul>' + "".join(f"<li>{esc(x)}</li>" for x in th["risks"]) + '</ul></div></div>'
                     '<p class="note">初步判断，根据下方公告整理，供团队讨论和修改。</p>')
        P.append("<div class='cols'><div><h4>近期重要新闻</h4><ul class='news'>")
        for n in s["news"]:
            P.append(f"<li><span class='d'>{esc(md(n['date']))}</span><span>{esc(n['text'])} <a href='{esc(n['url'])}' target='_blank' rel='noopener'>原文</a><span class='src'>{src_label(n['url'])}</span></span></li>")
        P.append("</ul>")
        fl = filings.get(t) or []
        P.append(f"<h4>SEC 最新文件<small class='auto'>每日自动抓取 · 近 {FILING_DAYS} 天</small></h4>")
        if fl:
            P.append("<ul class='news'>")
            for f in fl:
                P.append(f"<li><span class='d'>{esc(md(f['date']))}</span><span><b>{esc(f['form'])}</b> {esc(f['what'])} <a href='{esc(f['url'])}' target='_blank' rel='noopener'>原文</a></span></li>")
            P.append("</ul>")
        else:
            P.append(f"<p class='note'>近 {FILING_DAYS} 天没有新的 8-K、季报或年报。</p>")
        P.append("</div><div><h4>接下来的时间点</h4><ul class='events'>")
        for e in s["events"]:
            est = "" if e.get("confirmed") else "<span class='est'>预计</span>"
            P.append(f"<li><span class='d'>{esc(e['when'])}</span><span>{esc(e['text'])}{est}</span></li>")
        P.append("</ul></div></div><h4>会上的判断与对账</h4>")
        if s.get("views"):
            P.append(views_table(s["views"]))
        else:
            P.append("<p class='empty'>近几次会上没有针对这只股票的判断。</p>")
        if DATA.get("form_url"):
            P.append(f"<a class='btn' href='{esc(DATA['form_url'])}' target='_blank' rel='noopener'>写下我对 {esc(t)} 的看法</a>")
        P.append("</div>")

    P.append('<div class="sec">近期异动记录</div><div class="card log">')
    recent = sorted(alerts_log, key=lambda a: a["date"], reverse=True)[:40]
    if recent:
        P.append("<ul>" + "".join(f"<li><b>{esc(md(a['date']))} {esc(a['ticker'])}</b>：{esc(a['text'])}</li>" for a in recent) + "</ul>")
    else:
        P.append("<p class='empty'>暂无记录。</p>")
    P.append(f"""</div><div class="sec">规则说明</div><div class="card rules">
<details class="fold" open><summary>信号强度（0–10）怎么算</summary><ul>
<li>五项各 0–2 分，加起来是总分。只用行情和已登记的事件，规则固定，谁来算都是同一个结果。</li>
<li><b>趋势</b>：股价在 50 日均线上方得 1 分，20 日均线在 50 日均线上方再得 1 分。</li>
<li><b>相对强弱</b>：近 1 个月比标普 500 多涨 5 个点以上得 2 分，少涨 5 个点以上得 0 分，中间得 1 分。</li>
<li><b>位置</b>：距一年高点不到 20% 得 2 分，20%–40% 得 1 分，超过 40% 得 0 分。</li>
<li><b>短线动量</b>：近 5 个交易日涨超 3% 得 2 分，跌超 3% 得 0 分，中间得 1 分。</li>
<li><b>事件</b>：未来 30 天有没有悬而未决的调查、融资、政策等事项，人工登记，0 分是有明显的不确定性，1 分是中性。行情跟踪的 15 只暂时都按 1 分计。</li>
<li>这个分数描述的是"现在的状态"，不预测涨跌。它是一个起点：以后接入多模型的中期判断时，沿用同样的 0–10 档和"每个分数都要有说法"的格式。</li></ul></details>
<details class="fold" style="margin-top:12px"><summary>异动规则</summary><ul>
<li>单日涨跌幅达到 {RULES['day_move_pct']}%</li>
<li>5 个交易日累计涨跌幅达到 {RULES['five_day_move_pct']}%</li>
<li>成交量达到 20 日均量的 {RULES['volume_ratio']} 倍</li>
<li>股价站上或跌破 {RULES['ma_cross_days']} 日均线</li></ul></details>
<details class="fold" style="margin-top:12px"><summary>{esc(ver)}改了什么（{esc(DATA.get('version_date', ''))}）</summary><ul>
<li>开头加了"今日要点"和大盘环境，一屏看完当天的情况。</li>
<li>名单从 5 只扩到 {len(allm)} 只，可以按涨跌、回撤、信号强度排序；回撤超过 30% 的自动标出。</li>
<li>每只详细跟踪的股票分短期、中期、长期三栏；中期给 0–10 分，并列出每一项的理由。</li>
<li>加了"较标普"和"入池以来"两个口径。</li>
<li>加了统一的日历，和"会上的判断 · 到期对账"。</li>
<li>每条新闻标了来源类型。</li></ul></details></div>
<footer>光量资本 Photon Fund · 内部参考，不构成投资建议<br>行情来自 Yahoo Finance，截至 {asof} 收盘 · 新闻摘要来自公司公告和 SEC 文件，人工核对于 {esc(DATA.get('news_checked', ''))} · SEC 文件列表自动抓取于 {esc(filings_checked) or '—'} · 页面生成于 {now}（美西时间）</footer>
</div><script src="echarts.min.js"></script><script>var CH={json.dumps(chart_data, ensure_ascii=False, separators=(',', ':'))};{JS}</script></body></html>""")
    return "\n".join(P)


def main():
    df = fetch()
    # 盘中运行时最后一行是未收盘的当天，去掉，保证页面上都是收盘价
    et = dt.datetime.now(ET)
    if df.index[-1].date() == et.date() and et.hour < 16:
        df = df.iloc[:-1]
    ms = {s["ticker"]: metrics(df, s["ticker"], s.get("base")) for s in STOCKS}
    wm = {s["ticker"]: metrics(df, s["ticker"], s.get("base")) for s in WATCH}
    im = {i["ticker"]: metrics(df, i["ticker"]) for i in INDICES}
    bench = metrics(df, BENCH)
    for m in list(ms.values()) + list(wm.values()):
        add_relative(m, df)
    sigs = {s["ticker"]: signal(ms[s["ticker"]], s.get("event")) for s in STOCKS}
    sigs.update({s["ticker"]: signal(wm[s["ticker"]], s.get("event")) for s in WATCH})
    log = json.loads(ALERTS_FILE.read_text(encoding="utf-8")) if ALERTS_FILE.exists() else []
    seen = {(a["date"], a["ticker"], a["text"]) for a in log}
    today = {}
    for t, m in {**ms, **wm}.items():
        items = check_alerts(t, m)
        if items:
            today[t] = items
        for it in items:
            if (m["date"], t, it) not in seen:
                log.append({"date": m["date"], "ticker": t, "text": it})
    filings, filings_checked = fetch_filings()
    ALERTS_FILE.write_text(json.dumps(log, ensure_ascii=False, indent=1), encoding="utf-8")
    (HERE / "index.html").write_text(render(ms, wm, im, bench, log, today, sigs, filings, filings_checked), encoding="utf-8")
    sys.stdout.reconfigure(encoding="utf-8")
    print("asof", bench["date"])
    for t in TICKERS + WTICKERS:
        print(f"  {t:6s} signal {sigs[t][0]}")
    for t, items in today.items():
        print("ALERT", t, "；".join(items))
    if not today:
        print("no alerts")


if __name__ == "__main__":
    main()
