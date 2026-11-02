from urllib.parse import urlsplit

from sdenv.client import ProtocolClient


headers = {
    "Accept": "text/html, */*; q=0.01",
    "Accept-Language": "zh-CN,zh;q=0.9,en;q=0.8",
    "Cache-Control": "no-cache",
    "Connection": "keep-alive",
    "Pragma": "no-cache",
    "Referer": "https://scjg.chengdu.gov.cn/cdscjgj/c133654/nav_list.shtml",
    "Sec-Fetch-Dest": "empty",
    "Sec-Fetch-Mode": "cors",
    "Sec-Fetch-Site": "same-origin",
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/156.0.0.0 Safari/537.36",
    "X-Requested-With": "XMLHttpRequest",
    "sec-ch-ua": "\"Not:A-Brand\";v=\"8\", \"Chromium\";v=\"156\", \"Google Chrome\";v=\"156\"",
    "sec-ch-ua-mobile": "?0",
    "sec-ch-ua-platform": "\"Windows\""
}
url = 'https://scjg.chengdu.gov.cn/es-search/search/d2f046bd533a433487e3e5a48dc05a3b'

def fetch_list():
    client = ProtocolClient(headers["User-Agent"])
    try:
        page = client.get(headers["Referer"], headers={"Accept": "text/html,application/xhtml+xml"})
        request_url = client.capture_xhr_url(page, urlsplit(url).path)
        return client.get(request_url, referer=headers["Referer"], headers=headers)
    finally:
        client.close()


if __name__ == "__main__":
    response = fetch_list()
    print(response.text)
    print(response)
