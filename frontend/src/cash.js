// 现金账本语义（与 backend/cash_service.py 保持一致，避免前端重复计费/口径不一致）。
// 纯函数，供交易表单、现金区复用。

// 现金收付币种：结算币种优先（港股通：HKD 计价、CNY 收付），否则同计价币种。
export const settleCurrency = (t) => t.cash_currency || t.currency

// buy/sell 净现金流（正数，结算币种）：手填 amount 为实际收付净额，
// 否则 量×价 ± 费，跨币种时再乘结算汇率。
export const tradeNet = (t) => {
  if (t.amount != null) return t.amount
  const gross = (t.quantity || 0) * (t.price || 0)
  const fee = t.fee || 0
  const net = t.action === 'buy' ? gross + fee : gross - fee
  if (t.cash_currency && t.cash_currency !== t.currency && t.fx_rate) return net * t.fx_rate
  return net
}

// deposit/withdraw/dividend/cash_adjust 的金额：优先 amount，其次 quantity（缺失/非正时回退）。
export const explicitAmount = (t) => {
  const amt = t.amount
  if (amt == null || amt <= 0) return t.quantity || 0
  return amt
}

// 带符号现金流；无现金流的动作返回 null。cash_adjust 是绝对余额（非增量），返回 null。
export const cashFlow = (t) => {
  switch (t.action) {
    case 'deposit': return explicitAmount(t)
    case 'withdraw': return -explicitAmount(t)
    case 'dividend': return explicitAmount(t)
    case 'buy': return -tradeNet(t)
    case 'sell': return tradeNet(t)
    default: return null // cash_adjust / adjust / other
  }
}

// 预计交易后余额：已初始化时返回 currentBalance + flow；未初始化/无增量返回 null。
export const projectedBalance = (currentBalance, flow) =>
  (currentBalance == null || flow == null) ? null : currentBalance + flow

// 交易后现金提示：已初始化且为负时，区分保证金账户与普通账户。
// tone: 'info' 尚未追踪 / 'ok' 非负 / 'margin' 保证金可保存 / 'warning' 普通账户需核对。
export const cashBalanceNotice = ({ initialized, balance, allowNegative }) => {
  if (!initialized || balance == null) {
    return { tone: 'info', text: '尚无现金基准；补录历史交易时以保存后的账本为准。' }
  }
  if (balance >= 0) return { tone: 'ok', text: '' }
  return allowNegative
    ? { tone: 'margin', text: '该账户允许负现金（保证金），可保存这笔交易。' }
    : { tone: 'warning', text: '交易后现金为负；请检查流水，或在账户设置中开启保证金账户。' }
}

// 按 (platform_id, symbol, currency) 精确匹配唯一持仓；未匹配返回 null。
export const findHolding = (holdings, platformId, symbol, currency) => {
  if (platformId == null || !symbol) return null
  const sym = (symbol || '').trim()
  return (holdings || []).find(
    (h) => h.asset_type !== 'cash'
      && h.platform_id === platformId
      && (h.symbol || '').trim() === sym
      && h.currency === currency,
  ) || null
}

// 持仓数量状态：'insufficient' 信息不足 / 'none' 未匹配（新标的）/ 'unknown' 数量未知 / 'known' 已知。
export const holdingStatus = (holdings, { platform_id, symbol, currency }) => {
  if (platform_id == null || !(symbol || '').trim()) return { kind: 'insufficient' }
  const h = findHolding(holdings, platform_id, symbol, currency)
  if (!h) return { kind: 'none' }
  if (h.quantity == null) return { kind: 'unknown', holding: h }
  return { kind: 'known', quantity: h.quantity, holding: h }
}

// 预计交易后数量：仅当当前数量已知且输入数量有效时返回数字，否则 null。
export const projectedQuantity = (action, currentQty, qty) => {
  if (currentQty == null || qty == null) return null
  if (action === 'buy') return currentQty + qty
  if (action === 'sell') return currentQty - qty
  return null
}
