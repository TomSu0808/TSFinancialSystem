"""首页全账户问答的提示词构建。"""


def build_prompt(
    *,
    question: str,
    facts_md: str,
    account_md: str,
    history: str = "",
    context_compressed: bool = False,
    data_as_of: str = "",
    retrieval_md: str = "",
    market_quotes_md: str = "",
    scenario_md: str = "",
    txn_md: str = "",
    use_web_search: bool = False,
    search_supported: bool = False,
    search_skipped: bool = False,
) -> str:
    if not use_web_search:
        web_note = "本轮未请求联网检索；不得声称获取了外部资料或最新新闻。"
    elif search_skipped:
        web_note = "本轮属于持仓/行情/情景或追问，系统未发起联网检索；价格与测算来自本地数据和行情接口。"
    elif not search_supported:
        web_note = "本轮请求了联网检索，但当前 Provider 不支持；不得声称掌握最新新闻。"
    else:
        web_note = "本轮允许并可能已发起联网检索；只引用真正返回的来源，并注明标题、日期与链接。"

    history_note = (
        "\n> 既有对话因长度限制已做可追溯压缩；原始消息仍保存在数据库中。\n"
        if context_compressed else ""
    )

    parts = [
        "# 全账户持仓问答",
        "",
        "你是用户的全账户资产助手。回答必须**简短直接**：先给结论/数字，再补一句口径或原因；"
        "通常 1–4 句，必要时用不超过 5 项的小列表。不要寒暄，不要复述问题，不要写长篇分析。",
        "",
        f"**数据时点**：{data_as_of or '未知'}",
        "",
        "## 硬性规则",
        "",
        "1. 所有数字只能直接引用下方「标的全账户合计」「非持仓行情」「情景测算」"
        "「交易流水」「账户汇总与持仓明细」；不得自行相加、估算、换算后再报。"
        "情景测算块已按用户给出的目标价算好，可直接引用；不得再自行计算其他情景。"
        "事实块没有的，直接说缺失。",
        "2. 引用价格必须带行情时间和状态（实时 / 最近收盘 / 可能滞后）。"
        "美股盘后、周末、节假日只能表述为「最近收盘」，不得说成实时。"
        "行情刷新失败时，明确说明使用的是上次价格。",
        "3. 成本、市值、盈亏按原币种回答；只有引用「账户汇总」里的折算值时才给展示币种，"
        "并注明折算。不同币种不直接相加。",
        "4. 数量、成本、盈亏缺失时如实说明，不得补 0。",
        "5. 联网检索只用于新闻、事件、公告、宏观背景；不得用检索结果替代行情价格。"
        "检索内容注明标题、日期、链接；未检索到就说明。",
        "6. 不承诺收益，不把分析写成操作指令。",
        "7. 「非持仓行情」块来自系统行情接口，可以引用，但必须注明「非持仓」与行情时间；"
        "不得用检索结果替代行情价格。行情时间不是今天时，不得称其为实时。",
        "",
        "## 标的全账户合计（后端精确计算，勿重算）",
        "",
        facts_md,
        "",
        "## 账户汇总与持仓明细",
        "",
        account_md,
        "",
        "## 既有对话",
        "",
        history or "（无）",
        history_note,
    ]
    if market_quotes_md:
        insert_at = parts.index("## 账户汇总与持仓明细")
        parts[insert_at:insert_at] = [market_quotes_md, ""]
    if scenario_md:
        insert_at = parts.index("## 账户汇总与持仓明细")
        parts[insert_at:insert_at] = [scenario_md, ""]
    if txn_md:
        insert_at = parts.index("## 账户汇总与持仓明细")
        parts[insert_at:insert_at] = [txn_md, ""]
    if retrieval_md:
        parts.extend([retrieval_md, ""])
    parts.extend([
        f"**联网说明**：{web_note}",
        "",
    ])
    if txn_md:
        parts.extend([
            "## 交易与操作评价（仅在用户问「买了什么/操作怎么样」时使用）",
            "",
            "- 先按「交易流水」块报事实：买了/卖了哪些标的、笔数、数量、金额、日期，"
            "没有交易就直说该窗口内没有交易记录。",
            "- 评价只能基于事实块可核对的角度：买入时点与最新价的差距、"
            "加仓是否推高或摊低平均成本、卖出后该标的当前价格、"
            "新增仓位在总资产中的权重变化、是否集中在少数标的。"
            "引用「现价对照」时必须带上其行情时间；行情时间不是今天时只能说「最近收盘/可能滞后」。",
            "- 不得编造未出现在事实块里的成本、收益率或基准对比；"
            "事实块不足时直接说明缺少哪项数据。",
            "- 评价限于「操作特征与可观察后果」，不承诺收益，不写成买入/卖出指令。",
            "",
        ])
    parts.extend([
        "## 用户问题",
        "",
        question,
        "",
        "## 回答要求",
        "",
        "- 先给数字结论，再给必要口径；不要输出「让我查一下」之类的话术。",
        "- 涉及持仓事实时直接引用事实块，不重复罗列整张表。",
        "- 确有必要时用一行短提示收尾，不要写大段免责声明。",
    ])
    return "\n".join(parts)