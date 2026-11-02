# -*- coding: utf-8 -*-
"""Minimal proxy-pool helper (no credentials, no default endpoint).

The public archive deliberately ships no proxy provider, account or endpoint.
Point the scripts at your own pool through the environment:

    set BINGTRIP_PROXY_API=http://<your-pool-endpoint>

The pool endpoint must return JSON in one of these shapes:

    {"data":    [{"username": "...", "password": "...", "ip": "1.2.3.4", "port": 8080}, ...]}
    {"proxyes": [{"user": "...", "password": "...", "host": "1.2.3.4", "port": 8080}, ...]}

Every entry is turned into ``http://user:pass@host:port``. Without the
environment variable the crawler simply runs direct (``--proxy none``).
"""

import json
import os
import random
import time

try:
    import requests
    _HAS_REQUESTS = True
except ImportError:                                     # stdlib fallback
    _HAS_REQUESTS = False

PROXY_API = os.environ.get("BINGTRIP_PROXY_API", "")
CACHE_TTL = 300

_cache = {"ts": 0.0, "items": []}


def _http_get_json(url, timeout):
    if _HAS_REQUESTS:
        resp = requests.get(url, timeout=timeout)
        resp.raise_for_status()
        return resp.json()

    from urllib.request import Request, urlopen
    req = Request(url, headers={"User-Agent": "Mozilla/5.0", "Accept": "*/*"})
    with urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8", errors="replace"))


def _to_url(item):
    host = item.get("ip") or item.get("host")
    port = item.get("port")
    user = item.get("username") or item.get("user")
    pwd = item.get("password") or item.get("passwd") or ""
    if not host or not port:
        return None
    if user:
        return "http://%s:%s@%s:%s" % (user, pwd, host, port)
    return "http://%s:%s" % (host, port)


def fetch(api=None, timeout=10, force=False):
    """Return a cached list of proxy URLs; empty list means 'run direct'."""
    api = api or PROXY_API
    now = time.time()
    if not force and _cache["items"] and now - _cache["ts"] < CACHE_TTL:
        return list(_cache["items"])
    if not api:
        return []

    try:
        body = _http_get_json(api, timeout)
    except Exception as exc:
        print("  [proxy] fetch failed: %s: %s" % (type(exc).__name__, exc))
        return list(_cache["items"])

    items = body.get("data") or body.get("proxyes") or body.get("result") or []
    urls = [u for u in (_to_url(it) for it in items if isinstance(it, dict)) if u]
    if urls:
        _cache["items"], _cache["ts"] = urls, now
    else:
        print("  [proxy] empty response: %s" % str(body)[:120])
    return urls


def get(api=None, timeout=10):
    urls = fetch(api=api, timeout=timeout)
    return random.choice(urls) if urls else None


def mask(url):
    """Hide credentials before logging: http://user:***@host:port"""
    if not url:
        return "-"
    try:
        scheme, rest = url.split("://", 1)
        cred, host = rest.split("@", 1)
        return "%s://%s:***@%s" % (scheme, cred.split(":", 1)[0], host)
    except ValueError:
        return url
