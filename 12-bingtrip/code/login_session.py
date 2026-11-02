# -*- coding: utf-8 -*-
"""
大然航空（bingtrip.cn）批量登录 —— 读取accounts.txt，获取每个账号的 sid / tn
仅用于个人学习与安全研究，请勿用于任何商业用途。

接口依据本地抓包记录（未随仓库提供）：
    GET /bingtrip/usr/login?user=<email>&pwd=<md5(password)>&verify_code=&_=<random>
    -> {"ret":10000,"msg":"获取成功","ver":1,
        "data":{"tn":"<base64-token>","sid":"BPUS<32-hex>"}}

要点：
  * pwd 与注册一致：无盐 md5（32 位小写 hex）；
  * verify_code 默认留空；只有触发风控时后端才会要求验证码（ret 20006/20007）；
  * sid 形如 BPUS + 32 hex，是后续所有业务接口的会话凭证；
  * tn 是随 sid 一起下发的 16 字节 base64 令牌（每次登录都会变），
    业务请求需要同时带上 Cookie: sid=...; tn=...；
  * 登录只需 Cookie: show_lang / currency，无签名、无 CSRF token。

代理：
  * 默认走代理池（每个账号随机一条，重试时换新 IP），池子取不到就自动退回直连；
  * 取号逻辑在同目录 proxy_pool.py，无外部脚本依赖。

用法：
    python login_session.py
    python login_session.py --dry-run
    python login_session.py --limit 1
    python login_session.py --proxy none                 # 直连
    python login_session.py --proxy http://u:p@1.2.3.4:8080
    python login_session.py --proxy-api http://x.x.x.x:port/xxx
"""

import argparse
import base64
import csv
import gzip
import hashlib
import json
import os
import random
import sys
import time
from datetime import datetime
from urllib.parse import urlencode
from urllib.request import ProxyHandler, Request, build_opener, urlopen

try:                       # 有 requests 就用，没有就退回标准库
    import requests
    _HAS_REQUESTS = True
except ImportError:
    _HAS_REQUESTS = False

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
if BASE_DIR not in sys.path:
    sys.path.insert(0, BASE_DIR)

import proxy_pool  # noqa: E402  同目录模块

DEFAULT_FILE = os.path.join(BASE_DIR, "accounts.txt")
LOGIN_URL = "https://bingtrip.cn/bingtrip/usr/login"
INFO_URL = "https://bingtrip.cn/bingtrip/usr/info"

HEADERS = {
    "Accept": "*/*",
    "Accept-Language": "zh-CN,zh;q=0.9",
    "Cache-Control": "no-cache",
    "Connection": "keep-alive",
    "Content-type": "application/x-www-form-urlencoded",
    "Pragma": "no-cache",
    "Referer": "https://bingtrip.cn/login",
    "Sec-Fetch-Dest": "empty",
    "Sec-Fetch-Mode": "cors",
    "Sec-Fetch-Site": "same-origin",
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/156.0.0.0 Safari/537.36"
    ),
    "sec-ch-ua": '"Not:A-Brand";v="8", "Chromium";v="156", "Google Chrome";v="156"',
    "sec-ch-ua-mobile": "?0",
    "sec-ch-ua-platform": '"Windows"',
}


def md5_hex(text):
    return hashlib.md5(text.encode("utf-8")).hexdigest()


def load_accounts(path):
    if not os.path.exists(path):
        raise SystemExit("accounts.txt 不存在: %s" % path)

    for enc in ("utf-8-sig", "utf-8", "gbk"):
        try:
            with open(path, "r", encoding=enc) as f:
                raw = f.read()
            break
        except UnicodeDecodeError:
            continue
    else:
        raise SystemExit("accounts.txt文件编码无法识别（已尝试 utf-8 / gbk）")

    accounts, seen = [], set()
    for lineno, line in enumerate(raw.splitlines(), 1):
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        parts = line.replace("\t", " ").split()
        if len(parts) < 2:
            print("  [跳过] 第 %d 行格式不符: %r" % (lineno, line))
            continue
        email, password = parts[0], parts[1]
        if "@" not in email:
            print("  [跳过] 第 %d 行邮箱不合法: %r" % (lineno, email))
            continue
        key = email.lower()
        if key in seen:
            print("  [跳过] 第 %d 行邮箱重复: %s" % (lineno, email))
            continue
        seen.add(key)
        accounts.append((email, password))
    return accounts


def http_get(url, params, timeout, cookies=None, proxy=None):
    """GET，返回 (status, text)。proxy 为 http://user:pass@host:port 或 None。"""
    cookies = cookies or {"show_lang": "zh", "currency": "CNY"}
    if _HAS_REQUESTS:
        proxies = {"http": proxy, "https": proxy} if proxy else None
        resp = requests.get(url, params=params, headers=HEADERS,
                            cookies=cookies, timeout=timeout, proxies=proxies)
        return resp.status_code, resp.text

    full_url = url + "?" + urlencode(params)
    headers = dict(HEADERS)
    headers["Cookie"] = "; ".join("%s=%s" % kv for kv in cookies.items())
    req = Request(full_url, headers=headers, method="GET")
    if proxy:
        opener = build_opener(ProxyHandler({"http": proxy, "https": proxy}))
    else:
        opener = build_opener()
    with opener.open(req, timeout=timeout) as resp:
        body = resp.read()
        if resp.headers.get("Content-Encoding", "").lower() == "gzip":
            body = gzip.decompress(body)
        charset = "utf-8"
        ctype = resp.headers.get("Content-Type", "")
        if "charset=" in ctype:
            charset = ctype.split("charset=")[-1].split(";")[0].strip() or "utf-8"
        return resp.status, body.decode(charset, errors="replace")


def tn_info(tn):
    """tn 是 16 字节的 base64，返回字节长度，便于判断格式是否正常。"""
    try:
        return len(base64.b64decode(tn))
    except Exception:
        return -1


def login_one(email, password, timeout=15, retries=2, verify=False,
              proxy=None, proxy_getter=None):
    """登录单个账号；重试时若有 proxy_getter 就换一条新代理。"""
    params = {
        "user": email,
        "pwd": md5_hex(password),
        "verify_code": "",           # 默认不填；风控时才需要
        "_": random.random(),
    }
    last_err = None
    for attempt in range(retries + 1):
        try:
            status, text = http_get(LOGIN_URL, params, timeout, proxy=proxy)
            try:
                body = json.loads(text)
            except ValueError:
                body = {}
            data = body.get("data") or {}
            result = {
                "http": status,
                "ret": body.get("ret"),
                "msg": body.get("msg", ""),
                "sid": data.get("sid", "") or "",
                "tn": data.get("tn", "") or "",
                "uid": "",
                "proxy": proxy_pool.mask(proxy),
                "error": "",
            }
            # 可选：用 sid 调 /usr/info 校验会话是否真的可用，并取 uid
            if verify and result["ret"] == 10000 and result["sid"]:
                try:
                    _, info_text = http_get(
                        INFO_URL, {"sid": result["sid"], "_": random.random()},
                        timeout,
                        cookies={"show_lang": "zh", "currency": "CNY",
                                 "sid": result["sid"], "tn": result["tn"]},
                        proxy=proxy)
                    info = json.loads(info_text)
                    if info.get("ret") == 10000 and isinstance(info.get("data"), dict):
                        result["uid"] = info["data"].get("uid", "") or ""
                except Exception as exc:
                    result["error"] = "info: %s" % exc
            return result
        except Exception as exc:
            last_err = exc
            if attempt < retries:
                time.sleep(1.5 * (attempt + 1))
                if proxy_getter:
                    proxy = proxy_getter()
    return {"http": 0, "ret": None, "msg": "", "sid": "", "tn": "", "uid": "",
            "proxy": proxy_pool.mask(proxy),
            "error": "%s: %s" % (type(last_err).__name__, last_err)}


def build_proxy_getter(args):
    """返回一个“取一条代理”的函数；--proxy none 时返回 None。"""
    if args.proxy.lower() in ("none", "off", "direct"):
        return None
    if args.proxy.lower() != "auto":
        fixed = args.proxy
        return lambda: fixed
    return lambda: proxy_pool.get(api=args.proxy_api)


def main():
    parser = argparse.ArgumentParser(description="bingtrip.cn 批量登录，获取 sid / tn")
    parser.add_argument("--file", default=DEFAULT_FILE, help="accounts.txt 路径")
    parser.add_argument("--delay", type=float, default=1.5,
                        help="每条请求间隔秒数（另加 0~0.8s 随机抖动）")
    parser.add_argument("--timeout", type=float, default=15, help="单请求超时秒数")
    parser.add_argument("--retries", type=int, default=2, help="失败重试次数（重试会换代理）")
    parser.add_argument("--limit", type=int, default=0, help="只处理前 N 个账号（0=全部）")
    parser.add_argument("--out", default="", help="结果 CSV（默认 login_result_<时间>.csv）")
    parser.add_argument("--sid-out", default="", help="sid/tn 清单（默认 sids.txt）")
    parser.add_argument("--no-verify", action="store_true",
                        help="不调 /usr/info 校验会话（默认会校验并取 uid）")
    parser.add_argument("--proxy", default="auto",
                        help="auto=代理池（默认）/ none=直连 / 具体代理 URL")
    parser.add_argument("--proxy-api", default=None, help="覆盖代理池取号接口地址")
    parser.add_argument("--dry-run", action="store_true", help="只解析并打印，不发请求")
    args = parser.parse_args()

    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except Exception:
        pass

    print("HTTP 实现: %s" % ("requests" if _HAS_REQUESTS else "urllib(标准库)"))

    accounts = load_accounts(args.file)
    if args.limit > 0:
        accounts = accounts[:args.limit]
    print("accounts.txt: %s" % args.file)
    print("待登录 %d 个账号" % len(accounts))

    proxy_getter = build_proxy_getter(args)
    if proxy_getter is None:
        print("代理: 直连")
    else:
        pool = proxy_pool.fetch(api=args.proxy_api)
        print("代理: %s（池内 %d 条）" % (args.proxy if args.proxy.lower() != "auto" else "代理池", len(pool)))
    print()

    if not accounts:
        return

    if args.dry_run:
        for email, password in accounts:
            print("  %-22s pwd=%-16s -> %s" % (email, password, md5_hex(password)))
        print("\n[dry-run] 未发送任何请求")
        return

    out_path = args.out or os.path.join(
        BASE_DIR, "login_result_%s.csv" % datetime.now().strftime("%Y%m%d_%H%M%S"))
    sid_path = args.sid_out or os.path.join(BASE_DIR, "sids.txt")

    rows, ok = [], 0
    started = time.time()

    for idx, (email, password) in enumerate(accounts, 1):
        proxy = proxy_getter() if proxy_getter else None
        if proxy_getter and proxy is None:
            print("  [代理池] 本次没取到代理，该账号直连")
        print("[%d/%d] %s ..." % (idx, len(accounts), email), end=" ", flush=True)

        result = login_one(email, password, timeout=args.timeout,
                           retries=args.retries, verify=not args.no_verify,
                           proxy=proxy, proxy_getter=proxy_getter)
        success = result["ret"] == 10000 and bool(result["sid"]) and bool(result["tn"])
        ok += success

        if success:
            print("OK   sid=%s tn=%s(%dB)%s  via %s" % (
                result["sid"], result["tn"], tn_info(result["tn"]),
                ("  uid=" + result["uid"]) if result["uid"] else "",
                result["proxy"]))
        elif result["error"]:
            print("FAIL %s  via %s" % (result["error"], result["proxy"]))
        else:
            print("FAIL http=%s ret=%s msg=%s  via %s" % (
                result["http"], result["ret"], result["msg"], result["proxy"]))

        rows.append({
            "email": email,
            "password": password,
            "sid": result["sid"],
            "tn": result["tn"],
            "uid": result["uid"],
            "proxy": result["proxy"],
            "http": result["http"],
            "ret": result["ret"],
            "msg": result["msg"] or result["error"],
            "success": int(success),
            "time": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        })

        if idx < len(accounts):
            time.sleep(max(0.0, args.delay + random.uniform(0, 0.8)))

    with open(out_path, "w", encoding="utf-8-sig", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=list(rows[0].keys()))
        writer.writeheader()
        writer.writerows(rows)

    # 供下游脚本使用的清单：email \t sid \t tn \t uid
    with open(sid_path, "w", encoding="utf-8") as f:
        f.write("# email\tsid\ttn\tuid\n")
        for r in rows:
            if r["success"]:
                f.write("%s\t%s\t%s\t%s\n" % (r["email"], r["sid"], r["tn"], r["uid"]))

    print("\n完成: 成功 %d / %d，耗时 %.1fs" % (ok, len(accounts), time.time() - started))
    print("结果 CSV: %s" % out_path)
    print("sid 清单: %s" % sid_path)


if __name__ == "__main__":
    main()
