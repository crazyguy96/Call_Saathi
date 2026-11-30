import { useEffect, useRef, useState } from 'react'

type RecognitionResult = { isFinal: boolean; 0?: { transcript: string } }
type BrowserRecognition = {
  lang: string
  continuous: boolean
  interimResults: boolean
  onstart: (() => void) | null
  onspeechstart: (() => void) | null
  onspeechend: (() => void) | null
  onresult: ((event: { results: ArrayLike<RecognitionResult> }) => void) | null
  onerror: ((event: { error: string }) => void) | null
  onend: (() => void) | null
  start(): void
  stop(): void
  abort(): void
}

const browser = window as Window & {
  SpeechRecognition?: new () => BrowserRecognition
  webkitSpeechRecognition?: new () => BrowserRecognition
}
const Recognition = browser.SpeechRecognition ?? browser.webkitSpeechRecognition
const errors: Record<string, string> = {
  'not-allowed': 'Microphone access is blocked. Allow it in your browser or type your question.',
  'service-not-allowed': 'Voice recognition is unavailable in this browser. Try opening CallSaathi directly in Chrome or type your question.',
  'audio-capture': 'The browser could not access a microphone. Check your device or type your question.',
  'network': 'The browser could not reach its speech service. Check your connection or type your question.',
  'no-speech': 'No speech was detected. Try again or type your question.',
}

export function useBrowserVoice() {
  const session = useRef<BrowserRecognition | null>(null)
  const [state, setState] = useState<'idle' | 'starting' | 'listening' | 'finishing'>('idle')
  const [hearing, setHearing] = useState(false)
  const [error, setError] = useState('')

  function cancel() {
    const active = session.current
    session.current = null
    active?.abort()
    setState('idle')
    setHearing(false)
    setError('')
  }

  useEffect(() => () => {
    const active = session.current
    session.current = null
    active?.abort()
  }, [])

  function start(language: string, complete: (text: string) => void) {
    if (!Recognition || session.current) return
    setError('')
    const active = new Recognition()
    session.current = active
    active.lang = language
    active.continuous = false
    active.interimResults = false
    let transcript = ''
    let failed = false
    active.onstart = () => { if (session.current === active) setState('listening') }
    active.onspeechstart = () => { if (session.current === active) setHearing(true) }
    active.onspeechend = () => { if (session.current === active) setHearing(false) }
    active.onresult = event => {
      transcript = Array.from(event.results).filter(result => result.isFinal).map(result => result[0]?.transcript ?? '').join(' ').trim()
    }
    active.onerror = event => {
      if (session.current !== active) return
      failed = true
      setHearing(false)
      setError(errors[event.error] ?? 'The browser could not recognize your speech. Try again or type your question.')
    }
    active.onend = () => {
      if (session.current !== active) return
      session.current = null
      setState('idle')
      setHearing(false)
      if (failed) return
      if (transcript) complete(transcript)
      else setError(errors['no-speech'])
    }
    setState('starting')
    try { active.start() }
    catch {
      session.current = null
      setState('idle')
      setError(errors['service-not-allowed'])
    }
  }

  function stop() {
    if (!session.current) return
    setState('finishing')
    setHearing(false)
    session.current.stop()
  }

  return { available: Boolean(Recognition), state, hearing, error, start, stop, cancel }
}
