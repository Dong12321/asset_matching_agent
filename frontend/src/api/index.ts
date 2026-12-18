const API_BASE = '/api/v1'

function getToken(): string | null {
  return localStorage.getItem('ama_token')
}

export function authHeaders(): HeadersInit {
  const token = getToken()
  return token ? { Authorization: `Bearer ${token}` } : {}
}

/** 固定 Token 鉴权头 — 打标接口专用 */
export function taggingHeaders(): HeadersInit {
  const token = import.meta.env.VITE_TAGGING_TOKEN || 'fixed-tagging-token-change-me'
  return { Authorization: `Bearer ${token}` }
}

/** 401 全局拦截：JWT token 过期时自动清除登录态并跳转登录页 */
function handleUnauthorized() {
  localStorage.removeItem('ama_token')
  localStorage.removeItem('ama_user')
  if (window.location.pathname !== '/login') {
    window.location.href = '/login'
  }
}

/** 封装 fetch，自动处理 401 */
export async function authFetch(url: string, init?: RequestInit): Promise<Response> {
  const res = await fetch(url, init)
  if (res.status === 401) {
    handleUnauthorized()
    throw new Error('登录已过期，请重新登录')
  }
  return res
}

// ===== 用户鉴权 =====

export interface LoginRequest {
  username: string
  password: string
}

export interface RegisterRequest {
  username: string
  password: string
}

export interface UserInfo {
  id: string
  username: string
  is_admin: boolean
  created_at: string
  updated_at: string
}

export interface AuthResponse {
  code: number
  data: {
    token: string
    user: UserInfo
  }
  message?: string
}

export async function login(data: LoginRequest): Promise<AuthResponse> {
  const res = await fetch(`${API_BASE}/users/login`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(data),
  })
  return res.json()
}

export async function register(data: RegisterRequest): Promise<AuthResponse> {
  const res = await fetch(`${API_BASE}/users/register`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(data),
  })
  return res.json()
}

export async function getCurrentUser(): Promise<{ code: number; data: { user: UserInfo } }> {
  const res = await authFetch(`${API_BASE}/users/me`, { headers: authHeaders() })
  return res.json()
}

// ===== 会话 =====

export interface ConversationInfo {
  id: string
  title: string
  created_at: string
  updated_at: string
}

export interface MessageInfo {
  id: string
  conversation_id: string
  role: string
  content: string
  images?: string[]
  steps: StepInfo[]
  references: ReferenceInfo[]
  created_at: string
}

export interface StepInfo {
  type: string
  tool_name?: string
  tool_args?: Record<string, unknown>
  tool_result?: Record<string, unknown>
  round?: number
}

export interface ReferenceInfo {
  doc_name: string
  section: string
  relevance: string
}

export interface AgentEvent {
  type: string
  data?: Record<string, unknown>
  delta?: string
  message?: string
  content?: string
  tool_name?: string
  result?: Record<string, any>
}

export async function listConversations(): Promise<ConversationInfo[]> {
  const res = await authFetch(`${API_BASE}/chat/conversations`, { headers: authHeaders() })
  if (!res.ok) throw new Error(`Failed to list conversations: ${res.status}`)
  const json = await res.json()
  return json.data ?? json
}

export async function createConversation(title = '新对话'): Promise<ConversationInfo> {
  const res = await authFetch(`${API_BASE}/chat/conversations`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json', ...authHeaders() },
    body: JSON.stringify({ title }),
  })
  if (!res.ok) throw new Error(`Failed to create conversation: ${res.status}`)
  const json = await res.json()
  return json.data ?? json
}

export async function deleteConversation(id: string): Promise<void> {
  const res = await authFetch(`${API_BASE}/chat/conversations/${id}`, {
    method: 'DELETE',
    headers: authHeaders(),
  })
  if (!res.ok) throw new Error(`Failed to delete conversation: ${res.status}`)
}

export async function getMessages(conversationId: string): Promise<MessageInfo[]> {
  const res = await authFetch(`${API_BASE}/chat/conversations/${conversationId}/messages`, {
    headers: authHeaders(),
  })
  if (!res.ok) throw new Error(`Failed to get messages: ${res.status}`)
  const json = await res.json()
  return json.data ?? json
}

export interface ChatParams {
  query: string
  conversation_id?: string
  conversation_history: { role: string; content: string }[]
  max_rounds?: number
  signal?: AbortSignal
}

export async function* streamChat(params: ChatParams): AsyncGenerator<AgentEvent> {
  const res = await authFetch(`${API_BASE}/chat/conversations/${params.conversation_id}/messages`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json', ...authHeaders() },
    body: JSON.stringify({ content: params.query }),
    signal: params.signal,
  })

  if (!res.ok || !res.body) {
    if (res.status === 401) return // 已由 authFetch 处理
    throw new Error(`Chat request failed: ${res.status}`)
  }

  const reader = res.body.getReader()
  const decoder = new TextDecoder()
  let buffer = ''

  while (true) {
    const { done, value } = await reader.read()
    if (done) break

    buffer += decoder.decode(value, { stream: true })
    const lines = buffer.split('\n')
    buffer = lines.pop() || ''

    for (const line of lines) {
      const trimmed = line.trim()
      if (!trimmed || !trimmed.startsWith('data: ')) continue
      const data = trimmed.slice(6)
      if (data === '[DONE]') return

      try {
        const event = JSON.parse(data)
        yield event as AgentEvent
      } catch {
        // skip malformed
      }
    }
  }
}

// ===== 模型配置 =====

export interface ModelOption {
  id: string
  name: string
  params: string
  description: string
}

export interface ModelConfig {
  model: string
  temperature: number
  max_tokens: number
  configured?: boolean
  provider?: string
  base_url?: string
  read_only?: boolean
}

export interface ModelsResponse {
  models: ModelOption[]
  current: ModelConfig
}

export async function getModels(): Promise<ModelsResponse> {
  const res = await authFetch(`${API_BASE}/chat/models`, { headers: authHeaders() })
  if (!res.ok) throw new Error(`Failed to get models: ${res.status}`)
  const json = await res.json()
  return json.data ?? json
}

export async function updateModelConfig(config: Partial<ModelConfig>): Promise<ModelConfig> {
  const res = await authFetch(`${API_BASE}/chat/models/config`, {
    method: 'PUT',
    headers: { 'Content-Type': 'application/json', ...authHeaders() },
    body: JSON.stringify(config),
  })
  if (!res.ok) throw new Error(`Failed to update model config: ${res.status}`)
  const json = await res.json()
  return json.data ?? json
}

// ===== 打标（使用固定 Token 鉴权，不走 JWT）=====

export interface TaggingBatchRequest {
  modelIDList: string[]
}

export interface TaggingTaskInfo {
  task_id: string
  status: string
  total: number
  completed: number
  failed: number
}

export async function submitBatchTagging(data: TaggingBatchRequest): Promise<TaggingTaskInfo> {
  const res = await fetch(`${API_BASE}/tagging/batch`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json', ...taggingHeaders() },
    body: JSON.stringify(data),
  })
  if (!res.ok) throw new Error(`Failed to submit tagging: ${res.status}`)
  const json = await res.json()
  return json.data ?? json
}

export async function getTaggingTask(taskId: string): Promise<TaggingTaskInfo> {
  const res = await fetch(`${API_BASE}/tagging/task/${taskId}`, { headers: taggingHeaders() })
  if (!res.ok) throw new Error(`Failed to get tagging task: ${res.status}`)
  const json = await res.json()
  return json.data ?? json
}

// ===== 向量检索 =====

export interface VectorSearchRequest {
  query: string
  limit?: number
}

export interface VectorSearchResult {
  model_id: string
  score: number
  payload: Record<string, unknown>
}

export async function vectorSearch(data: VectorSearchRequest): Promise<VectorSearchResult[]> {
  const res = await authFetch(`${API_BASE}/vector/search`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json', ...authHeaders() },
    body: JSON.stringify(data),
  })
  if (!res.ok) throw new Error(`Failed to search: ${res.status}`)
  const json = await res.json()
  return json.data ?? json
}

// ===== 图片会话 =====

import type { PendingImage } from '../components/ChatInput'

export interface ChatWithImagesParams {
  conversation_id: string
  content: string
  images: PendingImage[]
  signal?: AbortSignal | null
}

export async function* streamChatWithImages(params: ChatWithImagesParams): AsyncGenerator<{ type: string; delta?: string; message?: string; content?: string }> {
  const formData = new FormData()
  formData.append('content', params.content)
  for (const img of params.images) {
    formData.append('images', img.file)
  }

  const res = await authFetch(`${API_BASE}/chat/conversations/${params.conversation_id}/messages-with-image`, {
    method: 'POST',
    headers: authHeaders(),
    body: formData,
    signal: params.signal || undefined,
  })

  if (!res.ok || !res.body) {
    if (res.status === 401) return
    throw new Error(`Chat with images failed: ${res.status}`)
  }

  const reader = res.body.getReader()
  const decoder = new TextDecoder()
  let buffer = ''

  while (true) {
    const { done, value } = await reader.read()
    if (done) break

    buffer += decoder.decode(value, { stream: true })
    const lines = buffer.split('\n')
    buffer = lines.pop() || ''

    for (const line of lines) {
      const trimmed = line.trim()
      if (!trimmed || !trimmed.startsWith('data: ')) continue
      const data = trimmed.slice(6)
      if (data === '[DONE]') return

      try {
        const event = JSON.parse(data)
        yield event
      } catch {
        // skip malformed
      }
    }
  }
}
