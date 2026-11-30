import { useEffect, useRef, useState, type FormEvent } from 'react'
import { BriefcaseBusiness, GraduationCap, Store, UserRound } from 'lucide-react'
import brandMark from './assets/callsaathi-mark.png'
import { Problem } from './ui'

const profiles = [
  { key: 'student', label: 'Student', icon: GraduationCap },
  { key: 'businessperson', label: 'Businessperson', icon: BriefcaseBusiness },
  { key: 'owner', label: 'Business owner', icon: Store },
  { key: 'individual', label: 'Individual', icon: UserRound },
] as const
type Category = typeof profiles[number]['key']
type Owner = { name: string; lastFour: string; category: Category }
const storageKey = 'callsaathi.owner-setup.v1'
const steps = ['Your details', 'Verification', 'Category']

export function loadOwner(): Owner | null {
  try {
    const value = JSON.parse(localStorage.getItem(storageKey) ?? 'null') as Owner | null
    if (value && typeof value.name === 'string' && value.name.trim() && /^\d{4}$/.test(value.lastFour)
      && profiles.some(profile => profile.key === value.category)) return value
  } catch { /* Use the setup screen when the browser has no saved profile. */ }
  return null
}

export function saveOwner(value: Owner) {
  try { localStorage.setItem(storageKey, JSON.stringify(value)) }
  catch { /* The profile remains usable for the current page session. */ }
}

export function ownerCategory(value: Owner) {
  return profiles.find(profile => profile.key === value.category)?.label
}

export function Onboarding({ onComplete }: { onComplete: (owner: Owner) => void }) {
  const [step, setStep] = useState(0)
  const [name, setName] = useState('')
  const [phone, setPhone] = useState('')
  const [code, setCode] = useState('')
  const [challenge, setChallenge] = useState({ code: '', expires: 0 })
  const [category, setCategory] = useState<Category>()
  const [error, setError] = useState('')
  const heading = useRef<HTMLHeadingElement>(null)
  const digits = phone.replace(/\D/g, '')
  const lastFour = digits.slice(-4)
  useEffect(() => { heading.current?.focus() }, [step])

  function issueCode() {
    const random = window.crypto.getRandomValues(new Uint32Array(1))[0]
    setChallenge({ code: String(100_000 + random % 900_000), expires: Date.now() + 5 * 60_000 })
    setCode('')
    setError('')
  }

  function submit(event: FormEvent) {
    event.preventDefault()
    setError('')
    if (step === 0) {
      if (!name.trim()) { setError('Enter your name.'); return }
      if (!/^\+?[0-9 ().-]+$/.test(phone.trim()) || digits.length < 8 || digits.length > 15) {
        setError('Enter a phone number with 8 to 15 digits, including the country code if needed.')
        return
      }
      issueCode()
      setStep(1)
    } else if (step === 1) {
      if (Date.now() >= challenge.expires) { setError('This code expired. Get a new code to continue.'); return }
      if (code !== challenge.code) { setError('That code doesn’t match. Check the six digits and try again.'); return }
      setChallenge({ code: '', expires: 0 })
      setCode('')
      setStep(2)
    } else if (category) {
      onComplete({ name: name.trim(), lastFour, category })
    }
  }

  return <main className="setup">
    <section className="setup-card panel" aria-labelledby="setup-heading">
      <div className="brand setup-brand"><img className="brand-icon" src={brandMark} alt="" /><span>CallSaathi</span></div>
      <ol className="setup-steps" aria-label="Setup progress">
        {steps.map((label, index) => <li key={label} aria-current={index === step ? 'step' : undefined}>{label}</li>)}
      </ol>
      <div className="setup-intro">
        <h1 id="setup-heading" ref={heading} tabIndex={-1}>{['Set up your profile', 'Verify your number', 'How will you use CallSaathi?'][step]}</h1>
        <p>{['Enter your name and phone number to get started.', 'Enter the six-digit code for the number ending in ' + lastFour + '.', 'Choose the category that fits you best.'][step]}</p>
      </div>
      <form className="stack" onSubmit={submit} noValidate>
        {step === 0 && <div className="stack compact">
          <label>Full name<input autoComplete="name" value={name} maxLength={80} onChange={event => setName(event.target.value)} required /></label>
          <label>Phone number<input type="tel" autoComplete="tel" value={phone} maxLength={30} onChange={event => setPhone(event.target.value)} placeholder="+91 98765 43210" required /></label>
        </div>}
        {step === 1 && <div className="stack compact">
          <div className="setup-code" aria-live="polite"><p>Your demo code</p><strong>{challenge.code}</strong><p>Shown here for local testing. Expires in five minutes.</p></div>
          <label>Verification code<input inputMode="numeric" autoComplete="one-time-code" value={code} maxLength={6} onChange={event => setCode(event.target.value.replace(/\D/g, ''))} required /></label>
          <div className="actions"><button type="button" className="text-button" onClick={issueCode}>Get a new code</button><button type="button" className="text-button" onClick={() => { setCode(''); setError(''); setChallenge({ code: '', expires: 0 }); setStep(0) }}>Change number</button></div>
        </div>}
        {step === 2 && <fieldset className="setup-categories"><legend>Category</legend>
          {profiles.map(({ key, label, icon: Icon }) => <label key={key}><input type="radio" name="category" value={key} checked={category === key} onChange={() => setCategory(key)} /><Icon size={19} />{label}</label>)}
        </fieldset>}
        <Problem message={error} />
        <button className="primary" disabled={step === 1 ? code.length !== 6 : step === 2 && !category}>{['Get verification code', 'Verify number', 'Open CallSaathi'][step]}</button>
      </form>
      {step === 0 && <details className="phone-setup">
        <summary>Using an iPhone with Jio?</summary>
        <p>You can finish setup and try simulated calls without forwarding your number.</p>
        <p>To answer real calls, CallSaathi first needs a connected Indian phone number. When forwarding applies, Jio sends the call to that number and the CallSaathi receptionist answers from there.</p>
        <ol>
          <li>Wait until CallSaathi provides a connected 10-digit destination number.</li>
          <li>In MyJio, open Profile → Mobile Settings → Service Settings → Call Forwarding → Voice.</li>
          <li>Choose No Answer to let your iPhone ring first. Verify your SIM, then enter the connected number and confirm.</li>
          <li>To turn it off, return to the same MyJio screen, select the active forwarding type and tap Disable.</li>
        </ol>
        <p>Jio lists forwarding as free with an active plan. The assistant’s destination number is a separate service.</p>
        <p><a href="https://www.jio.com/help/faq/mobile/services/hd-voice/how-can-i-activate-call-forwarding-service/" target="_blank" rel="noreferrer">Jio forwarding help</a></p>
      </details>}
    </section>
  </main>
}
