import { useEffect, useMemo, useRef, useState } from 'react'
import { createRoot } from 'react-dom/client'
import { Bell, CalendarClock, ChevronDown, Headphones, HelpCircle, LogOut, MessageSquare, Phone, PhoneIncoming, Settings2, Sparkles } from 'lucide-react'
import { errorText, formatDate, health, ownerApi, type CallDetail, type Profile } from './api'
import { AssistantPage } from './Assistant'
import { SignIn, Walkthrough, type Visit } from './Onboarding'
import { Landing } from './Landing'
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

type Session = { token: string; profile: Profile; visit?: Visit }

function App({ session, signOut, initialSimulation }: {
  session: Session
  signOut: () => void
  initialSimulation: boolean
}) {
  const [accountOpen, setAccountOpen] = useState(false)
  const [tour, setTour] = useState(false)
  const [location, setLocation] = useState(currentLocation)
  const [version, setVersion] = useState(0)
  const [simulator, setSimulator] = useState(initialSimulation)
  const [taskId, setTaskId] = useState<string>()
  const [reminderId, setReminderId] = useState<string>()
  const [ruleText, setRuleText] = useState('')
  const [selectedQuestion, setSelectedQuestion] = useState('')
  const [conversation, setConversation] = useState<string | null>(null)
  const [chatBusy, setChatBusy] = useState(false)
  const [chatError, setChatError] = useState('')
  const chatRequest = useRef(0)
  const api = useMemo(() => ownerApi(session.token), [session.token])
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
  const owner = profile.data ?? session.profile
  const accountName = session.visit?.name ?? owner.display_name
  const telephony = status.data?.telephony

  useEffect(() => {
    const onChange = () => setLocation(currentLocation())
    window.addEventListener('hashchange', onChange)
    return () => window.removeEventListener('hashchange', onChange)
  }, [])
  useEffect(() => {
    if (taskPanel) document.getElementById('tasks-panel-title')?.focus()
    else window.scrollTo(0, 0)
  }, [tab, callId, taskPanel])

  function navigate(tab: Tab, id?: string) {
    const hash = tab + (id ? '/' + encodeURIComponent(id) : '')
    window.location.hash = hash
    setLocation(currentLocation())
  }
  function openCall(id: string) { setTaskId(undefined); setReminderId(undefined); navigate('calls', id) }
  function askAbout(call: CallDetail) {
    const name = call.analysis?.caller_name?.text || call.caller_display || 'the caller'
    setSelectedQuestion('What did ' + name + ' request in call ' + call.call_id + '?')
    navigate('assistant')
  }
  function resetChat() {
    chatRequest.current++
    setConversation(null); setSelectedQuestion(''); setChatError(''); setChatBusy(false)
  }
  async function sendChat(text: string, confirmationId?: string) {
    const query = text.trim()
    if (!query || chatBusy) return
    const attempt = ++chatRequest.current
    setChatBusy(true); setChatError(''); setSelectedQuestion('')
    try {
      const reply = await api.chat(query, conversation, confirmationId)
      if (attempt !== chatRequest.current) return
      setConversation(reply.conversation_id)
      refresh()
      return reply
    } catch (error) {
      if (attempt !== chatRequest.current) return
      setChatError(errorText(error))
    } finally { if (attempt === chatRequest.current) setChatBusy(false) }
  }

  return <><div className="app" hidden={tour}>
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
      <div className="sidebar-bottom"><span className="sidebar-icon"><Headphones size={16} /></span><div><strong>CallSaathi workspace</strong><small>{telephony === 'twilio' ? 'Twilio telephony' : telephony === 'simulated' ? 'Simulated telephony' : 'Checking connection…'}</small></div></div>
    </aside>
    <div className="workspace">
      <header className="topbar">
        <a href="#calls" className="mobile-brand"><img className="brand-icon" src={brandMark} alt="" />CallSaathi</a>
        <span className="desktop-crumb">Workspace <span aria-hidden="true">/</span> {activeTab.title}</span>
        <div className="top-actions">
          {status.data?.mode === 'live' && !status.error && <span className="live-chip">Live AI</span>}
          <button className="account" aria-label="Workspace menu" onClick={() => setAccountOpen(true)}><span className="avatar">{Array.from(accountName)[0]?.toUpperCase() || 'O'}</span><ChevronDown size={15} /></button>
        </div>
      </header>
      <main className="main" id="main-content">
        <Problem message={status.error} retry={refresh} />
        {profile.error && !status.error && <Problem message={profile.error} retry={refresh} />}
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
        {tab === 'assistant' && <AssistantPage api={api} mode={status.data?.mode} selectedQuestion={selectedQuestion} send={sendChat} reset={resetChat} busy={chatBusy} error={chatError} routeRules={text => { setRuleText(text); navigate('settings') }} />}
      </main>
    </div>
    {simulator && <Simulator api={api} mode={status.data?.mode} close={() => setSimulator(false)} onFinish={refresh} onOpen={id => { setSimulator(false); openCall(id) }} />}
    {accountOpen && <Dialog title="Workspace" close={() => setAccountOpen(false)}>
      <div className="dialog-body stack">
        <div><h3>{accountName}</h3><p className="muted">{session.visit?.role ?? owner.business_name}</p></div>
        <div className="actions">
          <button className="secondary" onClick={() => { setAccountOpen(false); setTour(true); window.scrollTo(0, 0) }}><HelpCircle size={17} /> Quick tour</button>
          <button className="secondary" onClick={signOut}><LogOut size={17} /> Sign out</button>
        </div>
      </div>
    </Dialog>}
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
  {tour && <Walkthrough finish={tryCall => {
    setTour(false)
    if (tryCall) { navigate('calls'); setSimulator(true) }
  }} />}
  </>
}

function hasWorkspaceLocation() {
  return tabs.some(({ key }) => location.hash === '#' + key || location.hash.startsWith('#' + key + '/'))
}

function Workspace() {
  const [entry, setEntry] = useState(hasWorkspaceLocation)
  const [session, setSession] = useState<Session>()
  const [simulate, setSimulate] = useState(false)

  useEffect(() => {
    try {
      sessionStorage.removeItem('callsaathi.owner-session.v1')
      localStorage.removeItem('callsaathi.quick-tour.v1')
    } catch { /* The current visit works without browser storage. */ }
  }, [])

  useEffect(() => {
    if (!session) window.scrollTo(0, 0)
  }, [entry, session])

  async function connect(token: string, visit?: Visit) {
    const profile = await ownerApi(token).profile()
    if (simulate || !hasWorkspaceLocation()) window.history.replaceState(null, '', '#calls')
    setSession({ token, profile, visit })
  }

  function home() {
    window.history.replaceState(null, '', location.pathname + location.search)
    setSession(undefined)
    setSimulate(false)
    setEntry(false)
  }

  if (session) return <App session={session} signOut={home} initialSimulation={simulate} />
  if (entry) return <SignIn connect={connect} back={home} />
  return <Landing start={tryCall => { setSimulate(tryCall); setEntry(true) }} />
}

createRoot(document.getElementById('root')!).render(<Workspace />)
