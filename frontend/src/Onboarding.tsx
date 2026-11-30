import { useEffect, useRef, useState, type FormEvent } from 'react'
import { ArrowLeft, ArrowRight, Bell, Check, ChevronRight, CircleCheck, Eye, EyeOff, FileText, LockKeyhole, Phone, PhoneIncoming, UserRound } from 'lucide-react'
import { ApiError, demoToken, errorText, health, ownerApi } from './api'
import brandMark from './assets/callsaathi-mark.png'
import { Loading, Problem, useResource } from './ui'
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

function CallPreview({ step }: { step: number }) {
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

function PageHeading({ children }: { children: string }) {
  const heading = useRef<HTMLHeadingElement>(null)
  useEffect(() => { heading.current?.focus() }, [children])
  return <h1 ref={heading} tabIndex={-1}>{children}</h1>
}

export type Visit = { name: string; role: string }

const visitCode = '123456'

const roles = ['Business owner', 'Independent professional', 'Student', 'Personal use', 'Other']

export function SignIn({ back, connect }: {
  back: () => void
  connect: (token: string, visit?: Visit) => Promise<void>
}) {
  const [name, setName] = useState('')
  const [role, setRole] = useState('')
  const [phone, setPhone] = useState('')
  const [code, setCode] = useState('')
  const [confirmingPhone, setConfirmingPhone] = useState(false)
  const [token, setToken] = useState('')
  const [visible, setVisible] = useState(false)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const [refresh, setRefresh] = useState(0)
  const server = useResource(health, refresh)
  const demo = server.data?.mode === 'scripted_demo' || server.data?.local_visit === true
  const canSubmit = demo
    ? confirmingPhone ? code.length === 6 : !!name.trim() && roles.includes(role) && !!phone.trim()
    : !!token.trim()

  function changeNumber() {
    setCode('')
    setError('')
    setConfirmingPhone(false)
  }

  async function submit(event: FormEvent) {
    event.preventDefault()
    if (busy || !server.data || !canSubmit) return
    setError('')
    if (demo && !confirmingPhone) {
      const normalized = phone.trim().replace(/[ ().-]/g, '')
      if (!/^\+?[0-9]{7,15}$/.test(normalized)) {
        setError('Enter a phone number with 7 to 15 digits, including the country code if needed.')
        return
      }
      setConfirmingPhone(true)
      return
    }
    if (demo && code !== visitCode) {
      setError('That code doesn’t match. Try again.')
      return
    }
    setBusy(true)
    try {
      await connect(demo ? demoToken : token.trim(), demo ? { name: name.trim(), role } : undefined)
    } catch (issue) {
      setError(issue instanceof ApiError && [401, 403].includes(issue.status)
        ? demo ? 'Workspace access is unavailable on this server.' : 'That owner access key was not accepted. Check it and try again.'
        : errorText(issue))
    } finally {
      setBusy(false)
    }
  }

  return <div className="entry entry-flow">
    <header className="entry-header entry-frame">
      <Brand onClick={() => { if (!busy) back() }} />
      <button className="entry-button entry-outline" onClick={back} disabled={busy}><ArrowLeft size={17} /> Back to home</button>
    </header>
    <main className="entry-frame entry-flow-body entry-access-body">
      <section className="entry-form-card">
        {server.data ? <>
          <span className="entry-feature-icon">{demo ? <UserRound size={22} aria-hidden="true" /> : <LockKeyhole size={22} aria-hidden="true" />}</span>
          <PageHeading>{demo ? confirmingPhone ? 'Enter your code' : 'Enter CallSaathi' : 'Sign in to CallSaathi'}</PageHeading>
          <p>{demo
            ? confirmingPhone ? <>Your sign-in code is <strong>{visitCode}</strong>.</> : 'Enter your name, role, and phone number for this visit.'
            : 'Enter your workspace’s owner access key.'}</p>
          <form onSubmit={submit} className="entry-sign-in" autoComplete="off">
            {demo ? confirmingPhone ? <>
              <label htmlFor="visit-code">One-time code</label>
              <input id="visit-code" type="text" inputMode="numeric" maxLength={6} value={code}
                onChange={event => setCode(event.target.value.replace(/[^0-9]/g, ''))} required disabled={busy} />
            </> : <>
              <label htmlFor="visit-name">Name</label>
              <input id="visit-name" value={name} onChange={event => setName(event.target.value)} maxLength={80} required disabled={busy} />
              <label htmlFor="visit-role">Role</label>
              <select id="visit-role" value={role} onChange={event => setRole(event.target.value)} required disabled={busy}>
                <option value="" disabled>Choose a role</option>
                {roles.map(option => <option key={option}>{option}</option>)}
              </select>
              <label htmlFor="visit-phone">Phone number</label>
              <input id="visit-phone" type="tel" value={phone} onChange={event => setPhone(event.target.value)}
                placeholder="+91 98765 43210" maxLength={30} required disabled={busy} />
            </> : <>
              <label htmlFor="owner-access-key">Owner access key</label>
              <div className="entry-password">
                <input id="owner-access-key" type={visible ? 'text' : 'password'} autoCapitalize="none" spellCheck={false}
                  required value={token} disabled={busy} onChange={event => setToken(event.target.value)} aria-describedby="access-hint" />
                <button type="button" aria-label={visible ? 'Hide access key' : 'Show access key'}
                  onClick={() => setVisible(!visible)}>{visible ? <EyeOff size={20} /> : <Eye size={20} />}</button>
              </div>
              <small id="access-hint">Use the owner access key configured for this private workspace.</small>
            </>}
            <Problem message={error} />
            <button className="entry-button entry-primary" disabled={busy || !canSubmit}>
              {busy ? 'Opening workspace…' : demo ? confirmingPhone ? 'Enter workspace' : 'Get code' : 'Sign in'} <ArrowRight size={18} />
            </button>
            {demo && confirmingPhone && <button type="button" className="entry-button entry-outline"
              onClick={changeNumber} disabled={busy}>Change phone number</button>}
          </form>
        </> : <>
          <PageHeading>Open CallSaathi</PageHeading>
          {server.error ? <Problem message={server.error} retry={() => setRefresh(count => count + 1)} />
            : <Loading text="Connecting to the workspace…" />}
        </>}
      </section>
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
