import { useCallback, useEffect, useRef, useState } from 'react'
import { ArrowLeft, Bell, CalendarClock, Check, ChevronRight, ClipboardList, Headphones, MessageSquare, PhoneIncoming, Search, Trash2, TriangleAlert } from 'lucide-react'
import { errorText, formatDate, routes, type CallDetail, type CallRow, type Evidence, type Notification, type OwnerApi, type Reminder, type Task } from './api'
import { Dialog, Empty, Loading, Problem, Urgency, useResource } from './ui'

export function dateKey(date: Date, timezone: string) {
  return new Intl.DateTimeFormat('en-CA', { year: 'numeric', month: '2-digit', day: '2-digit', timeZone: timezone }).format(date)
}

function timeLabel(timestamp: string, timezone: string) {
  return new Intl.DateTimeFormat('en-IN', { timeStyle: 'short', timeZone: timezone }).format(new Date(timestamp))
}

export function isUrgentToday(task: Task, today: string, timezone: string) {
  return task.status === 'pending' && task.priority === 'high' && task.due_at !== null && dateKey(new Date(task.due_at), timezone) === today
}

export function CallHistory({ api, refresh, retry, openCall, timezone }: {
  api: OwnerApi; refresh: number; retry: () => void; openCall: (id: string) => void; timezone: string
}) {
  const [query, setQuery] = useState('')
  const [filter, setFilter] = useState('all')
  const [search, setSearch] = useState('')
  useEffect(() => {
    const timeout = window.setTimeout(() => setSearch(query.trim()), 240)
    return () => window.clearTimeout(timeout)
  }, [query])
  const load = useCallback((signal: AbortSignal) => api.calls(search, signal), [api, search])
  const { data, error } = useResource(load, refresh)
  const calls = data?.filter(call => filter === 'all' || (filter === 'unreviewed' ? !call.reviewed : call.urgency === 'high'))
  const dates = new Map<string, CallRow[]>()
  for (const call of calls ?? []) {
    const key = dateKey(new Date(call.occurred_at), timezone)
    const group = dates.get(key)
    if (group) group.push(call)
    else dates.set(key, [call])
  }
  const now = new Date()
  const today = dateKey(now, timezone)
  const yesterday = dateKey(new Date(now.getTime() - 86_400_000), timezone)
  const formatDay = new Intl.DateTimeFormat('en-IN', { dateStyle: 'full', timeZone: timezone })

  return <section className="records" aria-labelledby="recent-calls">
    <h2 id="recent-calls">Recents</h2>
    <div className="toolbar">
      <label className="search"><Search size={18} /><input type="search" placeholder="Search calls…" aria-label="Search calls" value={query} onChange={event => setQuery(event.target.value)} /></label>
      <div className="filters" aria-label="Filter calls">
        {[['all', 'All calls'], ['unreviewed', 'Unreviewed'], ['urgent', 'Urgent']].map(([value, label]) =>
          <button key={value} type="button" aria-pressed={filter === value} onClick={() => setFilter(value)}>{label}</button>)}
      </div>
    </div>
    <Problem message={error} retry={retry} />
    {!data && !error && <Loading text="Loading calls…" />}
    {calls?.length === 0 && <Empty title={filter !== 'all' || search ? 'No matching calls' : 'No calls yet'}>{filter !== 'all' || search ? 'Try a different search or filter.' : 'Use the simulator to create your first call recap.'}</Empty>}
    {[...dates].map(([day, group]) => <section key={day} className="call-log-group" aria-labelledby={'log-' + day}>
      <h3 id={'log-' + day}>{day === today ? 'Today' : day === yesterday ? 'Yesterday' : formatDay.format(new Date(group[0].occurred_at))}</h3>
      <ul className="record-list">{group.map(call => <li key={call.call_id}><CallItem call={call} timezone={timezone} open={() => openCall(call.call_id)} /></li>)}</ul>
    </section>)}
  </section>
}

function CallItem({ call, timezone, open }: { call: CallRow; timezone: string; open: () => void }) {
  return <button className="record-item call-log-row" onClick={open}>
    <span className="record-icon" aria-hidden="true"><PhoneIncoming size={18} /></span>
    <span className="record-content">
      <span className="record-title">{call.caller_display || 'Unknown caller'}{!call.reviewed && <span className="unreviewed-dot" aria-label="Unreviewed" />}</span>
      <span className="record-meta">Incoming · {routes[call.route]}{call.has_audio && <span className="with-audio"><Headphones size={13} /> Raw audio</span>}</span>
    </span>
    <span className="call-log-time"><time dateTime={call.occurred_at}>{timeLabel(call.occurred_at, timezone)}</time>{call.urgency === 'high' && <Urgency priority={call.urgency} />}</span><ChevronRight size={17} className="muted" aria-hidden="true" />
  </button>
}

export function TaskCard({ task, api, refresh, timezone, openCall }: {
  task: Task; api: OwnerApi; refresh: () => void; timezone: string; openCall?: (id: string) => void
}) {
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  async function toggle() {
    setBusy(true)
    setError('')
    try { await api.updateTask(task.task_id, { status: task.status === 'pending' ? 'completed' : 'pending' }); refresh() }
    catch (error) { setError(errorText(error)) }
    finally { setBusy(false) }
  }
  return <div className="task-card">
    <div className="split"><strong>{task.title}</strong><Urgency priority={task.priority} /></div>
    {openCall && task.evidence[0] && <p className="task-evidence">“{task.evidence[0].quote}”</p>}
    <p className="muted">{task.due_at ? formatDate(task.due_at, timezone) : task.deadline?.text || 'No due date'} · {task.status === 'completed' ? 'Completed' : 'Pending'}</p>
    <div className="actions">
      <button className="secondary" disabled={busy} onClick={() => void toggle()}><Check size={17} /> {task.status === 'pending' ? 'Mark complete' : 'Reopen task'}</button>
      {openCall && <button className="text-button" onClick={() => openCall(task.call_id)}>Open related call</button>}
    </div>
    <Problem message={error} />
  </div>
}

function EvidenceLinks({ evidence }: { evidence: Evidence[] }) {
  return evidence.length > 0 && <ul className="evidence-list">{evidence.map((source, index) =>
    <li key={index}><a href={'#evidence-turn-' + source.turn_index} onClick={event => { event.preventDefault(); document.getElementById('evidence-turn-' + source.turn_index)?.focus() }}>“{source.quote}”</a></li>,
  )}</ul>
}

export function CallRecord({ id, api, version, refresh, timezone, back, ask }: {
  id: string; api: OwnerApi; version: number; refresh: () => void; timezone: string; back: () => void; ask: (call: CallDetail) => void
}) {
  const load = useCallback((signal: AbortSignal) => api.call(id, signal), [api, id])
  const { data, error } = useResource(load, version, 5000)
  const [clip, setClip] = useState('')
  const [busy, setBusy] = useState('')
  const [actionError, setActionError] = useState('')
  const [confirm, setConfirm] = useState(false)
  const playbackRequest = useRef<AbortController>()
  useEffect(() => () => { if (clip) URL.revokeObjectURL(clip) }, [clip])
  useEffect(() => () => playbackRequest.current?.abort(), [])
  useEffect(() => { if (data && !data.has_audio) setClip('') }, [data])

  async function play() {
    setBusy('Loading recording…'); setActionError('')
    const controller = new AbortController()
    playbackRequest.current = controller
    try {
      const blob = await api.recording(id, controller.signal)
      if (!controller.signal.aborted) setClip(URL.createObjectURL(blob))
    } catch (error) { if (!controller.signal.aborted) setActionError(errorText(error)) }
    finally { if (!controller.signal.aborted) setBusy('') }
  }
  async function remove() {
    setBusy('Deleting recording…'); setActionError('')
    try { await api.deleteRecording(id); setClip(''); setConfirm(false); refresh() }
    catch (error) { setActionError(errorText(error)) }
    finally { setBusy('') }
  }
  async function review() {
    if (!data) return
    setBusy('Updating review state…'); setActionError('')
    try { await api.review(id, !data.reviewed); refresh() }
    catch (error) { setActionError(errorText(error)) }
    finally { setBusy('') }
  }

  const analysis = data?.analysis
  return <div className="stack">
    <button className="text-button back" onClick={back}><ArrowLeft size={17} /> Back to calls</button>
    <Problem message={error} retry={refresh} />
    {!data && !error && <Loading text="Loading call details…" />}
    {data && <>
      <header className="detail-heading">
        <div><h1>{analysis?.caller_name?.text || data.caller_display || 'Unknown caller'}</h1><p>{formatDate(data.occurred_at, timezone)} · {routes[data.route]}</p></div>
        <Urgency priority={data.urgency} />
      </header>
      <div className="actions">
        <button className="primary" onClick={() => ask(data)}><MessageSquare size={17} /> Ask about this call</button>
        <button className="secondary" disabled={Boolean(busy)} onClick={() => void review()}>{data.reviewed ? 'Mark unreviewed' : 'Mark reviewed'}</button>
      </div>
      <Problem message={confirm ? '' : actionError} />
      {busy && !confirm && <Loading text={busy} />}
      {data.analysis_status === 'pending' && <Loading text="The call was saved. Its recap is processing…" />}
      {data.analysis_status === 'failed' && <Problem message="Call analysis failed. The saved transcript is still available." />}
      {data.analysis_status === 'skipped' && <p className="muted">No recap was generated for this call.</p>}
      <section className="panel"><h2>Raw recording</h2>{data.has_audio ? <>
        {clip && <audio key={clip} controls src={clip} aria-label="Raw caller recording" />}
        <div className="actions">{!clip && <button className="secondary" disabled={Boolean(busy)} onClick={() => void play()}><Headphones size={17} /> Load recording</button>}
          <button className="secondary danger" disabled={Boolean(busy)} onClick={() => { setActionError(''); setConfirm(true) }}><Trash2 size={17} /> Delete recording</button>
        </div>
      </> : <p className="muted">No recording is available.</p>}</section>
      {data.summary && <section className="panel"><h2>Call recap</h2><p>{data.summary}</p>
        {analysis?.purpose && <p><strong>Purpose</strong> {analysis.purpose.text}</p>}
        {analysis?.urgency && <p><strong>Urgency</strong> {analysis.urgency.reason}</p>}
        {analysis?.callback?.requested && <div><strong>Callback requested</strong>{analysis.callback.details && <p>{analysis.callback.details}</p>}<EvidenceLinks evidence={analysis.callback.evidence} /></div>}
      </section>}
      {analysis && [analysis.quantities, analysis.amounts, analysis.deadlines, analysis.important_points].some(items => items.length) && <section className="panel"><h2>Key details and evidence</h2>
        {[
          { label: 'Quantities', items: analysis.quantities.map(item => ({ text: [item.value, item.unit].filter(Boolean).join(' '), evidence: item.evidence })) },
          { label: 'Amounts', items: analysis.amounts.map(item => ({ text: [item.value, item.unit].filter(Boolean).join(' '), evidence: item.evidence })) },
          { label: 'Deadlines', items: analysis.deadlines },
          { label: 'Important points', items: analysis.important_points },
        ].filter(group => group.items.length).map(group => <div key={group.label} className="finding"><h3>{group.label}</h3>{group.items.map((item, index) => <div key={index}><p>{item.text}</p><EvidenceLinks evidence={item.evidence} /></div>)}</div>)}
      </section>}
      <section className="panel"><h2>Tasks</h2>{data.tasks.length ? <div className="stack compact">{data.tasks.map(task => <div key={task.task_id}><TaskCard task={task} api={api} refresh={refresh} timezone={timezone} /><EvidenceLinks evidence={task.evidence} /></div>)}</div> : <p className="muted">{data.analysis_status === 'failed' ? 'Tasks unavailable because call analysis failed.'
        : data.analysis_status === 'pending' ? 'Checking the transcript for tasks…'
        : data.analysis_status === 'skipped' ? 'Task extraction was skipped.' : 'No tasks from this call.'}</p>}</section>
      <section className="panel"><h2>Transcript</h2>{data.transcript.length ? <div className="stack compact">{data.transcript.map(turn => <div id={'evidence-turn-' + turn.turn_index} tabIndex={-1} key={turn.turn_index} className="transcript-turn"><strong>{turn.role === 'user' ? 'Caller' : 'Receptionist'}</strong><p>{turn.content}</p></div>)}</div> : <p className="muted">No transcript is available.</p>}</section>
    </>}
    {confirm && <Dialog title="Delete recording?" close={() => setConfirm(false)} locked={Boolean(busy)}><div className="dialog-body stack"><p>The call transcript, recap, and tasks will stay available.</p><Problem message={actionError} /><div className="actions"><button className="secondary" disabled={Boolean(busy)} onClick={() => setConfirm(false)}>Cancel</button><button className="primary" disabled={Boolean(busy)} onClick={() => void remove()}>{busy || 'Delete recording'}</button></div></div></Dialog>}
  </div>
}

export function Inbox({ items, error, kind, timezone, retry, openCall, openReminder }: {
  items?: Notification[]; error: string; kind: Notification['kind']; timezone: string
  retry: () => void; openCall: (id: string) => void; openReminder: (id: string) => void
}) {
  const entries = items?.filter(item => item.kind === kind)
  const Icon = kind === 'call_recap' ? MessageSquare : Bell
  return <div className="stack">
    <Problem message={error} retry={retry} />
    {!entries && !error && <Loading />}
    {entries?.length === 0 && <Empty title={kind === 'call_recap' ? 'No messages yet' : 'No due reminders'}>{kind === 'call_recap' ? 'Call recaps will appear here after analysis.' : 'Scheduled reminders appear here when they become due.'}</Empty>}
    {entries && entries.length > 0 && <ul className="record-list">{entries.map(item => {
      const target = kind === 'call_recap' ? item.call_id : item.reminder_id
      const content = <><span className="record-icon"><Icon size={19} /></span><span className="record-content"><span className="record-title">{item.title}{!item.reviewed && <span className="unreviewed-dot" aria-label="Unreviewed" />}</span><span className="record-summary">{item.body}</span><span className="record-meta">{formatDate(item.created_at, timezone)} · {item.reviewed ? 'Reviewed' : 'Unreviewed'}</span></span><span className="record-side"><Urgency priority={item.urgency} />{target && <ChevronRight size={19} />}</span></>
      return <li key={item.notification_id}>{target ? <button className="record-item" onClick={() => kind === 'call_recap' ? openCall(target) : openReminder(target)}>{content}</button> : <div className="record-item">{content}</div>}</li>
    })}</ul>}
  </div>
}

export function ReminderList({ items, error, timezone, open }: { items?: Reminder[]; error: string; timezone: string; open: (id: string) => void }) {
  return <section className="panel"><h2>Scheduled reminders</h2><Problem message={error} />
    {!items && !error && <Loading />}
    {items?.filter(item => item.status === 'scheduled').length === 0 && <p className="muted">No scheduled reminders. Ask AI Assistant to set one.</p>}
    {items?.filter(item => item.status === 'scheduled').map(item => <button className="reminder-link" key={item.reminder_id} onClick={() => open(item.reminder_id)}><CalendarClock size={18} /><span>{item.title}<small>{formatDate(item.due_at, timezone)}</small></span><ChevronRight size={17} /></button>)}
  </section>
}

export function PriorityAlerts({ api, version, items, tasks, error, taskError, today, timezone, retry, openCall, openTask }: {
  api: OwnerApi; version: number; items?: Notification[]; tasks?: Task[]; error: string; taskError: string; today: string; timezone: string
  retry: () => void; openCall: (id: string) => void; openTask: (id: string) => void
}) {
  const urgentCalls = items?.filter(item => item.kind === 'call_recap' && item.urgency === 'high') ?? []
  const urgentTasks = tasks?.filter(task => isUrgentToday(task, today, timezone)) ?? []
  const loadCalls = useCallback((signal: AbortSignal) => api.calls('', signal), [api])
  const { data: calls } = useResource(loadCalls, version)
  const callsById = new Map(calls?.map(call => [call.call_id, call]))
  return <section className="panel priority-alerts" aria-labelledby="priority-alerts-title">
    <div className="section-heading"><div><h2 id="priority-alerts-title"><TriangleAlert size={19} /> High alerts</h2><p>Urgent caller reports and high-priority tasks due today.</p></div></div>
    <Problem message={error || taskError} retry={retry} />
    {((!items && !error) || (!tasks && !taskError)) && <Loading text="Loading high alerts…" />}
    {items && tasks && !urgentCalls.length && !urgentTasks.length && <p className="muted">No urgent calls or high-priority tasks due today.</p>}
    {(urgentCalls.length > 0 || urgentTasks.length > 0) && <ul className="record-list">
      {urgentCalls.map(item => {
        const call = item.call_id ? callsById.get(item.call_id) : undefined
        const demo = item.body.startsWith('Scripted demo. ')
        return <li key={item.notification_id}>
        <button className="record-item" disabled={!item.call_id} onClick={() => { if (item.call_id) openCall(item.call_id) }}>
          <span className="record-icon alert-icon"><PhoneIncoming size={19} /></span>
          <span className="record-content"><span className="record-title">{call?.caller_display || 'Caller'}</span><span className="record-summary">{demo ? item.body.slice('Scripted demo. '.length) : item.body}</span><span className="record-meta"><span>Urgent caller report</span> · {formatDate(call?.occurred_at ?? item.created_at, timezone)}{demo ? ' · Scripted demo' : ''}</span></span>
          <ChevronRight size={18} className="muted" />
        </button>
      </li>})}
      {urgentTasks.map(task => <li key={task.task_id}>
        <button className="record-item" onClick={() => openTask(task.task_id)}>
          <span className="record-icon alert-icon"><ClipboardList size={19} /></span>
          <span className="record-content"><span className="record-title">{task.title}</span><span className="record-meta">High-priority task · Due today at {timeLabel(task.due_at!, timezone)}</span></span>
          <ChevronRight size={18} className="muted" />
        </button>
      </li>)}
    </ul>}
  </section>
}

export function TasksPanel({ api, tasks, error, refresh, timezone, openCall }: {
  api: OwnerApi; tasks?: Task[]; error: string; refresh: () => void; timezone: string; openCall: (id: string) => void
}) {
  const [filter, setFilter] = useState('all')
  const visible = tasks?.filter(task => filter === 'all' || filter === task.status)
  return <section id="tasks-panel" className="panel" aria-labelledby="tasks-panel-title">
    <div className="section-heading">
      <div><h2 id="tasks-panel-title" tabIndex={-1}>Tasks</h2><p>{tasks ? tasks.filter(task => task.status === 'pending').length + ' pending · ' + tasks.length + ' total' : 'Follow-ups from saved calls'}</p></div>
      <div className="filters" aria-label="Filter tasks">
        {[['all', 'All'], ['pending', 'Pending'], ['completed', 'Completed']].map(([value, label]) =>
          <button type="button" key={value} aria-pressed={filter === value} onClick={() => setFilter(value)}>{label}</button>)}
      </div>
    </div>
    <Problem message={error} retry={refresh} />
    {!tasks && !error && <Loading text="Loading tasks…" />}
    {visible?.length === 0 && <p className="muted">{filter === 'all' ? 'No tasks yet.' : 'No ' + filter + ' tasks.'}</p>}
    <div className="stack compact">{visible?.map(task => <TaskCard key={task.task_id} task={task} api={api} refresh={refresh} timezone={timezone} openCall={openCall} />)}</div>
  </section>
}

export function TaskSummary({ tasks, error, open }: { tasks?: Task[]; error: string; open: () => void }) {
  return <section className="task-summary">
    <span className="record-icon"><ClipboardList size={20} /></span>
    <div><strong>Pending tasks</strong><small>{tasks ? tasks.filter(task => task.status === 'pending').length + ' to follow up' : error ? 'Task list unavailable' : 'Loading…'}</small></div>
    <button className="text-button" onClick={open}>View tasks</button>
  </section>
}
