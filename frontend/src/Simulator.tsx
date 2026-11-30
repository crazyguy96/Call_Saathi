import { useEffect, useRef, useState, type FormEvent } from 'react'
import { AudioLines, Mic, PhoneIncoming, PhoneOff, Send, Square } from 'lucide-react'
import { callerApi, errorText, routes, type CallEnd, type CallStart, type Mode, type OwnerApi } from './api'
import { Dialog, Loading, Problem, SpeechControls, useRecorder, useResource, useSpeech } from './ui'

const demoContacts = [
  { name: 'Rahul · customer', number: '+12025550102' },
  { name: 'Meera · family', number: '+12025550101' },
]
const demoLine = 'Mera naam Rahul Sharma hai. Mujhe 100 units steel sheets kal shaam tak chahiye. Owner ko bolna quotation bhej de.'
type Turn = { role: 'caller' | 'assistant'; text: string; language?: string | null }

export function Simulator({ api, mode, close, onFinish, onOpen }: {
  api: OwnerApi; mode?: Mode; close: () => void; onFinish: () => void; onOpen: (id: string) => void
}) {
  const [number, setNumber] = useState('')
  const [call, setCall] = useState<CallStart>()
  const [turns, setTurns] = useState<Turn[]>([])
  const [text, setText] = useState('')
  const [consent, setConsent] = useState(false)
  const [closed, setClosed] = useState(false)
  const [busy, setBusy] = useState('')
  const [error, setError] = useState('')
  const [receipt, setReceipt] = useState<CallEnd>()
  const [answered, setAnswered] = useState(false)
  const [seconds, setSeconds] = useState(0)
  const ringDeadline = useRef(0)
  const resolving = useRef(false)
  const autoAttempted = useRef(false)
  const speech = useSpeech()
  const recorder = useRecorder()
  const contacts = useResource(api.contacts, 0)
  const tail = useRef<HTMLDivElement>(null)
  const lastReply = turns.findLast(turn => turn.role === 'assistant')
  const currentMode = call?.mode ?? mode
  const caller = call?.call_token ? callerApi(call.call_id, call.call_token) : null
  const captureBusy = recorder.recording || recorder.starting
  const active = Boolean(caller && !receipt)
  useEffect(() => { tail.current?.scrollIntoView({ block: 'nearest' }) }, [turns])

  function showSession(session: CallStart) {
    setCall(session)
    if (session.ringing_seconds) {
      ringDeadline.current = Date.now() + session.ringing_seconds * 1000
      autoAttempted.current = false
      setSeconds(session.ringing_seconds)
    }
    if (session.greeting) {
      setTurns([{ role: 'assistant', text: session.greeting, language: session.language }])
      speech.speak(session.greeting, session.language)
    }
  }

  async function resolveRing(callId: string, ownerAnswered: boolean) {
    if (resolving.current) return
    resolving.current = true
    setBusy(ownerAnswered ? 'Connecting to the owner…' : 'Handing off to AI…')
    setError('')
    try {
      const session = await api.resolveRinging(callId, ownerAnswered)
      setAnswered(session.route === 'ring_owner')
      showSession(session)
    } catch (error) { setError(errorText(error)) }
    finally { resolving.current = false; setBusy('') }
  }

  useEffect(() => {
    if (!call?.ringing_seconds) return
    const timer = window.setInterval(() => {
      const left = Math.max(0, Math.ceil((ringDeadline.current - Date.now()) / 1000))
      setSeconds(left)
      if (left === 0 && !autoAttempted.current && !resolving.current) {
        autoAttempted.current = true
        void resolveRing(call.call_id, false)
      }
    }, 100)
    return () => window.clearInterval(timer)
  }, [call])

  async function start(event: FormEvent) {
    event.preventDefault()
    if (busy || !number.trim()) return
    setBusy('Routing call…')
    setError('')
    try {
      showSession(await api.start(number.trim()))
    } catch (error) { setError(errorText(error)) }
    finally { setBusy('') }
  }

  async function finish() {
    if (!caller) return
    setClosed(true)
    speech.stop()
    setBusy('Finalizing call…')
    setError('')
    try {
      const end = await caller.end()
      setReceipt(end)
      if (end.analysis_status !== 'failed') setCall(current => current && { ...current, call_token: null })
      onFinish()
    } catch (error) { setError(errorText(error)) }
    finally { setBusy('') }
  }

  async function send(value: string, language?: string | null) {
    if (!caller || !value.trim()) return
    setBusy('Waiting for the assistant…')
    setError('')
    speech.stop()
    try {
      const reply = await caller.message(value.trim())
      setText('')
      setTurns(current => [...current, { role: 'caller', text: value.trim() }, { role: 'assistant', text: reply.text, language: reply.language }])
      setConsent(reply.consent)
      if (reply.closed) { await finish(); return }
      speech.speak(reply.text, reply.language, language ?? 'en-IN')
    } catch (error) { setError(errorText(error)) }
    finally { setBusy('') }
  }

  async function transcribe(blob: Blob, hadConsent: boolean) {
    if (!caller) return
    setBusy('Transcribing audio…')
    setError('')
    try {
      const transcript = await caller.transcribe(blob, hadConsent)
      setText(transcript.text)
      await send(transcript.text, transcript.language)
    } catch (error) { setError(errorText(error)) }
    finally { setBusy('') }
  }

  async function sample() {
    setBusy('Loading demo sample…')
    setError('')
    try {
      const response = await fetch('/hinglish.wav')
      if (!response.ok) throw new Error('The bundled sample is unavailable.')
      await transcribe(new Blob([await response.arrayBuffer()], { type: 'audio/wav' }), consent)
    } catch (error) { setError(errorText(error)) }
    finally { setBusy('') }
  }

  return <Dialog title="Simulated call" close={close} locked={Boolean(busy || captureBusy || (active && !closed))}>
    <div className="dialog-body">
      <p className="muted mode-caption">{currentMode === 'live' ? 'Live AI' : currentMode === 'scripted_demo' ? 'Key-free demo' : 'Simulated telephony'}</p>
      {!call && <form onSubmit={start} className="stack">
        <p>{currentMode === 'live' ? 'Choose a saved contact or enter a phone number to test your routing rules.' : 'Choose a demo caller or enter a phone number to test your routing rules.'}</p>
        {currentMode === 'live' ? Boolean(contacts.data?.length) && <label>Saved contact<select value={contacts.data?.some(contact => contact.number === number) ? number : ''} disabled={Boolean(busy)} onChange={event => setNumber(event.target.value)}>
          <option value="">Choose a contact</option>{contacts.data?.map(contact => <option key={contact.contact_id} value={contact.number}>{contact.name}</option>)}
        </select></label> : <div className="actions">{demoContacts.map(contact => <button className="secondary" type="button" key={contact.number} disabled={Boolean(busy)} aria-pressed={number === contact.number} onClick={() => setNumber(contact.number)}>{contact.name}</button>)}</div>}
        <label>Caller phone number<input value={number} onChange={event => setNumber(event.target.value)} type="tel" autoComplete="off" placeholder="+12025550102" required /></label>
        <button className="primary" disabled={Boolean(busy) || !number.trim()}><PhoneIncoming size={18} /> Start simulated call</button>
      </form>}
      {call && !caller && !receipt && <div className="panel route-result">
        <h3>{answered ? 'You answered the call' : call.ringing_seconds ? 'Unknown caller is ringing' : routes[call.route]}</h3>
        <p>{answered ? 'You took this simulated call.' : call.ringing_seconds ? (seconds > 0 ? 'AI will answer in ' + seconds + ' seconds if you leave it ringing.' : 'The ring timer has ended.') : call.route === 'ring_owner' ? 'The rules routed this simulated call to you.' : 'The rules blocked this simulated call.'}</p>
        <div className="actions">
          {!answered && call.route === 'ring_owner' && (!call.ringing_seconds || seconds > 0) && <button className="primary" disabled={Boolean(busy)} onClick={() => call.ringing_seconds ? void resolveRing(call.call_id, true) : setAnswered(true)}><PhoneIncoming size={17} /> Answer as owner</button>}
          {call.ringing_seconds && seconds === 0 && error && !busy && <button className="secondary" onClick={() => void resolveRing(call.call_id, false)}>Retry AI handoff</button>}
          <button className="secondary" disabled={Boolean(busy)} onClick={close}>{call.ringing_seconds ? 'Cancel simulation' : 'Done'}</button>
        </div>
      </div>}
      {call && (caller || receipt) && <div className="stack">
        <div className="split"><strong>{routes[call.route]}</strong><span className="chip">{consent ? 'Recording consent granted' : 'Recording consent pending'}</span></div>
        <div className="conversation" aria-label="Caller conversation" aria-live="polite">{turns.map((turn, index) =>
          <div key={index} className={'bubble ' + (turn.role === 'caller' ? 'mine' : '')}><span>{turn.role === 'caller' ? 'Caller' : 'Receptionist'}</span><p>{turn.text}</p></div>,
        )}<div ref={tail} /></div>
        {!closed && <>
          <form className="stack" onSubmit={event => { event.preventDefault(); if (!busy && !captureBusy) void send(text) }}>
            <label>Caller reply<textarea value={text} onChange={event => setText(event.target.value)} rows={2} placeholder="Type a reply…" disabled={Boolean(busy) || captureBusy} /></label>
            <div className="actions">
              <button className="primary" disabled={!text.trim() || Boolean(busy) || captureBusy}><Send size={17} /> Send reply</button>
              {currentMode === 'live' && <button type="button" className="secondary" disabled={Boolean(busy) || recorder.starting || speech.speaking} onClick={() => recorder.recording ? recorder.stop() : void recorder.start(blob => void transcribe(blob, consent))}>{recorder.recording ? <Square size={16} /> : <Mic size={17} />}{recorder.recording ? 'Stop · ' + recorder.duration + 's' : recorder.starting ? 'Opening microphone…' : 'Record reply'}</button>}
              {lastReply && <SpeechControls speech={speech} text={lastReply.text} language={lastReply.language ?? null} disabled={Boolean(busy) || captureBusy} />}
            </div>
          </form>
          {currentMode === 'scripted_demo' && <div className="actions">
            <button className="secondary" disabled={Boolean(busy)} onClick={() => setText(consent ? demoLine : 'Yes, I agree to the recording.')}>{consent ? 'Fill sample request' : 'Fill consent reply'}</button>
            <button className="secondary" disabled={!consent || Boolean(busy)} onClick={() => void sample()}><AudioLines size={18} /> Use demo audio</button>
          </div>}
          <button className="secondary danger" disabled={Boolean(busy) || captureBusy} onClick={() => void finish()}><PhoneOff size={18} /> End call</button>
        </>}
        {closed && !receipt && !busy && <button className="secondary" onClick={() => void finish()}>Retry finalization</button>}
        {receipt && <div className="panel route-result">
          <h3>{receipt.status === 'discarded' ? 'Call discarded' : receipt.analysis_status === 'ready' ? 'Call recap is ready' : receipt.analysis_status === 'pending' ? 'Recap is processing' : receipt.analysis_status === 'failed' ? 'Call saved. Analysis failed.' : 'Call saved without a recap'}</h3>
          {receipt.status === 'discarded' ? <p>No call record was saved.</p> : <div className="actions">
            <button className="primary" onClick={() => onOpen(receipt.call_id)}>{receipt.analysis_status === 'ready' ? 'View call recap' : 'Open call details'}</button>
            {receipt.analysis_status === 'failed' && caller && <button className="secondary" disabled={Boolean(busy)} onClick={() => void finish()}>Retry analysis</button>}
          </div>}
        </div>}
      </div>}
      {(busy || recorder.starting) && <Loading text={busy || 'Requesting microphone access…'} />}
      <Problem message={error || recorder.error || speech.speechError} />
    </div>
  </Dialog>
}
