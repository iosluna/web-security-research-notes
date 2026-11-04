import base64
import getpass
import os
import re
import sys
import time
import uuid

import ddddocr
import requests
from Crypto.Cipher import AES
from Crypto.Util.Padding import pad, unpad


BASE_URL = "https://www.4seller.cn"
LOGIN_PAGE = f"{BASE_URL}/zh-CN/login.html"
VALIDATION_URL = f"{BASE_URL}/api/user/validation"
LOGIN_URL = f"{BASE_URL}/api/user/login"
SEND_2FA_URL = f"{BASE_URL}/api/user/send-2fa-code"
VERIFY_2FA_URL = f"{BASE_URL}/api/user/verify-2fa"
MAX_CAPTCHA_ATTEMPTS = 4
PASSWORD_WRAPPED_KEY = "EBgQzQB0hVxI+RhxY3OFDBn460YGh5AarqgEZecwBy4kVyHyRhuieabMBlCz11GU"
PASSWORD_WRAPPING_KEY = "kqmBRPoW6tn0rpDfijlzGVTZQuMcIebO"


def encrypt_password(password, timestamp_ms=None):
    if timestamp_ms is None:
        timestamp_ms = int(time.time() * 1000)

    wrapped_key = base64.b64decode(PASSWORD_WRAPPED_KEY)
    encryption_key = unpad(
        AES.new(PASSWORD_WRAPPING_KEY.encode("utf-8"), AES.MODE_ECB).decrypt(
            wrapped_key
        ),
        AES.block_size,
    )
    plaintext = f"{password}\u00b1\u00b1{timestamp_ms}".encode("utf-8")
    ciphertext = AES.new(encryption_key, AES.MODE_ECB).encrypt(
        pad(plaintext, AES.block_size)
    )
    return base64.b64encode(ciphertext).decode("ascii")


def create_session():
    session = requests.Session()
    proxy_url = os.environ.get("FOURSELLER_PROXY", "").strip()
    if proxy_url:
        session.proxies.update({"http": proxy_url, "https": proxy_url})
    session.headers.update(
        {
            "Accept": "application/json, text/plain, */*",
            "Content-Type": "application/json",
            "Origin": BASE_URL,
            "Referer": LOGIN_PAGE,
            "User-Agent": (
                "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                "AppleWebKit/537.36 (KHTML, like Gecko) "
                "Chrome/156.0.0.0 Safari/537.36"
            ),
        }
    )
    return session


def response_json(response, step):
    response.raise_for_status()
    try:
        result = response.json()
    except ValueError as exc:
        raise RuntimeError(f"{step}：响应不是有效 JSON") from exc
    if not isinstance(result, dict):
        raise RuntimeError(f"{step}：响应结构异常")
    return result


def safe_error_identifier(result):
    candidates = [result.get("messages"), result.get("msg")]
    for candidate in candidates:
        values = candidate if isinstance(candidate, list) else [candidate]
        for value in values:
            if isinstance(value, str) and re.fullmatch(
                r"(?:[A-Za-z][A-Za-z0-9_-]*\.)+[A-Za-z0-9_.-]+", value
            ):
                return value
    return None


def fetch_validation(session):
    result = response_json(
        session.get(VALIDATION_URL, timeout=(10, 30)), "获取图片验证码"
    )
    image_data = result.get("data")
    if result.get("code") != 0 or not isinstance(image_data, str):
        raise RuntimeError("获取图片验证码失败")

    match = re.fullmatch(r"data:image/[^;]+;base64,(.+)", image_data, re.DOTALL)
    encoded_image = match.group(1) if match else image_data
    try:
        return base64.b64decode(encoded_image, validate=True)
    except (ValueError, base64.binascii.Error) as exc:
        raise RuntimeError("图片验证码数据格式异常") from exc


def verify_email_code(session, login_data, device_id):
    temp_token = login_data.get("tempToken")
    channel = login_data.get("defaultChannel")
    if not temp_token or not channel:
        raise RuntimeError("需要邮箱验证，但验证会话信息不完整")

    sent = response_json(
        session.post(
            SEND_2FA_URL,
            data={"tempToken": temp_token, "channel": channel},
            headers={"Content-Type": "application/x-www-form-urlencoded"},
            timeout=(10, 30),
        ),
        "发送邮箱验证码",
    )
    if sent.get("code") != 0:
        marker = safe_error_identifier(sent)
        detail = f"；服务端标识：{marker}" if marker else ""
        raise RuntimeError(f"发送邮箱验证码失败（code={sent.get('code')}）{detail}")

    email_code = getpass.getpass("邮箱验证码（输入不回显）: ").strip()
    if not email_code:
        raise RuntimeError("邮箱验证码不能为空")

    verified = response_json(
        session.post(
            VERIFY_2FA_URL,
            json={
                "deviceId": device_id,
                "tempToken": temp_token,
                "channel": channel,
                "emailCode": email_code,
            },
            timeout=(10, 30),
        ),
        "校验邮箱验证码",
    )
    if verified.get("code") != 0:
        raise RuntimeError(f"邮箱验证码校验失败（code={verified.get('code')}）")


def create_authenticated_session():
    account = input("账号邮箱: ").strip()
    password = getpass.getpass("账号密码（输入不回显）: ")
    if not account or not password:
        raise RuntimeError("账号和密码不能为空")

    session = create_session()
    try:
        image_bytes = fetch_validation(session)
        if not any(cookie.name == "userToken" for cookie in session.cookies):
            raise RuntimeError("验证码会话未建立")

        captcha_reader = ddddocr.DdddOcr(show_ad=False)
        device_id = uuid.uuid4().hex
        for attempt in range(1, MAX_CAPTCHA_ATTEMPTS + 1):
            captcha_text = captcha_reader.classification(image_bytes).strip()
            print(f"验证码识别完成，第 {attempt}/{MAX_CAPTCHA_ATTEMPTS} 次尝试。")
            if not captcha_text:
                image_bytes = fetch_validation(session)
                continue

            result = response_json(
                session.post(
                    LOGIN_URL,
                    json={
                        "email": account,
                        "password": encrypt_password(password),
                        "validateCode": captcha_text,
                        "deviceId": device_id,
                    },
                    timeout=(10, 30),
                ),
                "登录",
            )
            if result.get("code") == 0 and isinstance(result.get("data"), dict):
                if result["data"].get("need2FA"):
                    verify_email_code(session, result["data"], device_id)
                if not any(cookie.name == "userToken" for cookie in session.cookies):
                    raise RuntimeError("登录完成，但会话中没有 userToken Cookie")
                print("登录成功；已获取当前会话 Cookie。")
                return session

            marker = safe_error_identifier(result)
            if marker == "Login.Back.Validate_Code_Error":
                print("验证码未通过，刷新后重试。", file=sys.stderr)
                image_bytes = fetch_validation(session)
                continue
            if marker == "Login.Back.Wrong_Account_Or_Password":
                raise RuntimeError("账号或密码错误")
            detail = f"；服务端标识：{marker}" if marker else ""
            raise RuntimeError(f"登录失败（code={result.get('code')}）{detail}")

        raise RuntimeError("验证码尝试次数已达上限")
    except requests.RequestException as exc:
        session.close()
        raise RuntimeError(f"网络请求失败（{type(exc).__name__}）；已隐藏请求和代理详情") from None
    except Exception:
        session.close()
        raise


def main():
    try:
        session = create_authenticated_session()
    except Exception as exc:
        print(f"登录失败：{exc}", file=sys.stderr)
        return 1
    session.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
