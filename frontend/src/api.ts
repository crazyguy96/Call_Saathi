export type Mode = 'scripted_demo' | 'live'
export type Route = 'ring_owner' | 'ai_handle' | 'take_message' | 'block'
export type Priority = 'low' | 'normal' | 'high'
export type Group = 'family' | 'customer' | 'other'
export type AnalysisStatus = 'pending' | 'ready' | 'failed' | 'skipped'
export type Health = { status: 'ok'; mode: Mode; telephony: 'simulated' | 'twilio'; local_visit?: true }
export type CallHandling = 'rules' | 'ring_owner' | 'ai_handle'
export type Contact = { contact_id: string; name: string; number: string; group: Group; call_handling?: CallHandling; keep_history?: boolean; effective_route: Route }
export type Rules = {
  default_route: Route; busy_route: Route; busy_until: string | null
  group_routes: Partial<Record<Group, Route>>
  contact_overrides: { contact_id: string; route: Route }[]
}
export type RulePreview = { rules: Rules; requires_confirmation: true; explanation: string; mode: Mode }
export type Settings = { preferred_language: string; mode: Mode; timezone: string; retention_days: number; unknown_ring_seconds: number; unknown_ai_fallback: boolean }
export type Profile = { owner_id: string; display_name: string; business_name: string; approved_business_facts: Record<string, string>; timezone: string }
export type CallRow = {
  call_id: string; caller_display: string | null; route: Route; occurred_at: string
  summary: string | null; urgency: Priority | null; reviewed: boolean; has_audio: boolean
}
export type Evidence = { turn_index: number; quote: string }
type Finding = { text: string; evidence: Evidence[] }
type Measurement = { value: string; unit: string | null; evidence: Evidence[] }
export type Task = {
  title: string; deadline: Finding | null; priority: Priority; evidence: Evidence[]
  task_id: string; call_id: string; due_at: string | null; status: 'pending' | 'completed'
}
export type CallDetail = CallRow & {
  transcript: { turn_index: number; role: 'user' | 'assistant'; content: string }[]
  analysis_status: AnalysisStatus; tasks: Task[]
  analysis: {
    summary: Finding | null; important_points: Finding[]; caller_name: Finding | null; purpose: Finding | null
    quantities: Measurement[]; amounts: Measurement[]; deadlines: Finding[]
    callback: { requested: boolean; details: string | null; evidence: Evidence[] } | null
    urgency: { level: Priority; reason: string; evidence: Evidence[] } | null
  } | null
}
export type Notification = {
  notification_id: string; kind: 'call_recap' | 'reminder'; title: string; body: string
  call_id: string | null; reminder_id: string | null; created_at: string; reviewed: boolean; urgency: Priority | null
}
export type Reminder = {
  reminder_id: string; title: string; due_at: string; call_id: string | null
  task_id: string | null; status: 'scheduled' | 'triggered'
}
export type AssistantTurn = {
  conversation_id: string; text: string; language: string | null
  related_call_ids: string[]; related_task_ids: string[]; mode: Mode
  pending_confirmation_id?: string | null
}
export type CallStart = {
  call_id: string; call_token: string | null; route: Route; greeting: string | null
  language: string | null; mode: Mode; telephony: 'simulated'
  ringing_seconds?: number | null
}
export type CallTurn = { call_id: string; text: string; language: string | null; consent: boolean; closed: boolean; mode: Mode }
export type CallEnd = { call_id: string; status: 'completed' | 'discarded'; analysis_status: AnalysisStatus }
export type Transcription = { text: string; language: string | null; saved: boolean; mode: Mode }

export const demoToken = 'callsaathi-local-demo'
const apiBase = import.meta.env.VITE_API_BASE_URL?.trim().replace(/\/$/, '') ?? ''
const id = encodeURIComponent

export class ApiError extends Error {
  constructor(message: string, readonly status: number) { super(message) }
}
export const errorText = (error: unknown) => error instanceof Error ? error.message : 'Something went wrong. Try again.'

type Request = { method?: string; body?: unknown; token?: string; signal?: AbortSignal; audio?: boolean }

async function request<T>(path: string, { method = 'GET', body, token, signal, audio }: Request = {}): Promise<T> {
  if (import.meta.env.VITE_CALLSAATHI_NETLIFY === '1' && !apiBase) {
    throw new ApiError('The live AI backend has not been connected to this site yet.', 503)
  }
  const headers = new Headers()
  if (token) headers.set('Authorization', 'Bearer ' + token)
  if (body !== undefined) headers.set('Content-Type', body instanceof Blob ? body.type : 'application/json')
  let response: Response
  try {
    response = await fetch(apiBase + '/api' + path, {
      method, headers, signal, cache: 'no-store',
      body: body instanceof Blob ? body : body === undefined ? undefined : JSON.stringify(body),
    })
  } catch (error) {
    if (signal?.aborted) throw error
    throw new Error('Could not reach CallSaathi. Check that the backend is running.')
  }
  if (!response.ok) {
    const payload = await response.json().catch(() => null)
    throw new ApiError(payload?.error?.message ?? ('Request failed (HTTP ' + response.status + ').'), response.status)
  }
  if (response.status === 204) return undefined as T
  return audio ? await response.blob() as T : await response.json() as T
}

export const health = (signal?: AbortSignal) => request<Health>('/health', { signal })

export function ownerApi(token: string) {
  const get = <T>(path: string, signal?: AbortSignal) => request<T>(path, { token, signal })
  const list = <T>(path: string, signal?: AbortSignal) => get<{ items: T[] }>(path, signal).then(result => result.items)
  const write = <T>(method: string, path: string, body?: unknown) => request<T>(path, { token, method, body })
  const sampleWorkspace = token === demoToken
  const sampleName = (name: string) => name.replace(/ \(Demo (Customer|Family)\)$/, '')
  const sampleRecap = (summary: string) => summary.replace(/^Scripted demo\. /, '')
  const formatCall = <T extends CallRow>(call: T): T => sampleWorkspace ? {
    ...call,
    caller_display: call.caller_display && sampleName(call.caller_display),
    summary: call.summary && sampleRecap(call.summary),
  } : call
  return {
    calls: (query = '', signal?: AbortSignal) => list<CallRow>('/calls' + (query ? '?q=' + id(query) : ''), signal).then(items => items.map(formatCall)),
    call: (key: string, signal?: AbortSignal) => get<CallDetail>('/calls/' + id(key), signal).then(formatCall),
    review: (key: string, reviewed: boolean) => write<CallRow>('PATCH', '/calls/' + id(key), { reviewed }),
    recording: (key: string, signal?: AbortSignal) => request<Blob>('/calls/' + id(key) + '/audio', { token, signal, audio: true }),
    deleteRecording: (key: string) => write<void>('DELETE', '/calls/' + id(key) + '/audio?confirm=true'),
    start: (caller_number: string) => write<CallStart>('POST', '/calls/start', { caller_number, simulate_ringing: true }),
    resolveRinging: (call_id: string, answered: boolean) => write<CallStart>('POST', '/calls/resolve-ringing', { call_id, answered }),
    inbox: (signal?: AbortSignal) => list<Notification>('/inbox', signal).then(items => sampleWorkspace ? items.map(item => item.kind === 'call_recap'
      ? { ...item, body: sampleRecap(item.body) } : item) : items),
    reminders: (signal?: AbortSignal) => list<Reminder>('/reminders', signal),
    tasks: (signal?: AbortSignal) => list<Task>('/tasks', signal),
    updateTask: (key: string, body: Partial<Pick<Task, 'status' | 'due_at'>>) => write<Task>('PATCH', '/tasks/' + id(key), body),
    contacts: (signal?: AbortSignal) => list<Contact>('/contacts', signal).then(items => sampleWorkspace
      ? items.map(item => ({ ...item, name: sampleName(item.name) })) : items),
    saveContact: (contact: Omit<Contact, 'contact_id' | 'effective_route'> & { contact_id?: string }) => write<Contact>('PUT', '/contacts', contact),
    settings: (signal?: AbortSignal) => get<Settings>('/settings', signal),
    setLanguage: (preferred_language: string) => write<Settings>('PUT', '/settings', { preferred_language }),
    setUnknownFallback: (unknown_ai_fallback: boolean) => write<Settings>('PUT', '/settings', { unknown_ai_fallback }),
    profile: (signal?: AbortSignal) => get<Profile>('/profile', signal).then(profile => sampleWorkspace ? {
      ...profile,
      display_name: profile.display_name === 'Demo Owner' ? 'Workspace owner' : profile.display_name,
      business_name: profile.business_name === 'Demo Wholesale' ? 'CallSaathi' : profile.business_name,
    } : profile),
    saveProfile: (profile: Pick<Profile, 'display_name' | 'business_name' | 'approved_business_facts'>) => write<Profile>('PUT', '/profile', profile),
    rules: (signal?: AbortSignal) => get<Rules>('/rules', signal),
    parseRules: (text: string) => write<RulePreview>('POST', '/rules/parse', { text }),
    saveRules: (rules: Rules) => write<Rules>('PUT', '/rules', { rules, confirmed: true }),
    chat: (text: string, conversation_id: string | null, confirmation_id?: string) =>
      write<AssistantTurn>('POST', '/assistant/chat', { text, conversation_id, confirmation_id }),
    speech: (text: string, language: string, signal: AbortSignal) => request<Blob>('/hosted-speech', {
      token, method: 'POST', body: { text, language }, signal, audio: true,
    }),
    transcribe: (blob: Blob) => write<Transcription>('POST', '/audio/transcribe', blob),
  }
}
export type OwnerApi = ReturnType<typeof ownerApi>

export function callerApi(call_id: string, token: string) {
  const post = <T>(path: string, body: unknown) => request<T>(path, { token, method: 'POST', body })
  return {
    message: (text: string) => post<CallTurn>('/calls/message', { call_id, text }),
    end: () => post<CallEnd>('/calls/end', { call_id }),
    saveAudio: (blob: Blob) => post<void>('/calls/' + id(call_id) + '/recording', blob),
    transcribe: (blob: Blob, consent: boolean) => post<Transcription>(
      '/audio/transcribe?call_id=' + id(call_id) + '&save_recording=' + consent, blob,
    ),
  }
}

export const routes: Record<Route, string> = {
  ring_owner: 'Ring the owner', ai_handle: 'AI answers', take_message: 'Take a message', block: 'Block the call',
}
export const formatDate = (value: string, timezone = 'Asia/Kolkata') => new Intl.DateTimeFormat('en-IN', {
  dateStyle: 'medium', timeStyle: 'short', timeZone: timezone,
}).format(new Date(value))

