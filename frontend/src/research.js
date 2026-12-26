// Pure helpers for the research workspace (kept JSX-free so node --test can run them).

export const TASK_ENTRIES = [
  {
    key: 'company',
    title: '研究一家公司',
    desc: '经营、估值、管理层与风险',
    template: 'investment-research',
    tools: '单公司研究 · 企业质量 · 管理层评估',
  },
  {
    key: 'earnings',
    title: '分析最新财报',
    desc: '业绩变化及投资逻辑影响',
    template: 'earnings-review',
    tools: '财报解读 · 财报委员会',
  },
  {
    key: 'holdings',
    title: '检查我的持仓',
    desc: '组合问题与持仓变化',
    template: 'portfolio-review',
    tools: '组合复盘 · 异动归因',
  },
  {
    key: 'thesis',
    title: '复查投资逻辑',
    desc: '原有假设是否仍然成立',
    template: 'thesis-tracker',
    tools: '投资论文追踪 · 买入前检查',
  },
]

export const RESEARCH_STATUS = {
  draft: { text: '草稿', color: 'default' },
  prompt_ready: { text: '准备好', color: 'processing' },
  queued: { text: '排队中', color: 'processing' },
  running: { text: '研究中', color: 'processing' },
  completed: { text: '已完成', color: 'success' },
  failed: { text: '失败', color: 'error' },
  cancelled: { text: '已取消', color: 'warning' },
}

export function safeJson(raw, fallback = null) {
  if (raw == null || raw === '') return fallback
  if (typeof raw === 'object') return raw
  try {
    return JSON.parse(raw)
  } catch {
    return fallback
  }
}

export function parseStructuredReport(report) {
  const data = safeJson(report?.report_json, null)
  if (!data || typeof data !== 'object') return null
  return data
}

export function parseMultiAgent(report) {
  return safeJson(report?.multi_agent_json, null)
}

// 报告首屏只放结论、最多两条证据、一条风险、一条下一步；其余收进展开区。
// 只做去重与挑选，不改写原文；没有结构化摘要时返回 null 由界面降级展示全文。
export function buildReportBrief(structured) {
  if (!structured || typeof structured !== 'object' || structured.degraded) return null
  const norm = (value) => String(value || '').replace(/\s+/g, ' ').trim()
  const seen = new Set()
  const summary = norm(structured.summary)
  if (summary) seen.add(summary)
  const take = (items, limit) => {
    const out = []
    for (const item of items || []) {
      const text = typeof item === 'string' ? item : item?.text
      const key = norm(text)
      if (!key || seen.has(key)) continue
      seen.add(key)
      out.push(item)
      if (out.length >= limit) break
    }
    return out
  }
  const facts = take(structured.key_facts, 2)
  const risks = take(structured.risks, 1)
  const watchRaw = (structured.next_watch && structured.next_watch[0]) ||
    (structured.tracking && structured.tracking[0]) || null
  const nextWatch = watchRaw
    ? (typeof watchRaw === 'string' ? watchRaw : (watchRaw.text || ''))
    : ''
  if (!summary && !facts.length && !risks.length && !nextWatch) return null
  return { summary, facts, risks, nextWatch }
}

export function parseSourceStatus(report) {
  return safeJson(report?.source_status_json, null)
}

export function parseUsage(report) {
  return safeJson(report?.usage_json, null)
}

export function parseBudget(report) {
  return safeJson(report?.budget_json, null)
}

export function parseSnapshot(report) {
  return safeJson(report?.input_snapshot_json, null)
}

export function sourceList(report, structured) {
  const provider = safeJson(report?.sources_json, []) || []
  const model = (structured?.sources || [])
  const seen = new Set()
  const out = []
  for (const source of [...provider, ...model]) {
    const key = source?.url || source?.title
    if (!key || seen.has(key)) continue
    seen.add(key)
    out.push(source)
  }
  return out
}

export function evidenceLabel(kind, sourceMissing) {
  if (kind === 'fact') {
    return sourceMissing
      ? { text: '事实（来源缺失）', color: 'orange' }
      : { text: '有来源事实', color: 'green' }
  }
  if (kind === 'assumption') return { text: '待验证假设', color: 'orange' }
  return { text: '分析判断', color: 'blue' }
}

export function isActiveStatus(status) {
  return status === 'queued' || status === 'running'
}

export function versionLabel(report) {
  return `v${report?.version || 1}`
}

export function dataAsOf(report) {
  const snapshot = parseSnapshot(report)
  return report?.data_cutoff || snapshot?.data_cutoff || report?.completed_at || '未知'
}

// 报告元信息：合并语言、执行方式、模型 provider，重复标签不再堆叠。
export function researchMetaLine(report) {
  const parts = []
  if (report?.report_language) parts.push(report.report_language === 'en' ? 'English Report' : '中文报告')
  if (report?.execution_mode === 'multi_agent') parts.push('多 Agent')
  else if (report?.execution_mode) parts.push('标准研究')
  if (report?.provider) parts.push(report.provider)
  if (report?.model) parts.push(report.model)
  return parts.join(' · ')
}

export function compactQuestion(value, max = 32) {
  const text = String(value || '').replace(/\s+/g, ' ').trim()
  return text.length > max ? `${text.slice(0, max)}…` : text
}

export function mergeSources(providerSources, newSources) {
  const seen = new Set((providerSources || []).map((s) => s?.url || s?.title))
  return [
    ...(providerSources || []),
    ...((newSources || []).filter((s) => {
      const key = s?.url || s?.title
      if (!key || seen.has(key)) return false
      seen.add(key)
      return true
    })),
  ]
}
