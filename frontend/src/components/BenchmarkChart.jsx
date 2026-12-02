import { useEffect, useMemo, useRef, useState } from 'react'
import { Alert, Card, Empty, Grid, Space, Tag, Typography, theme as antdTheme } from 'antd'
import ReactECharts from 'echarts-for-react'

import { getBenchmarks, getStoredUser } from '../api'
import { CURRENCY_LABEL } from '../constants'

const { Text } = Typography

// 分类色板：固定槽位，颜色跟随标的、不随勾选顺序变化。
// 浅色 / 深色是同一批色相各自针对背景选取的一档（已跑过 dataviz 的相邻色
// CVD 与常视分度校验：浅色最差 ΔE 10.9 / 20.5，深色 11.7 / 21.1）。
const SERIES_COLORS = {
  light: {
    mine: '#257de0',    // slot 1 蓝
    SPX: '#f47230',     // slot 2 橙
    IXIC: '#00b894',    // slot 3 青
    HSTECH: '#f2a600',  // slot 4 黄
    SSE: '#ee7fac',     // slot 5 品红
  },
  dark: {
    mine: '#338ced',
    SPX: '#e76624',
    IXIC: '#00a888',
    HSTECH: '#d28e05',
    SSE: '#e24d8b',
  },
}
const ORDER = ['mine', 'SPX', 'IXIC', 'HSTECH', 'SSE']
const DEFAULT_SELECTED = ['mine', 'SPX', 'SSE']

// 与主题无关的中性色：深/浅背景都可读，避免图表只在一种主题下可用。
const AXIS_TEXT = 'rgba(128,128,128,0.95)'
const GRID_LINE = 'rgba(128,128,128,0.18)'

const storageKey = () => `benchmarkSelection:${getStoredUser()?.id}`

function loadSelection() {
  try {
    const raw = JSON.parse(localStorage.getItem(storageKey()) || 'null')
    if (Array.isArray(raw) && raw.length) return raw
  } catch {
    /* 忽略损坏的本地配置 */
  }
  return DEFAULT_SELECTED
}

const fmtPct = (v) => `${v >= 0 ? '+' : ''}${v.toFixed(2)}%`

// 用 antd 的实际背景色判断深浅，跟随全局主题（深色模式开关），不另存一份状态。
function isDarkSurface(color) {
  const hex = (color || '').replace('#', '')
  if (hex.length !== 6) return false
  const [r, g, b] = [0, 2, 4].map((i) => parseInt(hex.slice(i, i + 2), 16) / 255)
  return 0.2126 * r + 0.7152 * g + 0.0722 * b < 0.35
}

export default function BenchmarkChart({ range, currency }) {
  const { token } = antdTheme.useToken()
  const screens = Grid.useBreakpoint()
  const isMobile = !screens.md
  const isDark = isDarkSurface(token.colorBgContainer)
  const colors = isDark ? SERIES_COLORS.dark : SERIES_COLORS.light
  const [data, setData] = useState(null)
  const [loading, setLoading] = useState(false)
  const [error, setError] = useState(null)
  const [selected, setSelected] = useState(loadSelection)
  const seq = useRef(0)

  useEffect(() => {
    localStorage.setItem(storageKey(), JSON.stringify(selected))
  }, [selected])

  useEffect(() => {
    const cur = ++seq.current
    setLoading(true)
    setError(null)
    getBenchmarks({ range, currency })
      .then((res) => { if (cur === seq.current) setData(res) })
      .catch((e) => { if (cur === seq.current) setError(e.response?.data?.detail || e.message) })
      .finally(() => { if (cur === seq.current) setLoading(false) })
  }, [range, currency])

  const series = data?.series || []
  const ordered = useMemo(() => {
    const byKey = Object.fromEntries(series.map((s) => [s.key, s]))
    return ORDER.filter((k) => byKey[k]).map((k) => byKey[k])
  }, [series])
  const visible = useMemo(
    () => ordered.filter((s) => selected.includes(s.key)),
    [ordered, selected],
  )

  // 区间收益：每条曲线最后一个点的涨跌幅，直接回答「跑赢还是跑输」。
  const periodReturn = (s) => (s.points.length ? s.points[s.points.length - 1][1] : null)

  const days = useMemo(() => {
    const all = new Set()
    visible.forEach((s) => s.points.forEach(([d]) => all.add(d)))
    return [...all].sort()
  }, [visible])

  const option = useMemo(() => {
    const index = Object.fromEntries(days.map((d, i) => [d, i]))
    return {
      textStyle: { fontFamily: 'inherit' },
      tooltip: {
        trigger: 'axis',
        confine: true,                       // 手机上提示框不要溢出屏幕
        axisPointer: { type: 'line', lineStyle: { color: GRID_LINE, width: 1 } },
        backgroundColor: token.colorBgElevated,
        borderColor: token.colorBorderSecondary,
        textStyle: { color: token.colorText },
        valueFormatter: (v) => (typeof v === 'number' ? fmtPct(v) : '—'),
      },
      grid: {
        left: isMobile ? 44 : 56,
        right: isMobile ? 12 : 28,
        top: 16,
        bottom: isMobile ? 26 : 32,
      },
      xAxis: {
        type: 'category',
        data: days,
        boundaryGap: false,
        axisLine: { lineStyle: { color: GRID_LINE } },
        axisTick: { show: false },
        axisLabel: {
          color: AXIS_TEXT,
          hideOverlap: true,
          fontSize: isMobile ? 10 : 12,
          // 手机上日期挤不下，只留「月-日」
          formatter: isMobile ? (d) => String(d).slice(5) : undefined,
        },
      },
      yAxis: {
        type: 'value',
        scale: true,
        axisLine: { show: false },
        axisTick: { show: false },
        axisLabel: {
          color: AXIS_TEXT,
          fontSize: isMobile ? 10 : 12,
          formatter: (v) => `${v > 0 ? '+' : ''}${v}%`,
        },
        splitLine: { lineStyle: { color: GRID_LINE, width: 1 } },
      },
      series: visible.map((s) => {
        const values = new Array(days.length).fill(null)
        s.points.forEach(([d, v]) => { values[index[d]] = v })
        return {
          name: s.name,
          type: 'line',
          smooth: true,
          showSymbol: false,
          symbolSize: 8,                        // 悬停时显示的原点
          connectNulls: false,
          lineStyle: { width: 2, color: colors[s.key] },
          itemStyle: { color: colors[s.key] },
          emphasis: { focus: 'series', lineStyle: { width: 3 } },
          data: values,
          // 0% 是跑赢/跑输的分界。y 轴刻度已经写着 0%，这里只画线不再加文字标注，
          // 否则标注会压在起点附近的曲线上。
          markLine: s.key === visible[0]?.key
            ? {
                silent: true, symbol: 'none',
                label: { show: false },
                lineStyle: { color: 'rgba(128,128,128,0.5)', type: 'dashed', width: 1 },
                data: [{ yAxis: 0 }],
              }
            : undefined,
        }
      }),
    }
  }, [visible, days, colors, token, isMobile])

  const toggle = (key) => {
    setSelected((prev) => (prev.includes(key) ? prev.filter((k) => k !== key) : [...prev, key]))
  }

  const noData = data && (!series.length || data.message)

  return (
    <Card
      loading={loading || (!data && !error)}
      title="收益对比"
      extra={<Text type="secondary" style={{ fontSize: 12 }}>区间起点 = 0%</Text>}
    >
      {error ? (
        <Alert type="warning" showIcon message={`指数对比加载失败：${error}`} />
      ) : noData ? (
        <Empty description={data?.message || '暂无数据'} />
      ) : !data ? null : (
        <Space direction="vertical" size={12} style={{ display: 'flex' }}>
          <div style={{ display: 'flex', flexWrap: 'wrap', gap: 8 }}>
            {ordered.map((s) => {
              const checked = selected.includes(s.key)
              const ret = periodReturn(s)
              const chipStyle = {
                display: 'inline-flex',
                alignItems: 'center',
                // 触控目标 ≥ 40px 高，避免手机上点不中
                minHeight: isMobile ? 40 : 30,
                marginInlineEnd: 0,
                border: `1px solid ${checked ? colors[s.key] : token.colorBorder}`,
                borderRadius: 20,
                padding: isMobile ? '5px 11px' : '2px 10px',
                // 原生 button 默认样式：只覆盖字体族，字号/字重单独给，
                // 不能用 font 简写（会盖掉下面的 fontSize）
                fontFamily: 'inherit',
                fontSize: isMobile ? 12 : 13,
                fontWeight: 400,
                lineHeight: 1.4,
                color: 'inherit',
                textAlign: 'left',
                cursor: 'pointer',
                WebkitTapHighlightColor: 'transparent',
                touchAction: 'manipulation',
                background: checked ? `${colors[s.key]}${isDark ? '26' : '14'}` : 'transparent',
              }
              const dot = (
                <span
                  style={{
                    display: 'inline-block', width: 8, height: 8, borderRadius: 4, marginRight: 6,
                    background: checked ? colors[s.key] : token.colorTextQuaternary,
                  }}
                />
              )
              return (
                // 手机上改用原生 button：CheckableTag 在移动端是 span 上的 onClick，
                // 键盘与读屏器都拿不到开关语义和按压反馈。
                isMobile ? (
                  <button
                    key={s.key}
                    type="button"
                    role="switch"
                    aria-checked={checked}
                    aria-label={`${s.name}${ret !== null ? ` 区间收益 ${fmtPct(ret)}` : ''}`}
                    onClick={() => toggle(s.key)}
                    style={{ ...chipStyle, cursor: 'pointer', WebkitTapHighlightColor: 'transparent' }}
                  >
                    {dot}
                    {s.name}
                    {ret !== null && (
                      <span style={{ marginLeft: 6, fontVariantNumeric: 'tabular-nums', opacity: 0.75 }}>
                        {fmtPct(ret)}
                      </span>
                    )}
                  </button>
                ) : (
                  <Tag.CheckableTag
                    key={s.key}
                    checked={checked}
                    onChange={() => toggle(s.key)}
                    style={chipStyle}
                  >
                    {dot}
                    {s.name}
                    {ret !== null && (
                      <span style={{ marginLeft: 6, fontVariantNumeric: 'tabular-nums', opacity: 0.75 }}>
                        {fmtPct(ret)}
                      </span>
                    )}
                  </Tag.CheckableTag>
                )
              )
            })}
          </div>
                  {visible.length ? (
                    <ReactECharts option={option} style={{ height: isMobile ? 260 : 320 }} notMerge />
                  ) : (
                    <Empty description="请至少选择一个对比项" />
                  )}
          <Text type="secondary" style={{ fontSize: 11, display: 'block' }}>
            {`「我的资产」按${CURRENCY_LABEL[currency] || currency}口径；所有曲线按区间起点归零显示涨跌幅；`}
            指数按本币计价（美股美元 / 港股港币 / A 股人民币），未折算历史汇率。
            {data.start_day && ` 起点：${data.start_day}。`}
            {data.asset_first_day && data.start_day && data.asset_first_day !== data.start_day
              && `指数历史自 ${data.start_day} 起可用，更早的净值未纳入对比。`}
            {data?.warnings?.length ? ` ${data.warnings.join('；')}。` : ''}
          </Text>
        </Space>
      )}
    </Card>
  )
}
