import { useCallback, useEffect, useRef, useState, type CSSProperties } from 'react'
import { AudioLines, Bell, Keyboard, Mic, Plus, Send, Square, Volume2 } from 'lucide-react'
import { errorText, type AssistantTurn, type Mode, type OwnerApi } from './api'
import { Loading, Problem, useRecorder, useResource, useSpeech } from './ui'
import { useBrowserVoice } from './useBrowserVoice'

export type Exchange = { text: string; reply?: AssistantTurn }
const questions = ['What have I missed today?', 'Tell me my pending tasks', 'Who needs a callback?']
const waveform = [10, 16, 24, 20, 35, 44, 30, 38, 24, 18, 11]
const voicePreference = 'callsaathi.assistantVoice'

export function AssistantPage({
  api, mode, timezone, ownerName, version, exchanges, draft, setDraft, send, reset, busy, error,
  openCall, openTask, openNotifications, routeRules,
}: {
  api: OwnerApi; mode?: Mode; timezone: string; ownerName: string; version: number
  exchanges: Exchange[]; draft: string; setDraft: (value: string) => void
  send: (value: string, confirmationId?: string) => Promise<AssistantTurn | undefined>; reset: () => void; busy: boolean; error: string
  openCall: (id: string) => void; openTask: (id: string) => void; openNotifications: () => void
  routeRules: (text: string) => void
}) {
  const [voiceURI, setVoiceURI] = useState(() => localStorage.getItem(voicePreference) ?? '')
  const speech = useSpeech(voiceURI)
  const recorder = useRecorder()
  const browserVoice = useBrowserVoice()
  const { data: settings } = useResource(api.settings, 0)
  const readCalls = useCallback((signal: AbortSignal) => api.calls('', signal), [api])
  const calls = useResource(readCalls, version)
  const transcriptEnd = useRef<HTMLDivElement>(null)
  const wave = useRef<HTMLDivElement>(null)
  const voiceTurn = useRef(0)
  const [view, setView] = useState<'voice' | 'text'>('voice')
  const [resume, setResume] = useState(false)
  const [transcribing, setTranscribing] = useState(false)
  const [transcriptionError, setTranscriptionError] = useState('')
  const lastReply = exchanges.findLast(item => item.reply)?.reply

  useEffect(() => () => { voiceTurn.current++ }, [])
  useEffect(() => {
    if (view === 'text' && exchanges.length) transcriptEnd.current?.scrollIntoView({ block: 'nearest' })
  }, [view, exchanges, busy])

  useEffect(() => {
    const meter = wave.current
    const stream = recorder.stream
    if (!meter || !stream || typeof AudioContext === 'undefined' ||
      window.matchMedia('(prefers-reduced-motion: reduce)').matches) return

    const context = new AudioContext()
    const source = context.createMediaStreamSource(stream)
    const analyser = context.createAnalyser()
    analyser.fftSize = 512
    source.connect(analyser)
    const samples = new Float32Array(analyser.fftSize)
    let frame = 0
    let level = 0
    function measure() {
      analyser.getFloatTimeDomainData(samples)
      const meanSquare = samples.reduce((sum, sample) => sum + sample * sample, 0) / samples.length
      level += (Math.min(1, Math.sqrt(meanSquare) * 7) - level) * .24
      meter?.style.setProperty('--voice-level', level.toFixed(3))
      frame = requestAnimationFrame(measure)
    }
    void context.resume().then(() => { if (context.state === 'running') measure() }).catch(() => {})
    return () => {
      cancelAnimationFrame(frame)
      source.disconnect()
      meter.style.removeProperty('--voice-level')
      void context.close().catch(() => {})
    }
  }, [recorder.stream])

  const live = mode === 'live'
  const captureAvailable = live
    ? typeof navigator.mediaDevices?.getUserMedia === 'function' && typeof MediaRecorder !== 'undefined'
    : browserVoice.available
  const starting = recorder.starting || browserVoice.state === 'starting'
  const listening = recorder.recording || browserVoice.state === 'listening'
  const processing = transcribing || browserVoice.state === 'finishing'
  const working = busy || starting || listening || processing
  const language = settings?.preferred_language && settings.preferred_language !== 'mixed' ? settings.preferred_language : 'en-IN'
  const voiceOptions = speech.voices.filter(voice => /^(en|hi)(-|$)/i.test(voice.lang))
  const selectedVoice = voiceOptions.find(voice => voice.voiceURI === voiceURI)
  const voiceError = transcriptionError || recorder.error || browserVoice.error || speech.speechError
  const selectedQuestion = /^What did .+ request in call call_.*\?$/.test(draft) ? draft : ''
  const ruleQuestion = lastReply?.text.includes('review and confirm the changes') ? exchanges.at(-1)?.text : undefined

  function stopVoice() {
    voiceTurn.current++
    setResume(false)
    browserVoice.cancel()
    recorder.cancel()
    speech.stop()
    setTranscribing(false)
    setTranscriptionError('')
  }

  async function askByVoice(text: string, turn: number, followUp: boolean, fallback = language, confirmationId?: string) {
    const reply = await send(text, confirmationId)
    if (!reply || turn !== voiceTurn.current) return
    speech.speak(reply.text, reply.language, fallback, followUp && !reply.pending_confirmation_id
      ? () => { if (turn === voiceTurn.current) setResume(true) }
      : undefined)
  }

  const beginCapture = () => {
    const turn = ++voiceTurn.current
    setTranscriptionError('')
    if (!live) {
      browserVoice.start(language, text => void askByVoice(text, turn, true))
      return
    }
    void recorder.start(async blob => {
      if (turn !== voiceTurn.current) return
      setTranscribing(true)
      try {
        const result = await api.transcribe(blob)
        if (turn !== voiceTurn.current) return
        setTranscribing(false)
        await askByVoice(result.text, turn, true, result.language ?? language)
      } catch (error) {
        if (turn === voiceTurn.current) setTranscriptionError(errorText(error))
      } finally {
        if (turn === voiceTurn.current) setTranscribing(false)
      }
    })
  }
  const captureNext = useRef(beginCapture)
  useEffect(() => { captureNext.current = beginCapture })
  useEffect(() => {
    if (!resume || working || speech.speaking || view !== 'voice') return
    const timer = window.setTimeout(() => {
      setResume(false)
      if (captureAvailable) captureNext.current()
    }, 400)
    return () => window.clearTimeout(timer)
  }, [resume, working, speech.speaking, view, captureAvailable])

  function pressVoice() {
    if (speech.speaking) { speech.stop(); return }
    if (listening) { recorder.recording ? recorder.stop() : browserVoice.stop(); return }
    setResume(false)
    beginCapture()
  }

  function useQuestion(question: string) {
    stopVoice()
    if (view === 'voice') void askByVoice(question, voiceTurn.current, false)
    else void send(question)
  }

  function decideChange(decision: 'Confirm' | 'Cancel') {
    const confirmationId = lastReply?.pending_confirmation_id
    if (!confirmationId) return
    stopVoice()
    if (view === 'voice') void askByVoice(decision, voiceTurn.current, false, language, confirmationId)
    else void send(decision, confirmationId)
  }

  const confirmationActions = lastReply?.pending_confirmation_id && <div className="actions">
    <button type="button" className="primary" disabled={busy} onClick={() => decideChange('Confirm')}>Confirm change</button>
    <button type="button" className="secondary" disabled={busy} onClick={() => decideChange('Cancel')}>Cancel</button>
  </div>
  const voiceLabel = speech.speaking ? 'Stop reply' : listening ? 'Finish speaking' : 'Start speaking'
  const status = starting ? 'Opening the microphone…'
    : listening ? 'Listening…' : processing ? 'Transcribing…'
    : busy ? 'Thinking…' : speech.playing ? 'CallSaathi is speaking…' : speech.speaking ? 'Starting playback…'
    : resume ? 'Ready for your follow-up…' : 'Tap the microphone to ask a question.'
  const voiceState = speech.playing ? 'speaking' : recorder.recording ? 'recording'
    : browserVoice.hearing ? 'hearing' : listening ? 'listening'
    : busy || starting || processing || speech.speaking ? 'waiting' : 'idle'
  const hour = Number(new Intl.DateTimeFormat('en-GB', { hour: 'numeric', hourCycle: 'h23', timeZone: timezone }).format(new Date()))
  const greeting = hour < 12 ? 'Good morning' : hour < 17 ? 'Good afternoon' : 'Good evening'
  const metrics = [
    { label: 'Total calls', count: calls.data?.length },
    { label: 'AI handled', count: calls.data?.filter(call => call.route === 'ai_handle' || call.route === 'take_message').length },
    { label: 'Important', count: calls.data?.filter(call => call.urgency === 'high').length },
  ]

  return <section className="assistant-dash" aria-label="AI Assistant">
    <header className="assistant-dash-heading">
      <div><h1>{greeting}, {ownerName.split(/\s+/)[0]}</h1><p>AI Assistant</p></div>
      <button type="button" className="assistant-notifications" aria-label="Open notifications" onClick={openNotifications}><Bell size={19} /></button>
    </header>
    <dl className="assistant-metrics" aria-label="Call overview">
      {metrics.map(({ label, count }) => <div key={label}><dt>{label}</dt><dd>{count ?? '–'}</dd></div>)}
    </dl>
    <div className="assistant-mode">
      <div className="assistant-mode-switch" role="group" aria-label="Conversation mode">
        <button type="button" aria-pressed={view === 'voice'} onClick={() => { if (view !== 'voice') setView('voice') }}><AudioLines size={15} /> Voice</button>
        <button type="button" aria-pressed={view === 'text'} onClick={() => { if (view !== 'text') { stopVoice(); setView('text') } }}><Keyboard size={15} /> Text</button>
      </div>
      {exchanges.length > 0 && <button type="button" className="assistant-action" disabled={busy} onClick={() => { stopVoice(); reset() }}><Plus size={15} /> New conversation</button>}
    </div>
    {view === 'voice' ? <div className="assistant-voice">
      <h2>How can I help you?</h2>
      <div className="voice-stage">
        <div className="voice-wave" ref={wave} data-state={voiceState} aria-hidden="true">
          {waveform.map((height, index) => <span key={index}
            style={{ '--bar-height': height + 'px', '--bar-delay': -(index * 137 % 730) + 'ms' } as CSSProperties} />)}
        </div>
        <p className="assistant-status" role="status">{captureAvailable || speech.speaking || busy ? status : 'Microphone unavailable in this browser.'}</p>
        <button type="button" className="primary"
          disabled={starting || processing || busy || (!captureAvailable && !speech.speaking)} onClick={pressVoice}>
          {speech.speaking || listening ? <Square size={16} /> : <Mic size={17} />}{voiceLabel}
        </button>
      </div>
      {!captureAvailable && <p className="assistant-advice">Pick a question below or switch to Text.</p>}
      {voiceOptions.length > 0 && <div className="assistant-voice-picker">
        <label>Assistant voice<select value={selectedVoice?.voiceURI ?? ''} onChange={event => {
          const value = event.target.value
          setVoiceURI(value)
          localStorage.setItem(voicePreference, value)
        }} disabled={working || speech.speaking}>
          <option value="">Automatic by language</option>
          {voiceOptions.map(voice => <option key={voice.voiceURI} value={voice.voiceURI}>{voice.name} ({voice.lang})</option>)}
        </select></label>
        <button type="button" className="secondary" disabled={working || speech.speaking} onClick={() => {
          setResume(false)
          const previewLanguage = selectedVoice?.lang ?? language
          const sample = /^hi(-|$)/i.test(previewLanguage)
            ? 'नमस्ते, मैं कॉलसाथी हूँ। आज मैं आपकी कैसे मदद करूँ?'
            : 'Hi, I’m CallSaathi. How can I help you today?'
          speech.speak(sample, previewLanguage)
        }}><Volume2 size={16} /> Preview voice</button>
      </div>}
      <div className="assistant-questions" aria-label="Ready-to-use questions">
        {[...(selectedQuestion ? [selectedQuestion] : []), ...questions].map(question =>
          <button type="button" key={question} disabled={working || speech.speaking} onClick={() => useQuestion(question)}>
            {question === selectedQuestion ? 'Ask about the selected call' : question}
          </button>,
        )}
      </div>
      <div className="assistant-voice-actions">
        {(starting || listening || resume) && <button type="button" className="assistant-action" onClick={stopVoice}>Pause listening</button>}
        {lastReply && <button type="button" className="assistant-action" disabled={working || speech.speaking}
          onClick={() => { setResume(false); speech.speak(lastReply.text, lastReply.language, language) }}><Volume2 size={15} /> Replay reply</button>}
        {ruleQuestion && <button type="button" className="assistant-action" disabled={working} onClick={() => routeRules(ruleQuestion)}>Review routing changes</button>}
      </div>
      {lastReply && <div className="bubble voice-reply"><span>CallSaathi</span><p>{lastReply.text}</p>{confirmationActions}</div>}
      <Problem message={error || voiceError} />
    </div> : <div className="assistant-text stack compact">
      <div className="conversation assistant-transcript" aria-label="Assistant conversation" aria-live="polite">
        {!exchanges.length && <div className="assistant-text-empty">
          <h2>How can I help you?</h2>
          <div className="assistant-questions">{questions.map(question =>
            <button type="button" key={question} disabled={busy} onClick={() => useQuestion(question)}>{question}</button>,
          )}</div>
        </div>}
        {exchanges.map((item, index) => <div key={index} className="exchange">
          <div className="bubble mine"><span>You</span><p>{item.text}</p></div>
          {item.reply && <div className="bubble"><span>AI Assistant</span><p>{item.reply.text}</p>
            <div className="related actions">
              {item.reply.related_call_ids.map((id, index) => <button className="text-button" key={id} onClick={() => openCall(id)}>{item.reply!.related_call_ids.length > 1 ? 'Open call ' + (index + 1) : 'Open related call'}</button>)}
              {item.reply.related_task_ids.map((id, index) => <button className="text-button" key={id} onClick={() => openTask(id)}>{item.reply!.related_task_ids.length > 1 ? 'Open task ' + (index + 1) : 'Open related task'}</button>)}
            </div>
            {item.reply === lastReply && confirmationActions}
          </div>}
        </div>)}
        {busy && <Loading text="Thinking…" />}
        <div ref={transcriptEnd} />
      </div>
      <Problem message={error} />
      <form className="stack compact" onSubmit={event => { event.preventDefault(); if (draft.trim() && !busy) void send(draft) }}>
        <label>Ask AI Assistant<textarea rows={2} value={draft} placeholder={live ? 'Ask a question or ask about your calls…' : 'Ask about calls, tasks, or reminders…'}
          onChange={event => setDraft(event.target.value)} onKeyDown={event => {
            if (event.key !== 'Enter' || event.shiftKey || event.nativeEvent.isComposing) return
            event.preventDefault()
            event.currentTarget.form?.requestSubmit()
          }} /></label>
        <div className="actions">
          <button className="primary" disabled={busy || !draft.trim()}><Send size={17} />{busy ? 'Sending…' : 'Send'}</button>
          <button className="assistant-action" type="button" disabled={busy} onClick={() => routeRules(draft || ruleQuestion || '')}>Configure routing</button>
        </div>
      </form>
    </div>}
  </section>
}
