import { useEffect, useRef, useState, type CSSProperties, type FormEvent } from 'react'
import { Mic, PhoneIncoming, PhoneOff, Square, Volume2 } from 'lucide-react'
import { callerApi, errorText, routes, type CallEnd, type CallStart, type Mode, type OwnerApi } from './api'
import { Dialog, Loading, Problem, useRecorder, useResource, useSpeech } from './ui'
import { useBrowserVoice } from './useBrowserVoice'
import { useTurnDetection } from './useTurnDetection'

const demoContacts = [
  { name: 'Rahul · customer', number: '+12025550102' },
  { name: 'Meera · family', number: '+12025550101' },
]
const bars = [12, 20, 33, 23, 42, 53, 35, 43, 24, 18, 11]
type Phase = 'speaking' | 'listening' | 'thinking' | 'paused'
type SpokenReply = { text: string; language: string | null; fallback?: string; endsCall?: boolean }

export function Simulator({ api, mode, close, onFinish, onOpen }: {
  api: OwnerApi; mode?: Mode; close: () => void; onFinish: () => void; onOpen: (id: string) => void
}) {
  const [number, setNumber] = useState('')
  const [call, setCall] = useState<CallStart>()
  const [consent, setConsent] = useState(false)
  const [closed, setClosed] = useState(false)
  const [busy, setBusy] = useState('')
  const [error, setError] = useState('')
  const [recordingError, setRecordingError] = useState('')
  const audioUploads = useRef(Promise.resolve())
  const [receipt, setReceipt] = useState<CallEnd>()
  const [answered, setAnswered] = useState(false)
  const [seconds, setSeconds] = useState(0)
  const [phase, setPhase] = useState<Phase>('paused')
  const [retry, setRetry] = useState<'listen' | 'replay'>('listen')
  const lastReply = useRef<SpokenReply | null>(null)
  const revision = useRef(0)
  const finalizing = useRef(false)
  const ringDeadline = useRef(0)
  const resolving = useRef(false)
  const autoAttempted = useRef(false)
  const meter = useRef<HTMLDivElement>(null)
  const speech = useSpeech(api.speech)
  const recorder = useRecorder(true)
  const browserVoice = useBrowserVoice()
  const contacts = useResource(api.contacts, 0)
  const settings = useResource(api.settings, 0)
  const currentMode = call?.mode ?? mode
  const canRecord = typeof navigator.mediaDevices?.getUserMedia === 'function' && typeof MediaRecorder !== 'undefined'
  const hasCaller = Boolean(call?.call_token)
  const micOpening = recorder.starting || browserVoice.state === 'starting'
  const speaking = phase === 'speaking'
  const listening = phase === 'listening'

  useEffect(() => () => { revision.current++ }, [])
  useEffect(() => {
    if (!listening) return
    const microphoneError = recorder.error || browserVoice.error
    if (microphoneError) {
      revision.current++
      void recorder.stop()
      browserVoice.cancel()
      pause(microphoneError)
    }
  }, [listening, recorder.error, browserVoice.error])

  useTurnDetection(listening && currentMode === 'live' ? recorder.stream : undefined, meter, speech.prepare, recorder.stop, reason => {
    revision.current++
    void recorder.stop()
    pause(reason)
  })

  function pause(reason: string, next: 'listen' | 'replay' = 'listen') {
    setRetry(next)
    setError(reason)
    setPhase('paused')
  }

  function listen(session: CallStart, hasConsent: boolean) {
    if (!session.call_token) return
    const turn = ++revision.current
    const caller = callerApi(session.call_id, session.call_token)
    setRetry('listen')
    setError('')
    setPhase('listening')

    async function send(text: string, language?: string | null) {
      if (revision.current !== turn) return
      setPhase('thinking')
      try {
        const reply = await caller.message(text.trim())
        if (revision.current !== turn) return
        setConsent(reply.consent)
        play(session, {
          text: reply.text, language: reply.language, fallback: language ?? undefined, endsCall: reply.closed,
        }, reply.consent)
      } catch (cause) {
        if (revision.current === turn) pause(errorText(cause))
      }
    }

    const lastLanguage = lastReply.current?.language
    const language = lastLanguage && lastLanguage !== 'mixed' && hasConsent ? lastLanguage
      : settings.data?.preferred_language === 'mixed' ? 'en-IN' : settings.data?.preferred_language ?? 'en-IN'
    let transcript = ''
    void recorder.start(async clip => {
      if (hasConsent) await saveClip(session, clip)
      if (revision.current !== turn) return
      if (session.mode === 'scripted_demo') {
        if (transcript) await send(transcript, language)
        return
      }
      setPhase('thinking')
      try {
        const result = await caller.transcribe(clip, false)
        await send(result.text, result.language)
      } catch (cause) {
        if (revision.current === turn) pause(errorText(cause))
      }
    }).then(stream => {
      if (!stream || revision.current !== turn || session.mode !== 'scripted_demo') return
      browserVoice.start(language, text => {
        if (revision.current !== turn) return
        transcript = text
        setPhase('thinking')
        void recorder.stop()
      }, stream.getAudioTracks()[0])
    })

  }

  function saveClip(session: CallStart, clip: Blob) {
    const token = session.call_token
    if (!token) return
    audioUploads.current = audioUploads.current.then(async () => {
      try { await callerApi(session.call_id, token).saveAudio(clip) }
      catch (cause) { setRecordingError('Part of the recording could not be saved. ' + errorText(cause)) }
    })
    return audioUploads.current
  }

  function play(session: CallStart, reply: SpokenReply, hasConsent: boolean) {
    const turn = ++revision.current
    lastReply.current = reply
    setError('')
    setPhase('speaking')
    speech.speak(reply.text, reply.language, reply.fallback, played => {
      if (revision.current !== turn) return
      if (reply.endsCall && played) void finish(session)
      else if (played) listen(session, hasConsent)
      else pause('The voice could not play. Replay the reply to continue.', 'replay')
    }, hasConsent ? clip => { void saveClip(session, clip) } : undefined)
  }

  function showSession(session: CallStart) {
    setCall(session)
    if (session.ringing_seconds) {
      ringDeadline.current = Date.now() + session.ringing_seconds * 1000
      autoAttempted.current = false
      setSeconds(session.ringing_seconds)
    }
    if (session.greeting) play(session, { text: session.greeting, language: session.language }, false)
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
    } catch (cause) { setError(errorText(cause)) }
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
    if (!canRecord || (currentMode === 'scripted_demo' && !browserVoice.available)) {
      setError('This browser cannot record and recognize a simulated call. Open the preview in Chrome with microphone access.')
      return
    }
    speech.prepare()
    setBusy('Routing call…')
    setError('')
    try {
      showSession(await api.start(number.trim()))
    } catch (cause) { setError(errorText(cause)) }
    finally { setBusy('') }
  }

  async function finish(session: CallStart) {
    if (!session.call_token || finalizing.current) return
    finalizing.current = true
    revision.current++
    setClosed(true)
    browserVoice.cancel()
    speech.stop()
    setBusy('Ending call…')
    setError('')
    try {
      await recorder.stop()
      recorder.cancel()
      await audioUploads.current
      const end = await callerApi(session.call_id, session.call_token).end()
      setReceipt(end)
      if (end.status === 'discarded') setRecordingError('')
      if (end.analysis_status !== 'failed') setCall(current => current && { ...current, call_token: null })
      onFinish()
    } catch (cause) { setError(errorText(cause)) }
    finally { finalizing.current = false; setBusy('') }
  }

  const voiceStatus = speaking ? (speech.playing ? 'Receptionist is speaking…' : 'Connecting voice…')
    : listening ? (micOpening ? 'Opening microphone…' : 'Listening…')
    : phase === 'thinking' ? 'Thinking…' : 'Call paused'
  const waveState = speech.playing ? 'speaking' : recorder.recording ? 'recording'
    : browserVoice.hearing ? 'hearing' : listening && !micOpening ? 'listening'
    : phase === 'thinking' || speaking || micOpening ? 'waiting' : 'idle'

  return <Dialog title="Simulated call" close={close} locked={Boolean(busy || (hasCaller && !closed))}>
    <div className="dialog-body">
      {!hasCaller && !receipt && <p className="muted mode-caption">{currentMode === 'live' ? 'Live AI' : 'Simulated calls'}</p>}
      {!call && <form onSubmit={start} className="stack">
        <p>{currentMode === 'live' ? 'Choose a saved contact or enter a phone number to start a voice call.' : 'Choose a sample caller or enter a phone number to start a voice call.'}</p>
        {currentMode === 'live' ? Boolean(contacts.data?.length) && <label>Saved contact<select value={contacts.data?.some(contact => contact.number === number) ? number : ''} disabled={Boolean(busy)} onChange={event => setNumber(event.target.value)}>
          <option value="">Choose a contact</option>{contacts.data?.map(contact => <option key={contact.contact_id} value={contact.number}>{contact.name}</option>)}
        </select></label> : <div className="actions">{demoContacts.map(contact => <button className="secondary" type="button" key={contact.number} disabled={Boolean(busy)} aria-pressed={number === contact.number} onClick={() => setNumber(contact.number)}>{contact.name}</button>)}</div>}
        <label>Caller phone number<input value={number} onChange={event => setNumber(event.target.value)} type="tel" autoComplete="off" placeholder="+12025550102" required /></label>
        <button className="primary" disabled={Boolean(busy) || !number.trim()}><PhoneIncoming size={18} /> Start simulated call</button>
      </form>}
      {call && !hasCaller && !receipt && <div className="panel route-result">
        <h3>{answered ? 'You answered the call' : call.ringing_seconds ? 'Unknown caller is ringing' : routes[call.route]}</h3>
        <p>{answered ? 'You took this simulated call.' : call.ringing_seconds ? (seconds > 0 ? 'AI will answer in ' + seconds + ' seconds if you leave it ringing.' : 'The ring timer has ended.') : call.route === 'ring_owner' ? 'The rules routed this simulated call to you.' : 'The rules blocked this simulated call.'}</p>
        <div className="actions">
          {!answered && call.route === 'ring_owner' && (!call.ringing_seconds || seconds > 0) && <button className="primary" disabled={Boolean(busy)} onClick={() => call.ringing_seconds ? void resolveRing(call.call_id, true) : setAnswered(true)}><PhoneIncoming size={17} /> Answer as owner</button>}
          {call.ringing_seconds && seconds === 0 && error && !busy && <button className="secondary" onClick={() => void resolveRing(call.call_id, false)}>Retry AI handoff</button>}
          <button className="secondary" disabled={Boolean(busy)} onClick={close}>{call.ringing_seconds ? 'Cancel simulation' : 'Done'}</button>
        </div>
      </div>}
      {call && (hasCaller || receipt) && <div className="stack">
        {!closed && <div className="voice-stage call-voice">
          <div ref={meter} className="voice-wave" data-state={waveState} aria-hidden="true">
            {bars.map((height, index) => <span key={index} style={{
              '--bar-height': height + 'px', '--bar-delay': -(index * 113 % 730) + 'ms',
            } as CSSProperties} />)}
          </div>
          <p className="assistant-status" role="status">{voiceStatus}</p>
          {consent && <span className="muted">Recording this call</span>}
          <div className="actions">
            {phase === 'paused' && <button className="secondary" onClick={() => {
              if (retry === 'replay' && lastReply.current) play(call, lastReply.current, consent)
              else listen(call, consent)
            }}>{retry === 'replay' ? <Volume2 size={17} /> : <Mic size={17} />}{retry === 'replay' ? 'Replay reply' : 'Resume listening'}</button>}
            {speaking && speech.playing && consent && !lastReply.current?.endsCall && <button className="secondary" onClick={() => {
              speech.stop()
              listen(call, consent)
            }}><Square size={17} /> Interrupt</button>}
            <button className="secondary danger" onClick={() => void finish(call)}><PhoneOff size={18} /> End call</button>
          </div>
        </div>}
        {closed && !receipt && !busy && <button className="secondary" onClick={() => void finish(call)}>Retry finalization</button>}
        {receipt && <div className="panel route-result">
          <h3>{receipt.status === 'discarded' ? 'Call discarded' : receipt.analysis_status === 'ready' ? 'Call recap is ready' : receipt.analysis_status === 'pending' ? 'Recap is processing' : receipt.analysis_status === 'failed' ? 'Call saved. Analysis failed.' : 'Call saved without a recap'}</h3>
          {receipt.status === 'discarded' ? <p>No call record was saved.</p> : <div className="actions">
            <button className="primary" onClick={() => onOpen(receipt.call_id)}>{receipt.analysis_status === 'ready' ? 'View call recap' : 'Open call details'}</button>
            {receipt.analysis_status === 'failed' && hasCaller && <button className="secondary" disabled={Boolean(busy)} onClick={() => void finish(call)}>Retry analysis</button>}
          </div>}
        </div>}
      </div>}
      {busy && <Loading text={busy} />}
      <Problem message={error} />
      <Problem message={recordingError} />
    </div>
  </Dialog>
}
