import test from 'node:test'
import assert from 'node:assert/strict'
import { cashBalanceNotice, projectedBalance } from '../src/cash.js'

test('margin account explains negative projected cash instead of warning about breakage', () => {
  const notice = cashBalanceNotice({ initialized: true, balance: -2000, allowNegative: true })
  assert.equal(notice.tone, 'margin')
  assert.match(notice.text, /允许负现金/)
})

test('regular account warns when projected cash is negative', () => {
  const notice = cashBalanceNotice({ initialized: true, balance: -2000, allowNegative: false })
  assert.equal(notice.tone, 'warning')
  assert.match(notice.text, /保证金/)
})

test('non-negative and untracked balances take the neutral branches', () => {
  assert.equal(cashBalanceNotice({ initialized: true, balance: 0, allowNegative: false }).tone, 'ok')
  assert.equal(cashBalanceNotice({ initialized: false, balance: null, allowNegative: true }).tone, 'info')
})

test('projectedBalance only applies to tracked balances', () => {
  assert.equal(projectedBalance(1000, -2300), -1300)
  assert.equal(projectedBalance(null, -2300), null)
})
