"""AI provider client abstraction for research reports.

Supported providers (only these two):
- gpt: OpenAI Responses API, with optional web_search.
- deepseek: OpenAI-compatible Chat Completions; web retrieval goes through the
  separate DeepSeek Search API (see web_search.py), because the Responses API
  `web_search` tool is only available on deepseek-v4-pro.
"""
import ipaddress
import os
import time
from types import SimpleNamespace
from typing import Any, Dict, List, Optional
from urllib.parse import urlsplit

import requests

AI_PROVIDER: str = os.getenv("AI_PROVIDER", "gpt")
AI_MODEL: str = os.getenv("AI_MODEL", "")
AI_ENABLE_WEB_SEARCH: bool = os.getenv("AI_ENABLE_WEB_SEARCH", "true").lower() == "true"
AI_BACKGROUND_MODE: bool = os.getenv("AI_BACKGROUND_MODE", "true").lower() == "true"
AI_MAX_INPUT_CHARS: int = int(os.getenv("AI_MAX_INPUT_CHARS", "60000"))

_SYNC_RESPONSES: Dict[str, Dict[str, Any]] = {}

DEFAULT_MODELS = {
    "gpt": os.getenv("OPENAI_MODEL", os.getenv("AI_MODEL_GPT", "gpt-5.5")),
    # deepseek-flash 即 DeepSeek-V4.1-Flash-1017（官方推荐调用名）。
    "deepseek": os.getenv("DEEPSEEK_MODEL", "deepseek-flash"),
}

PROVIDER_ALIASES = {
    "openai": "gpt",
    "gpt": "gpt",
    "deepseek": "deepseek",
}

SUPPORTED_PROVIDERS = ("gpt", "deepseek")


class AIServiceNotConfigured(Exception):
    pass


def validate_base_url(base_url: Optional[str]) -> Optional[str]:
    """校验用户自带 Provider 的 base_url，阻止后端被引去访问内网/本机。

    只允许 https + 公网主机名或公网 IP。主机名这里不做 DNS 解析（见下方
    residual risk 注释），但 localhost/.local/.internal 与字面量内网 IP 一律拒绝。

    residual risk: 攻击者仍可通过解析到内网 IP 的域名绕过（DNS rebinding）。
    如需彻底封堵，可在发起请求前解析并校验实际连接的 IP，或改成 Provider 域名白名单。
    """
    if base_url is None:
        return None
    raw = base_url.strip()
    if not raw:
        return None

    parsed = urlsplit(raw)
    if parsed.scheme != "https":
        raise ValueError("base_url 必须是 https:// 地址")
    if parsed.username or parsed.password:
        raise ValueError("base_url 不允许包含用户名或密码")

    host = (parsed.hostname or "").strip().lower().rstrip(".")
    if not host:
        raise ValueError("base_url 缺少主机名")
    if (
        host == "localhost"
        or host.endswith(".localhost")
        or host.endswith(".local")
        or host.endswith(".internal")
    ):
        raise ValueError("base_url 不允许指向本机或内网主机")

    try:
        ip = ipaddress.ip_address(host)
    except ValueError:
        # 普通域名：无法在不发 DNS 查询的情况下确认，交给请求阶段。
        return raw

    if (
        ip.is_private
        or ip.is_loopback
        or ip.is_link_local
        or ip.is_multicast
        or ip.is_reserved
        or ip.is_unspecified
    ):
        raise ValueError("base_url 不允许指向内网、回环或保留地址")
    # 100.64.0.0/10（CGNAT）在旧版 Python 的 is_private 里可能不算私有。
    if ip.version == 4 and ip in ipaddress.ip_network("100.64.0.0/10"):
        raise ValueError("base_url 不允许指向运营商级 NAT 地址")
    return raw


def is_supported_provider(provider: Optional[str]) -> bool:
    return normalize_provider(provider) in SUPPORTED_PROVIDERS


def normalize_provider(provider: Optional[str] = None) -> str:
    raw = (provider or AI_PROVIDER or "gpt").strip().lower()
    return PROVIDER_ALIASES.get(raw, raw)


def choose_model(provider: Optional[str] = None, model: Optional[str] = None) -> str:
    provider_key = normalize_provider(provider)
    if model:
        return model
    if AI_MODEL and normalize_provider() == provider_key:
        return AI_MODEL
    return DEFAULT_MODELS.get(provider_key, AI_MODEL or "gpt-5.5")


def is_configured(provider: Optional[str] = None, api_key: Optional[str] = None) -> bool:
    """Check if provider is usable. If api_key is explicitly provided, always returns True."""
    if api_key:
        return True
    provider_key = normalize_provider(provider)
    if provider_key == "gpt":
        return bool(os.getenv("OPENAI_API_KEY", ""))
    if provider_key == "deepseek":
        return bool(os.getenv("DEEPSEEK_API_KEY", ""))
    return False


def _truncate(prompt: str) -> str:
    return prompt[:AI_MAX_INPUT_CHARS] if len(prompt) > AI_MAX_INPUT_CHARS else prompt


def _openai_client(api_key: str, base_url: Optional[str] = None) -> Any:
    try:
        from openai import OpenAI
    except ImportError as exc:
        raise AIServiceNotConfigured(
            "openai package is not installed. Run: pip install openai>=2.0.0"
        ) from exc
    kwargs: Dict[str, Any] = {"api_key": api_key}
    if base_url:
        kwargs["base_url"] = base_url
    return OpenAI(**kwargs)


def _sync_id(provider: str) -> str:
    return f"sync-{provider}-{int(time.time() * 1000)}"


def _store_sync_response(
    provider: str,
    model: str,
    text: str,
    sources: Optional[List[Dict[str, str]]] = None,
    usage: Optional[Dict[str, Any]] = None,
) -> str:
    response_id = _sync_id(provider)
    _SYNC_RESPONSES[response_id] = {
        "id": response_id,
        "status": "completed",
        "provider": provider,
        "model": model,
        "output_text": text,
        "sources": sources or [],
        "usage": usage,
    }
    return response_id


def provider_supports_web_search(provider: Optional[str]) -> bool:
    """Whether this system wires retrieval for the provider.

    GPT uses the OpenAI web_search tool. DeepSeek has no usable server-side
    search on flash, so retrieval runs through its standalone Search API and
    is always available when the switch is on.
    """
    provider_key = normalize_provider(provider)
    if provider_key == "gpt":
        return AI_ENABLE_WEB_SEARCH
    if provider_key == "deepseek":
        return AI_ENABLE_WEB_SEARCH and os.getenv("DEEPSEEK_SEARCH_ENABLED", "true").lower() != "false"
    return False


def _usage_dict(value: Any) -> Optional[Dict[str, Any]]:
    if value is None:
        return None
    if isinstance(value, dict):
        return value
    # Test doubles / SDK proxies occasionally expose arbitrary attributes.
    # Never recurse into them or we can walk an endless mock graph.
    if type(value).__module__.startswith(("unittest.mock", "mock")):
        return None
    for attr in ("model_dump", "to_dict", "dict"):
        fn = getattr(value, attr, None)
        if callable(fn):
            try:
                data = fn()
                if isinstance(data, dict):
                    return data
            except Exception:
                pass
    data: Dict[str, Any] = {}
    for key in (
        "input_tokens", "output_tokens", "total_tokens",
        "prompt_tokens", "completion_tokens", "input_tokens_details",
        "output_tokens_details", "prompt_tokens_details", "completion_tokens_details",
        "cache_read_input_tokens", "cache_creation_input_tokens",
    ):
        val = getattr(value, key, None)
        if val is None:
            continue
        if isinstance(val, (int, float, str)):
            data[key] = val
        elif isinstance(val, dict):
            data[key] = val
    return data or None


def extract_usage(response: Any, provider: Optional[str] = None, model: Optional[str] = None) -> Optional[Dict[str, Any]]:
    """Normalize provider usage without double-counting cached tokens."""
    raw = _usage_dict(getattr(response, "usage", None))
    if raw is None and isinstance(response, dict):
        raw = response.get("usage")
    if raw is None:
        return None
    try:
        import research_usage
        return research_usage.normalize_usage(
            raw,
            provider=provider,
            model=model,
            calls=1,
            output_chars=len(extract_output_text(response) or ""),
        )
    except Exception:
        return None


def start_research(
    prompt: str,
    use_web_search: bool = True,
    provider: Optional[str] = None,
    model: Optional[str] = None,
    api_key: Optional[str] = None,
    base_url: Optional[str] = None,
) -> str:
    """Submit a research prompt. Returns the provider response ID.

    api_key and base_url are user-supplied keys (BYOK). When provided they take
    priority over the system environment variables.
    """
    provider_key = normalize_provider(provider)
    chosen_model = choose_model(provider_key, model)
    prompt = _truncate(prompt)

    if provider_key == "gpt":
        return _start_openai(prompt, use_web_search, chosen_model, api_key=api_key)
    if provider_key == "deepseek":
        return _start_openai_compatible(
            provider="deepseek",
            prompt=prompt,
            model=chosen_model,
            api_key=api_key or os.getenv("DEEPSEEK_API_KEY", ""),
            base_url=base_url or os.getenv("DEEPSEEK_BASE_URL", "https://api.deepseek.com"),
        )
    raise AIServiceNotConfigured(f"Unsupported AI provider: {provider_key}")


def _start_openai(prompt: str, use_web_search: bool, model: str, api_key: Optional[str] = None) -> str:
    key = api_key or os.getenv("OPENAI_API_KEY", "")
    if not key:
        raise AIServiceNotConfigured("GPT service is not configured. Please set OPENAI_API_KEY.")
    client = _openai_client(key)

    tools: List[Dict[str, str]] = []
    if use_web_search and AI_ENABLE_WEB_SEARCH:
        tools = [{"type": "web_search_preview"}]

    kwargs: Dict[str, Any] = {"model": model, "input": prompt}
    if tools:
        kwargs["tools"] = tools
    if AI_BACKGROUND_MODE:
        kwargs["background"] = True

    response = client.responses.create(**kwargs)
    return response.id


def _start_openai_compatible(provider: str, prompt: str, model: str, api_key: str, base_url: str) -> str:
    if not api_key:
        raise AIServiceNotConfigured(f"{provider} service is not configured. Please set {provider.upper()}_API_KEY.")
    client = _openai_client(api_key, base_url=base_url)
    response = client.chat.completions.create(
        model=model,
        messages=[{"role": "user", "content": prompt}],
    )
    text = response.choices[0].message.content or ""
    usage = extract_usage(response, provider=provider, model=model)
    return _store_sync_response(provider, model, text, usage=usage)


def complete_text(
    prompt: str,
    provider: Optional[str] = None,
    model: Optional[str] = None,
    api_key: Optional[str] = None,
    base_url: Optional[str] = None,
    max_tokens: int = 400,
) -> str:
    """一次同步、小输出的文本补全；用于解析标的名称等轻量任务。

    不用于报告生成，也不走后台轮询。
    """
    provider_key = normalize_provider(provider)
    chosen_model = choose_model(provider_key, model)
    if provider_key == "gpt":
        key = api_key or os.getenv("OPENAI_API_KEY", "")
        if not key:
            raise AIServiceNotConfigured("GPT service is not configured. Please set OPENAI_API_KEY.")
        client = _openai_client(key, base_url=base_url)
    elif provider_key == "deepseek":
        key = api_key or os.getenv("DEEPSEEK_API_KEY", "")
        if not key:
            raise AIServiceNotConfigured(
                "DeepSeek service is not configured. Please set DEEPSEEK_API_KEY."
            )
        client = _openai_client(
            key,
            base_url=base_url or os.getenv("DEEPSEEK_BASE_URL", "https://api.deepseek.com"),
        )
    else:
        raise AIServiceNotConfigured(f"Unsupported AI provider: {provider_key}")

    try:
        response = client.chat.completions.create(
            model=chosen_model,
            messages=[{"role": "user", "content": prompt}],
            max_tokens=max_tokens,
        )
    except Exception as exc:
        # 部分新模型不接受 max_tokens（要求 max_completion_tokens）；退回不设上限。
        message = str(exc)
        if "max_tokens" not in message and "max_completion_tokens" not in message:
            raise
        response = client.chat.completions.create(
            model=chosen_model,
            messages=[{"role": "user", "content": prompt}],
        )
    return response.choices[0].message.content or ""


def test_provider_connection(
    provider: str,
    api_key: str,
    base_url: Optional[str] = None,
    model: Optional[str] = None,
) -> Dict[str, Any]:
    """轻量连接测试：发送最小 prompt，不保存结果。

    成功：{"ok": True, "message": "连接成功"}
    失败：{"ok": False, "message": "..."}  (错误信息不包含 api_key)
    """
    provider_key = normalize_provider(provider)
    test_model = model or DEFAULT_MODELS.get(provider_key, "")

    try:
        if provider_key == "gpt":
            client = _openai_client(api_key, base_url=base_url)
            client.chat.completions.create(
                model=test_model,
                messages=[{"role": "user", "content": "ping"}],
                max_tokens=5,
            )
        elif provider_key == "deepseek":
            _base = base_url or os.getenv("DEEPSEEK_BASE_URL", "https://api.deepseek.com")
            client = _openai_client(api_key, base_url=_base)
            client.chat.completions.create(
                model=test_model,
                messages=[{"role": "user", "content": "ping"}],
                max_tokens=5,
            )
        else:
            raise AIServiceNotConfigured(
                f"不支持的 provider: {provider_key}；仅支持 {' / '.join(SUPPORTED_PROVIDERS)}")

        return {"ok": True, "message": "连接成功"}

    except AIServiceNotConfigured as exc:
        return {"ok": False, "message": str(exc)}
    except Exception as exc:
        # 截断错误并移除可能包含 key 的内容
        msg = str(exc)[:200]
        if api_key and api_key in msg:
            msg = msg.replace(api_key, "***")
        return {"ok": False, "message": f"连接失败：{msg}"}


def retrieve_response(
    response_id: str,
    api_key: Optional[str] = None,
    provider: Optional[str] = None,
) -> Any:
    """Retrieve a response by its ID.

    When BYOK api_key and provider are provided, use the user's own key.
    Falls back to system env key only for sync (non-OpenAI) responses.
    """
    if response_id in _SYNC_RESPONSES:
        return SimpleNamespace(**_SYNC_RESPONSES[response_id])

    # BYOK: use the user's key if provided
    if api_key and provider:
        provider_key = normalize_provider(provider)
        if provider_key == "gpt":
            client = _openai_client(api_key)
            return client.responses.retrieve(response_id)
        # Non-GPT providers are sync — response should be in _SYNC_RESPONSES
        raise AIServiceNotConfigured(
            f"Cannot retrieve remote response for {provider_key}: "
            f"this provider returned a synchronous response."
        )

    api_key_env = os.getenv("OPENAI_API_KEY", "")
    if not api_key_env:
        raise AIServiceNotConfigured("GPT service is not configured. Please set OPENAI_API_KEY.")
    client = _openai_client(api_key_env)
    return client.responses.retrieve(response_id)


def extract_output_text(response: Any) -> str:
    """Extract the text content from a completed response."""
    try:
        if hasattr(response, "output_text") and response.output_text:
            return response.output_text
        texts: List[str] = []
        for item in (getattr(response, "output", None) or []):
            if getattr(item, "type", None) == "message":
                for content in (getattr(item, "content", None) or []):
                    if getattr(content, "type", None) == "output_text":
                        texts.append(getattr(content, "text", "") or "")
        return "\n".join(texts)
    except Exception:
        return ""


def extract_sources(response: Any) -> List[Dict[str, str]]:
    """Extract URL citations from a completed response. Returns [] on any error."""
    if hasattr(response, "sources"):
        return getattr(response, "sources", []) or []
    sources: List[Dict[str, str]] = []
    try:
        for item in (getattr(response, "output", None) or []):
            if getattr(item, "type", None) == "message":
                for content in (getattr(item, "content", None) or []):
                    for ann in (getattr(content, "annotations", None) or []):
                        if getattr(ann, "type", None) == "url_citation":
                            sources.append({
                                "url": getattr(ann, "url", "") or "",
                                "title": getattr(ann, "title", "") or "",
                            })
    except Exception:
        pass
    return sources


def is_response_complete(response: Any) -> bool:
    return getattr(response, "status", None) == "completed"


def is_response_failed(response: Any) -> bool:
    return getattr(response, "status", None) in ("failed", "cancelled", "incomplete")


def cancel_response(
    response_id: str,
    api_key: Optional[str] = None,
    provider: Optional[str] = None,
) -> bool:
    """Attempt to cancel a background response. Returns True on success.

    When BYOK api_key and provider are provided, use the user's own key.
    """
    if response_id in _SYNC_RESPONSES:
        _SYNC_RESPONSES[response_id]["status"] = "cancelled"
        return True

    # BYOK: use the user's key if provided
    if api_key and provider:
        provider_key = normalize_provider(provider)
        try:
            if provider_key == "gpt":
                client = _openai_client(api_key)
                client.responses.cancel(response_id)
                return True
            # Non-GPT providers are sync — already completed
            return True
        except Exception:
            return False

    try:
        api_key_env = os.getenv("OPENAI_API_KEY", "")
        if not api_key_env:
            return False
        client = _openai_client(api_key_env)
        client.responses.cancel(response_id)
        return True
    except Exception:
        return False
