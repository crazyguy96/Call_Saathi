import { useEffect, useRef, useState, type CSSProperties } from 'react'
import { Mic, PhoneOff, Square, Volume2 } from 'lucide-react'
import { errorText, type AssistantTurn, type Mode, type OwnerApi } from './api'
import { Problem, useRecorder, useResource, useSpeech } from './ui'
import { useBrowserVoice } from './useBrowserVoice'
import { useTurnDetection } from './useTurnDetection'

const bars = [10, 16, 24, 20, 35, 44, 30, 38, 24, 18, 11]
type Phase = 'idle' | 'listening' | 'thinking' | 'speaking' | 'paused'
type VoiceReply = { reply: AssistantTurn; fallback: string }

export function AssistantPage({
  api, mode, selectedQuestion, send, reset, busy, error, routeRules,
}: {
  api: OwnerApi; mode?: Mode; selectedQuestion: string
  send: (value: string, confirmationId?: string) => Promise<AssistantTurn | undefined>
  reset: () => void; busy: boolean; error: string; routeRules: (text: string) => void
}) {
  const speech = useSpeech(api.speech)
  const recorder = useRecorder(true)
  const browserVoice = useBrowserVoice()
  const { data: settings } = useResource(api.settings, 0)
  const meter = useRef<HTMLDivElement>(null)
  const revision = useRef(0)
  const sendRef = useRef(send)
  const lastReply = useRef<VoiceReply | null>(null)
  const [phase, setPhase] = useState<Phase>('idle')
  const [voiceError, setVoiceError] = useState('')
  const [retryPlayback, setRetryPlayback] = useState(false)
  const [ruleQuestion, setRuleQuestion] = useState('')
  const language = settings?.preferred_language && settings.preferred_language !== 'mixed'
    ? settings.preferred_language : 'en-IN'
  const captureWithWhisper = mode === 'live' && typeof navigator.mediaDevices?.getUserMedia === 'function'
    && typeof MediaRecorder !== 'undefined'
  const captureAvailable = captureWithWhisper || browserVoice.available
  const listening = phase === 'listening'
  const starting = recorder.starting || browserVoice.state === 'starting'

  useEffect(() => { sendRef.current = send }, [send])
  useEffect(() => () => { revision.current++ }, [])
  useEffect(() => {
    if (!listening) return
    const reason = recorder.error || browserVoice.error
    if (reason) pause(reason)
  }, [listening, recorder.error, browserVoice.error])
  useTurnDetection(listening ? recorder.stream : undefined, meter, speech.prepare, recorder.stop, reason => {
    recorder.cancel()
    pause(reason)
  })

  function pause(reason = '', replay = false) {
    setVoiceError(reason)
    setRetryPlayback(replay)
    setPhase('paused')
  }

  function listen(previous = lastReply.current) {
    const turn = ++revision.current
    if (!captureAvailable) {
      pause('Microphone input is unavailable in this browser.')
      return
    }
    setVoiceError('')
    setRetryPlayback(false)
    setPhase('listening')
    const fallback = previous?.reply.language && previous.reply.language !== 'mixed'
      ? previous.reply.language : language

    if (!captureWithWhisper) {
      browserVoice.start(fallback, text => void ask(text, turn, fallback, previous?.reply.pending_confirmation_id))
      return
    }
    void recorder.start(async clip => {
      if (revision.current !== turn) return
      setPhase('thinking')
      try {
        const result = await api.transcribe(clip)
        if (revision.current !== turn) return
        await ask(result.text, turn, result.language ?? fallback, previous?.reply.pending_confirmation_id)
      } catch (cause) {
        if (revision.current === turn) pause(errorText(cause))
      }
    })
  }

  function play(item: VoiceReply) {
    const turn = ++revision.current
    lastReply.current = item
    setVoiceError('')
    setPhase('speaking')
    speech.speak(item.reply.text, item.reply.language, item.fallback, played => {
      if (revision.current !== turn) return
      if (played) listen(item)
      else pause('The reply could not play. Replay it to continue.', true)
    })
  }

  async function ask(text: string, turn: number, fallback = language, confirmationId?: string | null) {
    setPhase('thinking')
    const reply = await sendRef.current(text, confirmationId ?? undefined)
    if (revision.current !== turn) return
    if (!reply) {
      pause()
      return
    }
    setRuleQuestion(reply.text.includes('review and confirm the changes') ? text : '')
    play({ reply, fallback })
  }

  function endConversation() {
    revision.current++
    recorder.cancel()
    browserVoice.cancel()
    speech.stop()
    lastReply.current = null
    setRuleQuestion('')
    setVoiceError('')
    setRetryPlayback(false)
    setPhase('idle')
    reset()
  }

  const status = starting ? 'Opening microphone…'
    : listening ? 'Listening…'
    : phase === 'thinking' || busy ? 'Thinking…'
    : phase === 'speaking' ? (speech.playing ? 'Jarvis is speaking…' : 'Connecting voice…')
    : phase === 'paused' ? 'Voice paused' : 'Ready'
  const waveState = speech.playing ? 'speaking' : recorder.recording ? 'recording'
    : browserVoice.hearing ? 'hearing' : listening && !starting ? 'listening'
    : phase === 'thinking' || speech.speaking || starting ? 'waiting' : 'idle'

  return <section className="assistant-dash" aria-label="AI Assistant">
    <header className="assistant-dash-heading"><h1>AI Assistant</h1></header>
    <div className="assistant-voice">
      <div className="voice-stage">
        <div className="voice-wave" ref={meter} data-state={waveState} aria-hidden="true">
          {bars.map((height, index) => <span key={index}
            style={{ '--bar-height': height + 'px', '--bar-delay': -(index * 137 % 730) + 'ms' } as CSSProperties} />)}
        </div>
        <p className="assistant-status" role="status">{status}</p>
        <div className="actions">
          {(phase === 'idle' || phase === 'paused') && <button type="button" className="primary" disabled={busy}
            onClick={() => {
              speech.prepare()
              if (retryPlayback && lastReply.current) play(lastReply.current)
              else listen()
            }}>
            {retryPlayback ? <Volume2 size={17} /> : <Mic size={17} />}
            {retryPlayback ? 'Replay reply' : phase === 'paused' ? 'Resume listening' : 'Start voice'}
          </button>}
          {phase === 'idle' && selectedQuestion && <button type="button" className="secondary" disabled={busy} onClick={() => {
            speech.prepare()
            void ask(selectedQuestion, ++revision.current)
          }}>Ask about selected call</button>}
          {speech.playing && !lastReply.current?.reply.pending_confirmation_id && <button type="button" className="secondary"
            onClick={() => { speech.stop(); listen() }}><Square size={17} /> Interrupt</button>}
          {phase !== 'idle' && <button type="button" className="secondary danger" onClick={endConversation}>
            <PhoneOff size={17} /> End voice
          </button>}
        </div>
        {ruleQuestion && <button type="button" className="secondary" onClick={() => routeRules(ruleQuestion)}>
          Review routing changes
        </button>}
      </div>
      <Problem message={voiceError || (phase === 'paused' ? error : '')} />
    </div>
  </section>
}
