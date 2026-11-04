import argparse
import json
import math
import re
import sys
import time
from datetime import datetime
from pathlib import Path

import requests

from login_session import create_authenticated_session


API_URL = "https://www.4seller.cn/api/listing/tiktok/sale-rank"
REFERER = "https://www.4seller.cn/web/tiktok/productRank.html"
DEFAULT_CATEGORIES = [
    "",
    "Health",
    "Collectibles",
    "Sports & Outdoor",
    "Automotive & Motorcycle",
    "Tools & Appliances",
    "Mobile phones&computers & electronic devices",
    "Beauty & Personal Care",
    "Baby & Maternity",
    "Pet Supplies",
    "Home Supplies",
    "Toys & Accessories",
    "Food & Beverages",
    "Clothing & Bags",
]
OUTPUT_DIR = Path(__file__).resolve().parent / "output"


def parse_args():
    parser = argparse.ArgumentParser(description="按商品分类采集 4Seller 榜单")
    parser.add_argument(
        "--category",
        action="append",
        dest="categories",
        help="分类名称；可重复传入。默认使用脚本内示例分类。",
    )
    parser.add_argument("--region", default="US", help="站点地区代码")
    parser.add_argument("--date-type", type=int, default=1)
    parser.add_argument(
        "--date", type=int, default=int(datetime.now().strftime("%Y%m%d"))
    )
    parser.add_argument("--page-size", type=int, default=100)
    parser.add_argument("--delay", type=float, default=1.0)
    return parser.parse_args()


def fetch_page(session, args, category, page):
    payload = {
        "pageCurrent": page,
        "pageSize": args.page_size,
        "region": args.region,
        "orderDesc": "desc",
        "pcname": category,
        "dateType": args.date_type,
        "dateValue": args.date,
        "order": "gmv_range",
    }
    response = session.post(API_URL, json=payload, timeout=(10, 30))
    if response.status_code in (401, 403, 429):
        raise RuntimeError(
            f"HTTP {response.status_code}：认证失败或触发访问限制，已停止。"
        )
    response.raise_for_status()
    try:
        result = response.json()
    except ValueError as exc:
        raise RuntimeError("榜单接口返回非 JSON 内容") from exc
    if not isinstance(result, dict) or result.get("code") != 0:
        code = result.get("code") if isinstance(result, dict) else "响应结构异常"
        raise RuntimeError(
            f"分类“{category or '全部'}”第 {page} 页业务请求失败（code={code}）"
        )
    data = result.get("data")
    if not isinstance(data, dict) or not isinstance(data.get("records"), list):
        raise RuntimeError("榜单接口响应结构异常：缺少 data.records 列表")
    return data


def crawl_category(session, args, category, output):
    first_page = fetch_page(session, args, category, 1)
    records = first_page["records"]
    total = first_page.get("total")
    if total is None:
        page_count = 1 if len(records) < args.page_size else None
    else:
        page_count = max(1, math.ceil(int(total) / args.page_size))

    seen = set()
    written = 0

    def write_records(page_records, page_number):
        nonlocal written
        for record in page_records:
            record_id = record.get("product_id") or record.get("id")
            if record_id is not None:
                dedupe_key = str(record_id)
                if dedupe_key in seen:
                    continue
                seen.add(dedupe_key)
            output.write(
                json.dumps(
                    {
                        "category": category or "all",
                        "region": args.region,
                        "date": args.date,
                        "page": page_number,
                        "record": record,
                    },
                    ensure_ascii=False,
                )
                + "\n"
            )
            written += 1
        output.flush()

    write_records(records, 1)
    print(
        f"[{category or '全部'}] 日期={args.date} 第 1 页：{len(records)} 条（总数={total}）"
    )

    page = 2
    while page_count is None or page <= page_count:
        time.sleep(args.delay)
        data = fetch_page(session, args, category, page)
        records = data["records"]
        if not records:
            break
        write_records(records, page)
        print(
            f"[{category or '全部'}] 日期={args.date} 第 {page} 页：{len(records)} 条"
        )
        if page_count is None and len(records) < args.page_size:
            break
        page += 1
    return written


def main():
    args = parse_args()
    if args.page_size < 1 or args.delay < 0:
        print("--page-size 必须大于 0，--delay 不能小于 0。", file=sys.stderr)
        return 2
    if not re.fullmatch(r"[A-Za-z0-9_-]+", args.region):
        print("--region 仅支持字母、数字、下划线和连字符。", file=sys.stderr)
        return 2
    if not 20000101 <= args.date <= 29991231:
        print("--date 格式应为 YYYYMMDD。", file=sys.stderr)
        return 2

    categories = args.categories if args.categories is not None else DEFAULT_CATEGORIES
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    output_path = OUTPUT_DIR / f"category_rank_{args.region}_{args.date}.jsonl"
    session = None
    total_written = 0
    try:
        session = create_authenticated_session()
        session.headers.update(
            {
                "Accept": "application/json, text/plain, */*",
                "Content-Type": "application/json",
                "Origin": "https://www.4seller.cn",
                "Referer": REFERER,
            }
        )
        with output_path.open("w", encoding="utf-8") as output:
            for index, category in enumerate(categories):
                if index:
                    time.sleep(args.delay)
                total_written += crawl_category(session, args, category, output)
    except requests.RequestException as exc:
        print(
            f"网络请求失败（{type(exc).__name__}）；已隐藏请求和代理详情。",
            file=sys.stderr,
        )
        return 1
    except (ValueError, RuntimeError) as exc:
        print(f"停止：{exc}", file=sys.stderr)
        return 1
    finally:
        if session is not None:
            session.close()

    print(f"已写入 {total_written} 条记录：{output_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
