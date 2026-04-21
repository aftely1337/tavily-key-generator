"""
统一邮箱 provider 抽象。
当前支持：
1. Cloudflare 自定义邮件 API
2. DuckMail API
"""
import html
import logging
import random
import re
import string
import time

import requests as std_requests

from console_utils import safe_print
from config import (
    DUCKMAIL_API_KEY,
    DUCKMAIL_API_URL,
    DUCKMAIL_DOMAIN,
    DUCKMAIL_DOMAINS,
    EMAIL_API_TOKEN,
    EMAIL_API_URL,
    EMAIL_DOMAIN,
    EMAIL_DOMAINS,
    EMAIL_POLL_INTERVAL,
    EMAIL_PROVIDER,
    YYDSMAIL_API_KEY,
    YYDSMAIL_API_URL,
)

print = safe_print

_DUCKMAIL_DOMAIN_PRIORITY = (
    "baldur.edu.kg",
    "duckmail.sbs",
)
_DUCKMAIL_DOMAIN_CACHE = None
_DUCKMAIL_MAILBOX_CACHE = {}
_YYDSMAIL_DOMAIN_CACHE = None
_YYDSMAIL_MAILBOX_CACHE = {}
_SELECTED_DOMAIN = ""
_SUPPORTED_SERVICES = ("tavily", "firecrawl", "exa")
RANDOM_DOMAIN_SENTINEL = "__RANDOM__"


class YYDSMailAuthConfigError(RuntimeError):
    pass


def rand_str(n=8):
    return "".join(random.choices(string.ascii_lowercase + string.digits, k=n))

def get_configured_domains():
    """Return configured domains for the active provider."""
    if EMAIL_PROVIDER == "yydsmail":
        return _yydsmail_domains()[:]
    if EMAIL_PROVIDER == "duckmail":
        return DUCKMAIL_DOMAINS[:]
    return EMAIL_DOMAINS[:]

def get_active_domain():
    """返回当前实际使用的域名。"""
    if _SELECTED_DOMAIN:
        if _SELECTED_DOMAIN == RANDOM_DOMAIN_SENTINEL:
            configured = get_configured_domains()
            if configured:
                return configured[0]

            if EMAIL_PROVIDER == "duckmail":
                return DUCKMAIL_DOMAIN
            return EMAIL_DOMAIN
        return _SELECTED_DOMAIN

    configured = get_configured_domains()
    if configured:
        return configured[0]

    if EMAIL_PROVIDER == "duckmail":
        return DUCKMAIL_DOMAIN
    return EMAIL_DOMAIN

def set_selected_domain(domain):
    """设置本轮运行使用的域名。"""
    global _SELECTED_DOMAIN
    _SELECTED_DOMAIN = (domain or "").strip()


def _normalize_service(service):
    service = (service or "tavily").strip().lower()
    if service not in _SUPPORTED_SERVICES:
        return "tavily"
    return service


def _username_prefix(service):
    service = _normalize_service(service)
    if service == "firecrawl":
        return "fc"
    if service == "exa":
        return "exa"
    return "tavily"


def create_email(service="tavily"):
    """按当前 provider 生成邮箱与强密码。"""
    password = f"Tv{rand_str(6)}{random.randint(100, 999)}!A"
    prefix = _username_prefix(service)

    if EMAIL_PROVIDER == "duckmail":
        email = _create_duckmail_mailbox(password, prefix)
    elif EMAIL_PROVIDER == "yydsmail":
        email = _create_yydsmail_mailbox(password, prefix)
    else:
        username = f"{prefix}-{rand_str()}"
        email = f"{username}@{get_active_domain()}"

    print(f"✅ 邮箱({EMAIL_PROVIDER}): {email}")
    return email, password


def get_verification_link(email, timeout=120):
    """等待验证邮件并提取验证链接。"""
    print(f"⏳ 等待验证邮件（最多 {timeout} 秒）...", end="", flush=True)
    return _poll_mailbox(
        email=email,
        timeout=timeout,
        extractor=_extract_verification_link,
        found_message="\n✅ 找到验证链接",
        timeout_message="\n❌ 验证邮件超时",
        error_prefix="检查验证邮件失败",
        dot_progress=True,
    )


def get_email_code(email, timeout=120, service="tavily"):
    """等待邮箱里的 6 位验证码。"""
    print(f"📨 等待邮箱验证码（最多 {timeout} 秒）...")
    return _poll_mailbox(
        email=email,
        timeout=timeout,
        extractor=lambda message: _extract_email_code(message, service=service),
        found_message="✅ 收到 6 位验证码",
        timeout_message="❌ 等待邮箱验证码超时",
        error_prefix="读取邮箱验证码失败",
        dot_progress=False,
    )


def _poll_mailbox(email, timeout, extractor, found_message, timeout_message, error_prefix, dot_progress):
    start_time = time.time()
    seen_ids = set()

    while time.time() - start_time < timeout:
        try:
            for message in _iter_messages(email):
                message_id = _message_id(message)
                if message_id and message_id in seen_ids:
                    continue
                if message_id:
                    seen_ids.add(message_id)

                result = extractor(message)
                if result:
                    print(found_message)
                    return result
        except YYDSMailAuthConfigError:
            raise
        except Exception as exc:
            print(f"⚠️  {error_prefix}: {exc}")

        time.sleep(EMAIL_POLL_INTERVAL)
        if dot_progress:
            print(".", end="", flush=True)

    print(timeout_message)
    return None


def _extract_verification_link(message):
    subject = (message.get("subject") or "").lower()
    sender = (message.get("from") or message.get("message_from") or "").lower()
    content = _message_content(message)
    urls = [
        html.unescape(raw).rstrip(").,;")
        for raw in re.findall(r'https://[^\s<>"\']+', content, re.IGNORECASE)
    ]

    primary_link_hints = ("verif", "confirm", "magic", "auth", "callback", "signin", "signup")
    primary_host_hints = ("tavily", "firecrawl", "clerk", "stytch", "auth", "login")
    for url in urls:
        lowered = url.lower()
        if any(token in lowered for token in primary_link_hints) and any(host in lowered for host in primary_host_hints):
            return url

    combined = f"{sender} {subject} {content[:4000]}".lower()
    message_hints = ("verify", "verification", "confirm", "magic link", "sign in", "tavily", "firecrawl")
    if not any(token in combined for token in message_hints):
        return None

    for url in urls:
        lowered = url.lower()
        if any(token in lowered for token in primary_link_hints):
            return url

    return None


def _extract_email_code(message, service="tavily"):
    service = _normalize_service(service)
    subject = (message.get("subject") or "").lower()
    text = message.get("text") or ""
    content = _message_content(message)
    combined = f"{subject}\n{content}".lower()

    if service == "exa":
        if "exa" not in combined:
            return None
        if "verification code" not in combined and "sign in" not in combined:
            return None
        for source in (text, content):
            match = re.search(
                r"verification code(?:\s+for\s+exa)?(?:\s+is)?[^0-9]*(\d{6})",
                source,
                re.IGNORECASE,
            )
            if match:
                return match.group(1)
    else:
        if "verify your identity" not in subject and "verify" not in subject and "tavily" not in combined:
            return None

    for source in (text, content):
        match = re.search(r"\b(\d{6})\b", source)
        if match:
            return match.group(1)
    return None


def _iter_messages(email):
    if EMAIL_PROVIDER == "yydsmail":
        yield from _yydsmail_iter_messages(email)
        return

    if EMAIL_PROVIDER == "duckmail":
        yield from _duckmail_iter_messages(email)
        return

    yield from _cloudflare_iter_messages(email)



def _unwrap_yydsmail_data(payload):
    if isinstance(payload, dict):
        return payload.get("data", payload)
    return payload



def _yydsmail_mailbox_context(email):
    mailbox = _YYDSMAIL_MAILBOX_CACHE.get(email)
    if not mailbox:
        raise RuntimeError("YYDS Mail 邮箱上下文不存在，请重新生成邮箱后再试")
    return mailbox



def _yydsmail_api_data(response):
    response.raise_for_status()
    return _unwrap_yydsmail_data(response.json())


def _yydsmail_message_items(response):
    data = _yydsmail_api_data(response)
    if isinstance(data, list):
        return data
    if isinstance(data, dict):
        messages = data.get("messages")
        if isinstance(messages, list):
            return messages
    return []



def _yydsmail_iter_messages(email):
    mailbox = _yydsmail_mailbox_context(email)
    temp_token = mailbox.get("temp_token")
    use_api_key = not bool(temp_token)

    response = _yydsmail_request(
        "GET",
        "/messages",
        temp_token=temp_token,
        use_api_key=use_api_key,
        params={"address": email},
    )
    if temp_token and response.status_code == 401:
        use_api_key = True
        response = _yydsmail_request(
            "GET",
            "/messages",
            use_api_key=True,
            params={"address": email},
        )
    if use_api_key and response.status_code in (401, 403):
        raise YYDSMailAuthConfigError("YYDS Mail auth/config error while listing messages")

    messages = _yydsmail_message_items(response)
    for message in messages:
        message_id = message.get("id")
        if not message_id:
            continue

        detail = _yydsmail_request(
            "GET",
            f"/messages/{message_id}",
            temp_token=None if use_api_key else temp_token,
            use_api_key=use_api_key,
            params={"address": email},
        )
        if temp_token and not use_api_key and detail.status_code == 401:
            use_api_key = True
            detail = _yydsmail_request(
                "GET",
                f"/messages/{message_id}",
                use_api_key=True,
                params={"address": email},
            )
        if use_api_key and detail.status_code in (401, 403):
            raise YYDSMailAuthConfigError("YYDS Mail auth/config error while fetching message details")

        try:
            yield _yydsmail_api_data(detail)
        except Exception as exc:
            logging.warning("YYDS Mail 拉取邮件详情失败: %s", exc)


def _cloudflare_iter_messages(email):
    response = std_requests.get(
        f"{EMAIL_API_URL}/messages",
        params={"address": email},
        headers={"Authorization": f"Bearer {EMAIL_API_TOKEN}"},
        timeout=10,
    )
    response.raise_for_status()

    for message in response.json().get("messages", []):
        yield message


def _duckmail_iter_messages(email):
    token = _duckmail_get_token(email)
    response = _duckmail_request("GET", "/messages", token=token)

    if response.status_code == 401:
        token = _duckmail_get_token(email, refresh=True)
        response = _duckmail_request("GET", "/messages", token=token)

    response.raise_for_status()

    for message in response.json().get("hydra:member", []):
        message_id = message.get("id")
        if not message_id:
            continue

        detail = _duckmail_request("GET", f"/messages/{message_id}", token=token)
        if detail.status_code == 401:
            token = _duckmail_get_token(email, refresh=True)
            detail = _duckmail_request("GET", f"/messages/{message_id}", token=token)
        detail.raise_for_status()
        yield detail.json()


def _create_yydsmail_mailbox(password, prefix):
    domain = _choose_yydsmail_domain()
    local_part = f"{prefix}-{rand_str()}"
    response = _yydsmail_request(
        "POST",
        "/accounts",
        use_api_key=True,
        json={"localPart": local_part, "domain": domain},
    )
    response.raise_for_status()

    account = _unwrap_yydsmail_data(response.json()) or {}
    email = account.get("address") or f"{local_part}@{domain}"
    _YYDSMAIL_MAILBOX_CACHE[email] = {
        "address": email,
        "domain": domain,
        "local_part": local_part,
        "password": password,
        "temp_token": account.get("token") or account.get("tempToken"),
    }
    return email



def _choose_yydsmail_domain():
    domains = _yydsmail_domains()
    selected = _SELECTED_DOMAIN or get_active_domain()

    if selected == RANDOM_DOMAIN_SENTINEL:
        return random.choice(domains)

    if selected:
        if selected not in domains:
            raise RuntimeError(
                f"Configured YYDS Mail domain unavailable: {selected}; current domains: {', '.join(domains)}"
            )
        return selected

    return domains[0]



def _yydsmail_domains(force_refresh=False):
    global _YYDSMAIL_DOMAIN_CACHE
    if _YYDSMAIL_DOMAIN_CACHE is not None and not force_refresh:
        return _YYDSMAIL_DOMAIN_CACHE

    response = _yydsmail_request("GET", "/domains", use_api_key=True)
    domains = [
        item.get("domain")
        for item in (_yydsmail_api_data(response) or [])
        if isinstance(item, dict) and item.get("domain")
    ]
    if not domains:
        raise RuntimeError("YYDS Mail 未返回可用域名")

    _YYDSMAIL_DOMAIN_CACHE = domains
    return domains



def _yydsmail_request(method, path, temp_token=None, use_api_key=False, **kwargs):
    headers = dict(kwargs.pop("headers", {}))
    if temp_token:
        headers["Authorization"] = f"Bearer {temp_token}"
    elif use_api_key:
        if not YYDSMAIL_API_KEY:
            raise YYDSMailAuthConfigError("YYDSMAIL_API_KEY is required when use_api_key=True")
        headers["X-API-Key"] = YYDSMAIL_API_KEY

    if "json" in kwargs:
        headers.setdefault("Content-Type", "application/json")

    return std_requests.request(
        method,
        f"{YYDSMAIL_API_URL.rstrip('/')}{path}",
        headers=headers,
        timeout=kwargs.pop("timeout", 15),
        **kwargs,
    )


def _create_duckmail_mailbox(password, prefix):
    domain = _choose_duckmail_domain()

    for _ in range(5):
        username = f"{prefix}-{rand_str()}"
        email = f"{username}@{domain}"
        response = _duckmail_request(
            "POST",
            "/accounts",
            json={"address": email, "password": password},
            use_api_key=True,
        )

        if response.status_code == 201:
            account = response.json()
            token = _duckmail_issue_token(email, password)
            _DUCKMAIL_MAILBOX_CACHE[email] = {
                "account_id": account.get("id", ""),
                "password": password,
                "token": token,
            }
            return email

        if response.status_code not in (409, 422):
            response.raise_for_status()

        message = _response_error_message(response).lower()
        if "exists" in message or "already" in message or response.status_code == 409:
            continue

        raise RuntimeError(f"DuckMail 创建邮箱失败: {_response_error_message(response)}")

    raise RuntimeError("DuckMail 邮箱创建失败：随机地址重复次数过多")


def _choose_duckmail_domain():
    domains = _duckmail_domains()
    selected = get_active_domain()
    configured = get_configured_domains()

    if selected:
        if selected not in domains:
            raise RuntimeError(
                f"配置的 DuckMail 域名不可用: {selected}，当前可用域名: {', '.join(domains)}"
            )
        return selected

    for domain in configured:
        if domain in domains:
            return domain

    for domain in _DUCKMAIL_DOMAIN_PRIORITY:
        if domain in domains:
            return domain

    return domains[0]


def _duckmail_domains():
    global _DUCKMAIL_DOMAIN_CACHE
    if _DUCKMAIL_DOMAIN_CACHE is not None:
        return _DUCKMAIL_DOMAIN_CACHE

    response = _duckmail_request("GET", "/domains", use_api_key=True)
    response.raise_for_status()
    domains = [
        item.get("domain")
        for item in response.json().get("hydra:member", [])
        if item.get("domain")
    ]

    if not domains:
        raise RuntimeError("DuckMail 未返回可用域名")

    _DUCKMAIL_DOMAIN_CACHE = domains
    return domains


def _duckmail_get_token(email, refresh=False):
    mailbox = _DUCKMAIL_MAILBOX_CACHE.get(email)
    if not mailbox:
        raise RuntimeError("DuckMail 邮箱上下文不存在，请重新生成邮箱后再试")

    if mailbox.get("token") and not refresh:
        return mailbox["token"]

    mailbox["token"] = _duckmail_issue_token(email, mailbox["password"])
    return mailbox["token"]


def _duckmail_issue_token(email, password):
    response = _duckmail_request(
        "POST",
        "/token",
        json={"address": email, "password": password},
    )
    response.raise_for_status()

    token = response.json().get("token")
    if not token:
        raise RuntimeError("DuckMail 登录成功但未返回 token")
    return token


def _duckmail_request(method, path, token=None, use_api_key=False, **kwargs):
    headers = dict(kwargs.pop("headers", {}))
    if token:
        headers["Authorization"] = f"Bearer {token}"
    elif use_api_key and DUCKMAIL_API_KEY:
        headers["Authorization"] = f"Bearer {DUCKMAIL_API_KEY}"

    if "json" in kwargs:
        headers.setdefault("Content-Type", "application/json")

    return std_requests.request(
        method,
        f"{DUCKMAIL_API_URL.rstrip('/')}{path}",
        headers=headers,
        timeout=kwargs.pop("timeout", 15),
        **kwargs,
    )


def _message_id(message):
    return message.get("id") or message.get("msgid")


def _message_content(message):
    html = message.get("html") or ""
    if isinstance(html, list):
        html = " ".join(str(item) for item in html)
    text = message.get("text") or ""
    return f"{html} {text}"


def _response_error_message(response):
    try:
        data = response.json()
    except ValueError:
        return response.text.strip() or f"HTTP {response.status_code}"

    if isinstance(data, dict):
        return data.get("message") or data.get("detail") or data.get("error") or str(data)
    return str(data)
