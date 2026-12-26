"""投研报告「先结论、少废话」契约与跟踪字段保留。"""
from research_prompt_builder import build_prompt
import research_structured as rs


def test_prompt_has_decision_first_contract_for_all_reports():
    prompt = build_prompt(skill_md="# skill", target_name="NVDA", report_language="zh")
    assert "先结论、少废话的阅读契约" in prompt
    assert "最多补两条有来源的依据" in prompt
    assert "约 200 字以内" in prompt
    # 原有章节契约仍保留（跟踪事项/行动项依赖固定标题）
    for heading in ("结论摘要", "核心假设", "主要风险", "待验证问题", "跟踪指标", "行动项"):
        assert heading in prompt


def test_multi_agent_brief_skips_rating_only_paragraph_and_impact_duplication():
    state = {
        "final_trade_decision": "Rating: Hold\n\nNVDA 短期估值已反映增长，维持观察。",
        "risk_debate_state": {"conservative_history": "回调风险\n\n若数据中心订单放缓则承压。"},
        "fundamentals_report": "增长稳健\n\n数据中心收入同比继续增长。",
    }
    structured = rs.build_multi_agent_structured(state, {"rating": "Hold"})
    assert structured["summary"] == "NVDA 短期估值已反映增长，维持观察。"
    assert structured["impact"] is None


def test_tracking_fields_survive_normalisation():
    markdown = '''## 结论摘要
一句话。

```research-json
{"summary": "一句话", "tracking": [{"text": "关注下季毛利率", "metric": "毛利率",
 "review_date": "2026-12-31", "trigger_condition": "低于 70% 时复核"}]}
```'''
    parsed = rs.parse_structured_report(markdown)
    assert parsed["tracking"][0]["metric"] == "毛利率"
    assert parsed["tracking"][0]["review_date"] == "2026-12-31"
    assert parsed["tracking"][0]["trigger_condition"] == "低于 70% 时复核"
    tracked = rs.extract_structured_tracking(parsed)
    assert tracked[0]["metric"] == "毛利率"
    assert tracked[0]["review_date"] == "2026-12-31"