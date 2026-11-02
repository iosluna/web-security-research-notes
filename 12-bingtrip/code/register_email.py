# -*- coding: utf-8 -*-
"""
大然航空（bingtrip.cn）批量注册 —— 仅提交注册请求（不做邮箱验证码校验）
仅用于个人学习与安全研究，请勿用于任何商业用途。

接口依据本地抓包记录（未随仓库提供）：
    GET /bingtrip/usr/apply_email?user=<email>&pwd=<md5(password)>&lang=zh-cn&_=<random>
    -> {"ret":10000,"msg":"获取成功","ver":1,"data":null}

要点：
  * 密码为无盐 md5（32 位小写 hex），与 HAR 中的 pwd 参数完全一致；
  * 只发 apply_email，不取验证码、不调 check_email，
    提交后账号处于“待邮箱验证”状态，需要用户自己去邮箱点验证；
  * 有效凭证仅 Cookie: show_lang=zh; currency=CNY，无需登录态、无签名；
  * accounts.txt每行格式：邮箱<空白>密码，空行与 # 开头行自动跳过。

代理：
  * 默认走代理池（每个账号随机一条，重试时换新 IP），池子取不到就自动退回直连；
  * 取号逻辑在同目录 proxy_pool.py，无外部脚本依赖。

用法：
    python 批量注册.py
    python 批量注册.py --dry-run                 # 只解析打印，不发请求
    python 批量注册.py --delay 3 --timeout 15    # 每条间隔 3s，超时 15s
    python 批量注册.py --proxy none              # 直连
    python 批量注册.py --proxy http://u:p@1.2.3.4:8080
    python 批量注册.py --proxy-api http://x.x.x.x:port/xxx
"""

import argparse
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
from urllib.request import ProxyHandler, Request, build_opener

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
APPLY_URL = "https://bingtrip.cn/bingtrip/usr/apply_email"

HEADERS = {
    "Accept": "*/*",
    "Accept-Language": "zh-CN,zh;q=0.9",
    "Cache-Control": "no-cache",
    "Connection": "keep-alive",
    "Content-type": "application/x-www-form-urlencoded",
    "Pragma": "no-cache",
    "Referer": "https://bingtrip.cn/reg",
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
    """注册接口的 pwd 参数：无盐 md5 小写 hex。"""
    return hashlib.md5(text.encode("utf-8")).hexdigest()


def load_accounts(path):
    """读取accounts.txt，返回 [(email, password), ...]。"""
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


def http_get(url, params, timeout, proxy=None):
    """GET 请求，返回 (status_code, text)。requests 缺失时走标准库。"""
    if _HAS_REQUESTS:
        proxies = {"http": proxy, "https": proxy} if proxy else None
        resp = requests.get(url, params=params, headers=HEADERS,
                            cookies={"show_lang": "zh", "currency": "CNY"},
                            timeout=timeout, proxies=proxies)
        return resp.status_code, resp.text

    full_url = url + "?" + urlencode(params)
    headers = dict(HEADERS)
    headers["Cookie"] = "show_lang=zh; currency=CNY"   # 不发 Accept-Encoding，避免 gzip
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


def register_one(email, password, lang="zh-cn", timeout=15, retries=2,
                 proxy=None, proxy_getter=None):
    """发送一次注册请求；重试时若有 proxy_getter 就换一条新代理。"""
    params = {
        "user": email,
        "pwd": md5_hex(password),
        "lang": lang,
        "_": random.random(),      # 前端请求封装自动追加的随机数，非签名
    }
    last_err = None
    for attempt in range(retries + 1):
        try:
            status, text = http_get(APPLY_URL, params, timeout, proxy=proxy)
            try:
                body = json.loads(text)
            except ValueError:
                body = {}
            return {
                "http": status,
                "ret": body.get("ret"),
                "msg": body.get("msg", ""),
                "raw": (text or "")[:200].replace("\n", " "),
                "proxy": proxy_pool.mask(proxy),
                "error": "",
            }
        except Exception as exc:                      # 网络/超时/解码异常
            last_err = exc
            if attempt < retries:
                time.sleep(1.5 * (attempt + 1))
                if proxy_getter:
                    proxy = proxy_getter()
    return {"http": 0, "ret": None, "msg": "", "raw": "",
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
    parser = argparse.ArgumentParser(description="bingtrip.cn 批量注册（仅 apply_email）")
    parser.add_argument("--file", default=DEFAULT_FILE, help="accounts.txt 路径")
    parser.add_argument("--lang", default="zh-cn", help="lang 参数：zh-cn / zh-hk / en")
    parser.add_argument("--delay", type=float, default=1.5,
                        help="每条请求间隔秒数（另加 0~0.8s 随机抖动）")
    parser.add_argument("--timeout", type=float, default=15, help="单请求超时秒数")
    parser.add_argument("--retries", type=int, default=2, help="失败重试次数（重试会换代理）")
    parser.add_argument("--out", default="", help="结果 CSV（默认 register_result_<时间>.csv）")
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
    print("accounts.txt: %s" % args.file)
    print("共读取 %d 个账号" % len(accounts))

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
        BASE_DIR, "register_result_%s.csv" % datetime.now().strftime("%Y%m%d_%H%M%S"))

    rows, ok = [], 0
    started = time.time()

    for idx, (email, password) in enumerate(accounts, 1):
        proxy = proxy_getter() if proxy_getter else None
        if proxy_getter and proxy is None:
            print("  [代理池] 本次没取到代理，该账号直连")
        print("[%d/%d] %s ..." % (idx, len(accounts), email), end=" ", flush=True)

        result = register_one(email, password, lang=args.lang,
                              timeout=args.timeout, retries=args.retries,
                              proxy=proxy, proxy_getter=proxy_getter)
        success = result["ret"] == 10000
        ok += success

        if success:
            print("OK   ret=%s msg=%s  via %s" % (result["ret"], result["msg"], result["proxy"]))
        elif result["error"]:
            print("FAIL %s  via %s" % (result["error"], result["proxy"]))
        else:
            print("FAIL http=%s ret=%s msg=%s  via %s%s" % (
                result["http"], result["ret"], result["msg"], result["proxy"],
                (" | " + result["raw"]) if result["raw"] else ""))

        rows.append({
            "email": email,
            "password": password,
            "pwd_md5": md5_hex(password),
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

    print("\n完成: 成功 %d / %d，耗时 %.1fs" % (ok, len(accounts), time.time() - started))
    print("结果已写入: %s" % out_path)


if __name__ == "__main__":
    main()
