# -*- coding: utf-8 -*-
"""
大然航空（bingtrip.cn）航班搜索爬虫
仅用于个人学习与安全研究，请勿用于任何商业用途。

接口依据本地抓包中的两条成功响应（未随仓库提供）：
    GET /bingtrip/search
        ?currency=CNY&sid=<sid>&tripType=1
        &depart_city=CAN&arrive_city=SIN&depart_day=2026-11-22&return_day=
        &depart_type=1&arrive_type=1&adultNumber=1&childNumber=0&infantNumber=0
        &classGrade=all&is_nonstop_only=no&languageType=1&_=<random>

鉴权（实测结论，和 HAR 一致）：
    * 必须带 Cookie: sid=<sid>; tn=<tn>，缺 tn 直接 401；query 里的 sid 只是摆设；
    * 无航班时返回 {"ret":40001,"msg":"查询无航班","data":null}，属正常结果。

响应结构：
    data.routings[] = {
        adultPrice, adultTax, childPrice, childTax, invoiceType,
        fromSegments = {carrier, depAirport, arrAirport, depTime:"202611221045",
                        arrTime, transferCount, stopCount, total_duration_time(分钟),
                        arrCrossDay, cabinGrade, transit:"直达"/中转城市, segments:[{flightNumber,...}]}
    }

用法示例：
    # 中国全部城市、单日、双向（默认 scope=domestic）
    python search_crawler.py --date 2026-11-22

    # 国际线：中国所有城市 → 境外所有城市（量很大，先用 --max-dests 试）
    python search_crawler.py --scope international --date 2026-11-22 --max-dests 50 --dry-run
    python search_crawler.py --scope international --date 2026-11-22 --max-origins 5 --max-dests 30

    # 国际线：只飞某个国家 / 手动指定航线
    python search_crawler.py --scope international --dest-country 日本 --date 2026-11-22
    python search_crawler.py --origin CAN,SZX --dest SIN,BKK,TYO --date 2026-11-22

    # 指定起降城市 + 日期区间
    python search_crawler.py --origin CAN,SHA --dest SIN,BKK --start-date 2026-11-22 --end-date 2026-11-24

    # 先看看要跑多少任务
    python search_crawler.py --date 2026-11-22 --dry-run

    # 断点续跑（默认就会跳过 done/empty），重跑失败任务
    python search_crawler.py --date 2026-11-22 --retry-errors

    # 导出 CSV
    python search_crawler.py --export-csv flights.csv
"""

import argparse
import csv
import gzip
import json
import os
import random
import re
import sqlite3
import sys
import threading
import time
from datetime import date as _date
from datetime import datetime, timedelta
from queue import Empty, Queue
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import ProxyHandler, Request, build_opener

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
if BASE_DIR not in sys.path:
    sys.path.insert(0, BASE_DIR)

import proxy_pool  # noqa: E402  同目录模块

SEARCH_URL = "https://bingtrip.cn/bingtrip/search"
CITY_LIST_URL = "https://bingtrip.cn/bingtrip/constant/city_list"
AIRPORT_LIST_URL = "https://bingtrip.cn/bingtrip/constant/airport_list"
CITY_CACHE = os.path.join(BASE_DIR, "cities_cache.json")

UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/156.0.0.0 Safari/537.36")
HEADERS = {
    "Accept": "*/*",
    "Accept-Language": "zh-CN,zh;q=0.9",
    "Cache-Control": "no-cache",
    "Connection": "keep-alive",
    "Content-type": "application/x-www-form-urlencoded",
    "Pragma": "no-cache",
    "Referer": "https://bingtrip.cn/",
    "Sec-Fetch-Dest": "empty",
    "Sec-Fetch-Mode": "cors",
    "Sec-Fetch-Site": "same-origin",
    "User-Agent": UA,
    "sec-ch-ua": '"Not:A-Brand";v="8", "Chromium";v="156", "Google Chrome";v="156"',
    "sec-ch-ua-mobile": "?0",
    "sec-ch-ua-platform": '"Windows"',
}


# --------------------------------------------------------------------------- #
# HTTP
# --------------------------------------------------------------------------- #
class HttpStatusError(Exception):
    def __init__(self, code, body=""):
        super().__init__("HTTP %s" % code)
        self.code = code
        self.body = body


def http_get(url, params=None, timeout=30, cookies=None, proxy=None):
    """GET 并返回 (status, text)；非 2xx 抛 HttpStatusError，网络错误抛 URLError。"""
    if params:
        url = url + ("&" if "?" in url else "?") + urlencode(params)
    headers = dict(HEADERS)
    if cookies:
        headers["Cookie"] = "; ".join("%s=%s" % kv for kv in cookies.items())
    req = Request(url, headers=headers, method="GET")

    opener = build_opener(ProxyHandler({"http": proxy, "https": proxy})) if proxy else build_opener()
    try:
        with opener.open(req, timeout=timeout) as resp:
            body = resp.read()
            if resp.headers.get("Content-Encoding", "").lower() == "gzip":
                body = gzip.decompress(body)
            charset = "utf-8"
            ctype = resp.headers.get("Content-Type", "")
            if "charset=" in ctype:
                charset = ctype.split("charset=")[-1].split(";")[0].strip() or "utf-8"
            return resp.status, body.decode(charset, errors="replace")
    except HTTPError as exc:
        try:
            body = exc.read().decode("utf-8", errors="replace")[:200]
        except Exception:
            body = ""
        raise HttpStatusError(exc.code, body)


# --------------------------------------------------------------------------- #
# sid 池
# --------------------------------------------------------------------------- #
class SidPool:
    """sid/tn pool. Each line of the file is: email<TAB>sid<TAB>tn."""

    def __init__(self, path):
        self.path = path
        self.lock = threading.Lock()
        self.items = []
        self.dead = set()
        self._load()

    def _load(self):
        if not os.path.exists(self.path):
            raise SystemExit("sid file not found: %s (run login_session.py first)" % self.path)
        items = []
        for line in open(self.path, encoding="utf-8"):
            line = line.strip()
            if not line or line.startswith("#"):
                continue
            parts = line.split("\t")
            if len(parts) < 3 or not parts[1] or not parts[2]:
                continue
            items.append((parts[0], parts[1], parts[2]))
        if not items:
            raise SystemExit("no usable rows in sid file: %s" % self.path)
        self.items = items

    def acquire(self):
        with self.lock:
            alive = [it for it in self.items if it[1] not in self.dead]
            if not alive:
                raise RuntimeError("all sids rejected (401); rerun login_session.py")
            return random.choice(alive)

    def report_bad(self, sid):
        with self.lock:
            if sid not in self.dead:
                self.dead.add(sid)
                left = len([i for i in self.items if i[1] not in self.dead])
                print("  [sid] %s rejected (401), %d left" % (sid[:12] + "...", left))


# --------------------------------------------------------------------------- #
# 城市表
# --------------------------------------------------------------------------- #
def fetch_city_universe(timeout=60, force=False):
    """返回 [{code, zh, country, has_airport}]；带本地缓存。"""
    if os.path.exists(CITY_CACHE) and not force:
        try:
            data = json.load(open(CITY_CACHE, encoding="utf-8"))
            if data.get("cities"):
                return data["cities"]
        except Exception:
            pass

    print("拉取城市/机场常量表 ...")
    _, t = http_get(CITY_LIST_URL, {"sid": "constant", "_": random.random()}, timeout)
    cities = json.loads(t)["data"]["result"]
    _, t2 = http_get(AIRPORT_LIST_URL, {"sid": "constant", "_": random.random()}, timeout)
    airports = json.loads(t2)["data"]["result"]
    with_airport = {a.get("cityCode") for a in airports if a.get("cityCode")}

    out = []
    for c in cities:
        code = (c.get("cityCode") or "").strip().upper()
        if len(code) != 3:
            continue
        out.append({
            "code": code,
            "zh": c.get("cityZhname"),
            "en": c.get("cityEnname"),
            "country": c.get("countryZhname"),
            "has_airport": code in with_airport,
        })
    # 去重（同一 cityCode 可能多行）
    uniq = {}
    for c in out:
        uniq.setdefault(c["code"], c)
    out = list(uniq.values())
    json.dump({"updated": datetime.now().isoformat(timespec="seconds"),
               "cities": out}, open(CITY_CACHE, "w", encoding="utf-8"), ensure_ascii=False)
    print("城市表已缓存: %s（%d 个城市，其中有航班代码 %d 个）"
          % (CITY_CACHE, len(out), sum(1 for c in out if c["has_airport"])))
    return out


def country_label(cities):
    """把城市列表的国家去重成一行说明，避免打印出与实际不符的国家名。"""
    cs = {c.get("country") or "未知" for c in cities}
    if len(cs) == 1:
        return cs.pop()
    if len(cs) <= 3:
        return "、".join(sorted(cs))
    return "%d 个国家/地区" % len(cs)


def resolve_side(all_cities, args, side):
    """返回某一侧的 city 列表（含 code/zh/country）。

    side='origin' / 'dest'。
    优先级：显式代码（--origin/--dest 或 --cities）> 国家+scope 规则。
    """
    explicit = args.origin if side == "origin" else args.dest
    if explicit:
        wanted = [x.strip().upper() for x in explicit.split(",") if x.strip()]
        by_code = {c["code"]: c for c in all_cities}
        missing = [c for c in wanted if c not in by_code]
        if missing:
            print("  [警告] %s 侧城市表里没有: %s" % (side, ",".join(missing)))
        return [by_code[c] for c in wanted if c in by_code]

    if args.cities:
        wanted = {x.strip().upper() for x in args.cities.split(",") if x.strip()}
        sel = [c for c in all_cities if c["code"] in wanted]
        missing = wanted - {c["code"] for c in sel}
        if missing:
            print("  [警告] 城市表里没有这些代码: %s" % ",".join(sorted(missing)))
        return sorted(sel, key=lambda c: c["code"])

    origin_country = args.origin_country or args.country
    dest_country = args.dest_country
    sel = all_cities
    if args.scope == "international":
        if side == "origin":
            if origin_country:
                sel = [c for c in sel if (c.get("country") or "") == origin_country]
        else:
            if dest_country:
                sel = [c for c in sel if (c.get("country") or "") == dest_country]
            else:
                sel = [c for c in sel if (c.get("country") or "") != (origin_country or "")]
    elif args.scope == "domestic":
        if origin_country:
            sel = [c for c in sel if (c.get("country") or "") == origin_country]
    else:                                   # scope=all：不按 --country 过滤，可用两边的 country 收窄
        cc = args.origin_country if side == "origin" else args.dest_country
        if cc:
            sel = [c for c in sel if (c.get("country") or "") == cc]

    if not args.include_no_airport:
        sel = [c for c in sel if c["has_airport"]]
    sel.sort(key=lambda c: c["code"])
    cap = args.max_origins if side == "origin" else args.max_dests
    if args.max_cities > 0:
        cap = args.max_cities
    if cap > 0:
        sel = sel[:cap]
    return sel


# --------------------------------------------------------------------------- #
# 任务 / 解析
# --------------------------------------------------------------------------- #
def parse_date(s):
    return datetime.strptime(s, "%Y-%m-%d").date()


def expand_dates(args):
    if args.date:
        return sorted({parse_date(x.strip()) for x in args.date.split(",") if x.strip()})
    if args.start_date:
        d0 = parse_date(args.start_date)
        d1 = parse_date(args.end_date) if args.end_date else d0
        out, d = [], d0
        while d <= d1:
            out.append(d)
            d += timedelta(days=1)
        return out
    raise SystemExit("请用 --date YYYY-MM-DD 或 --start-date/--end-date 指定日期")


def build_tasks(origins, dests, dates, args, done):
    same_sides = list(origins) == list(dests)
    tasks = []
    for d in dates:
        ds = d.isoformat()
        for a in origins:
            for b in dests:
                if a == b:
                    continue
                if same_sides and not args.both and a > b:
                    continue
                if (ds, a, b) in done:
                    continue
                tasks.append((ds, a, b))
    if args.limit > 0:
        tasks = tasks[:args.limit]
    if args.shard:
        idx, total = (int(x) for x in args.shard.split("/"))
        tasks = [t for i, t in enumerate(tasks) if i % total == idx - 1]
    return tasks


def parse_offers(payload, day, dep, arr):
    """把一次 /search 响应拆成报价行。"""
    data = payload.get("data") or {}
    routings = data.get("routings") or []
    rows = []
    for r in routings:
        seg0 = r.get("fromSegments") or {}
        segs = seg0.get("segments") or []
        if not segs:
            continue
        price = r.get("adultPrice")
        tax = r.get("adultTax")
        rows.append({
            "date": day, "dep": dep, "arr": arr,
            "carrier": seg0.get("carrier") or "",
            "flight_no": "-".join([s.get("flightNumber") or "" for s in segs]),
            "aircraft": "-".join([s.get("aircraftCode") or "" for s in segs]),
            "dep_airport": seg0.get("depAirport") or "",
            "arr_airport": seg0.get("arrAirport") or "",
            "dep_time": seg0.get("depTime") or "",
            "arr_time": seg0.get("arrTime") or "",
            "duration": seg0.get("total_duration_time"),
            "legs": len(segs),
            "transfers": max(0, len(segs) - 1),
            "stops": seg0.get("stopCount"),
            "transit": seg0.get("transit") or "",
            "cabin": ",".join([s.get("cabin") or "" for s in segs]),
            "price": float(price) if price is not None else None,
            "tax": float(tax) if tax is not None else None,
            "total": (float(price or 0) + float(tax or 0)) if price is not None else None,
        })
    return rows


# --------------------------------------------------------------------------- #
# 存储
# --------------------------------------------------------------------------- #
SCHEMA = """
CREATE TABLE IF NOT EXISTS tasks (
    date TEXT, dep TEXT, arr TEXT,
    status TEXT,            -- done / empty / error
    ret INTEGER, msg TEXT, n_offers INTEGER,
    updated_at TEXT,
    PRIMARY KEY (date, dep, arr)
);
CREATE TABLE IF NOT EXISTS offers (
    date TEXT, dep TEXT, arr TEXT,
    carrier TEXT, flight_no TEXT, aircraft TEXT,
    dep_airport TEXT, arr_airport TEXT,
    dep_time TEXT, arr_time TEXT,
    duration INTEGER, legs INTEGER, transfers INTEGER, stops INTEGER,
    transit TEXT, cabin TEXT,
    price REAL, tax REAL, total REAL,
    fetched_at TEXT,
    PRIMARY KEY (date, dep, arr, carrier, flight_no, dep_time, arr_time, price, total)
);
CREATE INDEX IF NOT EXISTS idx_offers_route ON offers(date, dep, arr);
"""

INSERT_OFFER = """
INSERT OR REPLACE INTO offers
(date, dep, arr, carrier, flight_no, aircraft, dep_airport, arr_airport,
 dep_time, arr_time, duration, legs, transfers, stops, transit, cabin,
 price, tax, total, fetched_at)
VALUES (:date,:dep,:arr,:carrier,:flight_no,:aircraft,:dep_airport,:arr_airport,
        :dep_time,:arr_time,:duration,:legs,:transfers,:stops,:transit,:cabin,
        :price,:tax,:total,:fetched_at)
"""


def open_db(path):
    conn = sqlite3.connect(path, check_same_thread=False, timeout=30)
    conn.executescript(SCHEMA)
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA synchronous=NORMAL")
    conn.commit()
    return conn


def load_done(conn, retry_errors):
    if retry_errors:
        conn.execute("UPDATE tasks SET status='error' WHERE status='error'")
    done = set()
    for d, a, b in conn.execute("SELECT date, dep, arr FROM tasks WHERE status IN ('done','empty')"):
        done.add((d, a, b))
    return done


# --------------------------------------------------------------------------- #
# 抓取
# --------------------------------------------------------------------------- #
def crawl_one(task, ctx):
    day, dep, arr = task
    params = {
        "currency": "CNY", "sid": "", "tripType": "1",
        "depart_city": dep, "arrive_city": arr, "depart_day": day, "return_day": "",
        "depart_type": "1", "arrive_type": "1",
        "adultNumber": "1", "childNumber": "0", "infantNumber": "0",
        "classGrade": "all", "is_nonstop_only": "no", "languageType": "1",
        "_": random.random(),
    }
    last = None
    for attempt in range(ctx.retries + 1):
        email, sid, tn = ctx.sids.acquire()
        proxy = ctx.proxy_getter() if ctx.proxy_getter else None
        ctx.rate.acquire()
        try:
            _, text = http_get(SEARCH_URL, params, ctx.timeout,
                               {"show_lang": "zh", "currency": "CNY", "sid": sid, "tn": tn},
                               proxy)
            payload = json.loads(text)
            ret = payload.get("ret")
            if ret == 10000:
                offers = parse_offers(payload, day, dep, arr)
                return {"task": task, "status": "done" if offers else "empty",
                        "ret": ret, "msg": payload.get("msg", ""),
                        "offers": offers, "proxy": proxy_pool.mask(proxy)}
            if ret == 40001:                      # 查询无航班
                return {"task": task, "status": "empty", "ret": ret,
                        "msg": payload.get("msg", ""), "offers": [],
                        "proxy": proxy_pool.mask(proxy)}
            # 其他 ret：多半是会话问题，换 sid 重试
            last = "ret=%s msg=%s" % (ret, payload.get("msg", ""))
        except HttpStatusError as exc:
            if exc.code == 401:
                ctx.sids.report_bad(sid)
                last = "401 会话失效"
            elif exc.code in (403, 429):
                last = "HTTP %s 限流" % exc.code
                time.sleep(1.0 + random.random() * 2)
            else:
                last = "HTTP %s %s" % (exc.code, exc.body[:80])
        except (URLError, TimeoutError, OSError) as exc:
            last = "%s: %s" % (type(exc).__name__, exc)
        except json.JSONDecodeError:
            last = "响应非 JSON"

        if attempt < ctx.retries:
            time.sleep(0.1 + random.random())

    return {"task": task, "status": "error", "ret": None, "msg": last or "unknown",
            "offers": [], "proxy": ""}


class RateLimiter:
    """全局 QPS 限制。"""

    def __init__(self, qps):
        self.interval = 1.0 / qps if qps > 0 else 0.0
        self.lock = threading.Lock()
        self.next_at = 0.0

    def acquire(self):
        if self.interval <= 0:
            return
        with self.lock:
            now = time.time()
            wait = max(0.0, self.next_at - now)
            self.next_at = max(now, self.next_at) + self.interval
        if wait:
            time.sleep(wait)


class Ctx:
    def __init__(self, sids, proxy_getter, rate, timeout, retries):
        self.sids = sids
        self.proxy_getter = proxy_getter
        self.rate = rate
        self.timeout = timeout
        self.retries = retries


# --------------------------------------------------------------------------- #
# 导出
# --------------------------------------------------------------------------- #
def export_csv(conn, path):
    cur = conn.execute("""SELECT date, dep, arr, carrier, flight_no, aircraft,
                                 dep_airport, arr_airport, dep_time, arr_time,
                                 duration, legs, transfers, stops, transit, cabin,
                                 price, tax, total, fetched_at
                          FROM offers ORDER BY date, dep, arr, total""")
    cols = [d[0] for d in cur.description]
    n = 0
    with open(path, "w", encoding="utf-8-sig", newline="") as f:
        w = csv.writer(f)
        w.writerow(cols)
        for row in cur:
            w.writerow(row)
            n += 1
    print("已导出 %d 行到 %s" % (n, path))


# --------------------------------------------------------------------------- #
# main
# --------------------------------------------------------------------------- #
def main():
    p = argparse.ArgumentParser(description="bingtrip.cn 航班搜索爬虫（按出发地×目的地×日期）")
    p.add_argument("--date", default="", help="单个/多个日期，逗号分隔：2026-11-22,2026-11-23")
    p.add_argument("--start-date", default="", help="日期区间开始")
    p.add_argument("--end-date", default="", help="日期区间结束（默认同开始）")
    p.add_argument("--country", default="中国", help="按国家筛城市（默认 中国；传空串=不筛）")
    p.add_argument("--scope", default="domestic", choices=["domestic", "international", "all"],
                   help="domestic=中国境内（默认）；international=中国飞境外；all=按 --country 不区分")
    p.add_argument("--origin-country", default="", help="出发地国家（默认用 --country）")
    p.add_argument("--dest-country", default="", help="目的地国家（配合 --scope international 收窄）")
    p.add_argument("--max-origins", type=int, default=0, help="出发城市最多取前 N 个")
    p.add_argument("--max-dests", type=int, default=0, help="目的城市最多取前 N 个")
    p.add_argument("--cities", default="", help="自定义城市代码，逗号分隔（覆盖 --country）")
    p.add_argument("--origin", default="", help="只爬这些出发城市，逗号分隔")
    p.add_argument("--dest", default="", help="只爬这些目的城市，逗号分隔")
    p.add_argument("--both", action="store_true", default=True, help="双向（默认开）")
    p.add_argument("--one-way", dest="both", action="store_false", help="只爬 A<B 一个方向")
    p.add_argument("--max-cities", type=int, default=0, help="最多取前 N 个城市")
    p.add_argument("--include-no-airport", action="store_true", help="包含无机场的城市")
    p.add_argument("--limit", type=int, default=0, help="最多跑 N 个任务（0=全部）")
    p.add_argument("--shard", default="", help="分片：1/4 表示 4 台机器里跑第 1 片")
    p.add_argument("--workers", type=int, default=4, help="并发线程数")
    p.add_argument("--qps", type=float, default=2.0, help="全局每秒请求数上限")
    p.add_argument("--timeout", type=float, default=30, help="单请求超时秒数")
    p.add_argument("--retries", type=int, default=2, help="单任务失败重试次数")
    p.add_argument("--db", default=os.path.join(BASE_DIR, "flights.db"), help="SQLite 路径")
    p.add_argument("--jsonl", default=os.path.join(BASE_DIR, "flights.jsonl"),
                   help="JSONL 结果文件（追加写；传空串关闭）")
    p.add_argument("--sid-file", default=os.path.join(BASE_DIR, "sids.txt"), help="sid 池文件")
    p.add_argument("--proxy", default="auto", help="auto=代理池 / none=直连 / 具体代理 URL")
    p.add_argument("--proxy-api", default=None, help="覆盖代理池取号接口")
    p.add_argument("--retry-errors", action="store_true", help="把上次 error 的任务重新跑")
    p.add_argument("--export-csv", default="", help="导出 CSV 后退出")
    p.add_argument("--dry-run", action="store_true", help="只统计任务量，不发请求")
    args = p.parse_args()

    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except Exception:
        pass

    conn = open_db(args.db)

    if args.export_csv:
        export_csv(conn, args.export_csv)
        return

    # 只给了 --dest-country 却没写 --scope 时，自动按国际线理解（避免误跑成国内 411×411）
    if args.dest_country and args.scope == "domestic":
        print("[提示] 检测到 --dest-country=%s，自动切换为 --scope international" % args.dest_country)
        args.scope = "international"

    dates = expand_dates(args)
    all_cities = fetch_city_universe()
    origins = resolve_side(all_cities, args, "origin")
    dests = resolve_side(all_cities, args, "dest")
    if not origins or not dests:
        raise SystemExit("城市列表为空，检查 --country / --cities / --origin / --dest 参数")

    done = load_done(conn, args.retry_errors)
    tasks = build_tasks([c["code"] for c in origins], [c["code"] for c in dests],
                        dates, args, done)

    print("出发城市: %d 个（%s）" % (len(origins), country_label(origins)))
    print("目的城市: %d 个（%s）" % (len(dests), country_label(dests)))
    print("日期: %s" % ", ".join(d.isoformat() for d in dates))
    print("待跑任务: %d 个（已跳过完成 %d 个）" % (len(tasks), len(done)))
    if not tasks:
        print("没有需要跑的任务")
        return

    if args.dry_run:
        eta = len(tasks) / max(args.qps, 0.01)
        print("按 %.1f qps 估算约 %.1f 小时（%d 并发）" % (args.qps, eta / 3600, args.workers))
        print("样例:", tasks[:5])
        return

    sids = SidPool(args.sid_file)
    print("sid 池: %d 组" % len(sids.items))

    if args.proxy.lower() in ("none", "off", "direct"):
        proxy_getter = None
        print("代理: 直连")
    elif args.proxy.lower() == "auto":
        pool = proxy_pool.fetch(api=args.proxy_api)
        print("代理: 代理池（%d 条）" % len(pool))
        proxy_getter = lambda: proxy_pool.get(api=args.proxy_api)  # noqa: E731
    else:
        fixed = args.proxy
        proxy_getter = lambda: fixed  # noqa: E731
        print("代理: %s" % proxy_pool.mask(fixed))
    print()

    ctx = Ctx(sids, proxy_getter, RateLimiter(args.qps), args.timeout, args.retries)
    q = Queue()
    for t in tasks:
        q.put(t)

    write_lock = threading.Lock()
    stats = {"done": 0, "empty": 0, "error": 0, "offers": 0}
    started = time.time()
    stop = threading.Event()
    jf = open(args.jsonl, "a", encoding="utf-8") if args.jsonl else None

    def worker():
        while not stop.is_set():
            try:
                task = q.get_nowait()
            except Empty:
                return
            try:
                res = crawl_one(task, ctx)
            except Exception as exc:                      # 兜底，别让线程死掉
                res = {"task": task, "status": "error", "ret": None,
                       "msg": "%s: %s" % (type(exc).__name__, exc), "offers": []}
            now = datetime.now().isoformat(timespec="seconds")
            with write_lock:
                if jf:
                    jf.write(json.dumps({
                        "date": task[0], "dep": task[1], "arr": task[2],
                        "status": res["status"], "ret": res["ret"],
                        "msg": res.get("msg", ""), "proxy": res.get("proxy", ""),
                        "n_offers": len(res["offers"]),
                        "offers": res["offers"], "fetched_at": now,
                    }, ensure_ascii=False) + "\n")
                    jf.flush()
                conn.executemany(INSERT_OFFER,
                                 [dict(o, fetched_at=now) for o in res["offers"]])
                conn.execute(
                    "INSERT OR REPLACE INTO tasks(date,dep,arr,status,ret,msg,n_offers,updated_at)"
                    " VALUES (?,?,?,?,?,?,?,?)",
                    (task[0], task[1], task[2], res["status"], res["ret"],
                     (res.get("msg") or "")[:200], len(res["offers"]), now))
                conn.commit()
                stats[res["status"]] += 1
                stats["offers"] += len(res["offers"])
                finished = stats["done"] + stats["empty"] + stats["error"]
                if finished % 20 == 0 or finished == len(tasks):
                    elapsed = max(time.time() - started, 0.001)
                    rate = finished / elapsed
                    eta = (len(tasks) - finished) / rate if rate else 0
                    print("  %d/%d  done=%d empty=%d error=%d offers=%d  %.1f/s  ETA %.0fmin"
                          % (finished, len(tasks), stats["done"], stats["empty"],
                             stats["error"], stats["offers"], rate, eta / 60))
            q.task_done()

    threads = [threading.Thread(target=worker, daemon=True) for _ in range(max(1, args.workers))]
    try:
        for t in threads:
            t.start()
        for t in threads:
            t.join()
    except KeyboardInterrupt:
        stop.set()
        print("\n中断中，等待在途请求收尾（已写入的数据不会丢）...")
        for t in threads:
            t.join(timeout=30)
    finally:
        if jf:
            jf.close()
        conn.commit()
        conn.close()

    elapsed = time.time() - started
    print("\n完成: done=%d empty=%d error=%d，报价 %d 行，耗时 %.1f 分钟"
          % (stats["done"], stats["empty"], stats["error"], stats["offers"], elapsed / 60))
    print("数据库: %s" % args.db)
    if args.jsonl:
        print("JSONL : %s" % args.jsonl)
    print("导出: python search_crawler.py --export-csv flights.csv")


if __name__ == "__main__":
    main()
