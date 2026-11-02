import json
import subprocess
import time
from email.utils import parsedate_to_datetime
from html.parser import HTMLParser
from http.cookies import SimpleCookie
from pathlib import Path
from urllib.parse import urljoin, urlsplit

import requests


RUNNER = Path(__file__).with_name("runner.js")
MAX_CHALLENGE_ROUNDS = 5
CHALLENGE_STATUSES = {400, 412}


class Page(HTMLParser):
    def __init__(self, text):
        super().__init__(convert_charrefs=True)
        self.scripts = []
        self.metas = []
        self.active = None
        self.feed(text)

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if tag == "script":
            self.active = dict(attrs, code="")
            self.scripts.append(self.active)
        elif tag == "meta":
            self.metas.append(attrs)

    def handle_data(self, data):
        if self.active is not None:
            self.active["code"] += data

    def handle_endtag(self, tag):
        if tag == "script":
            self.active = None


class ProtocolClient:
    def __init__(self, user_agent):
        self.session = requests.Session()
        self.session.headers.update({
            "User-Agent": user_agent,
            "Accept-Language": "zh-CN,zh;q=0.9,en;q=0.8",
        })

    def close(self):
        self.session.close()

    def _get(self, url, referer, headers=None, params=None):
        merged_headers = dict(headers or {})
        merged_headers["Referer"] = referer or urlsplit(url).scheme + "://" + urlsplit(url).netloc
        response = self.session.get(url, headers=merged_headers, params=params, timeout=(10, 40))
        if urlsplit(response.url).hostname != urlsplit(url).hostname:
            raise ValueError("Unexpected cross-origin redirect")
        return response

    def _is_challenge(self, response):
        if response.status_code not in CHALLENGE_STATUSES:
            return False
        body = response.content[:1024 * 1024].decode("utf-8", errors="replace")
        return "$_ts.cd" in body and "<script" in body.lower()

    def _visible_cookie_data(self, url):
        host = urlsplit(url).hostname
        visible = requests.cookies.RequestsCookieJar()
        cookie_data = []
        for cookie in self.session.cookies:
            if cookie.domain.lstrip(".") != host:
                continue
            if cookie.is_expired(time.time()):
                continue
            is_http_only = cookie.has_nonstandard_attr("HttpOnly")
            cookie_data.append({
                "name": cookie.name,
                "value": cookie.value,
                "domain": cookie.domain.lstrip("."),
                "path": cookie.path or "/",
                "secure": cookie.secure,
                "httpOnly": is_http_only,
            })
            if not is_http_only:
                visible.set_cookie(cookie)
        request = requests.Request("GET", url).prepare()
        return cookie_data, requests.cookies.get_cookie_header(visible, request) or ""

    def _scripts_from_page(self, page, page_url, same_origin_only=False):
        scripts = []
        host = urlsplit(page_url).hostname
        for index, script in enumerate(page.scripts):
            src = script.get("src")
            if not src:
                scripts.append({"code": script["code"], "filename": f"inline_{index}.js"})
                continue
            full_url = urljoin(page_url, src)
            if urlsplit(full_url).hostname != host:
                if same_origin_only:
                    continue
                raise ValueError("Challenge script points to another host")
            external = self._get(full_url, page_url)
            external.raise_for_status()
            scripts.append({
                "src": full_url,
                "code": external.content.decode("utf-8", errors="replace"),
                "filename": f"script_{index}.js",
            })
        return scripts

    def capture_xhr_url(self, response, path_prefix):
        page_url = response.url
        html = response.content.decode("utf-8", errors="replace")
        page = Page(html)
        scripts = self._scripts_from_page(page, page_url, same_origin_only=True)
        cookies, cookie_header = self._visible_cookie_data(page_url)
        payload = {
            "html": html,
            "pageUrl": page_url,
            "userAgent": self.session.headers["User-Agent"],
            "cookie": cookie_header,
            "cookies": cookies,
            "scripts": scripts,
            "metas": page.metas,
            "captureXhr": True,
        }
        process = subprocess.run(
            ["node", str(RUNNER)],
            input=json.dumps(payload, ensure_ascii=False),
            capture_output=True,
            text=True,
            encoding="utf-8",
            timeout=40,
            cwd=RUNNER.parent,
        )
        try:
            solved = json.loads(process.stdout)
        except json.JSONDecodeError as error:
            raise RuntimeError(process.stderr or process.stdout) from error
        if process.returncode or not solved.get("ok"):
            raise RuntimeError(solved.get("error") or process.stderr or "Local sdenv page execution failed")
        if solved.get("writes"):
            self._apply_cookie_writes(solved["writes"], page_url)
        host = urlsplit(page_url).hostname
        matches = []
        for item in solved.get("requests", []):
            request_url = urljoin(page_url, item["url"])
            parsed_url = urlsplit(request_url)
            if parsed_url.hostname == host and parsed_url.path.startswith(path_prefix):
                matches.append(request_url)
        if not matches:
            raise RuntimeError(f"sdenv did not capture an XHR for {path_prefix}")
        return matches[-1]

    def _run_challenge(self, response):
        page_url = response.url
        html = response.content.decode("utf-8", errors="replace")
        page = Page(html)
        scripts = self._scripts_from_page(page, page_url)
        cookies, cookie_header = self._visible_cookie_data(page_url)
        user_agent = self.session.headers["User-Agent"]
        payload = {
            "html": html,
            "pageUrl": page_url,
            "userAgent": user_agent,
            "cookie": cookie_header,
            "cookies": cookies,
            "scripts": scripts,
            "metas": page.metas,
        }
        process = subprocess.run(
            ["node", str(RUNNER)],
            input=json.dumps(payload, ensure_ascii=False),
            capture_output=True,
            text=True,
            encoding="utf-8",
            timeout=40,
            cwd=RUNNER.parent,
        )
        try:
            solved = json.loads(process.stdout)
        except json.JSONDecodeError as error:
            raise RuntimeError(process.stderr or process.stdout) from error
        if process.returncode or not solved.get("ok") or not solved.get("writes"):
            raise RuntimeError(solved.get("error") or process.stderr or "Local sdenv challenge failed")
        self._apply_cookie_writes(solved["writes"], page_url)

    def _apply_cookie_writes(self, writes, url):
        host = urlsplit(url).hostname
        for raw in writes:
            cookie = SimpleCookie()
            cookie.load(raw)
            if not cookie:
                raise ValueError("Malformed JavaScript cookie write")
            for name, item in cookie.items():
                domain = (item["domain"] or host).lstrip(".")
                path = item["path"] or "/"
                if domain != host:
                    raise ValueError("Unexpected cookie domain")
                if any(existing.name == name and existing.has_nonstandard_attr("HttpOnly")
                       for existing in self.session.cookies):
                    raise ValueError("JavaScript attempted to overwrite an HttpOnly cookie")
                expires = None
                if item["max-age"]:
                    expires = int(time.time()) + int(item["max-age"])
                elif item["expires"]:
                    expires = int(parsedate_to_datetime(item["expires"]).timestamp())
                if expires is not None and expires <= time.time():
                    for existing in list(self.session.cookies):
                        if existing.name == name and existing.domain.lstrip(".") == domain and existing.path == path:
                            self.session.cookies.clear(existing.domain, existing.path, existing.name)
                    continue
                self.session.cookies.set(name, item.value, domain=domain, path=path,
                                         secure=bool(item["secure"]), expires=expires, rest={})
                for stored in self.session.cookies:
                    if stored.name == name and stored.domain.lstrip(".") == domain and stored.path == path:
                        stored._rest.pop("HttpOnly", None)

    def get(self, url, referer="", headers=None, params=None):
        response = self._get(url, referer, headers, params)
        for _ in range(MAX_CHALLENGE_ROUNDS):
            if not self._is_challenge(response):
                break
            self._run_challenge(response)
            response = self._get(url, referer, headers, params)
        response.raise_for_status()
        return response
