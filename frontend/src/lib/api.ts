import type { ApiErrorBody, HealthResponse, MeResponse } from '../types'
import { supabase } from './supabase'

export const API_URL = (import.meta.env.VITE_API_URL ?? 'http://localhost:8000').replace(/\/$/, '')

export class ApiError extends Error {
  readonly status: number
  readonly code: string
  readonly requestId?: string

  constructor(status: number, code: string, message: string, requestId?: string) {
    super(message)
    this.name = 'ApiError'
    this.status = status
    this.code = code
    this.requestId = requestId
  }
}

async function accessToken(): Promise<string | null> {
  // supabase-js refreshes an expired token here before returning it.
  const { data } = await supabase.auth.getSession()
  return data.session?.access_token ?? null
}

async function send(path: string, init: RequestInit): Promise<Response> {
  const headers = new Headers(init.headers)
  const token = await accessToken()
  if (token) headers.set('Authorization', `Bearer ${token}`)
  try {
    return await fetch(`${API_URL}${path}`, { ...init, headers })
  } catch {
    throw new ApiError(0, 'network_error', 'Cannot reach the server. Is the backend running?')
  }
}

async function toApiError(res: Response): Promise<ApiError> {
  try {
    const body = (await res.json()) as Partial<ApiErrorBody>
    if (body.error) {
      return new ApiError(res.status, body.error.code, body.error.message, body.error.request_id)
    }
  } catch {
    // non-JSON error body
  }
  return new ApiError(res.status, 'http_error', `Request failed (${res.status})`)
}

/** Fetch JSON from the FastAPI backend with the user's Supabase access token attached. */
export async function apiFetch<T>(path: string, init: RequestInit = {}): Promise<T> {
  let res = await send(path, init)

  // One retry with a freshly refreshed token if the backend says it expired.
  if (res.status === 401) {
    const body = (await res.clone().json().catch(() => null)) as Partial<ApiErrorBody> | null
    if (body?.error?.code === 'token_expired') {
      const { error } = await supabase.auth.refreshSession()
      if (!error) res = await send(path, init)
    }
  }

  if (!res.ok) throw await toApiError(res)
  if (res.status === 204) return undefined as T
  return (await res.json()) as T
}

export const getHealth = () => apiFetch<HealthResponse>('/health')
export const getMe = () => apiFetch<MeResponse>('/health/me')

export type WorkbookFile = {
  id: string
  filename: string
  size_bytes: number | null
  status: 'uploaded' | 'parsing' | 'embedding' | 'ready' | 'failed'
  error: string | null
  sheet_count: number | null
  created_at: string | null
}

export type Citation = {
  id: number
  file_id: string
  sheet: string | null
  chunk_type: string
  row_start: number | null
  row_end: number | null
}

export type ChatMessage = {
  id?: string
  role: 'user' | 'assistant'
  content: string
  citations?: Citation[] | null
  created_at?: string
}

export type Conversation = {
  id: string
  title: string | null
  file_ids: string[]
  created_at: string
  updated_at: string
}

export type ConversationDetail = Conversation & { messages: ChatMessage[] }

export type ChatModel = { id: string; name: string }

export const listChatModels = () => apiFetch<{ models: ChatModel[] }>('/api/chat/models')

export const listFiles = () => apiFetch<WorkbookFile[]>('/api/files')

export function uploadWorkbook(file: File) {
  const form = new FormData()
  form.append('file', file)
  return apiFetch<WorkbookFile>('/api/files', { method: 'POST', body: form })
}

export const deleteFile = (id: string) =>
  apiFetch<void>(`/api/files/${encodeURIComponent(id)}`, { method: 'DELETE' })

export function askQuestion(
  question: string,
  file_ids: string[],
  conversation_id?: string,
  model_id?: string,
) {
  return apiFetch<{ conversation_id: string; answer: string; citations: Citation[] }>(
    '/api/chat/ask',
    {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ question, file_ids, conversation_id, model_id }),
    },
  )
}

export const listConversations = () => apiFetch<Conversation[]>('/api/conversations')

export const getConversation = (id: string) =>
  apiFetch<ConversationDetail>(`/api/conversations/${encodeURIComponent(id)}`)

export const deleteConversation = (id: string) =>
  apiFetch<void>(`/api/conversations/${encodeURIComponent(id)}`, { method: 'DELETE' })
