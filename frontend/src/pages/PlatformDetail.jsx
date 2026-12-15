import { useEffect, useMemo, useState } from 'react'
import { useParams, Link, useNavigate, useLocation } from 'react-router-dom'
import {
  Button, Card, Col, Collapse, DatePicker, Drawer, Empty, Form, Grid, Input, InputNumber, Modal, Popconfirm, Row,
  Segmented, Select, Space, Spin, Switch, Table, Tag, Tooltip, Typography, message,
} from 'antd'
import { BookOutlined, PlusOutlined, ReloadOutlined, ArrowLeftOutlined, LinkOutlined, WarningOutlined } from '@ant-design/icons'
import dayjs from 'dayjs'
import {
  listPlatforms, listHoldings, createHolding, updateHolding, deleteHolding, refreshPrices,
  createTransaction, getRate, getHoldingResearchBrief, listCash, getCashLedger,
} from '../api'
import {
  CURRENCIES, ASSET_TYPES, MARKETS, MARKET_LABEL, ASSET_TYPE_LABEL, CURRENCY_SYMBOL, fmt,
  TXN_ACTION_LABEL,
} from '../constants'
import { marketValue, dayChange, costBasis, profitOf, isDerived, isClosed, isAnomalous } from '../holdings'
import { useColorScheme } from '../colorScheme.jsx'
import { useDisplaySettings, convertAmount } from '../displaySettings.jsx'

const NOTE_TYPE_LABEL = {
  thesis: '投资逻辑', risk: '风险点', review: '复盘笔记',
  action: '待跟进', observation: '观察', general: '笔记',
}
const NOTE_TYPE_COLOR = {
  thesis: 'blue', risk: 'red', review: 'purple',
  action: 'orange', observation: 'cyan', general: 'default',
}

export default function PlatformDetail() {
  const screens = Grid.useBreakpoint()
  const isMobile = !screens.md
  const navigate = useNavigate()
  const location = useLocation()
  const { upColor, downColor } = useColorScheme()
  const { displayCurrency, setDisplayCurrency } = useDisplaySettings()
  const { id } = useParams()
  const platformId = Number(id)
  const [platform, setPlatform] = useState(null)
  const marginAccount = !!platform?.allow_negative_cash
  const [data, setData] = useState([])
  const [fx, setFx] = useState(null)
  const [loading, setLoading] = useState(false)
  const [refreshing, setRefreshing] = useState(false)
  const [showClosed, setShowClosed] = useState(false)
  const [open, setOpen] = useState(false)
  const [saving, setSaving] = useState(false)
  const [editing, setEditing] = useState(null)
  const [mode, setMode] = useState('derived')
  const [form] = Form.useForm()
  const [calibrating, setCalibrating] = useState(null)
  const [calibrationForm] = Form.useForm()
  const [calibrationSaving, setCalibrationSaving] = useState(false)

  // Research brief drawer
  const [briefOpen, setBriefOpen] = useState(false)
  const [briefHolding, setBriefHolding] = useState(null)
  const [briefData, setBriefData] = useState(null)
  const [briefLoading, setBriefLoading] = useState(false)

  // Cash accounts + ledger
  const [cashAccounts, setCashAccounts] = useState([])
  const [cashEntryOpen, setCashEntryOpen] = useState(false)
  const [cashEntryAction, setCashEntryAction] = useState('deposit') // deposit | withdraw | cash_adjust
  const [cashEntrySaving, setCashEntrySaving] = useState(false)
  const [cashForm] = Form.useForm()
  const [ledgerOpen, setLedgerOpen] = useState(false)
  const [ledgerData, setLedgerData] = useState(null)
  const [ledgerLoading, setLedgerLoading] = useState(false)

  const rate = fx?.updated_at ? fx.rate : null
  // 港股通：HKD 计价、CNY 结算
  const wCurrency = Form.useWatch('currency', form)
  const wCashCurrency = Form.useWatch('cash_currency', form)
  const isCrossCurrency = !!wCashCurrency && wCashCurrency !== wCurrency
  const rateToCny = (cur) => (cur === 'CNY' || !rate ? 1 : cur === 'USD' ? rate : rate / 7.8)
  const crossRate = (from, to) => (from && to && from !== to && rate
    ? rateToCny(from) / rateToCny(to) : null)
  const conv = (amount, srcCur) => {
    const result = convertAmount(amount, srcCur, displayCurrency, rate)
    return result != null
      ? { value: result, sym: CURRENCY_SYMBOL[displayCurrency] || '' }
      : { value: amount, sym: CURRENCY_SYMBOL[srcCur] || '' }
  }
  const accountTotals = useMemo(() => {
    let invested = 0
    let cash = 0
    let complete = true
    for (const holding of data) {
      const value = convertAmount(marketValue(holding), holding.currency, displayCurrency, rate)
      if (value == null) { complete = false; continue }
      if (holding.asset_type === 'cash') cash += value
      else invested += value
    }
    return { invested, cash, total: invested + cash, complete }
  }, [data, displayCurrency, rate])

  const load = async () => {
    setLoading(true)
    try {
      const [plats, holdings, fxRate, cash] = await Promise.all([
        listPlatforms(),
        listHoldings({ platform_id: platformId, include_closed: showClosed }),
        getRate(),
        listCash({ platform_id: platformId }),
      ])
      setPlatform(plats.find((p) => p.id === platformId) || null)
      setData(holdings)
      setFx(fxRate)
      setCashAccounts(cash)
    } catch (e) {
      message.error('加载失败：' + e.message)
    } finally {
      setLoading(false)
    }
  }

  useEffect(() => {
    load()
  }, [platformId, showClosed]) // eslint-disable-line react-hooks/exhaustive-deps

  const doRefresh = async () => {
    setRefreshing(true)
    try {
      const res = await refreshPrices()
      message.success(`已更新 ${res.updated}/${res.total} 条行情`)
      load()
    } catch (e) {
      message.error('更新行情失败：' + e.message)
    } finally {
      setRefreshing(false)
    }
  }

  const openAdd = () => {
    setEditing(null)
    setMode('derived')
    form.resetFields()
    form.setFieldsValue({
      currency: 'CNY', asset_type: 'stock', market: 'A', cash_currency: null, fx_rate: null, date: dayjs(),
    })
    setOpen(true)
  }
  const openEdit = (r) => {
    setEditing(r)
    setMode(r.source === 'derived' ? 'derived' : 'manual')
    form.setFieldsValue(r)
    setOpen(true)
  }

  const submit = async () => {
    const values = await form.validateFields()
    setSaving(true)
    try {
      if (editing) {
        // 编辑：derived 持仓只改可改字段；数量/成本由流水决定
        const patch = editing.source === 'derived'
          ? { name: values.name, asset_type: values.asset_type, market: values.market }
          : values
        await updateHolding(editing.id, patch)
      } else if (mode === 'derived') {
        // 按交易记录：记一笔买入，后端自动建/更新 derived 持仓
        const cashCurrency = values.cash_currency && values.cash_currency !== values.currency
          ? values.cash_currency : null
        await createTransaction({
          platform_id: platformId, action: 'buy',
          date: values.date ? values.date.format('YYYY-MM-DD') : dayjs().format('YYYY-MM-DD'),
          name: values.name, symbol: values.symbol, currency: values.currency,
          cash_currency: cashCurrency,
          fx_rate: cashCurrency ? (values.fx_rate ?? null) : null,
          quantity: values.quantity, price: values.price, fee: values.fee,
        })
      } else {
        await createHolding({ ...values, platform_id: platformId, source: 'manual' })
      }
      message.success('已保存')
      setOpen(false)
      load()
    } catch (e) {
      message.error('保存失败：' + (e.response?.data?.detail || e.message))
    } finally {
      setSaving(false)
    }
  }

  const remove = async (hid) => {
    try {
      await deleteHolding(hid)
      message.success('已删除')
      load()
    } catch (e) {
      message.error('删除失败：' + e.message)
    }
  }

  const openCalibration = (holding) => {
    calibrationForm.resetFields()
    calibrationForm.setFieldsValue({
      date: dayjs(), quantity: holding.quantity,
      price: holding.cost_value != null && holding.quantity > 0
        ? holding.cost_value / holding.quantity : holding.cost_price,
    })
    setCalibrating(holding)
  }

  const saveCalibration = async () => {
    try {
      const values = await calibrationForm.validateFields()
      setCalibrationSaving(true)
      await createTransaction({
        platform_id: platformId, symbol: calibrating.symbol, name: calibrating.name,
        currency: calibrating.currency, action: 'adjust', quantity: values.quantity,
        price: values.price ?? null, date: values.date.format('YYYY-MM-DD'), note: values.note,
      })
      message.success('已校准持仓，后续买卖将自动更新数量')
      setCalibrating(null)
      load()
    } catch (e) {
      if (!e.errorFields) message.error('校准失败：' + (e.response?.data?.detail || e.message))
    } finally {
      setCalibrationSaving(false)
    }
  }

  const openResearchBrief = async (holding) => {
    setBriefHolding(holding)
    setBriefData(null)
    setBriefOpen(true)
    setBriefLoading(true)
    try {
      setBriefData(await getHoldingResearchBrief(holding.id))
    } catch (e) {
      message.error('加载研究记录失败：' + e.message)
    } finally {
      setBriefLoading(false)
    }
  }

  const openCashEntry = (action, currency = 'CNY') => {
    setCashEntryAction(action)
    cashForm.resetFields()
    cashForm.setFieldsValue({ currency, date: dayjs() })
    setCashEntryOpen(true)
  }

  useEffect(() => {
    const currency = location.state?.openCashAdjust
    if (!currency) return
    openCashEntry('cash_adjust', currency)
    window.history.replaceState({}, '')
  }, []) // eslint-disable-line react-hooks/exhaustive-deps

  const submitCashEntry = async () => {
    try {
      const v = await cashForm.validateFields()
      setCashEntrySaving(true)
      await createTransaction({
        platform_id: platformId, currency: v.currency, action: cashEntryAction,
        date: v.date.format('YYYY-MM-DD'), amount: v.amount, note: v.note,
      })
      message.success('已保存现金记录')
      setCashEntryOpen(false)
      load()
    } catch (e) {
      if (!e.errorFields) message.error('保存失败：' + (e.response?.data?.detail || e.message))
    } finally {
      setCashEntrySaving(false)
    }
  }

  const openLedger = async (currency) => {
    setLedgerOpen(true)
    setLedgerData(null)
    setLedgerLoading(true)
    try {
      setLedgerData(await getCashLedger(platformId, currency))
    } catch (e) {
      message.error('加载现金流水失败：' + e.message)
    } finally {
      setLedgerLoading(false)
    }
  }

  const cashColumns = [
    { title: '币种', dataIndex: 'currency', width: 90, render: (v) => <Tag>{v}</Tag> },
    {
      title: '现金余额（原币）', dataIndex: 'balance', align: 'right',
      render: (v, r) => r.initialized
        ? `${CURRENCY_SYMBOL[r.currency] || ''}${fmt(v)}`
        : <Tag color="orange">未初始化</Tag>,
    },
    {
      title: `折合 ${displayCurrency}`, align: 'right',
      render: (_, r) => {
        const value = convertAmount(r.balance, r.currency, displayCurrency, rate)
        return value == null ? '—' : `${CURRENCY_SYMBOL[displayCurrency]}${fmt(value)}`
      },
    },
    {
      title: '基准', dataIndex: 'last_anchor_date', width: 140,
      render: (v, r) => r.balance < 0
        ? (marginAccount
          ? <Tag color="blue">负现金（保证金账户）</Tag>
          : <Tag color="red">流水不完整，请核对</Tag>)
        : (r.initialized ? (v || '按已录流水累计') : '可校准已有现金'),
    },
    {
      title: '操作', width: 220,
      render: (_, r) => (
        <Space size={4}>
          <a onClick={() => openCashEntry('deposit', r.currency)}>入金</a>
          <a onClick={() => openCashEntry('withdraw', r.currency)}>提现/出金</a>
          <a onClick={() => openCashEntry('cash_adjust', r.currency)}>校准</a>
          <a onClick={() => openLedger(r.currency)}>流水</a>
        </Space>
      ),
    },
  ]

  const ledgerColumns = [
    { title: '日期', dataIndex: 'date', width: 100 },
    { title: '类型', dataIndex: 'action', width: 90, render: (v) => TXN_ACTION_LABEL[v] || v },
    {
      title: '变动', dataIndex: 'flow', align: 'right', width: 110,
      render: (v) => {
        if (v == null) return <span style={{ color: '#bbb' }}>—</span>
        const up = v >= 0
        return <span style={{ color: up ? upColor : downColor }}>{up ? '+' : ''}{fmt(v)}</span>
      },
    },
    {
      title: '余额', dataIndex: 'balance', align: 'right', width: 110,
      render: (v) => (v == null ? '—' : fmt(v)),
    },
    { title: '备注', dataIndex: 'note', ellipsis: true },
  ]

  const columns = useMemo(() => [
    {
      title: '名称', dataIndex: 'name',
      render: (t, r) => (
        <Space direction="vertical" size={0}>
          <Space size={4}>
            <span>{t || '（未命名）'}</span>
            {isDerived(r) && (
              <Tooltip title="由交易与持仓校准记录计算；漏记买入时可使用「校准持仓」">
                <Tag color="blue" icon={<LinkOutlined />} style={{ marginInlineStart: 0 }}>流水</Tag>
              </Tooltip>
            )}
            {isClosed(r) && <Tag>已清仓</Tag>}
            {isAnomalous(r) && (
              <Tooltip title="持仓数量为负，可能漏录了买入，请检查交易流水">
                <Tag color="warning" icon={<WarningOutlined />}>数量异常</Tag>
              </Tooltip>
            )}
          </Space>
          <span style={{ color: '#999', fontSize: 12 }}>{r.symbol}</span>
        </Space>
      ),
    },
    { title: '类型', dataIndex: 'asset_type', render: (v) => ASSET_TYPE_LABEL[v] },
    { title: '市场', dataIndex: 'market', render: (v) => MARKET_LABEL[v] },
    { title: '币种', dataIndex: 'currency', render: (v) => <Tag>{v}</Tag> },
    { title: '数量', dataIndex: 'quantity', align: 'right', render: (v) => (v == null ? '—' : v) },
    {
      title: '现价', dataIndex: 'current_price', align: 'right',
      render: (v, r) => (v == null ? '—' : `${CURRENCY_SYMBOL[r.currency] || ''}${fmt(v)}`),
    },
    {
      title: '市值', align: 'right',
      render: (_, r) => {
        const { value, sym } = conv(marketValue(r), r.currency)
        return `${sym}${fmt(value)}`
      },
      sorter: (a, b) => marketValue(a) - marketValue(b),
    },
    {
      title: '今日涨跌', align: 'right',
      render: (_, r) => {
        const c = dayChange(r)
        if (!c) return '—'
        const up = c >= 0
        const { value, sym } = conv(c, r.currency)
        return <span style={{ color: up ? upColor : downColor }}>{up ? '+' : ''}{sym}{fmt(value)}</span>
      },
    },
    {
      title: '成本', align: 'right',
      render: (_, r) => {
        const cb = costBasis(r)
        if (cb == null) return '—'
        const { value, sym } = conv(cb, r.currency)
        return `${sym}${fmt(value)}`
      },
    },
    {
      title: '盈亏', align: 'right',
      sorter: (a, b) => (profitOf(a) ?? -Infinity) - (profitOf(b) ?? -Infinity),
      render: (_, r) => {
        const p = profitOf(r)
        if (p == null) return '—'
        const cb = costBasis(r)
        const pct = cb ? (p / cb) * 100 : 0
        const up = p >= 0
        const { value, sym } = conv(p, r.currency)
        return (
          <span style={{ color: up ? upColor : downColor }}>
            {up ? '+' : ''}{sym}{fmt(value)}
            <span style={{ fontSize: 12, marginLeft: 4 }}>({up ? '+' : ''}{pct.toFixed(1)}%)</span>
          </span>
        )
      },
    },
    {
      title: '已实现', align: 'right',
      render: (_, r) => {
        if (r.realized_pnl_incomplete) return <Tooltip title="历史卖出缺少成本；请在交易记录中补齐原持仓校准的平均成本"><Tag color="warning">待补充成本</Tag></Tooltip>
        const realized = (r.realized_pnl || 0) + (r.realized_income || 0)
        if (!isDerived(r) || realized === 0) return '—'
        const up = realized >= 0
        const { value, sym } = conv(realized, r.currency)
        const { value: pnlVal } = conv(r.realized_pnl || 0, r.currency)
        const { value: incVal } = conv(r.realized_income || 0, r.currency)
        return (
          <Tooltip title={`已实现盈亏 ${fmt(pnlVal)} + 分红 ${fmt(incVal)}`}>
            <span style={{ color: up ? upColor : downColor }}>
              {up ? '+' : ''}{sym}{fmt(value)}
            </span>
          </Tooltip>
        )
      },
    },
    {
      title: '操作', width: 250,
      render: (_, r) => (
        <Space>
          <a onClick={() => openEdit(r)}>编辑</a>
          {r.symbol && r.manual_value == null && r.asset_type !== 'cash' && (
            <a onClick={() => openCalibration(r)}>校准持仓</a>
          )}
          {isDerived(r) ? (
            <Tooltip title="该持仓由交易流水驱动，请在「交易记录」删除其流水">
              <span style={{ color: '#ccc', cursor: 'not-allowed' }}>删除</span>
            </Tooltip>
          ) : (
            <Popconfirm title="删除该资产？" onConfirm={() => remove(r.id)}>
              <a style={{ color: '#cf1322' }}>删除</a>
            </Popconfirm>
          )}
          <Tooltip title="查看相关研究记录和报告">
            <a onClick={() => openResearchBrief(r)} style={{ color: '#1677ff' }}>
              <BookOutlined />
            </a>
          </Tooltip>
        </Space>
      ),
    },
  ], [upColor, downColor, displayCurrency, rate]) // eslint-disable-line react-hooks/exhaustive-deps

  const accountControls = (
        <div className={isMobile ? 'mobile-toolbar' : 'desktop-toolbar'}>
          <Segmented aria-label="账户展示币种" value={displayCurrency} onChange={setDisplayCurrency}
            options={[{ value: 'CNY', label: '人民币 ¥' }, { value: 'USD', label: '美元 $' }]} />
          <Space className="closed-toggle" size={4}>
            <span style={{ color: '#888', fontSize: 13 }}>显示已清仓</span>
            <Switch size="small" checked={showClosed} onChange={setShowClosed} />
          </Space>
          <Button icon={<ReloadOutlined />} loading={refreshing} onClick={doRefresh}>更新行情</Button>
          <Button type="primary" icon={<PlusOutlined />} onClick={openAdd}>添加资产</Button>
        </div>
  )

  return (
    <Card
      title={
        <Space>
          <Link to="/platforms"><ArrowLeftOutlined /></Link>
          {platform ? platform.name : '平台'} · 资产管理
          {marginAccount && <Tag color="blue" style={{ marginLeft: 8 }}>保证金</Tag>}
        </Space>
      }
      extra={screens.lg ? accountControls : null}
    >
      {!screens.lg && <div style={{ marginBottom: 16 }}>{accountControls}</div>}
      <Row gutter={[12, 12]} style={{ marginBottom: 16 }}>
        {[['账户总资产', 'total'], ['持仓市值', 'invested'], ['账户现金', 'cash']].map(([label, key]) => (
          <Col xs={key === 'total' ? 24 : 12} sm={8} key={key}>
            <Card size="small">
              <Typography.Text type="secondary">{label}（{displayCurrency}）</Typography.Text>
              <div className="account-total-value" style={{ fontSize: 22 }}>{accountTotals.complete
                ? `${CURRENCY_SYMBOL[displayCurrency]}${fmt(accountTotals[key])}` : '汇率待更新'}</div>
            </Card>
          </Col>
        ))}
      </Row>
      {isMobile ? (
        <Spin spinning={loading}>
          <div className="mobile-record-list" aria-label="持仓列表">
            {data.filter((r) => r.asset_type !== 'cash').map((r) => (
              <Card key={r.id} size="small" className={isClosed(r) ? 'row-closed' : ''}>
                <div className="mobile-record-header">
                  <div>
                    <div className="mobile-record-name">{r.name || r.symbol || '未命名资产'}</div>
                    <div className="mobile-record-meta">{[r.symbol, MARKET_LABEL[r.market], r.currency].filter(Boolean).join(' · ')}</div>
                    {isClosed(r) && <Tag>已清仓</Tag>}
                    {isAnomalous(r) && <Tag color="red">持仓数量异常</Tag>}
                  </div>
                  <div>
                    <span className="mobile-record-label">市值</span>
                    <div className="mobile-record-value">{columns.find((c) => c.title === '市值').render(null, r)}</div>
                  </div>
                </div>
                <div className="mobile-record-grid">
                  {columns.filter((c) => ['数量', '现价', '今日涨跌', '盈亏'].includes(c.title)).map((c) => (
                    <div key={c.title}><span className="mobile-record-label">{c.title}</span>{c.render(r[c.dataIndex], r)}</div>
                  ))}
                </div>
                <Collapse ghost items={[{ key: 'details', label: '成本、已实现收益与操作', children: (
                  <>
                    <div className="mobile-record-grid">
                      {columns.filter((c) => ['类型', '成本', '已实现'].includes(c.title)).map((c) => (
                        <div key={c.title}><span className="mobile-record-label">{c.title}</span>{c.render(r[c.dataIndex], r)}</div>
                      ))}
                    </div>
                    <div className="mobile-record-actions">{columns.at(-1).render(null, r)}</div>
                  </>
                ) }]} />
              </Card>
            ))}
            {!loading && !data.some((r) => r.asset_type !== 'cash') && <Empty description="暂无持仓，可添加资产或记录买入" image={Empty.PRESENTED_IMAGE_SIMPLE} />}
          </div>
        </Spin>
      ) : (
        <Table rowKey="id" loading={loading} dataSource={data} columns={columns} pagination={false} scroll={{ x: 860 }}
          rowClassName={(r) => (isClosed(r) ? 'row-closed' : '')} />
      )}

      {/* 现金账户 */}
      <Card size="small" title="现金账户" style={{ marginTop: 16 }}
        extra={!isMobile && (
          <Space size={4}>
            <Button size="small" onClick={() => openCashEntry('cash_adjust')}>初始化/校准</Button>
            <Button size="small" type="primary" onClick={() => openCashEntry('deposit')}>入金</Button>
            <Button size="small" onClick={() => openCashEntry('withdraw')}>提现/出金</Button>
          </Space>
        )}
      >
        {isMobile && <div className="mobile-toolbar">
          <Button onClick={() => openCashEntry('cash_adjust')}>初始化/校准</Button>
          <Button type="primary" onClick={() => openCashEntry('deposit')}>入金</Button>
          <Button onClick={() => openCashEntry('withdraw')}>提现/出金</Button>
        </div>}
        <Typography.Paragraph type="secondary">
          卖出所得扣除手续费后自动留在本账户现金中，可继续买入；提现/出金才会减少账户内资金。
          总资产 = 持仓市值 + 现金。已有但未录入的闲置现金，请用「初始化/校准」补齐。
        </Typography.Paragraph>
        {cashAccounts.length === 0 ? (
          <Empty description="暂无现金流水；首笔卖出会自动记入现金" image={Empty.PRESENTED_IMAGE_SIMPLE}>
            <Button type="primary" onClick={() => openCashEntry('cash_adjust')}>初始化现金余额</Button>
          </Empty>
        ) : isMobile ? (
          <div className="mobile-record-list" aria-label="现金账户列表">
            {cashAccounts.map((r) => (
              <Card key={r.currency} size="small">
                <div className="mobile-record-header">
                  <div><Tag>{r.currency}</Tag><div className="mobile-record-meta">现金余额（原币）</div></div>
                  <div className="mobile-record-value">{r.initialized ? `${CURRENCY_SYMBOL[r.currency] || ''}${fmt(r.balance)}` : '未初始化'}</div>
                </div>
                <div className="mobile-record-meta">折合 {displayCurrency}：{cashColumns[2].render(null, r)}</div>
                {r.balance < 0 && (marginAccount
                  ? <Tag color="blue">负现金（保证金账户）</Tag>
                  : <Tag color="red">流水不完整，请核对</Tag>)}
                <div className="mobile-record-actions">
                  <Button onClick={() => openCashEntry('deposit', r.currency)}>入金</Button>
                  <Button onClick={() => openCashEntry('withdraw', r.currency)}>提现</Button>
                  <Button onClick={() => openCashEntry('cash_adjust', r.currency)}>校准</Button>
                  <Button onClick={() => openLedger(r.currency)}>流水</Button>
                </div>
              </Card>
            ))}
          </div>
        ) : (
          <Table rowKey={(r) => `${r.platform_id}-${r.currency}`} dataSource={cashAccounts} pagination={false} size="small" columns={cashColumns} />
        )}
      </Card>

      {/* 现金入金/出金/校准 Modal */}
      <Modal
        title={cashEntryAction === 'cash_adjust' ? '初始化/校准现金' : cashEntryAction === 'deposit' ? '入金' : '提现/出金'}
        open={cashEntryOpen}
        onOk={submitCashEntry}
        confirmLoading={cashEntrySaving}
        onCancel={() => setCashEntryOpen(false)}
        destroyOnHidden
      >
        <Typography.Paragraph type="secondary">
          {cashEntryAction === 'cash_adjust'
            ? '金额填写该时点的现金绝对余额（不是增减量），用于建立/修正现金基准；同一币种只需初始化一次。'
            : cashEntryAction === 'deposit' ? '记录一笔资金转入该账户。' : '资金实际转出账户时才记录提现/出金，将扣减现金和本账户总资产。卖出股票无需再记录出金。'}
        </Typography.Paragraph>
        <Form form={cashForm} layout="vertical">
          <Form.Item name="currency" label="币种" rules={[{ required: true }]}>
            <Select options={CURRENCIES} />
          </Form.Item>
          <Form.Item name="date" label="日期" rules={[{ required: true, message: '请选择日期' }]}>
            <DatePicker style={{ width: '100%' }} />
          </Form.Item>
          <Form.Item name="amount" label={cashEntryAction === 'cash_adjust' ? '现金余额' : '金额'} rules={[{ required: true, message: '请填写金额' }]}>
            <InputNumber min={0} style={{ width: '100%' }} placeholder={cashEntryAction === 'cash_adjust' ? '该时点现金余额' : '金额'} />
          </Form.Item>
          <Form.Item name="note" label="备注">
            <Input placeholder="可选" />
          </Form.Item>
        </Form>
      </Modal>

      {/* 现金流水 Drawer */}
      <Drawer
        title={`现金流水 · ${ledgerData?.currency || ''}`}
        open={ledgerOpen}
        onClose={() => setLedgerOpen(false)}
        width={isMobile ? '100%' : 480}
      >
        {ledgerLoading ? (
          <div style={{ textAlign: 'center', padding: 40 }}><Spin /></div>
        ) : ledgerData ? (
          <>
            <div style={{ marginBottom: 12 }}>
              {ledgerData.initialized ? (
                <div>当前余额 <b style={{ fontSize: 16 }}>{fmt(ledgerData.balance)} {CURRENCY_SYMBOL[ledgerData.currency] || ''}</b>
                  {ledgerData.balance < 0 && (marginAccount
                    ? <Tag color="blue" style={{ marginLeft: 8 }}>负现金（保证金账户）</Tag>
                    : <Tag color="red" style={{ marginLeft: 8 }}>流水不完整，请核对</Tag>)}
                </div>
              ) : (
                <Tag color="orange">尚无现金收入；卖出将自动入账，也可校准已有现金</Tag>
              )}
            </div>
            {isMobile ? <div className="mobile-record-list">
              {ledgerData.entries.map((r) => <Card key={r.id} size="small">
                <div className="mobile-record-header"><span>{r.date}</span><Tag>{TXN_ACTION_LABEL[r.action] || r.action}</Tag></div>
                <div className="mobile-record-grid">
                  <div><span className="mobile-record-label">变动</span>{ledgerColumns[2].render(r.flow)}</div>
                  <div><span className="mobile-record-label">余额</span>{ledgerColumns[3].render(r.balance)}</div>
                </div>
                {r.note && <div className="mobile-record-meta">{r.note}</div>}
              </Card>)}
            </div> : <Table rowKey="id" dataSource={ledgerData.entries} pagination={false} size="small" columns={ledgerColumns} />}
          </>
        ) : null}
      </Drawer>

      <Modal title={`校准持仓 · ${calibrating?.name || calibrating?.symbol || ''}`}
        open={!!calibrating} onOk={saveCalibration} confirmLoading={calibrationSaving}
        onCancel={() => setCalibrating(null)} destroyOnHidden>
        <Typography.Paragraph type="secondary">
          无需补录每笔买入。请填写券商显示的持仓总数量及平均成本；校准本身不产生现金收支或卖出收益。
          如接下来要记录卖出，请填卖出前数量。同一天的记录按录入顺序生效。
        </Typography.Paragraph>
        <Form form={calibrationForm} layout="vertical">
          <Form.Item name="date" label="校准日期" rules={[{ required: true, message: '请选择日期' }]}>
            <DatePicker style={{ width: '100%' }} />
          </Form.Item>
          <Form.Item name="quantity" label="校准后的总数量" rules={[{ required: true, message: '请填写总数量' }]}>
            <InputNumber min={0} style={{ width: '100%' }} />
          </Form.Item>
          <Form.Item name="price" label="平均成本（可选）" extra="漏记买入后请同步核对平均成本；留空则相关盈亏待补充，不能按 0 成本计算。">
            <InputNumber min={0} style={{ width: '100%' }} />
          </Form.Item>
          <Form.Item name="note" label="备注"><Input placeholder="如：按券商持仓校准，补记漏录买入" /></Form.Item>
        </Form>
      </Modal>

      {/* Research Brief Drawer */}
      <Drawer
        title={
          <Space>
            <BookOutlined />
            <span>研究记录</span>
            {briefHolding && (
              <Tag>{briefHolding.name}{briefHolding.symbol ? ` (${briefHolding.symbol})` : ''}</Tag>
            )}
          </Space>
        }
        open={briefOpen}
        onClose={() => setBriefOpen(false)}
        width={420}
        footer={
          briefHolding?.symbol ? (
            <Space wrap>
              <Button size="small" onClick={() => navigate(`/notes?symbol=${briefHolding.symbol}`)}>
                查看全部相关笔记
              </Button>
              <Button
                size="small"
                type="primary"
                onClick={() => navigate(`/research?template=investment-research&holding_id=${briefHolding.id}`)}
              >
                研究此持仓
              </Button>
              <Button size="small" onClick={() => navigate(`/research?template=thesis-tracker&holding_id=${briefHolding.id}`)}>
                复查投资逻辑
              </Button>
            </Space>
          ) : (
            <Button size="small" onClick={() => navigate(`/research?holding_id=${briefHolding?.id || ''}`)}>去投研工作台</Button>
          )
        }
      >
        {briefLoading ? (
          <div style={{ textAlign: 'center', padding: 40 }}><Spin /></div>
        ) : briefData ? (
          <div>
            {/* Notes grouped by type priority */}
            {['thesis', 'action', 'risk', 'review', 'observation', 'general'].map((nt) => {
              const group = briefData.notes.filter((n) => n.note_type === nt)
              if (!group.length) return null
              const label = NOTE_TYPE_LABEL[nt] || nt
              const color = NOTE_TYPE_COLOR[nt] || 'default'
              return (
                <div key={nt} style={{ marginBottom: 16 }}>
                  <Tag color={color} style={{ marginBottom: 8 }}>{label}</Tag>
                  {group.map((n) => (
                    <div key={n.id} style={{ background: '#fafafa', borderRadius: 6, padding: '8px 10px', marginBottom: 6, fontSize: 13 }}>
                      {n.title && <div style={{ fontWeight: 500, marginBottom: 4 }}>{n.title}</div>}
                      <div style={{ color: '#595959', whiteSpace: 'pre-wrap', fontSize: 12 }}>
                        {n.content.length > 150 ? n.content.slice(0, 150) + '…' : n.content}
                      </div>
                      <div style={{ marginTop: 4, color: '#bbb', fontSize: 11 }}>
                        {n.status !== 'active' && <Tag style={{ fontSize: 10 }}>{n.status}</Tag>}
                        {n.updated_at?.slice(0, 10)}
                      </div>
                    </div>
                  ))}
                </div>
              )
            })}

            {/* Reports */}
            {briefData.reports.length > 0 && (
              <div style={{ marginBottom: 16 }}>
                <Tag color="geekblue" style={{ marginBottom: 8 }}>AI 报告</Tag>
                {briefData.reports.map((r) => (
                  <div key={r.id} style={{ background: '#f0f5ff', borderRadius: 6, padding: '8px 10px', marginBottom: 6 }}>
                    <div style={{ fontWeight: 500, fontSize: 13 }}>{r.title || r.target_name}</div>
                    <Space size={4} style={{ marginTop: 4, flexWrap: 'wrap' }}>
                      <Tag style={{ fontSize: 10 }}>{r.status === 'completed' ? '已完成' : r.status}</Tag>
                      <Tag style={{ fontSize: 10 }}>{r.report_language === 'en' ? 'EN' : '中文'}</Tag>
                      <Typography.Text type="secondary" style={{ fontSize: 11 }}>{r.updated_at?.slice(0, 10)}</Typography.Text>
                    </Space>
                  </div>
                ))}
              </div>
            )}

            {briefData.notes.length === 0 && briefData.reports.length === 0 && (
              <Empty description="暂无相关研究记录" image={Empty.PRESENTED_IMAGE_SIMPLE} />
            )}
          </div>
        ) : null}
      </Drawer>

      <Modal
        title={editing ? '编辑资产' : '添加资产'}
        open={open}
        onOk={submit}
        confirmLoading={saving}
        okText={saving ? '保存并更新行情中' : '保存'}
        onCancel={() => setOpen(false)}
        destroyOnHidden
      >
        <Form form={form} layout="vertical">
          {!editing && (
            <>
              <Segmented
                block
                value={mode}
                onChange={setMode}
                style={{ marginBottom: 8 }}
                options={[
                  { label: '通过交易自动计算（推荐）', value: 'derived' },
                  { label: '手动维护市值', value: 'manual' },
                ]}
              />
              <div style={{ marginBottom: 16, fontSize: 12, color: '#8c8c8c' }}>
                {mode === 'derived'
                  ? '适合股票、基金、ETF 等——先记买入交易，系统自动计算持仓数量和成本。'
                  : '适合现金、债券、私募、无法自动抓价的资产——直接填入当前市值即可。'}
              </div>
            </>
          )}
          <Row gutter={8}>
            <Col xs={24} md={8}>
              <Form.Item name="currency" label="币种" rules={[{ required: true }]}>
                <Select
                  options={CURRENCIES}
                  onChange={(v) => {
                    const cc = form.getFieldValue('cash_currency')
                    if (!cc) return
                    if (cc === v) form.setFieldsValue({ cash_currency: null, fx_rate: null })
                    else {
                      const r = crossRate(v, cc)
                      form.setFieldsValue({ fx_rate: r != null ? Number(r.toFixed(6)) : null })
                    }
                  }}
                />
              </Form.Item>
            </Col>
            <Col xs={24} md={8}>
              <Form.Item name="asset_type" label="类型" rules={[{ required: true }]}>
                <Select options={ASSET_TYPES} />
              </Form.Item>
            </Col>
            <Col xs={24} md={8}>
              <Form.Item name="market" label="市场（决定行情源）" rules={[{ required: true }]}>
                <Select options={MARKETS} />
              </Form.Item>
            </Col>
          </Row>
          <Form.Item name="name" label="名称" rules={[{ required: true, message: '请输入名称' }]}>
            <Input placeholder="如：Apple、贵州茅台、腾讯控股" />
          </Form.Item>
          <Form.Item name="symbol" label="代码" extra="A股如 600519，美股如 AAPL，港股如 00700，基金填基金代码；现金可留空">
            <Input placeholder="行情代码" />
          </Form.Item>
          {(mode === 'derived' && !editing) ? (
            <>
            <Row gutter={8}>
              <Col xs={24} md={8}>
                <Form.Item
                  name="cash_currency"
                  label="结算币种（可选）"
                  extra={isCrossCurrency
                    ? `按 ${wCurrency} 计价，现金按 ${wCashCurrency} 收付`
                    : '港股通：港股用港币计价、人民币结算时选 CNY'}
                >
                  <Select
                    allowClear
                    placeholder={`默认 ${wCurrency || '同计价币种'}`}
                    options={CURRENCIES}
                    onChange={(v) => {
                      if (!v || v === form.getFieldValue('currency')) {
                        form.setFieldsValue({ fx_rate: null })
                      } else {
                        const r = crossRate(form.getFieldValue('currency'), v)
                        form.setFieldsValue({ fx_rate: r != null ? Number(r.toFixed(6)) : null })
                      }
                    }}
                  />
                </Form.Item>
              </Col>
              {isCrossCurrency && (
                <Col xs={24} md={8}>
                  <Form.Item
                    name="fx_rate"
                    label={`结算汇率（1 ${wCurrency} = ? ${wCashCurrency}）`}
                    extra="留空按当前汇率估算"
                  >
                    <InputNumber min={0} step={0.0001} style={{ width: '100%' }} placeholder="如 0.9200" />
                  </Form.Item>
                </Col>
              )}
            </Row>
            <Row gutter={8}>
              <Col xs={24} md={6}>
                <Form.Item name="date" label="买入日期" rules={[{ required: true }]}>
                  <DatePicker style={{ width: '100%' }} />
                </Form.Item>
              </Col>
              <Col xs={24} md={6}>
                <Form.Item name="quantity" label="买入数量" rules={[{ required: true }]}>
                  <InputNumber style={{ width: '100%' }} placeholder="股数/份额" />
                </Form.Item>
              </Col>
              <Col xs={24} md={6}>
                <Form.Item name="price" label="买入价" rules={[{ required: true }]}>
                  <InputNumber style={{ width: '100%' }} placeholder="成交价" />
                </Form.Item>
              </Col>
              <Col xs={24} md={6}>
                <Form.Item name="fee" label="费用">
                  <InputNumber style={{ width: '100%' }} placeholder="手续费" />
                </Form.Item>
              </Col>
            </Row>
            </>
          ) : (
            <Row gutter={8}>
              <Col xs={24} md={12}>
                <Form.Item name="quantity" label="持有数量/份额">
                  <InputNumber style={{ width: '100%' }} placeholder="股数/份额" disabled={editing?.source === 'derived'} />
                </Form.Item>
              </Col>
              <Col xs={24} md={12}>
                <Form.Item name="cost_price" label="成本价（单价，可选）">
                  <InputNumber style={{ width: '100%' }} placeholder="用于盈亏" disabled={editing?.source === 'derived'} />
                </Form.Item>
              </Col>
              <Col xs={24} md={12}>
                <Form.Item name="cost_value" label="投入成本（总金额，可选）" extra="基金等：填总投入金额，盈亏 = 份额×净值 − 投入成本">
                  <InputNumber style={{ width: '100%' }} placeholder="总投入本金" disabled={editing?.source === 'derived'} />
                </Form.Item>
              </Col>
              <Col xs={24} md={12}>
                <Form.Item name="manual_value" label="手填市值">
                  <InputNumber style={{ width: '100%' }} placeholder="现金/债券等" disabled={editing?.source === 'derived'} />
                </Form.Item>
              </Col>
            </Row>
          )}
          {editing?.source === 'derived' && (
            <div style={{ color: '#888', fontSize: 12, marginTop: -8 }}>
              数量与成本由交易和校准记录计算。漏记买入时可使用列表中的「校准持仓」。
            </div>
          )}
        </Form>
      </Modal>
    </Card>
  )
}
