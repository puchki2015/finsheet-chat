import { useCallback, useEffect, useMemo, useState, type FormEvent } from 'react'

import { useAuth } from '../hooks/useAuth'
import {
  ApiError,
  askQuestion,
  deleteConversation,
  deleteFile,
  getConversation,
  getMe,
  listChatModels,
  listConversations,
  listFiles,
  uploadWorkbook,
  type ChatModel,
  type ChatMessage,
  type Conversation,
  type WorkbookFile,
} from '../lib/api'
import type { MeResponse } from '../types'

type Check =
  | { state: 'loading' }
  | { state: 'ok'; me: MeResponse }
  | { state: 'error'; message: string; code: string }

function errorMessage(error: unknown) {
  if (error instanceof ApiError) return error.message
  return error instanceof Error ? error.message : 'Something went wrong'
}

function fileStatusStyle(status: WorkbookFile['status']) {
  if (status === 'ready') return 'bg-emerald-100 text-emerald-800 dark:bg-emerald-950 dark:text-emerald-300'
  if (status === 'failed') return 'bg-rose-100 text-rose-800 dark:bg-rose-950 dark:text-rose-300'
  if (status === 'embedding') return 'bg-violet-100 text-violet-800 dark:bg-violet-950 dark:text-violet-300'
  if (status === 'parsing') return 'bg-amber-100 text-amber-800 dark:bg-amber-950 dark:text-amber-300'
  return 'bg-sky-100 text-sky-800 dark:bg-sky-950 dark:text-sky-300'
}

export default function Dashboard() {
  const { user, signOut } = useAuth()
  const [check, setCheck] = useState<Check>({ state: 'loading' })
  const [files, setFiles] = useState<WorkbookFile[]>([])
  const [conversations, setConversations] = useState<Conversation[]>([])
  const [selectedFiles, setSelectedFiles] = useState<string[]>([])
  const [activeConversation, setActiveConversation] = useState<string>()
  const [messages, setMessages] = useState<ChatMessage[]>([])
  const [question, setQuestion] = useState('')
  const [chatModels, setChatModels] = useState<ChatModel[]>([])
  const [selectedModel, setSelectedModel] = useState('gpt-4o-mini')
  const [uploadFiles, setUploadFiles] = useState<File[]>([])
  const [uploadNotice, setUploadNotice] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)
  const [notice, setNotice] = useState<string | null>(null)
  const [signOutError, setSignOutError] = useState<string | null>(null)

  const runCheck = useCallback(async () => {
    setCheck({ state: 'loading' })
    try {
      setCheck({ state: 'ok', me: await getMe() })
    } catch (error) {
      setCheck({
        state: 'error',
        message: errorMessage(error),
        code: error instanceof ApiError ? error.code : 'unknown',
      })
    }
  }, [])

  const refreshData = useCallback(async () => {
    try {
      const [nextFiles, nextConversations] = await Promise.all([listFiles(), listConversations()])
      setFiles(nextFiles)
      setConversations(nextConversations)
    } catch (error) {
      setNotice(errorMessage(error))
    }
  }, [])

  useEffect(() => {
    void runCheck()
    void refreshData()
    const timer = window.setInterval(() => void refreshData(), 3000)
    return () => window.clearInterval(timer)
  }, [runCheck, refreshData])

  useEffect(() => {
    if (!user?.id) return
    const preferenceKey = `finsheet-chat-model:${user.id}`
    const savedModel = window.localStorage.getItem(preferenceKey)
    setChatModels([])
    void listChatModels()
      .then(({ models }) => {
        setChatModels(models)
        const preferred = models.find((model) => model.id === savedModel)?.id ?? models[0]?.id
        if (preferred) setSelectedModel(preferred)
      })
      .catch((error) => setNotice(errorMessage(error)))
  }, [user?.id])

  const handleModelChange = (modelId: string) => {
    setSelectedModel(modelId)
    if (user?.id) window.localStorage.setItem(`finsheet-chat-model:${user.id}`, modelId)
  }

  const readyFiles = useMemo(() => files.filter((file) => file.status === 'ready'), [files])

  const handleUpload = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault()
    const input = event.currentTarget.elements.namedItem('workbook') as HTMLInputElement
    const chosen = uploadFiles
    if (!chosen.length) {
      setUploadNotice('Choose an .xlsx workbook above first.')
      return
    }
    setBusy(true)
    setUploadNotice('Uploading workbook…')
    try {
      for (const file of chosen) await uploadWorkbook(file)
      input.value = ''
      setUploadFiles([])
      setUploadNotice(`${chosen.length === 1 ? 'Workbook' : 'Workbooks'} uploaded. Processing…`)
      await refreshData()
    } catch (error) {
      setUploadNotice(`Upload failed: ${errorMessage(error)}`)
    } finally {
      setBusy(false)
    }
  }

  const toggleFile = (id: string) => {
    setSelectedFiles((current) =>
      current.includes(id) ? current.filter((item) => item !== id) : [...current, id],
    )
  }

  const handleAsk = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault()
    const prompt = question.trim()
    if (!prompt || !selectedFiles.length || busy) return
    setBusy(true)
    setNotice(null)
    setQuestion('')
    setMessages((current) => [...current, { role: 'user', content: prompt }])
    try {
      const response = await askQuestion(prompt, selectedFiles, activeConversation, selectedModel)
      setActiveConversation(response.conversation_id)
      setMessages((current) => [
        ...current,
        { role: 'assistant', content: response.answer, citations: response.citations },
      ])
      await refreshData()
    } catch (error) {
      setNotice(errorMessage(error))
    } finally {
      setBusy(false)
    }
  }

  const openConversation = async (id: string) => {
    setBusy(true)
    setNotice(null)
    try {
      const detail = await getConversation(id)
      setActiveConversation(id)
      setMessages(detail.messages)
      setSelectedFiles(detail.file_ids.filter((fileId) => readyFiles.some((file) => file.id === fileId)))
    } catch (error) {
      setNotice(errorMessage(error))
    } finally {
      setBusy(false)
    }
  }

  const newConversation = () => {
    setActiveConversation(undefined)
    setMessages([])
    setNotice(null)
  }

  const removeFile = async (file: WorkbookFile) => {
    if (!window.confirm(`Delete ${file.filename}?`)) return
    try {
      await deleteFile(file.id)
      setFiles((current) => current.filter((item) => item.id !== file.id))
      setSelectedFiles((current) => current.filter((item) => item !== file.id))
    } catch (error) {
      setNotice(errorMessage(error))
    }
  }

  const removeConversation = async (id: string) => {
    try {
      await deleteConversation(id)
      setConversations((current) => current.filter((item) => item.id !== id))
      if (activeConversation === id) newConversation()
    } catch (error) {
      setNotice(errorMessage(error))
    }
  }

  const handleSignOut = async () => {
    setSignOutError(null)
    try {
      await signOut()
    } catch (error) {
      setSignOutError(errorMessage(error))
    }
  }

  return (
    <div className="dashboard-canvas">
      <header className="sticky top-0 z-10 border-b border-white/70 bg-white/75 shadow-sm shadow-indigo-950/5 backdrop-blur-xl dark:border-slate-800/80 dark:bg-slate-950/70">
        <div className="mx-auto flex max-w-7xl items-center justify-between px-4 py-3">
          <div className="flex items-center gap-3">
            <div className="flex h-9 w-9 items-center justify-center rounded-xl bg-gradient-to-br from-violet-600 via-fuchsia-600 to-orange-400 text-sm font-black text-white shadow-lg shadow-fuchsia-500/25">F</div>
            <span className="font-semibold">FinSheet Chat</span>
          </div>
          <div className="flex items-center gap-3">
            <span className="hidden text-sm text-slate-500 sm:inline dark:text-slate-400">{user?.email}</span>
            <button type="button" className="btn-secondary" onClick={handleSignOut}>Sign out</button>
          </div>
        </div>
      </header>

      <main className="mx-auto max-w-7xl px-4 py-7 sm:py-10">
        <div className="mb-7 flex flex-col justify-between gap-5 sm:flex-row sm:items-end">
          <div>
            <span className="inline-flex items-center gap-2 rounded-full border border-violet-200 bg-white/70 px-3 py-1 text-xs font-semibold uppercase tracking-[0.16em] text-violet-700 shadow-sm dark:border-violet-900 dark:bg-slate-900/70 dark:text-violet-300">
              <span className="h-2 w-2 rounded-full bg-gradient-to-r from-fuchsia-500 to-cyan-400" />
              Your AI workbook studio
            </span>
            <h1 className="mt-4 font-display text-3xl font-bold tracking-tight text-slate-900 sm:text-4xl dark:text-white">
              Big picture, <span className="bg-gradient-to-r from-violet-600 via-fuchsia-600 to-cyan-600 bg-clip-text text-transparent">meet your numbers.</span>
            </h1>
            <p className="mt-2 max-w-2xl text-sm text-slate-600 sm:text-base dark:text-slate-400">
              Bring your spreadsheets together and explore what the numbers are saying.
            </p>
          </div>
          <img
            className="mx-auto -my-8 w-full max-w-[250px] drop-shadow-xl sm:mx-0 sm:-my-12 sm:max-w-[310px] lg:max-w-[360px]"
            src="/workbook-hero.svg"
            alt="Colorful spreadsheet cards becoming a chart"
          />
        </div>

        <div className="grid gap-5 lg:grid-cols-[320px,1fr]">
        <aside className="space-y-5">
          <section className="card overflow-hidden border-white/80 bg-gradient-to-br from-violet-50/90 via-white/90 to-cyan-50/80 p-5 shadow-xl shadow-indigo-950/5 backdrop-blur dark:border-slate-700/80 dark:from-violet-950/45 dark:via-slate-900/90 dark:to-cyan-950/30" aria-labelledby="workbooks-heading">
            <div className="mb-3 flex items-center justify-between">
              <div className="flex items-center gap-3">
                <span className="flex h-10 w-10 items-center justify-center rounded-xl bg-gradient-to-br from-violet-600 to-indigo-600 text-white shadow-md shadow-indigo-500/20">▤</span>
                <div><h2 id="workbooks-heading" className="font-semibold">Your workbooks</h2><p className="text-xs text-slate-500">Upload .xlsx files to begin</p></div>
              </div>
              <span className="rounded-full bg-white/80 px-2.5 py-1 text-xs font-semibold text-slate-600 dark:bg-slate-800 dark:text-slate-300">{files.length}</span>
            </div>
            <form className="space-y-3" onSubmit={handleUpload}>
              <input
                className="block w-full cursor-pointer rounded-xl border border-dashed border-violet-300 bg-white/70 p-3 text-sm file:mr-3 file:cursor-pointer file:rounded-lg file:border-0 file:bg-violet-100 file:px-3 file:py-1.5 file:font-semibold file:text-violet-700 hover:border-violet-500 dark:border-violet-900 dark:bg-slate-950/50 dark:file:bg-violet-950 dark:file:text-violet-300"
                type="file"
                name="workbook"
                accept=".xlsx"
                multiple
                onChange={(event) => {
                  setUploadFiles(Array.from(event.currentTarget.files ?? []))
                  setUploadNotice(null)
                }}
              />
              {uploadFiles.length > 0 && (
                <p className="break-words text-xs text-slate-500">
                  Selected: {uploadFiles.map((file) => file.name).join(', ')}
                </p>
              )}
              <button className="btn-primary w-full" type="submit" disabled={busy}>
                {busy && uploadNotice?.startsWith('Uploading')
                  ? 'Uploading…'
                  : `Upload ${uploadFiles.length || ''} workbook${uploadFiles.length === 1 ? '' : 's'}`}
              </button>
              {uploadNotice && (
                <p role="status" className={`break-words text-sm ${uploadNotice.startsWith('Upload failed') ? 'text-red-600' : 'text-slate-600 dark:text-slate-300'}`}>
                  {uploadNotice}
                </p>
              )}
            </form>
            <ul className="mt-4 max-h-72 space-y-2 overflow-y-auto">
              {files.map((file) => (
                <li key={file.id} className={`rounded-xl border p-3 text-sm shadow-sm transition ${selectedFiles.includes(file.id) ? 'border-violet-300 bg-violet-50/80 dark:border-violet-800 dark:bg-violet-950/40' : 'border-white/80 bg-white/75 hover:border-cyan-200 dark:border-slate-700 dark:bg-slate-900/70 dark:hover:border-cyan-900'}`}>
                  <div className="flex items-start gap-2">
                    {file.status === 'ready' && (
                      <input
                        aria-label={`Use ${file.filename} in chat`}
                        type="checkbox"
                        checked={selectedFiles.includes(file.id)}
                        onChange={() => toggleFile(file.id)}
                      />
                    )}
                    <div className="min-w-0 flex-1">
                      <p className="break-words font-medium">{file.filename}</p>
                      <span className={`mt-1 inline-flex rounded-full px-2 py-0.5 text-[11px] font-semibold capitalize ${fileStatusStyle(file.status)}`}>{file.status}</span>
                      {file.sheet_count ? <span className="ml-2 text-xs text-slate-500">{file.sheet_count} sheets</span> : null}
                      {file.error && <p className="mt-1 break-words text-xs text-red-600">{file.error}</p>}
                    </div>
                    <button className="text-xs text-slate-500 hover:text-red-600" type="button" onClick={() => void removeFile(file)} aria-label={`Delete ${file.filename}`}>Delete</button>
                  </div>
                </li>
              ))}
              {!files.length && <li className="text-sm text-slate-500">Upload an .xlsx workbook to get started.</li>}
            </ul>
            {readyFiles.length > 0 && <p className="mt-2 text-xs text-slate-500">Select one or more ready workbooks before asking.</p>}
          </section>

          <section className="card border-white/80 bg-white/80 p-5 shadow-xl shadow-indigo-950/5 backdrop-blur dark:border-slate-700/80 dark:bg-slate-900/80" aria-labelledby="history-heading">
            <div className="mb-3 flex items-center justify-between">
              <h2 id="history-heading" className="font-semibold">Recent chats</h2>
              <button className="rounded-full bg-gradient-to-r from-fuchsia-100 to-violet-100 px-3 py-1.5 text-sm font-semibold text-violet-700 transition hover:from-fuchsia-200 hover:to-violet-200 dark:from-fuchsia-950 dark:to-violet-950 dark:text-violet-300" type="button" onClick={newConversation}>+ New chat</button>
            </div>
            <ul className="space-y-1">
              {conversations.map((item) => (
                <li className="flex items-center gap-2" key={item.id}>
                  <button className={`min-w-0 flex-1 truncate rounded-lg px-3 py-2 text-left text-sm transition ${activeConversation === item.id ? 'bg-violet-100 font-semibold text-violet-800 dark:bg-violet-950 dark:text-violet-200' : 'hover:bg-cyan-50 dark:hover:bg-slate-800'}`} type="button" onClick={() => void openConversation(item.id)}>{item.title || 'Workbook chat'}</button>
                  <button className="px-1 text-xs text-slate-400 hover:text-red-600" type="button" onClick={() => void removeConversation(item.id)} aria-label="Delete conversation">×</button>
                </li>
              ))}
              {!conversations.length && <li className="text-sm text-slate-500">Your conversations will appear here.</li>}
            </ul>
          </section>
        </aside>

        <section className="card flex min-h-[70vh] flex-col overflow-hidden border-white/80 bg-white/85 p-5 shadow-xl shadow-indigo-950/5 backdrop-blur dark:border-slate-700/80 dark:bg-slate-900/85" aria-labelledby="chat-heading">
          <div className="flex items-center justify-between border-b border-violet-100 pb-4 dark:border-slate-700">
            <div>
              <div className="flex items-center gap-2">
                <span className="flex h-9 w-9 items-center justify-center rounded-xl bg-gradient-to-br from-fuchsia-500 to-violet-600 text-white shadow-md shadow-fuchsia-500/20">✦</span>
                <h2 id="chat-heading" className="font-semibold">Ask your workbook</h2>
              </div>
              <p className="mt-1 text-xs text-slate-500">Answers use retrieved rows and exact workbook queries when possible.</p>
            </div>
            <div className="flex flex-wrap items-center gap-3">
              <label className="flex items-center gap-2 text-xs font-medium text-slate-600 dark:text-slate-300">
                <span>Answer model</span>
                <select
                  aria-label="Answer model"
                  className="rounded-lg border border-violet-200 bg-white px-2.5 py-1.5 text-sm font-semibold text-slate-800 shadow-sm outline-none focus:border-violet-400 focus:ring-2 focus:ring-violet-200 dark:border-slate-700 dark:bg-slate-800 dark:text-white dark:focus:ring-violet-900"
                  value={selectedModel}
                  onChange={(event) => handleModelChange(event.target.value)}
                  disabled={!chatModels.length || busy}
                >
                  {chatModels.map((model) => <option key={model.id} value={model.id}>{model.name}</option>)}
                </select>
              </label>
              <div className="rounded-full bg-gradient-to-r from-violet-100 to-cyan-100 px-3 py-1.5 text-xs font-semibold text-indigo-800 dark:from-violet-950 dark:to-cyan-950 dark:text-cyan-200">{selectedFiles.length} selected</div>
            </div>
          </div>

          {check.state === 'error' && <p className="mt-3 text-sm text-red-600">Backend check failed: {check.message} ({check.code})</p>}
          {check.state === 'ok' && <p className="mt-2 text-xs text-slate-400">Connected as {check.me.email ?? check.me.user_id}</p>}
          {signOutError && <p role="alert" className="mt-2 text-sm text-red-600">{signOutError}</p>}
          {notice && <p role="status" className="mt-3 rounded bg-amber-50 p-3 text-sm text-amber-900 dark:bg-amber-950 dark:text-amber-100">{notice}</p>}

          <div className="flex-1 space-y-4 overflow-y-auto py-5" aria-live="polite">
            {!messages.length && <div className="mx-auto mt-16 max-w-lg text-center">
              <img className="mx-auto h-36 w-44 object-contain" src="/empty-chat.svg" alt="" />
              <p className="mt-4 font-semibold text-slate-800 dark:text-slate-100">Your next insight starts with a question</p>
              <p className="mt-2 text-sm text-slate-500">Ask about totals, trends, column meanings, or specific rows in your selected workbooks.</p>
            </div>}
            {messages.map((message, index) => (
              <article key={message.id ?? `${message.role}-${index}`} className={`max-w-3xl rounded-2xl p-4 shadow-sm ${message.role === 'user' ? 'ml-auto bg-gradient-to-br from-violet-600 to-indigo-600 text-white shadow-indigo-500/15' : 'border border-cyan-100 bg-gradient-to-br from-white to-cyan-50/70 dark:border-slate-700 dark:from-slate-800 dark:to-slate-800'}`}>
                <p className={`mb-1 text-xs font-semibold uppercase tracking-wide ${message.role === 'user' ? 'text-violet-100' : 'text-violet-600 dark:text-cyan-300'}`}>{message.role === 'user' ? 'You' : 'FinSheet'}</p>
                <p className="whitespace-pre-wrap text-sm leading-6">{message.content}</p>
                {!!message.citations?.length && (
                  <div className="mt-3 flex flex-wrap gap-2">
                    {message.citations.map((citation) => (
                      <span key={citation.id} className="rounded-full border border-slate-300 px-2 py-1 text-xs text-slate-600 dark:border-slate-600 dark:text-slate-300">
                        [{citation.id}] {citation.sheet ?? 'Workbook'}{citation.chunk_type === 'calculation' ? ' · exact query' : citation.row_start ? ` · rows ${citation.row_start}–${citation.row_end}` : ''}
                      </span>
                    ))}
                  </div>
                )}
              </article>
            ))}
            {busy && <p className="text-sm text-slate-500">Working…</p>}
          </div>

          <form className="flex gap-2 rounded-2xl border border-violet-100 bg-gradient-to-r from-violet-50/80 via-white to-cyan-50/80 p-2 dark:border-slate-700 dark:from-violet-950/30 dark:via-slate-900 dark:to-cyan-950/30" onSubmit={handleAsk}>
            <textarea
              className="min-h-12 flex-1 resize-y rounded-xl border border-transparent bg-transparent p-3 text-sm outline-none placeholder:text-slate-400 focus:border-violet-300 focus:bg-white dark:focus:bg-slate-900"
              aria-label="Your question"
              placeholder={selectedFiles.length ? 'Ask a question about the selected workbook…' : 'Select a ready workbook first…'}
              value={question}
              onChange={(event) => setQuestion(event.target.value)}
              onKeyDown={(event) => {
                if (event.key === 'Enter' && !event.shiftKey) {
                  event.preventDefault()
                  event.currentTarget.form?.requestSubmit()
                }
              }}
              maxLength={4000}
              disabled={!selectedFiles.length || busy}
            />
            <button className="btn-primary self-end" type="submit" disabled={!selectedFiles.length || !question.trim() || busy}>Ask</button>
          </form>
        </section>
        </div>
      </main>
    </div>
  )
}
