#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
A股每日情绪复盘 · 数据采集器
=================================
数据源（全部公开免费）：
  - 东方财富：涨停池 / 跌停池 / 炸板池 / 涨跌家数 / 龙虎榜 / 两融
  - 同花顺  ：行业资金流 / 概念资金流 / 个股资金流
  - 新浪财经：指数行情 / 个股行情 / 日K线 / 股指期货

用法：
  python collect.py                          # 生成最近一个交易日
  python collect.py --morning                # 早盘策略（开盘前跑，隔夜消息面 → 预期主线）
  python collect.py --date 2026-12-10        # 指定日期
  python collect.py --breadth 4671,786,125   # 手动覆盖涨跌家数（盘前补历史用）
  python collect.py --amount-chg 2455        # 手动指定成交额环比（亿元）
  python collect.py --no-backfill            # 不回溯历史
  python collect.py --no-news                # 不抓消息面（收盘/早盘通用）
"""

import json
import os
import re
import ssl
import sys
import time
import datetime as dt
import urllib.request
import urllib.parse

try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

BASE = os.path.dirname(os.path.abspath(__file__))
DATA_DIR = os.path.join(BASE, "data")
REPORT_DIR = os.path.join(BASE, "reports")
CONFIG_PATH = os.path.join(BASE, "config.json")
BREADTH_CACHE = os.path.join(DATA_DIR, "breadth_cache.json")

UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/131.0 Safari/537.36")
CTX = ssl.create_default_context()
CTX.check_hostname = False
CTX.verify_mode = ssl.CERT_NONE

WEEK_CN = ["周一", "周二", "周三", "周四", "周五", "周六", "周日"]


# ----------------------------------------------------------------------------
# 基础工具
# ----------------------------------------------------------------------------
def http_get(url, referer="https://finance.sina.com.cn/", timeout=25, retries=3):
    last = None
    for i in range(retries):
        try:
            req = urllib.request.Request(url, headers={
                "User-Agent": UA,
                "Referer": referer,
                "Accept": "*/*",
            })
            return urllib.request.urlopen(req, timeout=timeout, context=CTX).read()
        except Exception as e:  # noqa: BLE001
            last = e
            time.sleep(0.7 * (i + 1))
    raise last


def get_text(url, referer="https://finance.sina.com.cn/"):
    raw = http_get(url, referer)
    for enc in ("utf-8", "gbk", "gb18030"):
        try:
            return raw.decode(enc)
        except Exception:  # noqa: BLE001
            continue
    return raw.decode("utf-8", "ignore")


def get_json(url, referer="https://finance.sina.com.cn/"):
    return json.loads(get_text(url, referer))


def safe(fn, default, label=""):
    try:
        return fn()
    except Exception as e:  # noqa: BLE001
        print(f"  [warn] {label or fn.__name__} 获取失败: {e}", file=sys.stderr)
        return default


def num(s):
    """把 '5.89%' / '1.94亿' / '-6026.55万' / '--' 转成 float。"""
    if s is None:
        return None
    s = str(s).strip().replace(",", "").replace("%", "").replace("&nbsp;", "")
    if s in ("", "--", "-", "None", "null"):
        return None
    mult = 1.0
    if s.endswith("亿"):
        s, mult = s[:-1], 1.0
    elif s.endswith("万"):
        s, mult = s[:-1], 1e-4
    try:
        return round(float(s) * mult, 4)
    except Exception:  # noqa: BLE001
        return None


def num_yuan(s):
    """资金类字段统一转成“亿元”。"""
    v = num(s)
    if v is None:
        return None
    if isinstance(s, str) and (s.endswith("亿") or s.endswith("万")):
        return v
    return round(v / 1e8, 4)


def strip_tags(s):
    s = re.sub(r"<!--.*?-->", "", s, flags=re.S)
    s = re.sub(r"<[^>]+>", "", s)
    return s.replace("&nbsp;", " ").replace("&amp;", "&").strip()


def parse_hq(text):
    """解析新浪 hq_str_xxx="..." 返回 {symbol: [fields]}"""
    out = {}
    for m in re.finditer(r'hq_str_([a-zA-Z0-9_]+)="([^"]*)"', text):
        out[m.group(1)] = m.group(2).split(",")
    return out


def sina_symbol(code):
    code = str(code)
    if code.startswith(("6", "9")):
        return "sh" + code
    if code.startswith(("0", "2", "3")):
        return "sz" + code
    if code.startswith(("4", "8")):
        return "bj" + code
    return "sh" + code


def hq_date(fields):
    """从新浪行情字段里找交易日期。"""
    if not fields:
        return None
    for x in fields:
        if re.match(r"^\d{4}-\d{2}-\d{2}$", str(x)):
            return str(x)
    return None


def prev_weekday(d):
    d = d - dt.timedelta(days=1)
    while d.weekday() >= 5:
        d -= dt.timedelta(days=1)
    return d


def last_n_weekdays(end, n):
    days = []
    d = end
    while len(days) < n:
        if d.weekday() < 5:
            days.append(d)
        d -= dt.timedelta(days=1)
    return list(reversed(days))


# ----------------------------------------------------------------------------
# 数据抓取
# ----------------------------------------------------------------------------
INDEX_DEFS = [
    ("sh000001", "上证指数", "000001"),
    ("sz399001", "深证成指", "399001"),
    ("sz399006", "创业板指", "399006"),
    ("sh000688", "科创50", "000688"),
]

# 东财 secid，用于补成交额
INDEX_SECID = {
    "000001": "1.000001",
    "399001": "0.399001",
    "399006": "0.399006",
    "000688": "1.000688",
}


def fetch_indices(target_iso):
    hq = parse_hq(get_text("https://hq.sinajs.cn/list=" + ",".join(x[0] for x in INDEX_DEFS)))
    out = []
    for sym, name, code in INDEX_DEFS:
        f = hq.get(sym)
        use_hq = bool(f and len(f) > 9 and float(f[3]) > 0 and hq_date(f) == target_iso)
        if use_hq:
            close, prev = float(f[3]), float(f[2])
            out.append({
                "name": name, "code": code,
                "close": round(close, 2),
                "pct": round((close / prev - 1) * 100, 2) if prev else 0.0,
                "amount": round(float(f[9]) / 1e8, 1) if float(f[9]) > 0 else None,
                "high": round(float(f[4]), 2),
                "low": round(float(f[5]), 2),
            })
            continue
        kl = safe(lambda s=sym: fetch_kline(s, 5), [], f"指数K线 {sym}")
        if kl:
            close = kl[-1]["close"]
            prev = kl[-2]["close"] if len(kl) > 1 else close
            amount = None
            if f and len(f) > 9:
                try:
                    amt = float(f[9]) / 1e8
                    qd = hq_date(f)
                    # 行情日期不晚于目标日即可采用（非交易日已归一到最近交易日）
                    if amt > 0 and qd and qd <= target_iso:
                        amount = round(amt, 1)
                except Exception:  # noqa: BLE001
                    pass
            out.append({
                "name": name, "code": code,
                "close": round(close, 2),
                "pct": round((close / prev - 1) * 100, 2) if prev else 0.0,
                "amount": amount,
                "high": round(kl[-1]["high"], 2),
                "low": round(kl[-1]["low"], 2),
            })
    # 任一路缺失成交额时，用东财指数日线补齐
    for x in out:
        if x["amount"] is not None:
            continue
        secid = INDEX_SECID.get(x["code"])
        if not secid:
            continue
        rows = safe(lambda s=secid: fetch_index_daily(s, 10), [], f"指数日线 {secid}")
        hit = next((r for r in rows if r["date"] == target_iso), None)
        if hit:
            x["amount"] = round(hit["amount"] / 1e8, 1)
    return out


def fetch_breadth():
    up = down = flat = 0
    got = False
    try:
        for secid in ("1.000001", "0.399001"):
            j = get_json(f"https://push2.eastmoney.com/api/qt/stock/get?secid={secid}&fields=f104,f105,f106",
                         referer="https://quote.eastmoney.com/")
            d = j.get("data") or {}
            u, dn, fl = int(d.get("f104") or 0), int(d.get("f105") or 0), int(d.get("f106") or 0)
            up += u
            down += dn
            flat += fl
            if u or dn:
                got = True
    except Exception:  # noqa: BLE001
        got = False
    if got:
        res = {"up": up, "down": down, "flat": flat, "stale": False,
               "date": dt.date.today().isoformat()}
        try:
            with open(BREADTH_CACHE, "w", encoding="utf-8") as f:
                json.dump(res, f, ensure_ascii=False)
        except Exception:  # noqa: BLE001
            pass
        return res
    # 接口被限流时，退回最近一次成功值，并标记 stale
    if os.path.exists(BREADTH_CACHE):
        try:
            with open(BREADTH_CACHE, "r", encoding="utf-8") as f:
                c = json.load(f)
            c["stale"] = True
            return c
        except Exception:  # noqa: BLE001
            pass
    return None


POOL_URL = ("https://push2ex.eastmoney.com/getTopic{k}Pool?ut=7eea3edcaed734bea9cbfc24409ed989"
            "&dpt=wz.ztzt&Pageindex=0&pagesize=1000&sort={s}&date={d}")


def fetch_pool(kind, date_compact):
    sort = {"zt": "fbt%3Aasc", "dt": "fund%3Aasc", "zb": "fbt%3Aasc"}[kind]
    tag = {"zt": "ZT", "dt": "DT", "zb": "ZB"}[kind]
    url = POOL_URL.format(k=tag, s=sort, d=date_compact)
    j = get_json(url, referer="https://quote.eastmoney.com/")
    data = j.get("data") or {}
    return data.get("pool") or []


def fetch_pools(date_compact, prev_date_compact):
    zt = safe(lambda: fetch_pool("zt", date_compact), [], "涨停池")
    dtp = safe(lambda: fetch_pool("dt", date_compact), [], "跌停池")
    zb = safe(lambda: fetch_pool("zb", date_compact), [], "炸板池")
    prev_zt = safe(lambda: fetch_pool("zt", prev_date_compact), [], "昨日涨停池")

    leaders = []
    for it in zt:
        leaders.append({
            "code": str(it.get("c", "")),
            "name": it.get("n", ""),
            "board": int(it.get("lbc") or 1),
            "pct": round(float(it.get("zdp") or 0), 2),
            "price": round(float(it.get("p") or 0) / 1000, 2),
            "sector": it.get("hybk") or "",
            "seal": round(float(it.get("fund") or 0) / 1e8, 2),
            "broken_times": int(it.get("zbc") or 0),
            "first_time": str(it.get("fbt") or ""),
        })
    leaders.sort(key=lambda x: (-x["board"], -x["seal"]))

    limit_up = len(zt)
    limit_down = len(dtp)
    broken = len(zb)
    max_board = max([x["board"] for x in leaders], default=0)
    lianban = len([x for x in leaders if x["board"] >= 2])
    promotion = round(lianban / len(prev_zt) * 100, 1) if prev_zt else None
    broken_rate = round(broken / (limit_up + broken) * 100, 1) if (limit_up + broken) else 0.0

    return {
        "limit_up": limit_up,
        "limit_down": limit_down,
        "broken": broken,
        "broken_rate": broken_rate,
        "max_board": max_board,
        "lianban": lianban,
        "promotion_rate": promotion,
        "prev_limit_up": len(prev_zt),
        "leaders": leaders,
        "limit_down_list": [{
            "code": str(it.get("c", "")),
            "name": it.get("n", ""),
            "pct": round(float(it.get("zdp") or 0), 2),
            "sector": it.get("hybk") or "",
        } for it in dtp][:10],
    }


def fetch_ths_sectors(kind):
    """kind: hy=行业, gn=概念"""
    html = get_text(f"https://data.10jqka.com.cn/funds/{kind}zjl/",
                    referer="https://data.10jqka.com.cn/")
    rows = re.findall(r"<tr[^>]*>(.*?)</tr>", html, re.S)
    out = []
    for r in rows:
        cells = [strip_tags(c) for c in re.findall(r"<t[dh][^>]*>(.*?)</t[dh]>", r, re.S)]
        if len(cells) >= 11 and cells[0].isdigit():
            out.append({
                "rank": int(cells[0]),
                "name": cells[1],
                "pct": num(cells[3]),
                "inflow": num(cells[4]),
                "outflow": num(cells[5]),
                "net": num(cells[6]),
                "companies": int(num(cells[7]) or 0),
                "leader": cells[8],
                "leader_pct": num(cells[9]),
                "leader_price": num(cells[10]),
            })
    return out


def fetch_ths_stock_flow():
    html = get_text("https://data.10jqka.com.cn/funds/ggzjl/",
                    referer="https://data.10jqka.com.cn/")
    rows = re.findall(r"<tr[^>]*>(.*?)</tr>", html, re.S)
    out = []
    for r in rows:
        cells = [strip_tags(c) for c in re.findall(r"<t[dh][^>]*>(.*?)</t[dh]>", r, re.S)]
        if len(cells) >= 11 and cells[0].isdigit():
            out.append({
                "rank": int(cells[0]),
                "code": cells[1],
                "name": cells[2],
                "price": num(cells[3]),
                "pct": num(cells[4]),
                "turnover": num(cells[5]),
                "inflow": num_yuan(cells[6]),
                "outflow": num_yuan(cells[7]),
                "net": num_yuan(cells[8]),
                "amount": num_yuan(cells[9]),
                "mktcap": num_yuan(cells[10]),
            })
    return out


def epoch_hhmm(v):
    try:
        return dt.datetime.fromtimestamp(int(v)).strftime("%H:%M")
    except (TypeError, ValueError, OSError):
        return ""


def split_tags(reason):
    return [t.strip() for t in str(reason or "").split("+") if t.strip()]


def fetch_limit_up_reasons(date_compact):
    """同花顺涨停原因，返回 {code: {reason, days, type, first}}。"""
    url = ("https://data.10jqka.com.cn/dataapi/limit_up/limit_up_pool"
           "?page=1&limit=200"
           "&field=199112,10,9001,330323,330324,330325,9002,330329,133971,133970,1968584,3475914,9003,9004"
           "&filter=HS,GEM2STAR&order_field=330324&order_type=0"
           f"&date={date_compact}")
    j = get_json(url, referer="https://data.10jqka.com.cn/")
    out = {}
    for it in ((j.get("data") or {}).get("info") or []):
        code = str(it.get("code") or "")
        if not code:
            continue
        out[code] = {
            "reason": str(it.get("reason_type") or "").strip(),
            "days": str(it.get("high_days") or "").strip(),
            "type": str(it.get("limit_up_type") or "").strip(),
            "first": epoch_hhmm(it.get("first_limit_up_time")),
        }
    return out


def clean_news_text(s, limit=260):
    s = re.sub(r"\s+", " ", str(s or "")).strip()
    return s[:limit]


def news_themes(ext):
    """快讯 ext 里的 cn 主题名（如 人工智能），用于和涨停原因匹配。"""
    try:
        j = json.loads(ext or "{}")
    except (TypeError, ValueError):
        return []
    out = []
    for s in (j.get("stocks") or []):
        if not isinstance(s, dict) or s.get("market") != "cn":
            continue
        k = str(s.get("key") or "").strip()
        if k and k not in out:
            out.append(k)
    return out[:6]


def fetch_sina_news(window_start, max_pages=None, page_size=100):
    """新浪 7×24 快讯，向前翻页直到早于 window_start。"""
    try:
        start = dt.datetime.strptime(window_start, "%Y-%m-%d %H:%M:%S")
        hours = max(6.0, (dt.datetime.now() - start).total_seconds() / 3600.0)
    except ValueError:
        hours = 24.0
    if max_pages is None:
        max_pages = min(40, max(8, int(hours / 1.5) + 2))
    items, seen = [], set()
    for page in range(1, max_pages + 1):
        url = ("https://zhibo.sina.com.cn/api/zhibo/feed?"
               f"page={page}&page_size={page_size}&zhibo_id=152&tag_id=0&dire=f&dpc=1")
        j = safe(lambda u=url: get_json(u, referer="https://finance.sina.com.cn/"),
                 None, f"快讯 p{page}")
        if not j:
            break
        rows = ((((j.get("result") or {}).get("data") or {}).get("feed") or {})
                .get("list") or [])
        if not rows:
            break
        oldest = ""
        for it in rows:
            nid = str(it.get("id") or "")
            t = str(it.get("create_time") or "")
            if t:
                oldest = t
            if not nid or nid in seen:
                continue
            seen.add(nid)
            items.append({
                "id": nid,
                "time": t,
                "text": clean_news_text(it.get("rich_text") or ""),
                "url": str(it.get("docurl") or ""),
                "themes": news_themes(it.get("ext")),
            })
        if oldest and oldest < window_start:
            break
    items.sort(key=lambda x: x["time"])
    return [x for x in items if x["time"] >= window_start]


def news_title_key(text):
    """快讯标题归一化，用于去重（同一标题常在盘中/盘后重复推送）。"""
    m = re.match(r"^【([^】]{2,60})】", text or "")
    title = m.group(1) if m else str(text or "").split("。")[0][:40]
    return re.sub(r"\W", "", title)[:30]


def clean_driver(txt):
    """同花顺的驱动说明：去掉免责声明，压成一行。"""
    t = str(txt or "").split("（免责声明")[0]
    return re.sub(r"\s+", " ", t).strip()[:200]


def fetch_ths_blocks(date_compact):
    """同花顺涨停板块（带每只票的驱动说明）：返回 ({板块: {...}}, {代码: {...}})。"""
    url = ("https://data.10jqka.com.cn/dataapi/limit_up/block_top?"
           f"filter=HS,GEM2STAR&date={date_compact}")
    j = safe(lambda: get_json(url, referer="https://data.10jqka.com.cn/"), None, "同花顺涨停板块")
    blocks, infos = {}, {}
    for b in ((j or {}).get("data") or []):
        name = str(b.get("name") or "").strip()
        if name:
            blocks[name] = {
                "name": name,
                "pct": num(b.get("change")),
                "net": None, "up": None, "down": None, "leader": "",
                "n_up": int(num(b.get("limit_up_num")) or 0),
                "cont": int(num(b.get("continuous_plate_num")) or 0),
                "high": str(b.get("high") or ""),
            }
        for s in (b.get("stock_list") or []):
            code = str(s.get("code") or "")
            info = clean_driver(s.get("reason_info"))
            if code and info:
                infos[code] = {"reason": str(s.get("reason_type") or ""), "info": info}
    return blocks, infos


def fetch_em_boards(kind="concept"):
    """东财板块行情（覆盖全部概念/行业）：{名称: {name,pct,net,up,down,leader,leader_pct}}。"""
    fs = "m:90+t:3" if kind == "concept" else "m:90+t:2"
    out = {}
    for pn in range(1, 8):
        url = ("https://push2.eastmoney.com/api/qt/clist/get?"
               f"pn={pn}&pz=100&po=1&np=1&fltt=2&invt=2&fid=f3&fs={fs}"
               "&fields=f3,f12,f14,f62,f104,f105,f128,f136")
        j = safe(lambda u=url: get_json(u, referer="https://quote.eastmoney.com/"),
                 None, f"板块 {kind} p{pn}")
        diff = (((j or {}).get("data") or {}).get("diff")) or []
        if not diff:
            break
        for b in diff:
            name = str(b.get("f14") or "").strip()
            if not name:
                continue
            out[name] = {
                "name": name,
                "pct": num(b.get("f3")),
                "net": round((num(b.get("f62")) or 0) / 1e8, 2),
                "up": int(num(b.get("f104")) or 0),
                "down": int(num(b.get("f105")) or 0),
                "leader": str(b.get("f128") or ""),
                "leader_pct": num(b.get("f136")),
            }
        if len(diff) < 100:
            break
    return out


BOARD_ALIAS = {
    "大消费": ["食品加工制造", "零售"],
    "中华老字号": ["零售"],
    "后量子密码": ["量子科技"],
    "DeepSeek拟IPO": ["DeepSeek概念"],
}


def board_of(tag, boards):
    """把涨停原因里的题材名对上板块名：先全等，再互相包含，取重合度最高的。"""
    if not tag or not boards:
        return None
    for cand in [tag] + BOARD_ALIAS.get(tag, []):
        if cand in boards:
            return boards[cand]
    best, best_key = None, None
    for name, b in boards.items():
        if len(name) < 2:
            continue
        if tag in name or name in tag:
            key = (min(len(name), len(tag)), -abs(len(name) - len(tag)))
            if best_key is None or key > best_key:
                best, best_key = b, key
    return best


LOGIC_RULES = [
    (r"拟IPO|IPO|上市", "IPO 定价成为一级市场估值锚，参股/合作方按持股比例重估"),
    (r"重组|借壳|注入|收购|并购", "资产注入/重组预期，市值与估值重估"),
    (r"涨价|提价|价格", "产品价格上行，毛利与业绩弹性放大"),
    (r"中标|订单|合同|签约", "订单落地，未来业绩能见度提升"),
    (r"政策|规划|补贴|试点|批复|获批", "政策/审批驱动，行业估值修复"),
    (r"回购|增持", "筹码结构改善，估值修复"),
    (r"业绩|预增|扭亏", "盈利上修，估值切换"),
    (r"国资|国企改革", "国资整合预期，资产效率提升"),
    (r"机器人|算力|AI|芯片|半导体|光模块", "产业趋势叠加事件催化，资金抱团"),
]


def theme_logic(tag):
    for pat, txt in LOGIC_RULES:
        if re.search(pat, tag or ""):
            return txt
    return ""


NOISE_RE = re.compile(r"股票交易异常波动|交易异常波动|异动公告|澄清公告|涨停分析|午评|收评|主力资金")
PRICE_TALK = re.compile(r"涨停|拉升|冲高|跟涨|异动|封板|连板|涨超|走高")
EVENT_RE = re.compile(
    r"政策|规划|批复|获批|试点|补贴|关税|中标|签约|订单|合同|涨价|提价|收购|并购|重组|借壳"
    r"|注入|上市|IPO|融资|定增|回购|增持|投产|量产|突破|合作|授权|配额|出口|禁令|制裁"
    r"|降准|降息|加息|成立|发布|开工|纳入|调入")
FACT_RE = re.compile(r"\d+(?:\.\d+)?\s*(?:亿|万|%|元|吨|台|片|辆|架|GW|MW|kW|家|只|倍)")


def classify_news(text, support):
    """催化必须有“事件 + 量化事实/板块资金”支撑；纯行情描述算盘面；其余丢弃。"""
    if PRICE_TALK.search(text):
        return "盘面"
    if not EVENT_RE.search(text):
        return ""
    if FACT_RE.search(text):
        return "催化"
    pct = support.get("pct")
    net = support.get("net")
    if pct is not None and pct > 1 and (net or 0) > 0:
        return "催化"
    return ""


def build_reason_news(leaders, news, boards=None, max_groups=10, max_news=12):
    """把涨停原因按题材聚合，用板块行情做数据印证，再匹配有事件/事实支撑的快讯。"""
    boards = boards or {}
    news = [x for x in news if not NOISE_RE.search(x["text"])]
    tags = {}
    for s in leaders:
        for t in split_tags(s.get("reason")):
            tags.setdefault(t, []).append(s)
    if not tags:
        return {"groups": [], "news": []}

    def tag_hit(t, txt):
        if t in txt:
            return True
        # 英文题材名（如 DeepSeek）常以缩写/单词形式出现在快讯里
        return any(k in txt for k in re.findall(r"[A-Za-z0-9]{4,}", t))

    def score_of(item, tag, names):
        txt = item["text"]
        sc = 0
        if tag and tag in txt:
            sc += 3
        elif tag and tag_hit(tag, txt):
            sc += 2
        if tag and tag in item.get("themes", []):
            sc += 2
        for nm in set(names):
            if nm and nm in txt:
                sc += 2
        return sc

    top_tags = [t for t, _ in sorted(tags.items(), key=lambda kv: (-len(kv[1]), kv[0]))[:max_groups]]

    used = set()
    groups = []
    for tag in top_tags:
        stocks = tags[tag]
        names = [s["name"] for s in stocks]
        b = board_of(tag, boards)
        support = {
            "n": len(stocks),
            "max_board": max([int(s.get("board") or 1) for s in stocks]),
            "seal": round(sum(float(s.get("seal") or 0) for s in stocks), 2),
            "board": b["name"] if b else "",
            "pct": b.get("pct") if b else None,
            "net": b.get("net") if b else None,
            "up": b.get("up") if b else None,
            "down": b.get("down") if b else None,
            "n_up": b.get("n_up") if b else None,
            "cont": b.get("cont") if b else None,
            "high": (b.get("high") if b else "") or "",
            "leader": b.get("leader") if b else "",
        }
        if b:
            pct = b.get("pct") or 0
            net = b.get("net")
            if pct >= 1 and (net is None or net > 0):
                support["signal"] = "共振"
            elif pct <= -1:
                support["signal"] = "走弱"
            else:
                support["signal"] = "分歧"
        else:
            support["signal"] = ""

        driver = None
        for s in sorted(stocks, key=lambda z: -(float(z.get("seal") or 0))):
            if s.get("info"):
                driver = {"name": s["name"], "text": s["info"]}
                break

        scored = []
        for it in news:
            if it["id"] in used:
                continue
            sc = score_of(it, tag, names)
            if sc <= 0:
                continue
            kind = classify_news(it["text"], support)
            if not kind:
                continue  # 没有事件/事实/资金支撑的消息，宁可不放
            scored.append((1 if kind == "催化" else 0, sc, it["time"], kind, it))
        scored.sort(key=lambda x: (-x[0], -x[1], x[2]))
        picked, seen_titles = [], set()
        for x in scored:
            it = x[4]
            key = news_title_key(it["text"])
            if key in seen_titles:
                continue
            seen_titles.add(key)
            it["kind"] = x[3]
            picked.append(it)
            if len(picked) >= 2:
                break
        used.update(x["id"] for x in picked)
        groups.append({
            "name": tag,
            "count": len(stocks),
            "stocks": [s["name"] for s in stocks],
            "support": support,
            "logic": theme_logic(tag),
            "signal": support["signal"],
            "driver": driver,
            "news": picked,
        })

    # 全局“相关快讯”只在展示出来的题材里找有支撑的消息，避免长尾题材带出公告噪音
    hot, hot_seen = [], set()
    for it in news:
        hit = [t for t in top_tags if tag_hit(t, it["text"])]
        if not hit:
            continue
        kind = classify_news(it["text"], {})
        if not kind:
            continue
        key = news_title_key(it["text"])
        if key in hot_seen:
            continue
        hot_seen.add(key)
        it["kind"] = kind
        hot.append((len(hit) * 3, kind == "盘面", it["time"], it))
    hot.sort(key=lambda x: (-x[0], x[1], x[2]))
    return {"groups": groups, "news": [x[3] for x in hot[:max_news]]}


def fetch_lhb(date_iso):
    def _fetch(day):
        q = urllib.parse.quote(f"(TRADE_DATE='{day}')")
        url = ("https://datacenter-web.eastmoney.com/api/data/v1/get?"
               "reportName=RPT_DAILYBILLBOARD_DETAILSNEW&columns=ALL&source=WEB&client=WEB"
               "&sortColumns=BILLBOARD_NET_AMT&sortTypes=-1&pageNumber=1&pageSize=500"
               f"&filter={q}")
        j = get_json(url, referer="https://data.eastmoney.com/")
        return ((j.get("result") or {}).get("data")) or []

    rows = _fetch(date_iso)
    used = date_iso
    if not rows:
        prev = prev_weekday(dt.date.fromisoformat(date_iso)).isoformat()
        rows = _fetch(prev)
        used = prev

    seen = {}
    for r in rows:
        code = str(r.get("SECURITY_CODE") or "")
        if not re.match(r"^\d{6}$", code):
            continue
        if code.startswith(("11", "12", "15", "16", "18", "50", "51", "52", "56", "58")):
            continue
        net = float(r.get("BILLBOARD_NET_AMT") or 0) / 1e8
        if code not in seen or abs(net) > abs(seen[code]["net"]):
            seen[code] = {
                "code": code,
                "name": r.get("SECURITY_NAME_ABBR") or "",
                "pct": round(float(r.get("CHANGE_RATE") or 0), 2),
                "net": round(net, 2),
                "buy": round(float(r.get("BILLBOARD_BUY_AMT") or 0) / 1e8, 2),
                "sell": round(float(r.get("BILLBOARD_SELL_AMT") or 0) / 1e8, 2),
                "reason": (r.get("EXPLANATION") or "")[:28],
            }
    vals = sorted(seen.values(), key=lambda x: -x["net"])
    return {"date": used,
            "top_buy": [x for x in vals if x["net"] > 0][:8],
            "top_sell": [x for x in reversed(vals) if x["net"] < 0][:8]}


def fetch_margin():
    url = ("https://datacenter-web.eastmoney.com/api/data/v1/get?"
           "reportName=RPTA_RZRQ_LSHJ&columns=ALL&source=WEB&client=WEB"
           "&sortColumns=dim_date&sortTypes=-1&pageNumber=1&pageSize=1")
    j = get_json(url, referer="https://data.eastmoney.com/")
    d = (((j.get("result") or {}).get("data")) or [None])[0]
    if not d:
        return None
    return {
        "date": str(d.get("DIM_DATE") or "")[:10],
        "balance": round(float(d.get("RZRQYE") or 0) / 1e8, 1),
        "fin_balance": round(float(d.get("RZYE") or 0) / 1e8, 1),
        "fin_net_buy": round(float(d.get("RZJME") or 0) / 1e8, 2),
        "short_balance": round(float(d.get("RQYE") or 0) / 1e8, 1),
    }


def fetch_futures():
    text = get_text("https://hq.sinajs.cn/list=nf_IF0,nf_IC0,nf_IM0")
    q = parse_hq(text)
    spots = parse_hq(get_text("https://hq.sinajs.cn/list=sh000300,sh000905,sh000852"))
    spec = [("IF", "nf_IF0", "sh000300", "沪深300"),
            ("IC", "nf_IC0", "sh000905", "中证500"),
            ("IM", "nf_IM0", "sh000852", "中证1000")]
    out = []
    for name, sym, spot_sym, spot_name in spec:
        fut = q.get(sym)
        spot = spots.get(spot_sym)
        if not fut or not spot or len(fut) < 8:
            continue
        try:
            price = float(fut[7])
            spot_close = float(spot[3])
        except Exception:  # noqa: BLE001
            continue
        basis = price - spot_close
        out.append({
            "name": name,
            "spot_name": spot_name,
            "price": round(price, 1),
            "spot": round(spot_close, 2),
            "basis": round(basis, 1),
            "basis_pct": round(basis / spot_close * 100, 2) if spot_close else 0.0,
        })
    return out


def fetch_kline(symbol, n=25):
    url = ("https://quotes.sina.cn/cn/api/json_v2.php/CN_MarketDataService.getKLineData?"
           f"symbol={symbol}&scale=240&ma=no&datalen={n}")
    data = get_json(url)
    out = []
    for x in data:
        out.append({"date": x["day"], "open": float(x["open"]), "high": float(x["high"]),
                    "low": float(x["low"]), "close": float(x["close"]),
                    "volume": float(x["volume"])})
    return out


def fetch_index_daily(secid, n=60):
    """东财指数日线，含成交额（元）。secid 例：1.000001 / 0.399001。"""
    url = ("https://push2his.eastmoney.com/api/qt/stock/kline/get?"
           f"secid={secid}&klt=101&fqt=0&lmt={n}&end=20500101"
           "&fields1=f1,f2,f3&fields2=f51,f52,f53,f54,f55,f56,f57")
    j = get_json(url, referer="https://quote.eastmoney.com/")
    rows = []
    for line in ((j.get("data") or {}).get("klines") or []):
        p = str(line).split(",")
        if len(p) < 7:
            continue
        try:
            rows.append({
                "date": p[0],
                "open": float(p[1]), "close": float(p[2]),
                "high": float(p[3]), "low": float(p[4]),
                "volume": float(p[5]), "amount": float(p[6]),
            })
        except (TypeError, ValueError):
            continue
    return rows


def latest_quote_date():
    """行情里最新交易日（新浪 hq 日期字段；失败则退回东财指数日线）。"""
    hq = safe(lambda: parse_hq(get_text("https://hq.sinajs.cn/list=sh000001")), {}, "行情日期")
    f = hq.get("sh000001")
    d = hq_date(f) if f else None
    if d:
        return d
    rows = safe(lambda: fetch_index_daily("1.000001", 5), [], "指数日线")
    return rows[-1]["date"] if rows else None


def fetch_amount_series(days=60):
    """{交易日: 沪深两市成交额(亿)}，用于回填历史 amount。"""
    total = {}
    for secid in ("1.000001", "0.399001"):
        for row in safe(lambda s=secid: fetch_index_daily(s, days), [], f"指数日线 {secid}"):
            total[row["date"]] = total.get(row["date"], 0.0) + row["amount"]
    return {d: round(v / 1e8, 1) for d, v in total.items() if v > 0}


def fetch_watchlist(cfg, target_iso):
    items = cfg.get("watchlist") or []
    if not items:
        return []
    symbols = [sina_symbol(x["code"]) for x in items]
    q = parse_hq(get_text("https://hq.sinajs.cn/list=" + ",".join(symbols)))
    out = []
    for item in items:
        sym = sina_symbol(item["code"])
        f = q.get(sym)
        row = {"code": item["code"], "name": item.get("name") or (f[0] if f else ""),
               "close": None, "pct": None, "ma5": None, "ma10": None, "ma20": None,
               "low": None, "high": None, "signal": "无数据", "level": ""}
        kl = safe(lambda s=sym: fetch_kline(s, 25), [], f"K线 {item['code']}")
        closes = [x["close"] for x in kl]
        if closes:
            row["ma5"] = round(sum(closes[-5:]) / min(5, len(closes)), 2)
            row["ma10"] = round(sum(closes[-10:]) / min(10, len(closes)), 2)
            row["ma20"] = round(sum(closes[-20:]) / min(20, len(closes)), 2)

        use_hq = bool(f and len(f) > 9 and float(f[3]) > 0 and hq_date(f) == target_iso)
        if use_hq:
            close, prev = float(f[3]), float(f[2])
            row.update({"close": round(close, 2),
                        "pct": round((close / prev - 1) * 100, 2) if prev else 0.0,
                        "low": round(float(f[5]), 2),
                        "high": round(float(f[4]), 2)})
        elif closes:
            close = closes[-1]
            prev = closes[-2] if len(closes) > 1 else close
            row.update({"close": round(close, 2),
                        "pct": round((close / prev - 1) * 100, 2) if prev else 0.0,
                        "low": round(kl[-1]["low"], 2),
                        "high": round(kl[-1]["high"], 2)})
        c, pct, ma5, ma10 = row["close"], row["pct"], row["ma5"], row["ma10"]
        if c is None:
            pass
        elif ma5 and ma10 and c < ma5 and c < ma10 and (pct or 0) < 0:
            row["signal"] = "走弱"
            row["level"] = f"跌破MA5 {ma5}"
        elif ma5 and c < ma5:
            row["signal"] = "转弱"
            row["level"] = f"MA5 {ma5} 下方"
        elif ma5 and c >= ma5 and (pct or 0) >= 0:
            row["signal"] = "强势"
            row["level"] = f"站稳MA5 {ma5}"
        else:
            row["signal"] = "震荡"
            row["level"] = f"MA5 {ma5}"
        out.append(row)
    return out


# ----------------------------------------------------------------------------
# 情绪 & 建议
# ----------------------------------------------------------------------------
def compute_sentiment(b):
    lu = b.get("limit_up") or 0
    ld = b.get("limit_down") or 0
    mb = b.get("max_board") or 0
    lb = b.get("lianban") or 0
    s1 = min(100.0, lu * 1.0)
    s2 = max(0.0, 100.0 - ld * 10.0)
    s3 = min(100.0, mb / 10.0 * 100.0)
    s4 = min(100.0, lb / 30.0 * 100.0)
    score = round(0.35 * s1 + 0.25 * s2 + 0.25 * s3 + 0.15 * s4, 1)

    if score < 20:
        stage = "冰点"
    elif score < 40:
        stage = "修复"
    elif score < 60:
        stage = "发酵"
    elif score < 80:
        stage = "高潮"
    else:
        stage = "过热"

    flags = []
    if (b.get("broken_rate") or 0) >= 40:
        flags.append("炸板率偏高")
    if ld >= 10:
        flags.append("跌停扩散")
    if mb >= 6:
        flags.append("高位股加速")
    if lb >= 25:
        flags.append("连板拥挤")
    return {"score": score, "stage": stage, "flags": flags}


def make_advice(d):
    b = d["breadth"]
    s = d["sentiment"]
    secs = d.get("sectors") or []
    cons = d.get("concepts") or []
    stage = s["stage"]
    pos = {"冰点": "0-2成", "修复": "3-5成", "发酵": "5-7成",
           "高潮": "5成以下", "过热": "0-3成"}.get(stage, "3-5成")

    focus = []
    for x in secs[:3]:
        if x.get("pct") is not None:
            focus.append(f"{x['name']}（{x['pct']:+.1f}%）")
    for x in cons[:2]:
        if x.get("pct") is not None:
            focus.append(f"{x['name']}（{x['pct']:+.1f}%）")

    risks = []
    if b.get("broken_rate") and b["broken_rate"] >= 35:
        risks.append(f"炸板率 {b['broken_rate']:.0f}%，追高易吃面")
    if b.get("limit_down", 0) >= 5:
        risks.append(f"跌停 {b['limit_down']} 家，亏钱效应在扩散")
    if b.get("max_board", 0) >= 5:
        risks.append(f"最高板 {b['max_board']} 板，高位股分歧随时到来")
    if b.get("promotion_rate") is not None and b["promotion_rate"] < 20:
        risks.append(f"连板晋级率仅 {b['promotion_rate']:.0f}%，接力意愿弱")
    if not risks:
        risks.append("情绪偏暖，但注意分歧日的第一个炸板")

    summaries = {
        "冰点": "冰点期，先活下来：不抄底、不接力，等跌停数收敛和首板溢价回升。",
        "修复": "修复期，做主线低吸：优先选资金流靠前、有产业逻辑的方向，不追后排。",
        "发酵": "发酵期，主线明确：围绕最强板块的核心龙头做，分歧日低吸、一致日兑现。",
        "高潮": "高潮期，兑现优先：连板高度已高，宁可卖飞，不接最后一棒。",
        "过热": "过热期，防守第一：控制仓位，等一次像样的分歧再考虑出手。",
    }
    summary = summaries.get(stage, summaries["发酵"])
    if focus:
        summary += f" 今日资金主攻：{'、'.join(focus[:3])}。"

    return {
        "position": pos,
        "focus": focus[:6],
        "risks": risks,
        "summary": summary,
    }


# ----------------------------------------------------------------------------
# 历史
# ----------------------------------------------------------------------------
def load_history():
    path = os.path.join(DATA_DIR, "history.json")
    if os.path.exists(path):
        try:
            with open(path, "r", encoding="utf-8") as f:
                return json.load(f)
        except Exception:  # noqa: BLE001
            return []
    return []


def history_row(date_iso, b, amount=None):
    s = compute_sentiment(b)
    return {
        "date": date_iso,
        "score": s["score"],
        "stage": s["stage"],
        "limit_up": b.get("limit_up") or 0,
        "limit_down": b.get("limit_down") or 0,
        "max_board": b.get("max_board") or 0,
        "lianban": b.get("lianban") or 0,
        "broken_rate": b.get("broken_rate"),
        "amount": amount,
    }


def sanitize_history(hist):
    """去掉周末伪交易日、重复日期和明显残缺（无涨停数据）的记录。"""
    by_date = {}
    for r in hist:
        date = str(r.get("date") or "")
        try:
            wd = dt.date.fromisoformat(date).weekday()
        except ValueError:
            continue
        if wd >= 5:
            continue
        if not (r.get("limit_up") or r.get("max_board") or r.get("lianban")):
            continue
        by_date[date] = r
    return [by_date[k] for k in sorted(by_date)]


def fill_history_amounts(hist, series):
    """用指数成交额序列回填历史行里缺失的 amount，返回回填条数。"""
    n = 0
    for r in hist:
        if r.get("amount") is None and series.get(r.get("date")):
            r["amount"] = series[r["date"]]
            n += 1
    return n


def fetch_pool_retry(kind, compact, tries=2):
    """单日池子抓取，空结果重试，缓解东财限流导致的假 0。"""
    for i in range(tries):
        pool = safe(lambda: fetch_pool(kind, compact), [], f"{kind}池 {compact}")
        if pool:
            return pool
        if i + 1 < tries:
            time.sleep(0.8)
    return []


def backfill_history(end_date, days, amounts=None):
    amounts = amounts or {}
    rows = []
    for d in last_n_weekdays(end_date, days):
        compact = d.strftime("%Y%m%d")
        zt = fetch_pool_retry("zt", compact)
        if not zt:
            # 涨停家数为 0 只可能是接口无数据/限流，不能当成真实交易日写进曲线
            print(f"  [跳过] {compact} 涨停池为空（非交易日或接口限流）")
            continue
        dtp = fetch_pool_retry("dt", compact)
        leaders = [int(it.get("lbc") or 1) for it in zt]
        b = {
            "limit_up": len(zt),
            "limit_down": len(dtp),
            "max_board": max(leaders, default=0),
            "lianban": len([x for x in leaders if x >= 2]),
            "broken_rate": None,
        }
        rows.append(history_row(d.isoformat(), b, amounts.get(d.isoformat())))
    return rows


# ----------------------------------------------------------------------------
# 早盘策略：开盘前把隔夜消息面映射成「预期主线」
# ----------------------------------------------------------------------------
MORNING_RULES = [
    ("AI算力", ["算力", "智算", "数据中心", "服务器", "液冷", "光模块", "CPO", "交换机", "英伟达", "GPU", "IDC"],
     "算力看订单与资本开支：服务器招标、液冷渗透率、800G 光模块出货是核心变量"),
    ("半导体", ["半导体", "芯片", "晶圆", "存储", "DRAM", "HBM", "光刻", "封测", "国产替代", "EDA"],
     "涨价与国产替代两条线：存储/模拟看报价，设备材料看验证与订单"),
    ("人形机器人", ["人形机器人", "机器人", "减速器", "丝杠", "灵巧手", "具身智能", "特斯拉机器人"],
     "量产节奏是核心：头部厂商定点、订单、产能爬坡，题材对消息弹性大"),
    ("固态电池", ["固态电池", "半固态", "锂电", "电解液", "负极", "正极", "硫化物"],
     "看中试线与装车进展：硫化物路线、设备与材料环节先行"),
    ("创新药", ["创新药", "临床", "药企", "BD", "License", "医保", "GLP-1", "减肥药", "ADC"],
     "看 BD 金额与临床数据：授权首付、III 期读出、医保谈判是三个催化点"),
    ("商业航天", ["商业航天", "卫星", "火箭", "低空经济", "eVTOL", "无人机", "星座"],
     "看发射计划与订单：卫星组网进度、低空试点城市、整机厂订单"),
    ("核聚变", ["核聚变", "可控核聚变", "核电", "铀", "托卡马克", "BEST"],
     "看项目招标与装置进展：主机、磁体、真空室等核心部件先受益"),
    ("军工", ["军工", "国防", "导弹", "航母", "军贸", "航空发动机"],
     "看订单与军贸：规划落地、外贸订单、发动机放量"),
    ("大消费", ["消费", "零售", "白酒", "食品", "免税", "餐饮", "生育", "育儿补贴", "以旧换新"],
     "看政策与数据：促消费文件、社零数据、补贴落地节奏"),
    ("地产链", ["楼市", "城中村", "保障房", "收储", "房贷", "限购", "房企", "地产"],
     "看政策力度：限购松绑、收储规模、按揭利率"),
    ("券商并购", ["并购重组", "吸收合并", "借壳", "券商合并", "牌照整合", "券商"],
     "并购重组是券商与题材股的共同催化：停牌重组、牌照整合"),
    ("有色资源", ["稀土", "黄金", "铜", "铝", "锂矿", "钨", "锑", "小金属"],
     "看价格与供给：出口管制、库存去化、冶炼减产"),
    ("电力设备", ["电力", "电网", "特高压", "虚拟电厂", "储能", "变压器"],
     "看招标与装机：特高压开工、储能中标、电网投资计划"),
    ("医药医疗", ["医药", "医疗器械", "集采", "疫苗", "CXO"],
     "看集采规则与出海订单，器械看招标放量"),
    ("化工涨价", ["涨价", "提价", "化工", "制冷剂", "钛白粉", "磷矿", "纯碱"],
     "看报价与供给收缩：检修、出口、配额政策"),
    ("传媒游戏", ["游戏", "短剧", "影视", "传媒", "AI视频"],
     "看版号、票房与 AI 应用落地，题材弹性来自爆款"),
    ("数据要素", ["数据要素", "信创", "国产软件", "操作系统", "鸿蒙", "政务云"],
     "看政策与订单：数据确权、政务信创招标"),
]

M_POLICY = re.compile(r"国务院|发改委|工信部|财政部|证监会|央行|金融监管|部委|印发|出台|规划|方案|意见|部署|会议|补贴|减税|降准|降息")
M_DEAL = re.compile(r"订单|中标|签约|合同|采购|涨价|提价|扩产|量产|投产|获批|批文|上市|融资|增资|增持|回购|分红|首发")
# 汇总类快讯会把所有板块都带上，用来推主线只会制造噪音
M_DIGEST = re.compile(r"新闻联播|早间新闻|财经日历|隔夜要闻|盘前必读|三大报|证券报头条|要闻速览|市场综述|开盘前瞻|一周前瞻|惠誉|穆迪|主力资金|净流入居前|净流出居前|资金流向|涨停分析|复盘")
M_ACCIDENT = re.compile(r"爆炸|起火|坠毁|事故|伤亡|救援|善后|泄漏|双开|被查|落马|处分")
# 纯海外行情/外盘价格对 A 股板块的映射极弱（产业类新闻如 CES 展会仍保留）
M_ABROAD = re.compile(r"美股|美债|美联储|LME|COMEX|韩国|KOSPI|日本央行|欧洲央行|纳斯达克|道指|道琼斯|标普|费城|俄罗斯|乌克兰|以色列|塞尔维亚|加拿大|印度|欧盟|沙特|也门|胡塞|美国防长")
M_PRICE_TALK = re.compile(r"收涨|收跌|大涨|大跌|涨超|跌超|报收|收盘|指数|汇率|非农|CPI|复盘")
M_CN = re.compile(r"中国|国内|A股|人民币|沪深|国务院|发改委|工信部|财政部|证监会|央行")
M_FOREIGN = re.compile(r"美国|日本|伊朗|以色列|俄罗斯|欧洲|英国|法国|德国|韩国|印度|欧盟|沙特|马来西亚|加拿大|澳大利亚|巴西|土耳其|乌克兰")

# 昨日涨停题材 → 早盘板块（让“延续/发酵”能对上号）
MORNING_ALIAS = {
    "AI算力": ["DeepSeek", "算力", "华为昇腾", "CPO", "光模块", "液冷", "AI"],
    "半导体": ["半导体", "芯片", "存储", "光刻", "先进封装", "国产替代"],
    "人形机器人": ["人形机器人", "机器人", "减速器", "丝杠"],
    "固态电池": ["固态电池", "锂电", "电解液"],
    "创新药": ["创新药", "医药", "CRO", "医疗器械"],
    "商业航天": ["商业航天", "卫星", "低空经济", "无人机"],
    "核聚变": ["核聚变", "核电"],
    "军工": ["军工", "国防"],
    "大消费": ["大消费", "乳业", "零售", "食品", "白酒", "免税", "中华老字号"],
    "地产链": ["地产", "房地产"],
    "券商并购": ["券商", "并购重组", "IPO"],
    "有色资源": ["稀土", "黄金", "有色", "小金属"],
    "电力设备": ["电力", "电网", "储能", "特高压"],
    "医药医疗": ["医药", "医疗器械", "疫苗"],
    "化工涨价": ["化工", "涨价", "制冷剂"],
    "传媒游戏": ["传媒", "游戏", "影视", "短剧"],
    "数据要素": ["数据要素", "信创", "国产软件", "后量子密码"],
    "农业": ["农业", "种业", "养殖", "生猪"],
}


def morning_target(now):
    """开盘前运行 → 今天；收盘后/周末运行 → 下一个工作日。"""
    d = now.date()
    if d.weekday() < 5 and (now.hour, now.minute) < (9, 30):
        return d
    d += dt.timedelta(days=1)
    while d.weekday() >= 5:
        d += dt.timedelta(days=1)
    return d


def next_weekday_after(iso):
    d = dt.date.fromisoformat(iso) + dt.timedelta(days=1)
    while d.weekday() >= 5:
        d += dt.timedelta(days=1)
    return d


def _match_group(name, kws, groups):
    keys = [name] + MORNING_ALIAS.get(name, [])
    for g in groups:
        gn = g.get("name") or ""
        if gn == name or any(k == gn or (len(k) >= 2 and k in gn) for k in keys):
            return g
    for g in groups:
        gn = g.get("name") or ""
        if any(k in gn for k in kws):
            return g
    return None


def build_morning(cand, prev_iso, news, prev_d, now):
    """把隔夜快讯映射到板块，给出强度、阶段、相关个股与观察点。"""
    raw_count = len(news)
    news = [n for n in news if not M_DIGEST.search(n["text"]) and not M_ACCIDENT.search(n["text"])]
    groups = (prev_d.get("reason_news") or {}).get("groups") or []
    leaders = prev_d.get("leaders") or []
    watch = prev_d.get("watchlist") or []
    themes = []
    for name, kws, logic in MORNING_RULES:
        hits, seen = [], set()
        for n in reversed(news):
            t = n["text"]
            if (M_ABROAD.search(t) or M_FOREIGN.search(t)) and not M_CN.search(t):
                continue
            title = t.split("】")[0] if "】" in t else t[:40]
            if name not in title:
                core_in_title = sum(1 for k in kws[:3] if k in title)
                all_in_title = sum(1 for k in kws if k in title)
                all_in_text = sum(1 for k in kws if k in t)
                if core_in_title == 0 and all_in_title < 2 and all_in_text < 3:
                    continue
            if name in ("有色资源", "化工涨价", "农业") and re.search(r"下跌|走低|下探|回落|收跌|跌超", t):
                continue
            k = news_title_key(t)
            if k in seen:
                continue
            seen.add(k)
            hits.append(n)
            if len(hits) >= 10:
                break
        if not hits:
            continue

        top = hits[:4]
        has_policy = any(M_POLICY.search(n["text"]) for n in top)
        has_deal = any(M_DEAL.search(n["text"]) for n in top)
        score = sum(2.0 * (1.4 if n["time"][:10] == cand.isoformat() else 1.0) for n in top)
        score += (2.0 if has_policy else 0) + (1.5 if has_deal else 0)
        score += min(len(hits) - 1, 3) * 0.5      # 消息密度

        g = _match_group(name, kws, groups)
        sup = (g or {}).get("support") or {}
        n_up = int(sup.get("n") or 0)
        if n_up >= 4:
            score += 2.0
        elif n_up >= 2:
            score += 1.0
        pct = sup.get("pct")
        if pct is not None:
            if pct >= 1.5:
                score += 1.0
            elif pct <= -1.5:
                score -= 1.5
        if score < 5:
            continue

        if (has_policy or has_deal) and len(hits) >= 2 and (n_up >= 2 or (pct is not None and pct >= 1.5)):
            level = "强"
        elif len(hits) >= 2 or n_up >= 2:
            level = "中"
        else:
            level = "观察"
        stage = "发酵中" if n_up >= 4 else ("延续" if n_up >= 2 else ("退潮" if g else "新增"))

        picks = []
        for x in leaders:
            blob = (x.get("reason") or "") + " " + (x.get("sector") or "")
            if name in blob or any(k in blob for k in kws[:6]):
                picks.append(x)
        picks.sort(key=lambda x: (-(x.get("board") or 0), -(x.get("seal") or 0)))
        stocks = [{"name": x.get("name"), "code": x.get("code"),
                   "why": ((x.get("days") or "") + " · 封单 " + str(x.get("seal") or 0) + " 亿")}
                  for x in picks[:4]]
        if not stocks:
            blob = " ".join(n["text"] for n in hits[:3])
            for w in watch:
                if w.get("name") and w["name"] in blob:
                    stocks.append({"name": w.get("name"), "code": w.get("code"), "why": "自选股，被消息提及"})

        if g:
            bits = []
            if pct is not None:
                bits.append(f"板块 {pct:+.2f}%")
            if n_up:
                bits.append(f"涨停 {n_up} 家")
            if sup.get("cont"):
                bits.append(f"连板 {sup['cont']} 家")
            watch_tip = (("昨日 " + "、".join(bits) + "；") if bits else "") + \
                "竞价高开 >1% 且 9:40 前出现 2 只以上封板 → 承接有效，可打首板或龙头；" \
                "高开低走、首板炸板率 >40% → 按一日游处理，不追"
        else:
            watch_tip = "昨日无对应板块数据；竞价看同题材是否有 2 只以上高开，若无跟风则按个股行情对待"

        themes.append({
            "name": name,
            "score": round(score, 1),
            "level": level,
            "stage": stage,
            "logic": logic,
            "watch": watch_tip,
            "stocks": stocks,
            "news": [{"time": n["time"][5:16], "text": n["text"][:160], "url": n.get("url") or "",
                      "kind": "催化"} for n in hits[:3]],
        })

    themes.sort(key=lambda x: -x["score"])
    # 同一条快讯只归给最强的题材，避免几个板块反复出现同一条消息
    used_news, kept = set(), []
    for t in themes:
        fresh = []
        for n in t["news"]:
            k = news_title_key(n["text"])
            if k in used_news:
                continue
            used_news.add(k)
            fresh.append(n)
        if len(fresh) < 2:
            continue
        t["news"] = fresh[:3]
        kept.append(t)
    themes = kept[:6]

    sent = prev_d.get("sentiment") or {}
    money = prev_d.get("money") or {}
    breadth = prev_d.get("breadth") or {}
    names = [t["name"] for t in themes]
    strong = [t["name"] for t in themes if t["level"] == "强"]

    plan = []
    if themes:
        head = "、".join(names[:3])
        plan.append({"title": "主攻方向", "text": f"隔夜信息集中在 {head}；开盘先看这几条线的集合竞价与首板承接，只做有跟风的那一条。"})
    else:
        plan.append({"title": "主攻方向", "text": "隔夜没有强催化，按防守处理：不追高、不轻易开新仓，等盘中出现明确主线再跟。"})
    if strong:
        plan.append({"title": "参与方式", "text": f"{'、'.join(strong)} 属强预期：竞价高开 1%–4% 且 9:35 前有封板可参与首板/二板；高开超过 6% 不追，等回踩。"})
    plan.append({"title": "节奏纪律", "text": "9:25 看竞价（高开家数与金额），9:35 看首板封板，10:00 看炸板率；三次确认后再决定是否加仓。"})
    if sent.get("stage") in ("冰点", "过热"):
        plan.append({"title": "仓位", "text": f"上一交易日情绪处于「{sent.get('stage')}」，早盘只做观察仓（1–2 成），确认修复后再加。"})
    else:
        plan.append({"title": "仓位", "text": f"上一交易日情绪「{sent.get('stage')}」，可按 {prev_d.get('advice', {}).get('position', '5–7 成')} 的框架，先建底仓、盘中确认后加。"})

    risks = []
    if int(breadth.get("max_board") or 0) >= 5:
        risks.append(f"高位板已到 {breadth.get('max_board')} 板，分歧随时出现，不接加速板。")
    if int(breadth.get("limit_down") or 0) >= 5:
        risks.append(f"上一交易日跌停 {breadth.get('limit_down')} 家，亏钱效应未消，接力需谨慎。")
    if (money.get("amount_chg_pct") or 0) <= -10:
        risks.append(f"成交额环比 {money.get('amount_chg_pct')}%，量能萎缩，题材持续性差。")
    risks.append("早盘依据的是隔夜静态消息，开盘后以竞价与盘口为准，消息兑现即卖点。")

    return {
        "title": "早盘策略",
        "date": cand.isoformat(),
        "weekday": WEEK_CN[cand.weekday()],
        "generated_at": now.strftime("%Y-%m-%d %H:%M:%S"),
        "prev_date": prev_iso,
        "window": "",
        "prev": {
            "date": prev_iso,
            "score": sent.get("score"),
            "stage": sent.get("stage"),
            "limit_up": breadth.get("limit_up"),
            "limit_down": breadth.get("limit_down"),
            "max_board": breadth.get("max_board"),
            "lianban": breadth.get("lianban"),
            "amount": money.get("total_amount"),
            "amount_chg_pct": money.get("amount_chg_pct"),
            "position": (prev_d.get("advice") or {}).get("position"),
        },
        "themes": themes,
        "plan": plan,
        "risks": risks,
        "news_count": len(news),
        "news_raw": raw_count,
    }


def write_morning_report(m):
    os.makedirs(REPORT_DIR, exist_ok=True)
    L = []
    L.append(f"# {m['date']} {m['weekday']} 早盘策略")
    L.append("")
    L.append(f"> 生成 {m['generated_at']}｜信息窗口 {m['window']}｜上一交易日 {m['prev_date']}｜扫过快讯 {m['news_count']} 条")
    L.append("")
    p = m.get("prev") or {}
    L.append("## 一、情绪承接")
    L.append("")
    L.append(f"- 上一交易日：情绪 {p.get('score')}（{p.get('stage')}），涨停 {p.get('limit_up')} 家、跌停 {p.get('limit_down')} 家、最高板 {p.get('max_board')} 板、连板 {p.get('lianban')} 家")
    amt = p.get("amount")
    if amt:
        chg = p.get("amount_chg_pct")
        L.append(f"- 两市成交额 {amt:.0f} 亿" + (f"（环比 {chg:+.1f}%）" if chg is not None else ""))
    if p.get("position"):
        L.append(f"- 参考仓位：{p.get('position')}")
    L.append("")
    L.append("## 二、隔夜预期主线")
    L.append("")
    if not m["themes"]:
        L.append("隔夜没有找到足够强的催化，今日以防守为主。")
        L.append("")
    for i, t in enumerate(m["themes"], 1):
        L.append(f"### {i}. {t['name']} · {t['level']}预期｜{t['stage']}")
        L.append("")
        for n in t["news"]:
            L.append(f"- `{n['time']}` {n['text']}" + (f"（[链接]({n['url']})）" if n.get("url") else ""))
        if t["stocks"]:
            L.append("- 相关个股：" + "、".join(f"{s['name']}({s['code']})" for s in t["stocks"]))
        L.append(f"- 逻辑：{t['logic']}")
        L.append(f"- 观察点：{t['watch']}")
        L.append("")
    L.append("## 三、操作计划")
    L.append("")
    for x in m["plan"]:
        L.append(f"- **{x['title']}**：{x['text']}")
    L.append("")
    L.append("## 四、风险提示")
    L.append("")
    for r in m["risks"]:
        L.append(f"- {r}")
    L.append("")
    L.append("---")
    L.append("")
    L.append("*早盘策略由规则引擎根据隔夜公开快讯生成，只做方向提示，不构成投资建议。*")
    path = os.path.join(REPORT_DIR, f"{m['date']}-morning.md")
    with open(path, "w", encoding="utf-8") as f:
        f.write("\n".join(L))
    return path


def main_morning():
    now = dt.datetime.now()
    no_news = "--no-news" in sys.argv[1:]

    cand = morning_target(now)
    latest = safe(latest_quote_date, None, "最新交易日")
    if latest and cand.isoformat() <= latest:
        cand = next_weekday_after(latest)
        if cand <= now.date():
            nxt = now.date() + dt.timedelta(days=1)
            while nxt.weekday() >= 5:
                nxt += dt.timedelta(days=1)
            cand = max(cand, nxt)
    prev = prev_weekday(cand)
    prev_iso = prev.isoformat()
    print(f"早盘策略：{cand.isoformat()} {WEEK_CN[cand.weekday()]}（上一交易日 {prev_iso}）")

    prev_d = {}
    try:
        with open(os.path.join(DATA_DIR, "latest.json"), "r", encoding="utf-8") as f:
            prev_d = json.load(f)
    except Exception:  # noqa: BLE001
        prev_d = {}
    if prev_d and prev_d.get("date") != prev_iso:
        print(f"  [提示] data/latest.json 是 {prev_d.get('date')} 的，不是 {prev_iso}，按最接近的一份使用。")

    win_start = f"{prev_iso} 15:00:00"
    now_s = now.strftime("%Y-%m-%d %H:%M:%S")
    open_s = f"{cand.isoformat()} 09:00:00"
    win_end = min(now_s, open_s)
    news = []
    if not no_news:
        news = safe(lambda: fetch_sina_news(win_start), [], "7×24 快讯")
        news = [x for x in news if win_start <= x["time"] <= win_end]
    print(f"  信息窗口 {win_start[:16]} ~ {win_end[:16]}，快讯 {len(news)} 条")
    if not news:
        print("  [提示] 没有取到快讯，早盘结论会偏保守。")

    m = build_morning(cand, prev_iso, news, prev_d, now)
    m["window"] = f"{win_start[:16]} ~ {win_end[:16]}"

    write_js("morning.js", "ASHARE_MORNING", m)
    with open(os.path.join(DATA_DIR, "morning.json"), "w", encoding="utf-8") as f:
        json.dump(m, f, ensure_ascii=False, indent=1)
    path = write_morning_report(m)

    names = "、".join(f"{t['name']}({t['level']})" for t in m["themes"]) or "无明显主线"
    print(f"  预期主线：{names}")
    print(f"  报告：{path}")
    print("  打开 index.html 查看「早盘」模块")


# ----------------------------------------------------------------------------
# 输出
# ----------------------------------------------------------------------------
def write_js(filename, var_name, obj):
    os.makedirs(DATA_DIR, exist_ok=True)
    path = os.path.join(DATA_DIR, filename)
    with open(path, "w", encoding="utf-8") as f:
        f.write(f"window.{var_name} = ")
        json.dump(obj, f, ensure_ascii=False, indent=1)
        f.write(";\n")
    return path


def fmt(v, suffix="", nd=0, sign=False):
    if v is None:
        return "—"
    if isinstance(v, (int, float)):
        s = f"{v:+,.{nd}f}" if sign else f"{v:,.{nd}f}"
        return s + suffix
    return f"{v}{suffix}"


def write_report(d):
    os.makedirs(REPORT_DIR, exist_ok=True)
    path = os.path.join(REPORT_DIR, f"{d['date']}.md")
    L = []
    L.append(f"# {d['title']} · {d['date']}（{d['weekday']}）\n")
    L.append(f"> 生成时间：{d['generated_at']}　|　情绪温度：**{d['sentiment']['score']}**（{d['sentiment']['stage']}）　|　建议仓位：**{d['advice']['position']}**\n")
    if d["generated_at"][:10] != d["date"]:
        L.append(f"> 注：抓取于 {d['generated_at'][:10]}，对应最近交易日 **{d['date']}** 的数据。\n")

    L.append("## 一、市场概览\n")
    L.append("| 指数 | 收盘 | 涨跌幅 | 成交额(亿) |")
    L.append("|---|---:|---:|---:|")
    for x in d["indices"]:
        L.append(f"| {x['name']} | {fmt(x['close'], '', 2)} | {fmt(x['pct'], '%', 2, True)} | {fmt(x['amount'], '', 0)} |")
    L.append("")

    b = d["breadth"]
    L.append("## 二、情绪指标\n")
    L.append(f"- 涨停 **{b['limit_up']}** 家 / 跌停 **{b['limit_down']}** 家 / 炸板 **{b['broken']}** 家（炸板率 {b['broken_rate']}%）")
    L.append(f"- 最高板 **{b['max_board']}** 板 / 连板 **{b['lianban']}** 家 / 连板晋级率 **{fmt(b['promotion_rate'], '%', 1)}**")
    stale_txt = f"（缓存 {b['breadth_date']}）" if b.get("stale") and b.get("breadth_date") else ("（缓存数据）" if b.get("stale") else "")
    L.append(f"- 上涨 **{b['up']}** 家 / 下跌 **{b['down']}** 家 / 平盘 **{b['flat']}** 家" + stale_txt)
    chg_pct = d["money"].get("amount_chg_pct")
    chg_txt = fmt(d["money"]["amount_chg"], ' 亿', 0)
    if chg_pct is not None:
        chg_txt += f"（{fmt(chg_pct, '%', 1, True)}）"
    L.append(f"- 两市成交额 **{fmt(d['money']['total_amount'], ' 亿', 0)}**，环比 {chg_txt}")
    L.append("")

    L.append("## 三、资金与外围\n")
    m = d["money"]
    L.append(f"- 两融余额 **{fmt(m['margin_balance'], ' 亿', 0)}**，融资净买入 **{fmt(m['fin_net_buy'], ' 亿', 1)}**")
    for f in d["futures"]:
        L.append(f"- {f['name']} 基差 **{fmt(f['basis'], ' 点', 1, True)}**（{fmt(f['basis_pct'], '%', 2, True)}）")
    L.append("")

    L.append("## 四、热点板块\n")
    L.append("| 行业 | 涨跌幅 | 主力净额(亿) | 领涨股 |")
    L.append("|---|---:|---:|---|")
    for x in d["sectors"][:8]:
        L.append(f"| {x['name']} | {fmt(x['pct'], '%', 2, True)} | {fmt(x['net'], '', 2, True)} | {x['leader']} |")
    L.append("")

    L.append("## 五、龙头梯队\n")
    L.append("| 股票 | 板数 | 行业 | 涨停原因 | 封单(亿) |")
    L.append("|---|---:|---|---|---:|")
    for x in d["leaders"]:
        L.append(f"| {x['name']}({x['code']}) | {x['board']} | {x['sector']} | {x.get('reason') or '—'} | {fmt(x['seal'], '', 2)} |")
    L.append("")

    rn = d.get("reason_news") or {}
    groups = rn.get("groups") or []
    L.append("## 六、涨停原因 × 消息面\n")
    if rn.get("window"):
        L.append(f"> 快讯窗口：{rn['window']}（来源：新浪 7×24）\n")
    L.append("> 判定口径：催化 = 有事件（IPO/政策/订单/涨价等）+ 量化事实或板块资金印证；"
             "只有行情描述算「盘面」，两者都不沾的不展示。\n")
    if not groups:
        L.append("- 未获取到涨停原因数据。\n")
    for g in groups[:8]:
        s = g.get("support") or {}
        facts = [f"涨停 {s.get('n', g['count'])} 家"]
        if (s.get("max_board") or 1) > 1:
            facts.append(f"最高 {s['max_board']} 板")
        if s.get("seal"):
            facts.append(f"封单 {s['seal']} 亿")
        head = f"**{g['name']}**（{' · '.join(facts)}）"
        if g.get("stocks"):
            head += "　" + "、".join(g["stocks"][:5])
        L.append(head)
        if s.get("board"):
            pct = s.get("pct")
            parts = [f"板块 {pct:+.2f}%" if isinstance(pct, (int, float)) else "板块 —"]
            if s.get("net") is not None:
                net = s["net"]
                parts.append(f"主力{'净流入' if net >= 0 else '净流出'} {abs(net):.2f} 亿")
            if s.get("up") is not None and s.get("down") is not None:
                parts.append(f"涨跌 {s['up']}:{s['down']}")
            if s.get("n_up"):
                parts.append(f"板块涨停 {s['n_up']} 家")
            if s.get("cont"):
                parts.append(f"连板 {s['cont']} 家")
            L.append(f"  数据印证：{s['board']}　{'　'.join(parts)}　→ **{g.get('signal') or '—'}**")
        if g.get("logic"):
            L.append(f"  传导逻辑：{g['logic']}")
        drv = g.get("driver") or {}
        if drv.get("text"):
            dtxt = drv["text"]
            if len(dtxt) > 130:
                dtxt = dtxt[:128] + "…"
            L.append(f"  代表驱动（{drv.get('name', '')}）：{dtxt}")
        if not (g.get("news") or []):
            L.append("  - 今日没有找到有事实或资金支撑的催化。")
        for n in (g.get("news") or [])[:2]:
            t = str(n.get("time", ""))[5:16]
            txt = str(n.get("text", ""))
            if len(txt) > 90:
                txt = txt[:88] + "…"
            link = f"（[链接]({n['url']})）" if n.get("url") else ""
            kind = n.get("kind") or ""
            L.append(f"  - `{t}` {kind}　{txt}{link}")
        L.append("")

    news = rn.get("news") or []
    if news:
        L.append("### 相关快讯\n")
        for n in news[:10]:
            t = str(n.get("time", ""))[5:16]
            txt = str(n.get("text", ""))
            if len(txt) > 110:
                txt = txt[:108] + "…"
            link = f"（[链接]({n['url']})）" if n.get("url") else ""
            kind = n.get("kind") or ""
            L.append(f"- `{t}` {kind}　{txt}{link}")
        L.append("")

    L.append(f"## 七、龙虎榜（{d['lhb'].get('date', '')}）\n")
    L.append("**净买入前列**\n")
    L.append("| 股票 | 涨跌幅 | 净买入(亿) | 上榜原因 |")
    L.append("|---|---:|---:|---|")
    for x in d["lhb"]["top_buy"]:
        L.append(f"| {x['name']}({x['code']}) | {fmt(x['pct'], '%', 2, True)} | {fmt(x['net'], '', 2, True)} | {x['reason']} |")
    L.append("\n**净卖出前列**\n")
    L.append("| 股票 | 涨跌幅 | 净卖出(亿) | 上榜原因 |")
    L.append("|---|---:|---:|---|")
    for x in d["lhb"]["top_sell"]:
        L.append(f"| {x['name']}({x['code']}) | {fmt(x['pct'], '%', 2, True)} | {fmt(x['net'], '', 2, True)} | {x['reason']} |")
    L.append("")

    L.append("## 八、自选股\n")
    L.append("| 股票 | 收盘 | 涨跌幅 | MA5 | MA10 | 信号 | 关键位 |")
    L.append("|---|---:|---:|---:|---:|---|---|")
    for x in d["watchlist"]:
        L.append(f"| {x['name']}({x['code']}) | {fmt(x['close'], '', 2)} | {fmt(x['pct'], '%', 2, True)} | {fmt(x['ma5'], '', 2)} | {fmt(x['ma10'], '', 2)} | {x['signal']} | {x['level']} |")
    L.append("")

    L.append("## 九、次日策略\n")
    L.append(f"- **仓位建议：{d['advice']['position']}**")
    L.append(f"- **关注方向：** {'、'.join(d['advice']['focus']) or '—'}")
    L.append("- **风险提示：**")
    for r in d["advice"]["risks"]:
        L.append(f"  - {r}")
    L.append(f"\n> {d['advice']['summary']}\n")
    L.append("---")
    L.append("*数据来源：东方财富、同花顺、新浪财经。本报告为量化规则生成，不构成投资建议。*")

    with open(path, "w", encoding="utf-8") as f:
        f.write("\n".join(L))
    return path


# ----------------------------------------------------------------------------
# 主流程
# ----------------------------------------------------------------------------
def main():
    if "--morning" in sys.argv[1:]:
        main_morning()
        return
    args = sys.argv[1:]
    target = None
    breadth_override = None
    amount_chg_override = None
    no_backfill = False
    no_news = False
    i = 0
    while i < len(args):
        a = args[i]
        if a == "--date" and i + 1 < len(args):
            target = dt.date.fromisoformat(args[i + 1]); i += 2
        elif a == "--breadth" and i + 1 < len(args):
            parts = [int(x) for x in args[i + 1].split(",")]
            breadth_override = {"up": parts[0], "down": parts[1], "flat": parts[2] if len(parts) > 2 else 0}
            i += 2
        elif a == "--amount-chg" and i + 1 < len(args):
            amount_chg_override = float(args[i + 1]); i += 2
        elif a == "--no-backfill":
            no_backfill = True; i += 1
        elif a == "--no-news":
            no_news = True; i += 1
        else:
            i += 1

    now = dt.datetime.now()
    if target is None:
        target = now.date()
        if now.hour < 9 or (now.hour == 9 and now.minute < 30):
            target = prev_weekday(target)
    date_iso = target.isoformat()

    # 周末/节假日/未开盘时，行情日期会落后于目标日：归一到最近交易日，
    # 否则东财池子会返回上一交易日数据，历史里就多出一条“假交易日”。
    actual_iso = safe(latest_quote_date, None, "最新交易日")
    if actual_iso and actual_iso < date_iso:
        print(f"  {date_iso} 尚无行情，改用最近交易日 {actual_iso}。")
        target = dt.date.fromisoformat(actual_iso)
        date_iso = actual_iso
    date_compact = target.strftime("%Y%m%d")
    prev_compact = prev_weekday(target).strftime("%Y%m%d")

    print(f"[1/6] 采集 {date_iso} 数据 ...")
    indices = safe(lambda: fetch_indices(date_iso), [], "指数行情")
    breadth = safe(fetch_breadth, None, "涨跌家数")
    if breadth_override:
        breadth = dict(breadth_override, stale=False, date=date_iso)
        try:
            with open(BREADTH_CACHE, "w", encoding="utf-8") as f:
                json.dump(breadth, f, ensure_ascii=False)
        except Exception:  # noqa: BLE001
            pass
    pools = safe(lambda: fetch_pools(date_compact, prev_compact), None, "涨停/跌停/炸板池")
    for attempt in range(3):
        if pools and (pools["limit_up"] or pools["limit_down"]):
            break
        if target == now.date() and now.hour >= 15 and attempt < 2:
            print(f"  涨停池为空，90 秒后重试（{attempt + 1}/2）...")
            time.sleep(90)
            pools = safe(lambda: fetch_pools(date_compact, prev_compact), pools,
                         "涨停/跌停/炸板池(重试)")
        else:
            break
    sectors = safe(lambda: fetch_ths_sectors("hy"), [], "行业资金流")
    concepts = safe(lambda: fetch_ths_sectors("gn"), [], "概念资金流")
    stock_flows = safe(fetch_ths_stock_flow, [], "个股资金流")
    lhb = safe(lambda: fetch_lhb(date_iso), {"top_buy": [], "top_sell": []}, "龙虎榜")
    margin = safe(fetch_margin, None, "两融")
    futures = safe(fetch_futures, [], "期指")
    watchlist = safe(lambda: fetch_watchlist(load_config(), date_iso), [], "自选股")

    if not pools:
        pools = {"limit_up": 0, "limit_down": 0, "broken": 0, "broken_rate": 0,
                 "max_board": 0, "lianban": 0, "promotion_rate": None,
                 "prev_limit_up": 0, "leaders": [], "limit_down_list": []}
    if not indices:
        print("  [跳过] 指数行情为空，保留上一份数据。")
        return
    if not pools or (pools["limit_up"] == 0 and pools["limit_down"] == 0):
        print("  [跳过] 未获取到涨停/跌停数据（非交易日或接口未更新），保留上一份数据。")
        return

    if not breadth:
        breadth = {"up": 0, "down": 0, "flat": 0}

    sectors.sort(key=lambda x: (x["pct"] is None, -(x["pct"] or 0)))
    concepts.sort(key=lambda x: (x["pct"] is None, -(x["pct"] or 0)))
    sectors_by_net = sorted([x for x in sectors if x["net"] is not None], key=lambda x: -x["net"])
    concepts_by_net = sorted([x for x in concepts if x["net"] is not None], key=lambda x: -x["net"])
    flows_sorted = sorted([x for x in stock_flows if x["net"] is not None], key=lambda x: -x["net"])

    reasons = safe(lambda: fetch_limit_up_reasons(date_compact), {}, "涨停原因")
    for x in pools["leaders"]:
        r = reasons.get(x["code"])
        if r:
            x["reason"] = r["reason"]
            if r["days"]:
                x["days"] = r["days"]
            if r["first"]:
                x["first_time"] = r["first"]

    # 消息面窗口：前一自然日 15:00 到目标日收盘（盘后公告不具备“催化”意义）
    win_start = f"{(target - dt.timedelta(days=1)).isoformat()} 15:00:00"
    win_end = f"{date_iso} 15:00:00"
    news_items = []
    if not no_news:
        news_items = safe(lambda: fetch_sina_news(win_start), [], "7×24 快讯")
        news_items = [x for x in news_items if win_start <= x["time"] <= win_end]
    ths_blocks, ths_info = safe(lambda: fetch_ths_blocks(date_compact), ({}, {}), "同花顺涨停板块")
    for x in pools["leaders"]:
        info = ths_info.get(x["code"]) or {}
        if info.get("info") and not x.get("info"):
            x["info"] = info["info"]
    boards = {}
    for kind in ("concept", "industry"):
        for k, v in safe(lambda kk=kind: fetch_em_boards(kk), {}, f"板块行情 {kind}").items():
            boards.setdefault(k, v)
    for k, v in ths_blocks.items():
        boards.setdefault(k, v)
    reason_news = build_reason_news(pools["leaders"], news_items, boards)
    reason_news["window"] = f"{win_start[:16]} ~ {date_iso} 15:00"
    matched = sum(1 for g in reason_news["groups"] if g["support"].get("board"))
    print(f"  涨停原因 {sum(1 for x in pools['leaders'] if x.get('reason'))}/{len(pools['leaders'])} 只，"
          f"快讯 {len(news_items)} 条，板块印证 {matched}/{len(reason_news['groups'])} 个题材")

    hist = sanitize_history(load_history())
    amount_series = safe(fetch_amount_series, {}, "历史成交额")

    amts = [x["amount"] for x in indices
            if x["name"] in ("上证指数", "深证成指") and x.get("amount")]
    total_amount = round(sum(amts), 1) if amts else None
    if total_amount is None:
        total_amount = amount_series.get(date_iso)
    filled = fill_history_amounts(hist, amount_series)
    if filled:
        print(f"  回填历史成交额 {filled} 条")

    amount_chg = amount_chg_override
    amount_chg_pct = None
    prev_row = next((r for r in reversed(hist)
                     if r["date"] < date_iso and r.get("amount")), None)
    if amount_chg is None and prev_row and total_amount:
        amount_chg = round(total_amount - prev_row["amount"], 1)
    if amount_chg is not None and prev_row and prev_row.get("amount"):
        amount_chg_pct = round(amount_chg / prev_row["amount"] * 100, 1)

    sentiment = compute_sentiment(pools)
    d = {
        "title": load_config().get("report_title", "A股情绪复盘"),
        "date": date_iso,
        "weekday": WEEK_CN[target.weekday()],
        "generated_at": now.strftime("%Y-%m-%d %H:%M:%S"),
        "indices": indices,
        "breadth": {
            "up": breadth.get("up", 0),
            "down": breadth.get("down", 0),
            "flat": breadth.get("flat", 0),
            "stale": bool(breadth.get("stale")),
            "breadth_date": breadth.get("date"),
            "limit_up": pools["limit_up"],
            "limit_down": pools["limit_down"],
            "broken": pools["broken"],
            "broken_rate": pools["broken_rate"],
            "max_board": pools["max_board"],
            "lianban": pools["lianban"],
            "promotion_rate": pools["promotion_rate"],
            "prev_limit_up": pools["prev_limit_up"],
        },
        "money": {
            "total_amount": total_amount,
            "amount_chg": amount_chg,
            "amount_chg_pct": amount_chg_pct,
            "margin_balance": margin["balance"] if margin else None,
            "fin_net_buy": margin["fin_net_buy"] if margin else None,
            "margin_date": margin["date"] if margin else None,
        },
        "sectors": sectors[:12],
        "sectors_net_top": sectors_by_net[:8],
        "sectors_net_bottom": sectors_by_net[-5:][::-1],
        "concepts": concepts[:12],
        "concepts_net_top": concepts_by_net[:8],
        "stock_flows": flows_sorted[:10],
        "leaders": [x for x in pools["leaders"] if x["board"] >= 2]
                   + [x for x in pools["leaders"] if x["board"] < 2][:6],
        "reason_news": reason_news,
        "limit_down_list": pools["limit_down_list"],
        "lhb": lhb,
        "futures": futures,
        "watchlist": watchlist,
        "sentiment": sentiment,
    }
    d["advice"] = make_advice(d)

    print("[2/6] 更新历史 ...")
    row = history_row(date_iso, pools, total_amount)
    if no_backfill:
        hist = [r for r in hist if r["date"] != date_iso] + [row]
    elif len(hist) < 5 or (hist and hist[-1]["date"] < prev_weekday(target).isoformat()):
        print("  回溯最近 25 个交易日 ...")
        hist = backfill_history(target, 25, amount_series)
        hist = [r for r in hist if r["date"] != date_iso] + [row]
    else:
        hist = [r for r in hist if r["date"] != date_iso] + [row]
    hist = sanitize_history(hist)[-30:]

    print("[3/6] 写入数据文件 ...")
    write_js("latest.js", "ASHARE", d)
    write_js("history.js", "ASHARE_HISTORY", hist)
    with open(os.path.join(DATA_DIR, "latest.json"), "w", encoding="utf-8") as f:
        json.dump(d, f, ensure_ascii=False, indent=1)
    with open(os.path.join(DATA_DIR, "history.json"), "w", encoding="utf-8") as f:
        json.dump(hist, f, ensure_ascii=False, indent=1)

    print("[4/6] 生成 Markdown 复盘 ...")
    report_path = write_report(d)

    print("[5/6] 完成")
    print(f"  日期: {date_iso}  情绪: {sentiment['score']} ({sentiment['stage']})  "
          f"涨停: {pools['limit_up']}  跌停: {pools['limit_down']}  最高板: {pools['max_board']}")
    print(f"  报告: {report_path}")
    print("[6/6] 打开 index.html 查看")


def load_config():
    if os.path.exists(CONFIG_PATH):
        try:
            with open(CONFIG_PATH, "r", encoding="utf-8") as f:
                return json.load(f)
        except Exception:  # noqa: BLE001
            pass
    return {"watchlist": [], "report_title": "A股情绪复盘", "history_days": 25}


if __name__ == "__main__":
    main()
