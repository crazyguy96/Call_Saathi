import { useEffect, useRef, useState, type ReactNode } from 'react'
import { AlertCircle, LoaderCircle, Square, Volume2, X } from 'lucide-react'
import { errorText, type Priority } from './api'

export function useResource<T>(read: (signal: AbortSignal) => Promise<T>, refresh: number, poll = 0) {
  const [data, setData] = useState<T>()
  const [error, setError] = useState('')
  useEffect(() => {
    const controller = new AbortController()
    let reading = false
    const load = async () => {
      if (reading) return
      reading = true
      try {
        const next = await read(controller.signal)
        if (!controller.signal.aborted) { setData(next); setError('') }
      } catch (error) {
        if (!controller.signal.aborted) setError(errorText(error))
      } finally { reading = false }
    }
    void load()
    const interval = poll ? window.setInterval(() => { if (!document.hidden) void load() }, poll) : undefined
    return () => { controller.abort(); window.clearInterval(interval) }
  }, [read, refresh, poll])
  return { data, error, setData }
}

export function Problem({ message, retry }: { message: string; retry?: () => void }) {
  if (!message) return null
  return <div className="problem" role="alert"><AlertCircle size={18} /><span>{message}</span>{retry && <button className="text-button" onClick={retry}>Retry</button>}</div>
}
export function Loading({ text = 'Loading…' }: { text?: string }) {
  return <p className="loading" role="status"><LoaderCircle size={17} className="spin" />{text}</p>
}
export function Empty({ title, children }: { title: string; children: ReactNode }) {
  return <div className="empty"><h3>{title}</h3><p>{children}</p></div>
}
export function Urgency({ priority }: { priority: Priority | null }) {
  return priority ? <span className={'urgency ' + priority}>{priority === 'high' ? 'High urgency' : priority === 'low' ? 'Low urgency' : 'Normal'}</span> : null
}
export function Dialog({ title, children, close, locked = false }: {
  title: string; children: ReactNode; close: () => void; locked?: boolean
}) {
  const ref = useRef<HTMLDialogElement>(null)
  useEffect(() => {
    const dialog = ref.current
    dialog?.showModal()
    return () => dialog?.close()
  }, [])
  return <dialog ref={ref} aria-labelledby="dialog-title" onCancel={event => { event.preventDefault(); if (!locked) close() }}>
    <header className="dialog-header"><h2 id="dialog-title">{title}</h2><button type="button" className="icon-button" onClick={close} disabled={locked} aria-label="Close"><X size={22} /></button></header>
    {children}
  </dialog>
}

export function useSpeech(preferredVoiceURI = '') {
  const [speaking, setSpeaking] = useState(false)
  const [playing, setPlaying] = useState(false)
  const [speechError, setSpeechError] = useState('')
  const utterance = useRef<SpeechSynthesisUtterance | null>(null)
  const playbackTimer = useRef<number>()
  const available = typeof window.speechSynthesis !== 'undefined'
  const [voices, setVoices] = useState<SpeechSynthesisVoice[]>([])
  useEffect(() => {
    if (!available) return
    const loadVoices = () => setVoices(speechSynthesis.getVoices())
    loadVoices()
    speechSynthesis.addEventListener('voiceschanged', loadVoices)
    return () => speechSynthesis.removeEventListener('voiceschanged', loadVoices)
  }, [available])
  function stop() {
    window.clearTimeout(playbackTimer.current)
    utterance.current = null
    if (available) window.speechSynthesis.cancel()
    setSpeaking(false)
    setPlaying(false)
  }
  function speak(text: string, language: string | null, fallback = 'en-IN', onFinished?: () => void) {
    if (!available) return
    stop()
    setSpeechError('')
    const lang = language && language !== 'mixed' ? language : fallback === 'mixed' ? 'hi-IN' : fallback
    const reply = new SpeechSynthesisUtterance(text)
    const installed = speechSynthesis.getVoices()
    const base = lang.toLowerCase().split('-')[0]
    const preferred = installed.find(voice => voice.voiceURI === preferredVoiceURI && voice.lang.toLowerCase().split('-')[0] === base)
    reply.voice = preferred ?? installed.find(voice => voice.lang.toLowerCase() === lang.toLowerCase()) ??
      installed.find(voice => voice.lang.toLowerCase().split('-')[0] === base) ?? null
    reply.lang = reply.voice?.lang ?? lang
    reply.onstart = () => {
      if (utterance.current !== reply) return
      window.clearTimeout(playbackTimer.current)
      setPlaying(true)
    }
    reply.onend = () => {
      if (utterance.current !== reply) return
      window.clearTimeout(playbackTimer.current)
      utterance.current = null
      setSpeaking(false)
      setPlaying(false)
      onFinished?.()
    }
    reply.onerror = event => {
      if (utterance.current !== reply) return
      window.clearTimeout(playbackTimer.current)
      utterance.current = null
      setSpeaking(false)
      setPlaying(false)
      if (event.error !== 'canceled' && event.error !== 'interrupted') setSpeechError('Voice playback is unavailable. You can read the reply here.')
    }
    utterance.current = reply
    setSpeaking(true)
    playbackTimer.current = window.setTimeout(() => {
      if (utterance.current !== reply) return
      stop()
      setSpeechError('Voice playback could not start. Try replaying the reply.')
    }, 8000)
    speechSynthesis.speak(reply)
  }
  useEffect(() => () => {
    window.clearTimeout(playbackTimer.current)
    if (utterance.current && available) {
      utterance.current = null
      speechSynthesis.cancel()
    }
  }, [available])
  return { speak, stop, speaking, playing, available, speechError, voices }
}
export function SpeechControls({ speech, text, language, disabled, fallback }: {
  speech: ReturnType<typeof useSpeech>; text: string; language: string | null; disabled?: boolean; fallback?: string
}) {
  if (!speech.available) return null
  return speech.speaking
    ? <button type="button" className="secondary" onClick={speech.stop}><Square size={15} /> Stop voice</button>
    : <button type="button" className="secondary" disabled={disabled} onClick={() => speech.speak(text, language, fallback)}><Volume2 size={17} /> Replay reply</button>
}

const formats = ['audio/webm;codecs=opus', 'audio/ogg;codecs=opus', 'audio/mp4']
export function useRecorder() {
  const active = useRef<{ recorder: MediaRecorder; stream: MediaStream } | null>(null)
  const pending = useRef(0)
  const [recording, setRecording] = useState(false)
  const [starting, setStarting] = useState(false)
  const [duration, setDuration] = useState(0)
  const [error, setError] = useState('')
  const stop = () => {
    const recorder = active.current?.recorder
    if (recorder?.state === 'recording') recorder.stop()
  }
  const cancel = () => {
    pending.current++
    active.current?.stream.getTracks().forEach(track => track.stop())
    active.current = null
    setRecording(false)
    setStarting(false)
    setError('')
  }
  useEffect(() => {
    if (!recording) return
    const started = Date.now()
    const interval = window.setInterval(() => {
      const seconds = Math.floor((Date.now() - started) / 1000)
      setDuration(seconds)
      if (seconds >= 55) stop()
    }, 250)
    return () => window.clearInterval(interval)
  }, [recording])
  useEffect(() => () => {
    pending.current++
    active.current?.stream.getTracks().forEach(track => track.stop())
    active.current = null
  }, [])

  async function start(complete: (blob: Blob) => void) {
    if (!navigator.mediaDevices?.getUserMedia || typeof MediaRecorder === 'undefined') {
      setError('Microphone capture is unavailable here. Type your reply instead.')
      return
    }
    if (active.current || starting) return
    const attempt = ++pending.current
    setError('')
    setStarting(true)
    let stream: MediaStream | undefined
    try {
      const mimeType = formats.find(type => MediaRecorder.isTypeSupported(type))
      if (!mimeType) throw new Error('This browser cannot record a supported audio format.')
      stream = await navigator.mediaDevices.getUserMedia({ audio: true })
      if (attempt !== pending.current) { stream.getTracks().forEach(track => track.stop()); return }
      const recorder = new MediaRecorder(stream, { mimeType })
      const capture = { recorder, stream }
      const chunks: Blob[] = []
      const finish = () => {
        capture.stream.getTracks().forEach(track => track.stop())
        if (attempt !== pending.current || active.current !== capture) return false
        active.current = null
        setRecording(false)
        return true
      }
      recorder.ondataavailable = event => { if (event.data.size) chunks.push(event.data) }
      recorder.onstop = () => {
        if (!finish()) return
        const clip = new Blob(chunks, { type: recorder.mimeType })
        if (clip.size) complete(clip)
        else setError('No audio was captured. Try again or type your reply.')
      }
      recorder.onerror = () => { if (finish()) setError('Recording failed. Try again or type your reply.') }
      active.current = capture
      recorder.start()
      setDuration(0)
      setRecording(true)
    } catch (error) {
      stream?.getTracks().forEach(track => track.stop())
      if (attempt !== pending.current) return
      active.current = null
      setError(error instanceof DOMException && error.name === 'NotAllowedError'
        ? 'Microphone permission was denied. You can still type.' : errorText(error))
    } finally { if (attempt === pending.current) setStarting(false) }
  }

  return { start, stop, cancel, recording, starting, duration, error, stream: recording ? active.current?.stream : undefined }
}
