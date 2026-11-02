import base64
import hashlib
import json
import subprocess
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from html.parser import HTMLParser
from http.cookies import SimpleCookie
from pathlib import Path
from urllib.parse import urljoin, urlsplit


PROJECT_ROOT = Path(__file__).resolve().parents[1]
HAR_PATH = PROJECT_ROOT / "scjg.chengdu.gov.har"
NODE_RUNNER = Path(__file__).with_name("runner.js")
RESULT_PATH = Path(__file__).with_name("har_result.json")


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


def response_text(entry):
    content = entry["response"]["content"]
    text = content.get("text", "")
    if content.get("encoding") == "base64":
        return base64.b64decode(text).decode("utf-8")
    return text


def build_payload(har):
    entries = har["log"]["entries"]
    page_entry = next(entry for entry in entries
                      if entry["response"]["status"] == 412
                      and "/nav_list.shtml" in entry["request"]["url"])
    page_url = page_entry["request"]["url"]
    html = response_text(page_entry)
    page = Page(html)
    scripts = []
    for index, script in enumerate(page.scripts):
        src = script.get("src")
        if not src:
            scripts.append({"code": script["code"], "filename": f"inline_{index}.js"})
            continue
        full_url = urljoin(page_url, src)
        if urlsplit(full_url).hostname != urlsplit(page_url).hostname:
            raise ValueError("Challenge script points to another host")
        script_entry = next((entry for entry in entries
                             if entry["response"]["status"] == 200
                             and entry["request"]["url"] == full_url), None)
        if script_entry is None:
            raise ValueError(f"HAR lacks challenge script: {full_url}")
        scripts.append({"src": full_url, "code": response_text(script_entry),
                        "filename": f"script_{index}.js"})

    cookies = {}
    for item in page_entry["request"].get("cookies", []) + page_entry["response"].get("cookies", []):
        key = (item["name"], item.get("domain", ""), item.get("path", "/"))
        cookies[key] = item
    cookies = list(cookies.values())
    user_agent = next((item["value"] for item in page_entry["request"]["headers"]
                       if item["name"].lower() == "user-agent"), "Mozilla/5.0")
    return {
        "html": html,
        "pageUrl": page_url,
        "userAgent": user_agent,
        "cookie": "; ".join(f"{item['name']}={item['value']}" for item in cookies if not item.get("httpOnly")),
        "cookies": cookies,
        "scripts": scripts,
        "metas": page.metas,
    }


def default_cookie_path(url):
    path = urlsplit(url).path
    return path.rsplit("/", 1)[0] or "/"


def apply_cookie_writes(cookies, writes, page_url):
    host = urlsplit(page_url).hostname
    now = datetime.now(timezone.utc).timestamp()
    result = {(item["name"], item.get("domain", host).lstrip("."), item.get("path", "/")): dict(item)
             for item in cookies}
    for raw in writes:
        parsed = SimpleCookie()
        parsed.load(raw)
        if not parsed:
            raise ValueError("Malformed JavaScript cookie write")
        for name, morsel in parsed.items():
            domain = (morsel["domain"] or host).lstrip(".")
            if domain != host:
                raise ValueError("Unexpected cookie domain")
            path = morsel["path"] or default_cookie_path(page_url)
            key = (name, domain, path)
            expires = None
            if morsel["max-age"]:
                expires = now + int(morsel["max-age"])
            elif morsel["expires"]:
                expires = parsedate_to_datetime(morsel["expires"]).timestamp()
            result.pop(key, None)
            if expires is not None and expires <= now:
                continue
            result[key] = {
                "name": name,
                "value": morsel.value,
                "domain": domain,
                "path": path,
                "secure": bool(morsel["secure"]),
                "httpOnly": False,
                "expires": expires,
            }
    ordered = sorted(result.values(), key=lambda item: len(item.get("path", "/")), reverse=True)
    return "; ".join(f"{item['name']}={item['value']}" for item in ordered)


def main():
    har = json.loads(HAR_PATH.read_text(encoding="utf-8"))
    payload = build_payload(har)
    process = subprocess.run(
        ["node", str(NODE_RUNNER)],
        input=json.dumps(payload, ensure_ascii=False),
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=40,
        cwd=NODE_RUNNER.parent,
    )
    try:
        result = json.loads(process.stdout)
    except json.JSONDecodeError as error:
        raise RuntimeError(process.stderr or process.stdout) from error
    if process.returncode or not result.get("ok") or not result.get("writes"):
        raise RuntimeError(result.get("error") or process.stderr or "sdenv challenge failed")

    output = {
        "ok": result["ok"],
        "pageUrl": payload["pageUrl"],
        "writes": result["writes"],
        "cookieHeader": apply_cookie_writes(payload["cookies"], result["writes"], payload["pageUrl"]),
        "reloadCalled": result["reloadCalled"],
        "errors": result["errors"],
    }
    success_entry = next((entry for entry in har["log"]["entries"]
                          if entry["response"]["status"] == 200
                          and "/nav_list.shtml" in entry["request"]["url"]
                          and any(cookie["name"] == "azSsQE5NvspcP"
                                  for cookie in entry["request"].get("cookies", []))), None)
    final_cookies = SimpleCookie()
    final_cookies.load(output["cookieHeader"])
    generated_p = final_cookies.get("azSsQE5NvspcP")
    har_p = next((cookie["value"] for cookie in (success_entry or {}).get("request", {}).get("cookies", [])
                  if cookie["name"] == "azSsQE5NvspcP"), None)
    output["generatedP"] = None if generated_p is None else {
        "length": len(generated_p.value),
        "sha256": hashlib.sha256(generated_p.value.encode()).hexdigest(),
        "harExactMatch": generated_p.value == har_p,
    }
    serialized = json.dumps(output, ensure_ascii=False, indent=2)
    RESULT_PATH.write_text(serialized + "\n", encoding="utf-8")
    print(serialized)


if __name__ == "__main__":
    main()
