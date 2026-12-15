import test from 'node:test'
import assert from 'node:assert/strict'
import {
  buildAttentionItems,
  topHoldings,
  compositionChips,
  signedComposition,
} from '../src/dashboard.js'

const rate = 7.2

test('no attention items when data is complete and fresh', () => {
  const summary = {
    returns_incomplete: false,
    rate: 7.2,
    data_freshness: { priced_count: 3, stale_count: 0, stale_items: [] },
  }
  assert.deepEqual(buildAttentionItems(summary), [])
})

test('aggregates stale quotes and incomplete cost into one list', () => {
  const summary = {
    returns_incomplete: true,
    rate: null,
    data_freshness: {
      priced_count: 2,
      stale_count: 2,
      stale_items: [{ name: 'NVIDIA', symbol: 'NVDA' }, { name: '腾讯', symbol: '0700.HK' }],
    },
  }
  const items = buildAttentionItems(summary)
  assert.equal(items.length, 3)
  assert.deepEqual(items.map((i) => i.key), ['stale', 'returns', 'rate'])
  assert.match(items[0].title, /行情已过期/)
})

test('ignores missing summary safely', () => {
  assert.deepEqual(buildAttentionItems(null), [])
})

test('topHoldings ranks by display market value and converts currency', () => {
  const holdings = [
    { id: 1, name: 'A', currency: 'USD', quantity: 10, current_price: 100, cost_price: 50, status: 'open' },
    { id: 2, name: 'B', currency: 'CNY', quantity: 100, current_price: 20, cost_price: 10, status: 'open' },
    { id: 3, name: 'Cash', currency: 'USD', manual_value: 99999, asset_type: 'cash', status: 'open' },
    { id: 4, name: 'Closed', currency: 'USD', quantity: 5, current_price: 10, status: 'closed' },
  ]
  const rows = topHoldings(holdings, 'USD', rate, 2)
  assert.equal(rows.length, 2)
  assert.equal(rows[0].name, 'A')
  assert.equal(rows[0].display_value, 1000)
  assert.ok(Math.abs(rows[0].profit_pct - 100) < 1e-9)
})

test('topHoldings skips holdings that cannot be converted', () => {
  const holdings = [
    { id: 1, name: 'HKD', currency: 'HKD', quantity: 1, current_price: 1, status: 'open' },
  ]
  assert.deepEqual(topHoldings(holdings, 'USD', null), [])
})

test('composition chips express only categories that exist', () => {
  const summary = {
    total: 100,
    by_type: [
      { asset_type: 'cash', display_total: 20 },
      { asset_type: 'stock', display_total: 80 },
    ],
  }
  const chips = compositionChips(summary)
  assert.deepEqual(chips.map((c) => c.label), ['现金', '股票与 ETF'])
  assert.equal(chips[0].pct, '20.0%')
})

test('signedComposition switches to a signed list when cash is negative', () => {
  const rows = signedComposition({
    by_type: [
      { asset_type: 'stock', display_total: 1000 },
      { asset_type: 'cash', display_total: -200 },
    ],
  })
  assert.deepEqual(rows.map((r) => r.value), [1000, -200])
})

test('signedComposition leaves all-positive data to the pie chart', () => {
  assert.equal(signedComposition({
    by_type: [{ asset_type: 'stock', display_total: 1000 }],
  }), null)
})
