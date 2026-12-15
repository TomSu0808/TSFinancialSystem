// 总览页的聚合辅助函数，纯函数便于测试。
// 数据全部来自现有接口：/summary、/holdings。
import { marketValue, costBasis } from './holdings.js'

// 与 displaySettings.convertAmount 同语义（HKD 按 7.8 近似），
// 单独实现是为了让本模块保持纯 JS、可在 node --test 下直接导入。
export function toDisplay(amount, sourceCurrency, displayCurrency, rate) {
  if (amount == null) return null
  if (sourceCurrency === displayCurrency) return amount

  let cny
  if (sourceCurrency === 'CNY') cny = amount
  else if (sourceCurrency === 'USD') {
    if (!rate) return null
    cny = amount * rate
  } else if (sourceCurrency === 'HKD') {
    if (!rate) return null
    cny = amount * (rate / 7.8)
  } else {
    cny = amount
  }

  if (displayCurrency === 'CNY') return cny
  if (displayCurrency === 'USD') {
    if (!rate) return null
    return cny / rate
  }
  return cny
}

// 把「需要用户处理」的数据问题汇总成一条列表，按严重程度排序。
// 首页只展示前几条，完整清单仍在「今日归因 / 数据状态」卡片里。
export function buildAttentionItems(summary, limit = 3) {
  if (!summary) return []
  const items = []
  const df = summary.data_freshness

  if (df?.stale_count > 0) {
    const names = (df.stale_items || [])
      .map((i) => i.name || i.symbol)
      .filter(Boolean)
      .slice(0, 2)
    items.push({
      key: 'stale',
      severity: 'warning',
      title: `${df.stale_count} 项行情已过期`,
      text: names.length
        ? `${names.join('、')}${df.stale_count > names.length ? ' 等' : ''}的行情需要更新`
        : '部分持仓的行情超过 24 小时未更新',
    })
  }

  if (summary.returns_incomplete) {
    items.push({
      key: 'returns',
      severity: 'warning',
      title: '部分持仓缺少成本',
      text: '相关持仓的收益未计入总收益，补齐成本后自动重算',
    })
  }

  if (!summary.rate) {
    items.push({
      key: 'rate',
      severity: 'warning',
      title: '汇率未刷新',
      text: '多币种换算可能不准确，点击更新行情与汇率',
    })
  }

  return items.slice(0, limit)
}

// 首页「持仓重点」：按折算后的市值取前 N 条，排除现金和已清仓。
export function topHoldings(holdings, displayCurrency, rate, limit = 5) {
  if (!Array.isArray(holdings)) return []
  const rows = []

  for (const h of holdings) {
    if (!h || h.status === 'closed') continue
    if (h.asset_type === 'cash') continue
    const value = toDisplay(marketValue(h), h.currency, displayCurrency, rate)
    if (value == null || value <= 0) continue

    const cost = costBasis(h)
    const costDisplay = cost == null ? null : toDisplay(cost, h.currency, displayCurrency, rate)
    const profit = costDisplay == null ? null : value - costDisplay
    const profitPct = profit == null || !costDisplay ? null : (profit / costDisplay) * 100

    rows.push({
      id: h.id,
      name: h.name || h.symbol || '—',
      symbol: h.symbol,
      currency: h.currency,
      display_value: value,
      profit,
      profit_pct: profitPct,
    })
  }

  rows.sort((a, b) => b.display_value - a.display_value)
  return rows.slice(0, limit)
}

// 「组合概况」里的类别占比。现金与股票/ETF 合并展示，其余按资产类型原样列出。
export function compositionChips(summary) {
  if (!summary || !summary.total) return []
  const byType = summary.by_type || []
  const total = summary.total
  const find = (t) => byType.find((x) => x.asset_type === t)?.display_total ?? 0

  const definitions = [
    { key: 'cash', label: '现金', value: find('cash') },
    {
      key: 'stock',
      label: '股票与 ETF',
      value: find('stock') + find('etf'),
    },
    { key: 'fund', label: '场外基金', value: find('fund') },
    { key: 'bond', label: '债券', value: find('bond') },
    { key: 'crypto', label: '加密货币', value: find('crypto') },
  ]

  return definitions
    .filter((d) => d.value > 0)
    .map((d) => ({
      key: d.key,
      label: d.label,
      value: d.value,
      pct: `${((d.value / total) * 100).toFixed(1)}%`,
    }))
}

// 带负值的类别构成：饼图无法表达负现金流，改用带符号金额列表。
export function signedComposition(summary) {
  const rows = (summary?.by_type || []).map((row) => ({
    key: row.asset_type,
    label: row.asset_type,
    value: row.display_total,
  }))
  return rows.some((row) => row.value < 0) ? rows : null
}
