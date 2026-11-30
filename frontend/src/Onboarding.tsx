import { useEffect, useRef, useState, type FormEvent } from 'react'
import { ArrowLeft, ArrowRight, Bell, Check, ChevronRight, CircleCheck, Eye, EyeOff, FileText, LockKeyhole, Phone, PhoneIncoming } from 'lucide-react'
import { ApiError, demoToken, errorText, health, ownerApi } from './api'
import brandMark from './assets/callsaathi-mark.png'
import { Problem, useResource } from './ui'
import './onboarding.css'

const steps = [
  {
    title: 'Answer missed calls',
    description: 'When your connected phone rings out, CallSaathi can answer and take a message with the caller’s permission.',
    guide: 'Start with Simulate a call in Call History. Give consent as the caller, leave a message, and end the call to see what gets saved.',
    icon: PhoneIncoming,
  },
  {
    title: 'Read the recap',
    description: 'See what the caller needed, who called, and whether their request was urgent.',
    guide: 'Open Messages for recaps, or select a call in Call History to read its transcript and check the words behind each key detail.',
    icon: FileText,
  },
  {
    title: 'Follow up on time',
    description: 'Find callback requests and deadlines in one place so the next step is easy to see.',
    guide: 'Go to Notifications → Tasks to review requests and due times. Mark finished tasks complete, or ask the AI Assistant to help set a reminder.',
    icon: Bell,
  },
]

function Brand({ onClick }: { onClick?: () => void }) {
  return <a className="entry-brand" href="#" onClick={event => { if (onClick) { event.preventDefault(); onClick() } }}>
    <img src={brandMark} alt="" width="39" height="39" />
    <span>CallSaathi</span>
  </a>
}

function CallPreview({ step = 1 }: { step?: number }) {
  return <div className="entry-preview" aria-label="Example CallSaathi call">
    <div className="preview-card">
      <div className="preview-header"><span><span className="preview-dot" />CallSaathi workspace</span><small>Example</small></div>
      <div className="preview-call">
        <span className="preview-call-icon"><PhoneIncoming size={23} aria-hidden="true" /></span>
        <div><strong>Priya Mehta</strong><p>Incoming call · 1 min 12 sec</p></div>
        <span className="preview-handled"><Check size={13} /> Handled</span>
      </div>
      <div className={'preview-section' + (step === 0 ? ' preview-highlight' : '')}>
        <div className="preview-label"><Phone size={15} /> Caller message</div>
        <p>“Could you call me tomorrow at 11 about the delivery?”</p>
      </div>
      <div className={'preview-section' + (step === 1 ? ' preview-highlight' : '')}>
        <div className="preview-label"><FileText size={16} /> Call recap</div>
        <p>Priya asked to discuss her delivery and requested a callback.</p>
      </div>
      <div className={'preview-task' + (step === 2 ? ' preview-highlight' : '')}>
        <span className="preview-task-icon"><Bell size={17} /></span>
        <div><strong>Call Priya back</strong><p>Tomorrow · 11:00 AM</p></div>
        <ChevronRight size={16} aria-hidden="true" />
      </div>
    </div>
  </div>
}

export function Landing({ start }: { start: () => void }) {
  return <div className="entry landing">
    <header className="entry-header entry-frame">
      <Brand />
      <nav aria-label="Public navigation">
        <a className="entry-nav-link" href="#how-it-works">How it works</a>
        <button className="entry-button entry-outline" onClick={start}>Sign in <ArrowRight size={16} /></button>
      </nav>
    </header>
    <main id="landing-content" className="entry-frame">
      <section className="landing-hero" aria-labelledby="landing-title">
        <div className="landing-copy">
          <p className="entry-kicker"><span />AI receptionist</p>
          <h1 id="landing-title">Miss a call.<br /><em>Keep the conversation.</em></h1>
          <p className="landing-intro">CallSaathi answers when you’re away, then turns caller messages into clear recaps, tasks, and reminders.</p>
          <div className="landing-actions">
            <button className="entry-button entry-primary" onClick={start}>Get started <ArrowRight size={19} /></button>
            <a className="entry-nav-link" href="#how-it-works">See how it works <ChevronRight size={17} /></a>
          </div>
        </div>
        <CallPreview />
      </section>
      <section className="landing-how" id="how-it-works" aria-labelledby="how-title">
        <h2 id="how-title">How it works</h2>
        <ol className="landing-steps">
          {steps.map(({ title, description, icon: Icon }) => <li key={title}>
            <span className="entry-feature-icon"><Icon size={20} aria-hidden="true" /></span>
            <h3>{title}</h3><p>{description}</p>
          </li>)}
        </ol>
      </section>
    </main>
  </div>
}

function PageHeading({ children }: { children: string }) {
  const heading = useRef<HTMLHeadingElement>(null)
  useEffect(() => { heading.current?.focus() }, [children])
  return <h1 ref={heading} tabIndex={-1}>{children}</h1>
}

export function SignIn({ back, connect, notice = '' }: {
  back: () => void
  connect: (token: string) => Promise<void>
  notice?: string
}) {
  const [token, setToken] = useState('')
  const [visible, setVisible] = useState(false)
  const [busy, setBusy] = useState<'owner' | 'demo' | null>(null)
  const [error, setError] = useState(notice)
  const [refresh, setRefresh] = useState(0)
  const server = useResource(health, refresh)
  const demoAvailable = server.data?.mode === 'scripted_demo'

  async function signIn(value: string, kind: 'owner' | 'demo') {
    setBusy(kind)
    setError('')
    try { await connect(value) }
    catch (issue) {
      setError(issue instanceof ApiError && [401, 403].includes(issue.status)
        ? kind === 'demo' ? 'Demo access is disabled on this server.' : 'That owner access key was not accepted. Check it and try again.'
        : errorText(issue))
    } finally { setBusy(null) }
  }

  function submit(event: FormEvent) {
    event.preventDefault()
    if (!busy && token.trim()) void signIn(token.trim(), 'owner')
  }

  return <div className="entry entry-flow">
    <header className="entry-header entry-frame">
      <Brand onClick={() => { if (!busy) back() }} />
      <button className="entry-button entry-outline" onClick={back} disabled={!!busy}><ArrowLeft size={17} /> Back to home</button>
    </header>
    <main className="entry-frame entry-flow-body">
      <section className="entry-form-card">
        <span className="entry-feature-icon"><LockKeyhole size={22} aria-hidden="true" /></span>
        <PageHeading>Sign in to CallSaathi</PageHeading>
        <p>Enter your workspace’s owner access key.</p>
        <form onSubmit={submit} className="entry-sign-in">
          <label htmlFor="owner-access-key">Owner access key</label>
          <div className="entry-password">
            <input id="owner-access-key" type={visible ? 'text' : 'password'} autoComplete="off"
              autoCapitalize="none" spellCheck={false} required value={token} disabled={!!busy}
              onChange={event => setToken(event.target.value)} aria-describedby="access-hint" />
            <button type="button" aria-label={visible ? 'Hide access key' : 'Show access key'}
              onClick={() => setVisible(!visible)}>{visible ? <EyeOff size={20} /> : <Eye size={20} />}</button>
          </div>
          <small id="access-hint">Ask your workspace administrator for the key. If you set up this server, use CALLSAATHI_OWNER_TOKEN from your .env.</small>
          <Problem message={error} />
          <button className="entry-button entry-primary" disabled={!!busy || !token.trim()}>{busy === 'owner' ? 'Signing in…' : 'Sign in'} <ArrowRight size={18} /></button>
        </form>
        {demoAvailable && <div className="entry-demo">
          <button className="entry-button entry-outline" disabled={!!busy} onClick={() => void signIn(demoToken, 'demo')}>
            {busy === 'demo' ? 'Opening demo…' : 'Try the demo'} <ChevronRight size={18} />
          </button>
          <p>Explore a sample workspace without entering a key.</p>
        </div>}
        <Problem message={server.error} retry={() => setRefresh(count => count + 1)} />
      </section>
      <div className="entry-flow-preview"><CallPreview /></div>
    </main>
  </div>
}

export function Walkthrough({ finish }: { finish: (tryCall?: boolean) => void }) {
  const [step, setStep] = useState(0)
  const { title, guide, icon: Icon } = steps[step]
  const last = step === steps.length - 1

  return <div className="entry entry-flow">
    <header className="entry-header entry-frame">
      <div className="entry-brand"><img src={brandMark} alt="" width="39" height="39" />CallSaathi</div>
      <button className="entry-button entry-outline" onClick={() => finish()}>Skip tour <ChevronRight size={17} /></button>
    </header>
    <main className="entry-frame entry-flow-body">
      <section className="entry-form-card entry-tour-card">
        <ol className="entry-progress" aria-label="Quick tour progress">
          {steps.map((item, index) => <li key={item.title} aria-current={index === step ? 'step' : undefined}>
            <span>{index < step ? <Check size={15} /> : index + 1}</span><small>{['Calls', 'Recaps', 'Tasks'][index]}</small>
          </li>)}
        </ol>
        <span className="entry-feature-icon"><Icon size={22} aria-hidden="true" /></span>
        <PageHeading>{title}</PageHeading>
        <p>{guide}</p>
        {last && <p className="entry-tour-note"><CircleCheck size={18} /> You can reopen this tour from the workspace menu.</p>}
        <div className="entry-tour-actions">
          {step > 0 && <button className="entry-button entry-outline" onClick={() => setStep(step - 1)}><ArrowLeft size={17} /> Back</button>}
          <button className="entry-button entry-primary" onClick={() => last ? finish() : setStep(step + 1)}>
            {last ? 'Open workspace' : 'Continue'} <ArrowRight size={19} />
          </button>
        </div>
        {last && <button className="entry-nav-link entry-sample-link" onClick={() => finish(true)}>Simulate a call <ChevronRight size={17} /></button>}
      </section>
      <CallPreview step={step} />
    </main>
  </div>
}
