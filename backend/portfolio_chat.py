"""首页全账户问答编排。

每次提问都重建实时上下文：识别标的 -> 刷新过期行情 -> Python 精确聚合 ->
一次模型调用。线程、轮询、取消、BYOK、用量统计沿用 research_chat 的结构。
"""
import json
import os
import re
import threading
import time
from datetime import datetime
from typing import Any, Dict, List, Optional, Tuple

from sqlmodel import Session, select

import ai_client
import portfolio_chat_context
import portfolio_chat_prompt
import portfolio_history
import research_structured
import research_usage
import web_search
from config import ALLOW_SYSTEM_AI_FALLBACK
from crypto_utils import decrypt_secret
from models import (
    Currency, Holding, HoldingStatus, Market, PortfolioChatMessage, User, UserAIKey,
    market_value,
)

_GUARD = threading.RLock()
_THREADS: Dict[int, threading.Thread] = {}
_CANCEL: Dict[int, threading.Event] = {}

QUESTION_MAX = 2000
MAX_HISTORY_CHARS = 12000
DAILY_LIMIT = int(os.getenv("PORTFOLIO_CHAT_DAILY_QUESTIONS", "100"))
MAX_SECONDS = int(os.getenv("PORTFOLIO_CHAT_MAX_SECONDS", "300"))
RESOLVE_INSTRUMENTS = os.getenv(
    "PORTFOLIO_CHAT_RESOLVE_INSTRUMENTS", "true"
).lower() == "true"

_VALID_MARKETS = {"US", "HK", "A", "FUND", "CRYPTO"}

# 只有明确要“新闻/事件/背景”才联网；量化追问和情景问题一律不搜。
NEWS_TERMS = (
    "新闻", "消息", "公告", "财报", "业绩", "事件", "政策", "宏观", "最新",
    "最近", "怎么样", "如何", "情况", "发生了什么", "怎么看", "前景", "估值",
    "分析师", "评级", "目标价", "分红", "回购", "诉讼", "监管", "收购", "裁员",
)
QUANT_TERMS = (
    "多少股", "几股", "成本", "均价", "盈亏", "浮亏", "浮盈", "持仓", "仓位",
    "占比", "市值", "股数", "值多少", "赚多少", "能赚", "盈利", "收益",
    "不扣税", "扣税", "手续费", "汇率",
)


def _default_key(session: Session, user: User) -> Optional[UserAIKey]:
    keys = list(session.exec(
        select(UserAIKey).where(UserAIKey.user_id == user.id)
    ).all())
    if not keys:
        return None
    keys.sort(key=lambda k: (not k.is_default, k.id or 0))
    return keys[0]


def _resolve_key(session: Session, user: User) -> Tuple[Optional[str], str, Optional[str], str]:
    """用户默认 BYOK 优先；仅在显式允许时回退系统 Key。"""
    key = _default_key(session, user)
    if key:
        provider = ai_client.normalize_provider(key.provider)
        if not ai_client.is_supported_provider(provider):
            raise RuntimeError(
                f"当前 AI Key 的 Provider（{key.provider}）已停用；"
                f"仅支持 {' / '.join(ai_client.SUPPORTED_PROVIDERS)}"
            )
        try:
            base_url = ai_client.validate_base_url(key.base_url)
        except ValueError as exc:
            raise RuntimeError(f"AI Key 的 base_url 不被允许：{exc}")
        return (
            decrypt_secret(key.encrypted_api_key),
            provider,
            base_url,
            ai_client.choose_model(provider, key.default_model),
        )
    if not ALLOW_SYSTEM_AI_FALLBACK:
        raise RuntimeError("尚未配置 AI Key：请先在投研页「AI 设置」中添加 API Key")
    provider = ai_client.normalize_provider(None)
    if not ai_client.is_configured(provider):
        raise RuntimeError("尚未配置 AI Key，且系统未配置可用的默认 Key")
    return None, provider, None, ai_client.choose_model(provider, None)


def list_messages(session: Session, user: User) -> List[PortfolioChatMessage]:
    return list(session.exec(
        select(PortfolioChatMessage).where(
            PortfolioChatMessage.user_id == user.id,
        ).order_by(PortfolioChatMessage.id.asc())
    ).all())


def _history_for_prompt(messages: List[PortfolioChatMessage]) -> Tuple[str, bool]:
    completed = [m for m in messages if m.status == "completed" and m.content]
    if not completed:
        return "", False
    lines = []
    for message in completed:
        label = "用户" if message.role == "user" else "助手"
        lines.append(
            f"### {label}（{message.created_at.strftime('%Y-%m-%d %H:%M')}）\n{message.content}"
        )
    text = "\n\n".join(lines)
    if len(text) <= MAX_HISTORY_CHARS:
        return text, False
    kept = completed[:2] + completed[-6:]
    lines = []
    for message in kept:
        label = "用户" if message.role == "user" else "助手"
        lines.append(
            f"### {label}（{message.created_at.strftime('%Y-%m-%d %H:%M')}）\n"
            f"{message.content[:4000]}"
        )
    lines.append(
        f"\n> 已压缩：原对话共 {len(completed)} 条消息，此处保留最早 2 条与最近 6 条；"
        "完整消息仍保存在数据库中。"
    )
    return "\n\n".join(lines)[:MAX_HISTORY_CHARS], True


def _search_queries(question: str, referenced: List[Holding]) -> List[str]:
    if referenced:
        queries = []
        for h in referenced[:2]:
            subject = " ".join(
                part for part in [
                    (h.name or "").strip(),
                    (h.symbol or "").strip(),
                    portfolio_chat_context._enum_value(h.market),
                ] if part
            )
            queries.append(f"{subject} 最新消息 公告")
        return [q[:128] for q in queries]
    return [question[:128]]


def _resolve_instruments(
    question: str,
    provider: str,
    model: str,
    api_key: Optional[str],
    base_url: Optional[str],
) -> List[Dict[str, Any]]:
    """把中文名/别名解析成行情代码。只做身份解析，不产出价格。

    结果还会经过行情接口验证：取不到行情的候选不会进入事实块。
    """
    prompt = (
        "你是证券代码解析器。只解析用户问题中明确提到的、可查询行情的"
        "股票 / ETF / 场外基金 / 加密货币。\n"
        "只输出一个 JSON 对象，不要任何解释："
        '{"items":[{"name":"英伟达","market":"US","symbol":"NVDA"}]}\n'
        "规则：market 只能是 US/HK/A/FUND/CRYPTO；"
        "symbol 用该市场的代码（美股字母代码，港股数字代码，A股 6 位数字）。"
        "不确定或并非明确标的就省略；不要编造。\n\n"
        f"问题：{question[:500]}"
    )
    try:
        text = ai_client.complete_text(
            prompt,
            provider=provider,
            model=model,
            api_key=api_key,
            base_url=base_url,
            max_tokens=300,
        )
    except Exception:
        return []
    match = re.search(r"\{.*\}", text or "", re.S)
    if not match:
        return []
    try:
        data = json.loads(match.group(0))
    except ValueError:
        return []
    items = data.get("items") if isinstance(data, dict) else None
    out: List[Dict[str, Any]] = []
    for item in (items or [])[:3]:
        if not isinstance(item, dict):
            continue
        market = str(item.get("market") or "").upper().strip()
        symbol = str(item.get("symbol") or "").upper().strip()
        if market not in _VALID_MARKETS:
            continue
        if not re.fullmatch(r"[A-Z0-9.\-]{1,12}", symbol):
            continue
        out.append({
            "symbol": symbol,
            "markets": [market],
            "name": str(item.get("name") or ""),
        })
    return out


def _suggestions(session: Session, user: User) -> List[str]:
    holdings = [
        h for h in session.exec(
            select(Holding).where(Holding.user_id == user.id)
        ).all()
        if h.status == HoldingStatus.open
        and (h.symbol or "").strip()
        and h.market != Market.NONE
        and h.manual_value is None
    ]
    if not holdings:
        return []
    to_cny, _usdcny, _fx = portfolio_chat_context.get_to_cny_rates(session)
    totals: Dict[Tuple[str, str], Dict[str, Any]] = {}
    for h in holdings:
        market = portfolio_chat_context._enum_value(h.market)
        key = (market, h.symbol.upper())
        entry = totals.setdefault(
            key, {"name": (h.name or h.symbol).strip(), "mv": 0.0}
        )
        entry["mv"] += market_value(h) * to_cny.get(
            Currency(portfolio_chat_context._enum_value(h.currency)), 1.0
        )
    top = sorted(totals.values(), key=lambda e: e["mv"], reverse=True)[:3]
    return [
        "我过去一周买了什么，整体操作怎么样？",
        *[f"{e['name']} 总股数与总成本是多少？" for e in top],
    ]


def status(session: Session, user: User) -> Dict[str, Any]:
    configured = True
    provider = ai_client.normalize_provider(None)
    model = ai_client.choose_model(provider, None)
    try:
        _api_key, provider, _base_url, model = _resolve_key(session, user)
    except Exception:
        configured = False

    today_start = datetime.utcnow().replace(hour=0, minute=0, second=0, microsecond=0)
    used = len(list(session.exec(
        select(PortfolioChatMessage).where(
            PortfolioChatMessage.user_id == user.id,
            PortfolioChatMessage.role == "user",
            PortfolioChatMessage.created_at >= today_start,
        )
    ).all()))
    return {
        "configured": configured,
        "provider": provider,
        "model": model,
        "web_search_supported": ai_client.provider_supports_web_search(provider),
        "daily_used": used,
        "daily_limit": DAILY_LIMIT,
        "quote_ttl_seconds": portfolio_chat_context.QUOTE_TTL_SECONDS,
        "suggestions": _suggestions(session, user),
    }


def start_question(
    session: Session,
    user: User,
    question: str,
    use_web_search: bool = False,
    display_currency: Currency = Currency.CNY,
    request_id: Optional[str] = None,
    run_inline: bool = False,
) -> PortfolioChatMessage:
    question = (question or "").strip()
    if not question:
        raise ValueError("请输入问题")
    if len(question) > QUESTION_MAX:
        raise ValueError(f"单次提问最多 {QUESTION_MAX} 字")
    if not isinstance(display_currency, Currency):
        display_currency = Currency(str(display_currency or "CNY"))

    if request_id:
        existing = session.exec(
            select(PortfolioChatMessage).where(
                PortfolioChatMessage.user_id == user.id,
                PortfolioChatMessage.role == "assistant",
                PortfolioChatMessage.request_id == request_id,
            )
        ).first()
        if existing:
            return existing

    active = session.exec(
        select(PortfolioChatMessage).where(
            PortfolioChatMessage.user_id == user.id,
            PortfolioChatMessage.role == "assistant",
            PortfolioChatMessage.status.in_(["queued", "running"]),
        )
    ).first()
    if active:
        raise ValueError("已有一条回答正在生成，请等待或先停止它")

    if DAILY_LIMIT > 0:
        today_start = datetime.utcnow().replace(hour=0, minute=0, second=0, microsecond=0)
        used = len(list(session.exec(
            select(PortfolioChatMessage).where(
                PortfolioChatMessage.user_id == user.id,
                PortfolioChatMessage.role == "user",
                PortfolioChatMessage.created_at >= today_start,
            )
        ).all()))
        if used >= DAILY_LIMIT:
            raise ValueError(f"今日提问已达上限 {DAILY_LIMIT} 条")

    api_key, provider, base_url, model = _resolve_key(session, user)

    requested = bool(use_web_search)
    search_supported = ai_client.provider_supports_web_search(provider)
    search_status = (
        "requested" if requested and search_supported
        else "unsupported_provider" if requested
        else "not_requested"
    )

    user_message = PortfolioChatMessage(
        user_id=user.id, role="user", content=question, status="completed",
    )
    assistant = PortfolioChatMessage(
        user_id=user.id, role="assistant", content="", status="queued",
        request_id=request_id, provider=provider, model=model,
        used_web_search=requested, search_status=search_status,
    )
    session.add(user_message)
    session.add(assistant)
    session.commit()
    session.refresh(assistant)

    if run_inline:
        _run_answer(
            session, assistant.id, user.id, question, requested, display_currency
        )
        session.refresh(assistant)
        return assistant

    engine = session.get_bind()
    with _GUARD:
        cancel_flag = threading.Event()
        _CANCEL[assistant.id] = cancel_flag
        thread = threading.Thread(
            target=_run_thread,
            args=(
                engine, assistant.id, user.id, question,
                requested, display_currency, cancel_flag,
            ),
            name=f"portfolio-chat-{assistant.id}",
            daemon=True,
        )
        _THREADS[assistant.id] = thread
        thread.start()
    session.refresh(assistant)
    return assistant


def _run_thread(engine, assistant_id, user_id, question, use_web_search,
                display_currency, cancel_flag):
    with Session(engine) as session:
        try:
            _run_answer(
                session, assistant_id, user_id, question,
                use_web_search, display_currency, cancel_flag=cancel_flag,
            )
        finally:
            with _GUARD:
                _THREADS.pop(assistant_id, None)
                _CANCEL.pop(assistant_id, None)


def _is_cancelled(session: Session, assistant_id: int,
                  cancel_flag: Optional[threading.Event]) -> bool:
    if cancel_flag and cancel_flag.is_set():
        return True
    session.expire_all()
    message = session.get(PortfolioChatMessage, assistant_id)
    return message is None or message.status == "cancelled"


def _run_answer(
    session: Session,
    assistant_id: int,
    user_id: int,
    question: str,
    use_web_search: bool,
    display_currency: Currency,
    cancel_flag: Optional[threading.Event] = None,
) -> None:
    assistant = session.get(PortfolioChatMessage, assistant_id)
    user = session.get(User, user_id)
    if not assistant or not user or assistant.user_id != user.id:
        return
    assistant.status = "running"
    assistant.updated_at = datetime.utcnow()
    session.add(assistant)
    session.commit()

    try:
        api_key, provider, base_url, model = _resolve_key(session, user)
        assistant.provider = provider
        assistant.model = model
        session.add(assistant)
        session.commit()

        prior = list(session.exec(
            select(PortfolioChatMessage).where(
                PortfolioChatMessage.user_id == user.id,
                PortfolioChatMessage.id < assistant.id,
            ).order_by(PortfolioChatMessage.id.asc())
        ).all())
        # 最后一条是本题的用户消息；prompt 单独给出，历史里去掉避免重复。
        if prior and prior[-1].role == "user":
            prior = prior[:-1]
        history, compressed = _history_for_prompt(prior)

        # 短追问沿用上一轮标的；情景追问沿用上一轮的目标价。
        prior_users = [m for m in prior if m.role == "user" and m.content][-2:]
        context_hint = "\n".join(m.content[:300] for m in prior_users)
        # 上一轮问过「最高点」但没给价时，这一轮可能只回一个裸数字（「230」）。
        bare_price_ok = any(
            term in (m.content or "")
            for term in portfolio_chat_context.HISTORIC_HIGH_TERMS
            for m in prior_users
        )
        target_price = portfolio_chat_context.extract_target_price(
            question, bare_ok=bare_price_ok
        )
        asks_historic_high = any(
            term in (question or "")
            for term in portfolio_chat_context.HISTORIC_HIGH_TERMS
        )
        # 本轮问「回到最高点」时用行情源的 52 周最高价，不沿用上一轮的旧目标价。
        if target_price is None and not asks_historic_high:
            for message in reversed(
                [m for m in prior if m.role == "user" and m.content][-3:]
            ):
                target_price = portfolio_chat_context.extract_target_price(message.content)
                if target_price is not None:
                    break

        chat_ctx = portfolio_chat_context.build_chat_context(
            session, user, question, display_currency,
            context_hint=context_hint, target_price=target_price,
            resolve_missing=(
                (lambda: _resolve_instruments(
                    question, provider, model, api_key, base_url
                ))
                if RESOLVE_INSTRUMENTS and target_price is not None else None
            ),
        )
        # 未持有的标的也可以现查行情；中文名先由模型解析成代码，价格仍只来自行情接口。
        price_question = portfolio_chat_context.is_price_question(question)
        market_quotes = portfolio_chat_context.fetch_market_quotes(
            portfolio_chat_context.extract_ticker_candidates(question),
            chat_ctx.held_pairs,
        )
        if (
            not market_quotes
            and price_question
            and RESOLVE_INSTRUMENTS
            and not chat_ctx.referenced_holdings
            and target_price is None
        ):
            resolved = _resolve_instruments(
                question, provider, model, api_key, base_url
            )
            market_quotes = portfolio_chat_context.fetch_market_quotes(
                resolved, chat_ctx.held_pairs
            )
        market_quotes_md = portfolio_chat_context.build_market_quote_facts(
            market_quotes
        )

        assistant.data_as_of = chat_ctx.data_as_of
        assistant.quote_refresh_json = json.dumps(
            {
                "held": chat_ctx.refresh_summary,
                "market": market_quotes,
                "scenario_target_price": target_price,
            },
            ensure_ascii=False,
        )
        assistant.context_compressed = compressed
        session.add(assistant)
        session.commit()

        requested = bool(use_web_search)
        search_supported = ai_client.provider_supports_web_search(provider)
        wants_news = any(term in question for term in NEWS_TERMS)
        is_quant = (
            portfolio_chat_context.is_holdings_lookup(
                question, chat_ctx.referenced_holdings
            )
            or price_question
            or target_price is not None
            or any(term in question for term in QUANT_TERMS)
            or portfolio_chat_context.is_transaction_question(
                question, referenced=len(chat_ctx.referenced_holdings)
            )
            or portfolio_history.is_history_question(question)
        )
        effective_search = requested and search_supported and wants_news and not is_quant
        skipped_lookup = requested and not effective_search

        retrieval: Optional[Dict[str, Any]] = None
        if (
            effective_search
            and ai_client.normalize_provider(provider) == "deepseek"
            and web_search.search_enabled()
        ):
            retrieval = web_search.run_search(
                queries=_search_queries(question, chat_ctx.referenced_holdings),
                api_key=api_key or os.getenv("DEEPSEEK_API_KEY", ""),
                base_url=base_url,
                ori_question=question[:128],
            )

        retrieval_md = web_search.retrieval_block(retrieval, "zh")
        if skipped_lookup:
            retrieval_md = (
                "\n\n## 联网检索\n\n"
                "本轮问题属于持仓/行情/情景或简短追问，系统未发起联网检索；"
                "价格与测算来自本地数据和行情接口，回答不得声称使用了外部检索。\n"
            )
        elif requested and not search_supported:
            retrieval_md = (
                "\n\n## 联网检索\n\n"
                "本轮请求了联网检索，但当前 Provider 不支持；未获取任何外部资料，"
                "不得声称掌握最新新闻。\n"
            )

        prompt = portfolio_chat_prompt.build_prompt(
            question=question,
            facts_md=chat_ctx.facts_md,
            account_md=chat_ctx.account_md,
            history=history,
            context_compressed=compressed,
            data_as_of=chat_ctx.data_as_of,
            retrieval_md=retrieval_md,
            market_quotes_md=market_quotes_md,
            scenario_md=chat_ctx.scenario_md,
            txn_md=chat_ctx.txn_md,
            history_md=chat_ctx.history_md,
            use_web_search=requested,
            search_supported=search_supported,
            search_skipped=skipped_lookup,
        )

        if _is_cancelled(session, assistant_id, cancel_flag):
            session.expire_all()
            assistant = session.get(PortfolioChatMessage, assistant_id)
            if assistant:
                assistant.status = "cancelled"
                assistant.cancelled_at = datetime.utcnow()
                assistant.error_message = "取消发生在提交前，未向 Provider 发起调用"
                assistant.updated_at = datetime.utcnow()
                session.add(assistant)
                session.commit()
            return

        response_id = ai_client.start_research(
            prompt,
            use_web_search=effective_search,
            provider=provider,
            model=model,
            api_key=api_key,
            base_url=base_url,
        )
        assistant.provider_response_id = response_id
        assistant.updated_at = datetime.utcnow()
        session.add(assistant)
        session.commit()

        deadline = time.monotonic() + MAX_SECONDS
        response = None
        while True:
            if _is_cancelled(session, assistant_id, cancel_flag):
                provider_cancelled = ai_client.cancel_response(
                    response_id, api_key=api_key, provider=provider
                )
                session.expire_all()
                assistant = session.get(PortfolioChatMessage, assistant_id)
                if assistant:
                    assistant.status = "cancelled"
                    assistant.cancelled_at = datetime.utcnow()
                    assistant.error_message = (
                        "已取消；Provider 已确认中断" if provider_cancelled else
                        "已取消；Provider 不支持中断或未确认，在途调用可能仍会计费"
                    )
                    assistant.updated_at = datetime.utcnow()
                    session.add(assistant)
                    session.commit()
                return
            response = ai_client.retrieve_response(
                response_id, api_key=api_key, provider=provider
            )
            if ai_client.is_response_complete(response) or ai_client.is_response_failed(response):
                break
            if time.monotonic() >= deadline:
                raise RuntimeError(f"回答超过执行时间上限 {MAX_SECONDS} 秒")
            time.sleep(2)

        if ai_client.is_response_failed(response):
            status = getattr(response, "status", "failed")
            raise RuntimeError(f"Provider status: {status}")

        text = ai_client.extract_output_text(response) or ""
        system_sources = web_search.to_sources(retrieval)
        sources = research_structured.attach_retrieval_metadata(
            system_sources + ai_client.extract_sources(response)
        )
        usage = ai_client.extract_usage(response, provider=provider, model=model)
        billed = int((retrieval or {}).get("billed_requests") or 0)
        if usage and billed:
            usage["search_requests"] = billed
        cost = research_usage.calculate_cost(usage, provider, model)

        if not requested:
            final_search = "not_requested"
        elif skipped_lookup:
            final_search = "skipped_lookup"
        elif not search_supported:
            final_search = "unsupported_provider"
        elif sources:
            final_search = "sources_returned"
        else:
            final_search = "no_sources_returned"

        if effective_search and sources:
            text = text.rstrip() + "\n\n---\n**本次联网来源**：\n" + "\n".join(
                f"- [{s.get('title') or s.get('url')}]({s.get('url')})"
                + (f"（{s['date']}，" if s.get("date") else "（")
                + f"{s.get('via') or 'provider'}，获取于 {s.get('retrieved_at')}）"
                for s in sources
            )
        elif effective_search and not sources:
            text = text.rstrip() + (
                "\n\n---\n> 本次请求了联网检索，但没有取得可核验来源；"
                "回答不包含新增外部事实。"
            )

        session.expire_all()
        assistant = session.get(PortfolioChatMessage, assistant_id)
        if not assistant or assistant.status == "cancelled":
            return
        assistant.status = "completed"
        assistant.content = text
        assistant.sources_json = (
            json.dumps(sources, ensure_ascii=False) if sources else None
        )
        assistant.search_status = final_search
        assistant.usage_json = json.dumps(
            {"usage": usage, "cost": cost}, ensure_ascii=False
        )
        assistant.updated_at = datetime.utcnow()
        session.add(assistant)
        session.commit()
    except Exception as exc:
        session.rollback()
        session.expire_all()
        assistant = session.get(PortfolioChatMessage, assistant_id)
        if not assistant or assistant.status == "cancelled":
            return
        assistant.status = "failed"
        assistant.error_message = str(exc)[:1200]
        assistant.updated_at = datetime.utcnow()
        session.add(assistant)
        session.commit()


def cancel_message(
    session: Session,
    user: User,
    message: PortfolioChatMessage,
) -> Dict[str, Any]:
    if message.user_id != user.id:
        raise PermissionError("消息不存在")
    if message.role != "assistant":
        return {"ok": False, "provider_cancelled": False, "message": "只能取消助手回答"}
    if message.status not in ("queued", "running"):
        return {"ok": True, "provider_cancelled": False, "message": "回答已结束，无需取消"}

    with _GUARD:
        flag = _CANCEL.get(message.id)
        if flag:
            flag.set()

    provider_cancelled = False
    if message.provider_response_id:
        try:
            api_key, provider, _base_url, _model = _resolve_key(session, user)
            provider_cancelled = ai_client.cancel_response(
                message.provider_response_id, api_key=api_key, provider=provider
            )
        except Exception:
            provider_cancelled = False

    message.status = "cancelled"
    message.cancelled_at = datetime.utcnow()
    message.error_message = (
        "已取消；Provider 已确认中断" if provider_cancelled else
        "已取消；在途请求可能仍会计费，Provider 未确认中断"
    )
    message.updated_at = datetime.utcnow()
    session.add(message)
    session.commit()
    return {
        "ok": True,
        "provider_cancelled": provider_cancelled,
        "message": message.error_message,
    }


def clear_history(session: Session, user: User) -> Dict[str, Any]:
    """清空该用户的全部问答。先通知活跃线程停止，再删除记录。"""
    active_ids = [m.id for m in session.exec(
        select(PortfolioChatMessage).where(
            PortfolioChatMessage.user_id == user.id,
            PortfolioChatMessage.role == "assistant",
            PortfolioChatMessage.status.in_(["queued", "running"]),
        )
    ).all()]
    with _GUARD:
        for message_id in active_ids:
            flag = _CANCEL.get(message_id)
            if flag:
                flag.set()
    messages = list(session.exec(
        select(PortfolioChatMessage).where(
            PortfolioChatMessage.user_id == user.id,
        )
    ).all())
    for message in messages:
        session.delete(message)
    session.commit()
    return {"deleted": len(messages), "cancelled_active": len(active_ids)}