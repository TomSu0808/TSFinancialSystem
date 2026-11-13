import { useCallback, useEffect, useRef, useState } from 'react'
import { Link } from 'react-router-dom'
import {
  Alert, Button, Card, Checkbox, Input, Popconfirm, Space, Spin, Tag, Typography, message,
} from 'antd'
import {
  DeleteOutlined, RobotOutlined, SendOutlined, StopOutlined,
} from '@ant-design/icons'
import ReactMarkdown from 'react-markdown'
import remarkGfm from 'remark-gfm'
import {
  getPortfolioChatStatus, listPortfolioChatMessages, createPortfolioChatMessage,
  cancelPortfolioChatMessage, clearPortfolioChatMessages,
} from '../api'
import { isActiveStatus } from '../research'
import { useDisplaySettings } from '../displaySettings.jsx'

const { TextArea } = Input
const { Text } = Typography

const mdComponents = {
  p: ({ children }) => <p style={{ margin: '4px 0', lineHeight: 1.7 }}>{children}</p>,
  ul: ({ children }) => <ul style={{ margin: '4px 0', paddingLeft: 18, lineHeight: 1.7 }}>{children}</ul>,
  ol: ({ children }) => <ol style={{ margin: '4px 0', paddingLeft: 18, lineHeight: 1.7 }}>{children}</ol>,
  li: ({ children }) => <li style={{ marginBottom: 2 }}>{children}</li>,
  strong: ({ children }) => <strong style={{ fontWeight: 600 }}>{children}</strong>,
  blockquote: ({ children }) => (
    <blockquote style={{
      borderLeft: '3px solid #1677ff', margin: '6px 0', padding: '4px 10px',
      background: '#f0f5ff', color: '#595959',
    }}>{children}</blockquote>
  ),
  table: ({ children }) => (
    <div style={{ overflowX: 'auto', margin: '6px 0' }}>
      <table style={{ borderCollapse: 'collapse', width: '100%', fontSize: 12 }}>{children}</table>
    </div>
  ),
  th: ({ children }) => (
    <th style={{
      border: '1px solid #d9d9d9', padding: '4px 8px', background: '#fafafa',
      textAlign: 'left', whiteSpace: 'nowrap',
    }}>{children}</th>
  ),
  td: ({ children }) => <td style={{ border: '1px solid #d9d9d9', padding: '4px 8px' }}>{children}</td>,
  code: ({ children }) => (
    <code style={{ background: '#f0f0f0', padding: '1px 4px', borderRadius: 3, fontSize: '0.9em' }}>
      {children}
    </code>
  ),
  a: ({ href, children }) => (
    <a href={href} target="_blank" rel="noreferrer" style={{ color: '#1677ff' }}>{children}</a>
  ),
  hr: () => <hr style={{ border: 'none', borderTop: '1px solid #f0f0f0', margin: '8px 0' }} />,
}

const SEARCH_LABEL = {
  requested: '已请求检索',
  sources_returned: '已检索',
  no_sources_returned: '检索无结果',
  unsupported_provider: 'Provider 不支持检索',
  skipped_lookup: '本地行情·未检索',
  not_requested: '未联网',
}

function newRequestId() {
  if (typeof crypto !== 'undefined' && crypto.randomUUID) return crypto.randomUUID()
  return `${Date.now()}-${Math.random().toString(16).slice(2)}`
}

export default function PortfolioChat({ masked = false, extra = null }) {
  const { displayCurrency } = useDisplaySettings()
  const [status, setStatus] = useState(null)
  const [messages, setMessages] = useState([])
  const [loading, setLoading] = useState(true)
  const [input, setInput] = useState('')
  const [sending, setSending] = useState(false)
  const [useWeb, setUseWeb] = useState(true)
  const [clearing, setClearing] = useState(false)
  const sendingRef = useRef(false)
  const listRef = useRef(null)

  const load = useCallback(async () => {
    try {
      const data = await listPortfolioChatMessages()
      setMessages(data || [])
    } catch {
      // 历史加载失败不影响继续提问
    } finally {
      setLoading(false)
    }
  }, [])

  const loadStatus = useCallback(async () => {
    try {
      setStatus(await getPortfolioChatStatus())
    } catch {
      // 保持未知状态，发送时后端仍会校验
    }
  }, [])

  useEffect(() => {
    if (masked) return
    load()
    loadStatus()
  }, [load, loadStatus, masked])

  const hasActive = messages.some((m) => m.role === 'assistant' && isActiveStatus(m.status))
  // 状态接口失败时先允许输入，由后端返回明确的配置错误，避免输入框被误锁死。
  const configured = status ? status.configured !== false : true

  useEffect(() => {
    if (masked || !hasActive) return undefined
    const timer = setInterval(load, 2500)
    return () => clearInterval(timer)
  }, [hasActive, load, masked])

  useEffect(() => {
    if (listRef.current) listRef.current.scrollTop = listRef.current.scrollHeight
  }, [messages.length, hasActive])

  const send = async (questionOverride) => {
    const question = String(questionOverride ?? input).trim()
    if (!question || sendingRef.current || hasActive || !configured) return
    sendingRef.current = true
    setSending(true)
    try {
      await createPortfolioChatMessage({
        question,
        use_web_search: useWeb,
        request_id: newRequestId(),
        display_currency: displayCurrency,
      })
      setInput('')
      await load()
    } catch (e) {
      message.error('提问失败：' + (e.response?.data?.detail || e.message))
    } finally {
      sendingRef.current = false
      setSending(false)
    }
  }

  const stop = async (messageId) => {
    try {
      const result = await cancelPortfolioChatMessage(messageId)
      if (result.provider_cancelled === false) {
        message.warning(result.message || '已取消，但 Provider 未确认中断')
      }
      await load()
    } catch (e) {
      message.error('停止失败：' + (e.response?.data?.detail || e.message))
    }
  }

  const clear = async () => {
    setClearing(true)
    try {
      const result = await clearPortfolioChatMessages()
      setMessages([])
      await loadStatus()
      message.success(`已清空 ${result.deleted || 0} 条问答记录`)
    } catch (e) {
      message.error('清空失败：' + (e.response?.data?.detail || e.message))
    } finally {
      setClearing(false)
    }
  }

  const lastUserQuestion = () => {
    const userMessages = messages.filter((m) => m.role === 'user')
    return userMessages.length ? userMessages[userMessages.length - 1].content : ''
  }

  const title = (
    <Space>
      <RobotOutlined style={{ color: '#1677ff' }} />
      全账户 AI 问答
    </Space>
  )

  if (masked) {
    return (
      <Card size="small" title={title} extra={extra || undefined}>
        <Alert
          type="info"
          showIcon
          message="隐私模式已开启，问答内容已隐藏"
          description="关闭隐私模式后可继续使用 AI 问答。"
        />
      </Card>
    )
  }

  return (
    <Card size="small" title={title} extra={extra || undefined} styles={{ body: { padding: 12 } }}>
      <div style={{
        display: 'flex', justifyContent: 'space-between', alignItems: 'center',
        gap: 8, flexWrap: 'wrap', marginBottom: 6,
      }}>
        <Checkbox
          checked={useWeb}
          onChange={(e) => setUseWeb(e.target.checked)}
          style={{ fontSize: 12 }}
        >
          联网（新闻/事件；纯持仓查询会自动跳过）
        </Checkbox>
        <Space size={6}>
          {status?.daily_limit > 0 && (
            <Text type="secondary" style={{ fontSize: 11 }}>
              今日 {status.daily_used || 0}/{status.daily_limit}
            </Text>
          )}
          <Popconfirm
            title="清空全部问答记录？"
            description="清空后不可恢复；正在生成的回答也会停止。"
            okText="清空"
            cancelText="取消"
            onConfirm={clear}
          >
            <Button size="small" danger icon={<DeleteOutlined />} loading={clearing}>
              清空
            </Button>
          </Popconfirm>
        </Space>
      </div>

      {status && status.configured === false && (
        <Alert
          type="warning"
          showIcon
          style={{ marginBottom: 8 }}
          message="尚未配置 AI Key"
          description={(
            <span>
              请先到 <Link to="/research">投研页</Link> 的「AI 设置」中添加 API Key，再回到这里提问。
            </span>
          )}
        />
      )}

      <div
        ref={listRef}
        style={{ maxHeight: 360, overflowY: 'auto', marginBottom: 8, paddingRight: 2 }}
      >
        {loading && messages.length === 0 && <Spin size="small" />}
        {!loading && messages.length === 0 && (
          <div style={{ padding: '4px 0' }}>
            <Text type="secondary" style={{ fontSize: 12 }}>
              问：我的 NVDA 在所有账户里一共多少股、总成本多少？按当前价浮盈多少？
            </Text>
            {status?.suggestions?.length > 0 && (
              <div style={{ marginTop: 8 }}>
                <Space size={6} wrap>
                  {status.suggestions.map((q, i) => (
                    <Tag
                      key={i}
                      style={{
                        cursor: configured ? 'pointer' : 'not-allowed',
                        fontSize: 11, padding: '2px 8px',
                      }}
                      onClick={() => configured && send(q)}
                    >
                      {q}
                    </Tag>
                  ))}
                </Space>
              </div>
            )}
          </div>
        )}

        {messages.map((m) => {
          const isUser = m.role === 'user'
          const active = m.role === 'assistant' && isActiveStatus(m.status)
          let sources = []
          try { sources = JSON.parse(m.sources_json || '[]') } catch { sources = [] }
          return (
            <div
              key={m.id}
              style={{
                display: 'flex', justifyContent: isUser ? 'flex-end' : 'flex-start',
                marginBottom: 8,
              }}
            >
              <div style={{
                maxWidth: '92%', minWidth: 120,
                background: isUser ? '#e6f4ff' : '#fafafa',
                border: '1px solid ' + (isUser ? '#bae0ff' : '#eee'),
                borderRadius: 10, padding: '8px 10px',
              }}>
                <Space size={4} wrap style={{ marginBottom: 4 }}>
                  <Tag
                    color={
                      isUser ? 'blue'
                        : m.status === 'failed' ? 'red'
                        : m.status === 'cancelled' ? 'default'
                        : 'green'
                    }
                    style={{ fontSize: 10 }}
                  >
                    {isUser ? '你'
                      : m.status === 'failed' ? '失败'
                      : m.status === 'cancelled' ? '已取消'
                      : active ? '生成中' : '助手'}
                  </Tag>
                  {m.used_web_search && (
                    <Tag
                      color={
                        m.search_status === 'sources_returned' ? 'green'
                          : m.search_status === 'skipped_lookup' ? 'default'
                          : 'orange'
                      }
                      style={{ fontSize: 10 }}
                    >
                      {SEARCH_LABEL[m.search_status] || '已请求检索'}
                    </Tag>
                  )}
                  {m.context_compressed && <Tag style={{ fontSize: 10 }}>历史已压缩</Tag>}
                </Space>
                {m.content ? (
                  <div style={{ fontSize: 12, lineHeight: 1.7 }}>
                    <ReactMarkdown remarkPlugins={[remarkGfm]} components={mdComponents}>
                      {m.content}
                    </ReactMarkdown>
                  </div>
                ) : active ? (
                  <Text type="secondary" style={{ fontSize: 12 }}>正在汇总持仓并生成…</Text>
                ) : null}
                {m.error_message && (
                  <Alert
                    type={m.status === 'cancelled' ? 'warning' : 'error'}
                    showIcon
                    style={{ marginTop: 6, fontSize: 11 }}
                    message={m.error_message}
                  />
                )}
                {m.data_as_of && (
                  <div style={{ fontSize: 10, color: '#999', marginTop: 4 }}>
                    数据时点：{m.data_as_of}
                  </div>
                )}
                {sources.length > 0 && (
                  <div style={{ marginTop: 4, fontSize: 10 }}>
                    <Text strong style={{ fontSize: 10 }}>来源：</Text>
                    {sources.map((s, i) => (
                      <a
                        key={i}
                        href={s.url}
                        target="_blank"
                        rel="noreferrer"
                        style={{ marginLeft: 6 }}
                        title={s.date ? `${s.title || s.url}（${s.date}）` : (s.title || s.url)}
                      >
                        {s.title || s.url}
                      </a>
                    ))}
                  </div>
                )}
                {active && (
                  <Button
                    size="small"
                    danger
                    icon={<StopOutlined />}
                    style={{ marginTop: 6 }}
                    onClick={() => stop(m.id)}
                  >
                    停止
                  </Button>
                )}
                {m.status === 'failed' && !m.provider_response_id && (
                  <Button
                    size="small"
                    style={{ marginTop: 6 }}
                    onClick={() => send(lastUserQuestion())}
                  >
                    重试上一问题
                  </Button>
                )}
              </div>
            </div>
          )
        })}
      </div>

      <TextArea
        rows={2}
        value={input}
        disabled={hasActive || !configured}
        onChange={(e) => setInput(e.target.value)}
        placeholder="例：我的 META 总持仓多少股？按当前价总浮盈多少？"
        onPressEnter={(e) => {
          if (!e.shiftKey) {
            e.preventDefault()
            send()
          }
        }}
      />
      <div style={{
        display: 'flex', justifyContent: 'space-between', alignItems: 'center',
        marginTop: 6, gap: 8, flexWrap: 'wrap',
      }}>
        <Text type="secondary" style={{ fontSize: 10 }}>
          数字由后端汇总；行情刷新失败时会标注时间；纯持仓查询不联网。
        </Text>
        <Button
          type="primary"
          size="small"
          icon={<SendOutlined />}
          loading={sending}
          disabled={!input.trim() || hasActive || !configured}
          onClick={() => send()}
        >
          发送
        </Button>
      </div>
    </Card>
  )
}