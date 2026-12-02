import axios from 'axios'

// 同源 /api，由 Vite 代理到后端；上云后前后端同域也无需改
const client = axios.create({ baseURL: '/api', timeout: 300000 })

// ---- 登录态（token 存 localStorage）----
const TOKEN_KEY = 'token'
const USER_KEY = 'user'

export const getToken = () => localStorage.getItem(TOKEN_KEY)
export const getStoredUser = () => {
  try {
    return JSON.parse(localStorage.getItem(USER_KEY) || 'null')
  } catch {
    return null
  }
}
const saveAuth = ({ access_token, user }) => {
  localStorage.setItem(TOKEN_KEY, access_token)
  localStorage.setItem(USER_KEY, JSON.stringify(user))
  return user
}
export const clearAuth = () => {
  localStorage.removeItem(TOKEN_KEY)
  localStorage.removeItem(USER_KEY)
  loginRefreshToken = null
  loginRefreshPromise = null
}

// One refresh per authenticated browser session, shared across pages and StrictMode effects.
let loginRefreshToken = null
let loginRefreshPromise = null
export const ensureLoginRefresh = () => {
  const token = getToken()
  if (!token) return Promise.resolve(null)
  if (loginRefreshToken !== token || !loginRefreshPromise) {
    loginRefreshToken = token
    loginRefreshPromise = client.post('/automation/run-now', null, { params: { reason: 'login' } })
      .then((r) => r.data)
  }
  return loginRefreshPromise
}

export const getDailyPnl = (params = {}) => client.get('/snapshots/daily-pnl', { params }).then((r) => r.data)
export const getDailyPnlDetail = (day, params = {}) =>
  client.get(`/snapshots/daily-pnl/${day}`, { params }).then((r) => r.data)

// 每个请求自动带上 Bearer token
client.interceptors.request.use((cfg) => {
  const t = getToken()
  if (t) cfg.headers.Authorization = `Bearer ${t}`
  return cfg
})

// 401（未登录/过期）→ 清登录态并通知 App 跳登录页
client.interceptors.response.use(
  (r) => r,
  (err) => {
    if (err.response?.status === 401) {
      clearAuth()
      window.dispatchEvent(new Event('auth:logout'))
    }
    return Promise.reject(err)
  },
)

// ---- 认证 ----
export const register = (data) =>
  client.post('/auth/register', data).then((r) => {
    const user = saveAuth(r.data)
    if (r.data.dev_verification_url) user.dev_verification_url = r.data.dev_verification_url
    return user
  })
export const login = (data) =>
  client.post('/auth/login', data).then((r) => saveAuth(r.data))
export const logout = () => clearAuth()
export const changePassword = (data) =>
  client.post('/auth/change-password', data).then((r) => r.data)
export const getMe = () =>
  client.get('/auth/me').then((r) => r.data)
export const resendVerification = () =>
  client.post('/auth/resend-verification').then((r) => r.data)
export const verifyEmail = (token) =>
  client.post('/auth/verify-email', { token }).then((r) => r.data)
export const changeEmail = (data) =>
  client.post('/auth/change-email', data).then((r) => r.data)
export const forgotPassword = (email) =>
  client.post('/auth/forgot-password', { email }).then((r) => r.data)
export const resetPassword = (token, new_password) =>
  client.post('/auth/reset-password', { token, new_password }).then((r) => r.data)
export const listSecurityQuestions = () =>
  client.get('/auth/security-questions').then((r) => r.data)
export const getRecoveryQuestion = (username) =>
  client.post('/auth/recovery-question', { username }).then((r) => r.data)
export const resetPasswordBySecurityQuestion = (data) =>
  client.post('/auth/reset-password-by-security-question', data).then((r) => r.data)
export const setSecurityQuestion = (data) =>
  client.post('/auth/set-security-question', data).then((r) => r.data)

// ---- 平台 ----
export const listPlatforms = () => client.get('/platforms').then((r) => r.data)
export const createPlatform = (data) => client.post('/platforms', data).then((r) => r.data)
export const updatePlatform = (id, data) => client.put(`/platforms/${id}`, data).then((r) => r.data)
export const deletePlatform = (id) => client.delete(`/platforms/${id}`).then((r) => r.data)

// ---- 资产 ----
export const listHoldings = (params) => client.get('/holdings', { params }).then((r) => r.data)
export const createHolding = (data) => client.post('/holdings', data).then((r) => r.data)
export const updateHolding = (id, data) => client.put(`/holdings/${id}`, data).then((r) => r.data)
export const deleteHolding = (id) => client.delete(`/holdings/${id}`).then((r) => r.data)
export const refreshPrices = () => client.post('/holdings/refresh-prices').then((r) => r.data)

// ---- 现金 ----
export const listCash = (params) => client.get('/cash', { params }).then((r) => r.data)
export const getCashLedger = (platformId, currency) =>
  client.get('/cash/ledger', { params: { platform_id: platformId, currency } }).then((r) => r.data)

// ---- 汇率 ----
export const getRate = () => client.get('/fx/rate').then((r) => r.data)
export const refreshRate = () => client.post('/fx/refresh').then((r) => r.data)

// ---- 汇总 ----
export const getSummary = (currency) =>
  client.get('/summary', { params: { currency } }).then((r) => r.data)

// ---- 投资笔记 ----
export const listNotes = (params) => client.get('/notes', { params }).then((r) => r.data)
export const createNote = (data) => client.post('/notes', data).then((r) => r.data)
export const updateNote = (id, data) => client.put(`/notes/${id}`, data).then((r) => r.data)
export const deleteNote = (id) => client.delete(`/notes/${id}`).then((r) => r.data)

// ---- 净值走势 ----
export const getSnapshots = (params = {}) =>
  client.get('/snapshots', { params }).then((r) => r.data)
export const getBenchmarks = (params = {}) =>
  client.get('/snapshots/benchmarks', { params }).then((r) => r.data)

// ---- 全账户 AI 分析摘要 ----
export const getPortfolioSummary = () =>
  client.get('/research/portfolio-summary').then((r) => r.data)

// ---- 全账户 AI 问答 ----
export const getPortfolioChatStatus = () =>
  client.get('/portfolio-chat/status').then((r) => r.data)
export const listPortfolioChatMessages = () =>
  client.get('/portfolio-chat/messages').then((r) => r.data)
export const createPortfolioChatMessage = (data) =>
  client.post('/portfolio-chat/messages', data).then((r) => r.data)
export const cancelPortfolioChatMessage = (id) =>
  client.post(`/portfolio-chat/messages/${id}/cancel`).then((r) => r.data)
export const clearPortfolioChatMessages = () =>
  client.delete('/portfolio-chat/messages').then((r) => r.data)

// ---- 交易记录 ----
// 保存成功后再刷新行情；行情失败不能让用户误以为保存失败而重复录入。
const withTransactionRefresh = async (request) => {
  const response = await request
  try {
    const result = await refreshPrices()
    if (result.results?.some((r) => r.status === 'error' || r.status === 'not_found')) {
      window.dispatchEvent(new Event('quotes:refresh-failed'))
    }
  } catch {
    window.dispatchEvent(new Event('quotes:refresh-failed'))
  }
  return response.data
}

export const listTransactions = (params) =>
  client.get('/transactions', { params }).then((r) => r.data)
export const createTransaction = (data) => withTransactionRefresh(client.post('/transactions', data))
export const updateTransaction = (id, data) => withTransactionRefresh(client.put(`/transactions/${id}`, data))
export const deleteTransaction = (id) => withTransactionRefresh(client.delete(`/transactions/${id}`))
// ---- 旧版 CSV 导入（保留兼容）----
export const previewTransactionImport = (file) => {
  const fd = new FormData()
  fd.append('file', file)
  return client.post('/transactions/import/preview', fd).then((r) => r.data)
}
export const commitTransactionImport = (file) => {
  const fd = new FormData()
  fd.append('file', file)
  return withTransactionRefresh(client.post('/transactions/import/commit', fd))
}

// ---- 新版导入系统（Phase 1）----
export const previewImport = (file, { platform_id, broker_type, mapping }) => {
  const fd = new FormData()
  fd.append('file', file)
  if (platform_id != null) fd.append('platform_id', platform_id)
  fd.append('broker_type', broker_type || 'futu')
  if (mapping) fd.append('mapping', JSON.stringify(mapping))
  return client.post('/imports/preview', fd).then((r) => r.data)
}
export const commitImport = (importSessionId, { selected_rows, edited_rows }) => {
  const fd = new FormData()
  if (selected_rows) fd.append('selected_rows', selected_rows)
  if (edited_rows) fd.append('edited_rows', JSON.stringify(edited_rows))
  return withTransactionRefresh(client.post(`/imports/${importSessionId}/commit`, fd))
}
export const getImportReconciliation = (importSessionId) =>
  client.get(`/imports/${importSessionId}/reconciliation`).then((r) => r.data)
export const listImports = () =>
  client.get('/imports').then((r) => r.data)
export const getImportDetail = (importSessionId) =>
  client.get(`/imports/${importSessionId}`).then((r) => r.data)
export const getDataStatus = () =>
  client.get('/summary/data-status').then((r) => r.data)

// ---- 备份 ----
export const exportBackup = () => client.get('/backup').then((r) => r.data)
export const importBackup = (payload) => client.post('/backup/import', payload).then((r) => r.data)

// ---- 投研工作台 ----
export const listResearchTemplates = () => client.get('/research/templates').then((r) => r.data)
export const listResearchReports = (params) => client.get('/research/reports', { params }).then((r) => r.data)
export const getResearchReport = (id) => client.get(`/research/reports/${id}`).then((r) => r.data)
export const deleteResearchReport = (id) => client.delete(`/research/reports/${id}`).then((r) => r.data)
// AI 投研任务（直接调用 AI，无需手动复制 prompt）
export const createResearchRun = (data) => client.post('/research/runs', data).then((r) => r.data)
export const previewResearchRun = (data) => client.post('/research/preview', data).then((r) => r.data)
export const refreshResearchRun = (id) => client.post(`/research/runs/${id}/refresh`).then((r) => r.data)
export const cancelResearchReport = (id) => client.post(`/research/reports/${id}/cancel`).then((r) => r.data)
export const updateResearchRun = (id, data) => client.post(`/research/reports/${id}/update`, data).then((r) => r.data)
export const listResearchVersions = (id) => client.get(`/research/reports/${id}/versions`).then((r) => r.data)
export const listResearchEvents = (id) => client.get(`/research/reports/${id}/events`).then((r) => r.data)
export const generateTrackingNotes = (reportId, data) =>
  client.post(`/research/reports/${reportId}/tracking-notes`, data).then((r) => r.data)
export const listTrackingCandidates = (reportId) =>
  client.get(`/research/reports/${reportId}/tracking-candidates`).then((r) => r.data)
export const listResearchMessages = (reportId) =>
  client.get(`/research/reports/${reportId}/messages`).then((r) => r.data)
export const createResearchMessage = (reportId, data) =>
  client.post(`/research/reports/${reportId}/messages`, data).then((r) => r.data)
export const cancelResearchMessage = (reportId, messageId) =>
  client.post(`/research/reports/${reportId}/messages/${messageId}/cancel`).then((r) => r.data)
export const getResearchPreferences = () =>
  client.get('/research/preferences').then((r) => r.data)
export const saveResearchPreferences = (data) =>
  client.put('/research/preferences', data).then((r) => r.data)

// ---- 持仓研究摘要 ----
export const getHoldingResearchBrief = (holdingId) =>
  client.get(`/holdings/${holdingId}/research-brief`).then((r) => r.data)

// ---- AI Key 管理（BYOK）----
export const listAIKeys = () => client.get('/settings/ai-keys').then((r) => r.data)
export const saveAIKey = (data) => client.post('/settings/ai-keys', data).then((r) => r.data)
export const updateAIKey = (id, data) => client.put(`/settings/ai-keys/${id}`, data).then((r) => r.data)
export const deleteAIKey = (id) => client.delete(`/settings/ai-keys/${id}`).then((r) => r.data)
export const testAIKey = (data) => client.post('/settings/ai-keys/test', data).then((r) => r.data)

// ---- 自动化任务 ----
export const getAutomationStatus = () => client.get('/automation/status').then((r) => r.data)
export const runNow = () => client.post('/automation/run-now').then((r) => r.data)
export const listAutomationRuns = () => client.get('/automation/runs').then((r) => r.data)


export default client
