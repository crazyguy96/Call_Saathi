import { useEffect, useMemo, useRef, useState, type FormEvent } from 'react'
import { createRoot } from 'react-dom/client'
import { Bell, CalendarClock, ChevronDown, Headphones, KeyRound, MessageSquare, Phone, PhoneIncoming, Settings2, Sparkles } from 'lucide-react'
import { ApiError, demoToken, errorText, formatDate, health, ownerApi, type CallDetail } from './api'
import { AssistantPage, type Exchange } from './Assistant'
import { Onboarding, loadOwner, ownerCategory, saveOwner } from './Onboarding'
import { CallHistory, CallRecord, Inbox, PriorityAlerts, ReminderList, TaskCard, TaskSummary, TasksPanel, dateKey, isUrgentToday } from './Records'
import { SettingsPage } from './Settings'
import { Simulator } from './Simulator'
import { Dialog, Empty, Loading, Problem, useResource } from './ui'
import brandMark from './assets/callsaathi-mark.png'
import './style.css'

const tabs = [
  { key: 'calls', title: 'Call History', description: 'Incoming calls and their saved details.', icon: Phone },
  { key: 'messages', title: 'Messages', description: 'Recaps and key takeaways from calls handled by CallSaathi.', icon: MessageSquare },
  { key: 'notifications', title: 'Notifications', description: 'See what needs your attention and work through your tasks.', icon: Bell },
  { key: 'settings', title: 'Settings', description: 'Manage contacts, call routing, and language preferences.', icon: Settings2 },
  { key: 'assistant', title: 'AI Assistant', description: 'Ask about your calls, find pending tasks, or set a reminder.', icon: Sparkles },
] as const
type Tab = typeof tabs[number]['key']

function currentLocation(): { tab: Tab; callId?: string; taskPanel?: boolean } {
  const [key, call] = window.location.hash.slice(1).split('/')
  const tab = tabs.find(item => item.key === key)?.key ?? 'calls'
  if (tab === 'calls' && call) {
    try { return { tab, callId: decodeURIComponent(call) } } catch { return { tab } }
  }
  if (tab === 'notifications' && call === 'tasks') return { tab, taskPanel: true }
  return { tab }
}

function App({ owner }: { owner: NonNullable<ReturnType<typeof loadOwner>> }) {
  const [token, setToken] = useState(demoToken)
  const [credentialOpen, setCredentialOpen] = useState(false)
  const [location, setLocation] = useState(currentLocation)
  const [version, setVersion] = useState(0)
  const [simulator, setSimulator] = useState(false)
  const [taskId, setTaskId] = useState<string>()
  const [reminderId, setReminderId] = useState<string>()
  const [ruleText, setRuleText] = useState('')
  const [draft, setDraft] = useState('')
  const [exchanges, setExchanges] = useState<Exchange[]>([])
  const [conversation, setConversation] = useState<string | null>(null)
  const [chatBusy, setChatBusy] = useState(false)
  const [chatError, setChatError] = useState('')
  const chatRequest = useRef(0)
  const api = useMemo(() => ownerApi(token), [token])
  const status = useResource(health, version, 15000)
  const profile = useResource(api.profile, version)
  const inbox = useResource(api.inbox, version, 5000)
  const reminders = useResource(api.reminders, version, 5000)
  const tasks = useResource(api.tasks, version)
  const { tab, callId, taskPanel } = location
  const activeTab = tabs.find(item => item.key === tab) ?? tabs[0]
  const timezone = profile.data?.timezone ?? 'Asia/Kolkata'
  const today = dateKey(new Date(), timezone)
  const refresh = () => setVersion(count => count + 1)
  const unreadMessages = inbox.data?.filter(item => item.kind === 'call_recap' && !item.reviewed).length
  const notificationCount = (inbox.data?.filter(item => !item.reviewed && (item.kind === 'reminder' || item.urgency === 'high')).length ?? 0)
    + (tasks.data?.filter(task => isUrgentToday(task, today, timezone)).length ?? 0)
  const reminder = reminders.data?.find(item => item.reminder_id === reminderId)
  const selectedTask = tasks.data?.find(task => task.task_id === taskId)
  const live = status.data?.mode === 'live'
  const needsOwnerAccess = live && token === demoToken

  useEffect(() => {
    const onChange = () => setLocation(currentLocation())
    window.addEventListener('hashchange', onChange)
    return () => window.removeEventListener('hashchange', onChange)
  }, [])
  useEffect(() => {
    if (taskPanel) document.getElementById('tasks-panel-title')?.focus()
    else window.scrollTo(0, 0)
  }, [tab, callId, taskPanel])
  useEffect(() => { if (needsOwnerAccess) setCredentialOpen(true) }, [needsOwnerAccess])

  function navigate(tab: Tab, id?: string) {
    const hash = tab + (id ? '/' + encodeURIComponent(id) : '')
    window.location.hash = hash
    setLocation(currentLocation())
  }
  function openCall(id: string) { setTaskId(undefined); setReminderId(undefined); navigate('calls', id) }
  function askAbout(call: CallDetail) {
    const name = call.analysis?.caller_name?.text || call.caller_display || 'the caller'
    setDraft('What did ' + name + ' request in call ' + call.call_id + '?')
    navigate('assistant')
  }
  function resetChat() {
    chatRequest.current++
    setConversation(null); setExchanges([]); setDraft(''); setChatError(''); setChatBusy(false)
  }
  async function sendChat(text: string, confirmationId?: string) {
    const query = text.trim()
    if (!query || chatBusy) return
    const attempt = ++chatRequest.current
    setChatBusy(true); setChatError(''); setDraft('')
    setExchanges(items => [...items, { text: query }])
    try {
      const reply = await api.chat(query, conversation, confirmationId)
      if (attempt !== chatRequest.current) return
      setConversation(reply.conversation_id)
      setExchanges(items => [...items.slice(0, -1), { text: query, reply }])
      refresh()
      return reply
    } catch (error) {
      if (attempt !== chatRequest.current) return
      setExchanges(items => items.slice(0, -1))
      setDraft(query)
      setChatError(errorText(error))
    } finally { if (attempt === chatRequest.current) setChatBusy(false) }
  }

  return <div className="app">
    <aside className="sidebar">
      <a href="#calls" className="brand"><img className="brand-icon" src={brandMark} alt="" /><span>CallSaathi<small>Owner workspace</small></span></a>
      <nav aria-label="Main navigation">
        {tabs.map(({ key, title, icon: Icon }) => {
          const count = key === 'messages' ? unreadMessages : key === 'notifications' ? notificationCount : undefined
          return <a key={key} href={'#' + key} aria-current={tab === key ? 'page' : undefined} onClick={() => { if (key === 'settings') setRuleText('') }}>
            <Icon size={19} /><span>{title}</span>{count ? <span className="nav-count" aria-label={count + (key === 'messages' ? ' unreviewed' : ' alerts')}>{count}</span> : null}
          </a>
        })}
      </nav>
      <div className="sidebar-bottom"><span className="sidebar-icon"><Headphones size={16} /></span><div><strong>CallSaathi demo</strong><small>Simulated telephony</small></div></div>
    </aside>
    <div className="workspace">
      <header className="topbar">
        <a href="#calls" className="mobile-brand"><img className="brand-icon" src={brandMark} alt="" />CallSaathi</a>
        <span className="desktop-crumb">Workspace <span aria-hidden="true">/</span> {activeTab.title}</span>
        <div className="top-actions">
          <span className={'mode-chip ' + (status.error ? 'offline' : '')}><span /><span>{status.error ? 'Backend unavailable' : status.data?.mode === 'live' ? 'Live AI' : status.data ? 'Key-free demo' : 'Connecting…'}</span></span>
          <button className="account" aria-label="Owner access" onClick={() => setCredentialOpen(true)}><span className="avatar">{Array.from(owner.name)[0]?.toUpperCase() || 'O'}</span><ChevronDown size={15} /></button>
        </div>
      </header>
      <main className="main" id="main-content">
        <Problem message={status.error} retry={refresh} />
        {profile.error && !status.error && <Problem message={needsOwnerAccess ? 'Enter the private owner token from the backend .env to access the live workspace.' : profile.error} retry={() => setCredentialOpen(true)} />}
        {!callId && tab !== 'assistant' && <header className="page-heading split"><div><h1>{activeTab.title}</h1><p>{activeTab.description}</p></div>
          {tab === 'calls' && <button className="primary" onClick={() => setSimulator(true)}><PhoneIncoming size={18} /> Simulate a call</button>}
        </header>}
        {tab === 'calls' && (callId
          ? <CallRecord key={callId} id={callId} api={api} version={version} refresh={refresh} timezone={timezone} back={() => navigate('calls')} ask={askAbout} />
          : <div className="stack">
            <CallHistory api={api} refresh={version} retry={refresh} openCall={openCall} timezone={timezone} />
            <TaskSummary tasks={tasks.data} error={tasks.error} open={() => navigate('notifications', 'tasks')} />
          </div>)}
        {tab === 'messages' && <Inbox items={inbox.data} error={inbox.error} kind="call_recap" timezone={timezone} retry={refresh} openCall={openCall} openReminder={setReminderId} />}
        {tab === 'notifications' && <div className="stack">
          <PriorityAlerts api={api} version={version} items={inbox.data} tasks={tasks.data} error={inbox.error} taskError={tasks.error} today={today} timezone={timezone} retry={refresh} openCall={openCall} openTask={setTaskId} />
          <TasksPanel api={api} tasks={tasks.data} error={tasks.error} refresh={refresh} timezone={timezone} openCall={openCall} />
          <section className="panel"><h2>Due reminders</h2><Inbox items={inbox.data} error={inbox.error} kind="reminder" timezone={timezone} retry={refresh} openCall={openCall} openReminder={setReminderId} /></section>
          <ReminderList items={reminders.data} error={reminders.error} timezone={timezone} open={setReminderId} />
        </div>}
        {tab === 'settings' && <SettingsPage api={api} version={version} refresh={refresh} timezone={timezone} initialRule={ruleText} />}
        {tab === 'assistant' && <AssistantPage api={api} mode={status.data?.mode} timezone={timezone} ownerName={owner.name} version={version} exchanges={exchanges} draft={draft} setDraft={setDraft} send={sendChat} reset={resetChat} busy={chatBusy} error={chatError} openCall={openCall} openTask={setTaskId} openNotifications={() => navigate('notifications')} routeRules={text => { setRuleText(text); navigate('settings') }} />}
      </main>
    </div>
    {simulator && <Simulator api={api} mode={status.data?.mode} close={() => setSimulator(false)} onFinish={refresh} onOpen={id => { setSimulator(false); openCall(id) }} />}
    {credentialOpen && <CredentialForm owner={owner} live={live} close={() => setCredentialOpen(false)} save={value => { resetChat(); setToken(value); setCredentialOpen(false); refresh() }} />}
    {taskId && <Dialog title="Related task" close={() => setTaskId(undefined)}><div className="dialog-body stack compact">
      <Problem message={tasks.error} retry={refresh} />
      {!tasks.data && !tasks.error && <Loading />}
      {tasks.data && !selectedTask && <Empty title="Task unavailable">The call or task may have been removed.</Empty>}
      {selectedTask && <TaskCard key={selectedTask.task_id} task={selectedTask} api={api} refresh={refresh} timezone={timezone} openCall={openCall} />}
    </div></Dialog>}
    {reminderId && <Dialog title="Reminder" close={() => setReminderId(undefined)}><div className="dialog-body stack">
      <Problem message={reminders.error} retry={refresh} />
      {!reminders.data && !reminders.error && <Loading />}
      {reminder && <><h3>{reminder.title}</h3><p className="muted loading"><CalendarClock size={18} />{formatDate(reminder.due_at, timezone)} · {reminder.status === 'triggered' ? 'Delivered' : 'Scheduled'}</p>
        <div className="actions">{reminder.call_id && <button className="secondary" onClick={() => openCall(reminder.call_id!)}>Open related call</button>}
          {reminder.task_id && <button className="secondary" onClick={() => { setReminderId(undefined); setTaskId(reminder.task_id!) }}>Open related task</button>}</div></>}
      {reminders.data && !reminder && <Empty title="Reminder unavailable">This reminder could not be found.</Empty>}
    </div></Dialog>}
  </div>
}

function CredentialForm({ owner, live, close, save }: { owner: NonNullable<ReturnType<typeof loadOwner>>; live?: boolean; close: () => void; save: (value: string) => void }) {
  const [value, setValue] = useState('')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  async function connect(event: FormEvent) {
    event.preventDefault()
    setBusy(true); setError('')
    try { await ownerApi(value.trim()).profile(); save(value.trim()) }
    catch (error) { setError(error instanceof ApiError && error.status === 401 ? 'The backend did not accept that owner token.' : errorText(error)) }
    finally { setBusy(false) }
  }
  return <Dialog title="Owner access" close={close} locked={busy}><form onSubmit={connect} className="dialog-body stack">
    <div><h3>{owner.name}</h3><p className="muted">{ownerCategory(owner)} · Phone ending in {owner.lastFour}</p></div>
    <p>{live ? 'Enter CALLSAATHI_OWNER_TOKEN from your backend .env.' : 'Enter the owner token configured on your local backend.'}</p>
    <label>Owner token<input type="password" autoComplete="off" value={value} onChange={event => setValue(event.target.value)} required /></label>
    <Problem message={error} />
    <div className="actions"><button className="primary" disabled={busy || !value.trim()}><KeyRound size={17} />{busy ? 'Connecting…' : 'Connect'}</button>{!live && <button type="button" className="secondary" disabled={busy} onClick={() => save(demoToken)}>Use demo access</button>}</div>
  </form></Dialog>
}

function Workspace() {
  const [owner, setOwner] = useState(loadOwner)
  return owner ? <App owner={owner} /> : <Onboarding onComplete={profile => {
    saveOwner(profile)
    window.history.replaceState(null, '', '#calls')
    setOwner(profile)
  }} />
}

createRoot(document.getElementById('root')!).render(<Workspace />)
