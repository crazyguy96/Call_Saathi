import { useEffect, useRef, useState, type ReactNode } from 'react'
import { AlertCircle, LoaderCircle, X } from 'lucide-react'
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

function spokenLanguage(text: string, language: string | null, fallback: string) {
  const declared = language?.toLowerCase().split('-')[0]
  if (declared && declared !== 'mixed') return declared
  const scriptLanguage = [
    [/\p{Script=Devanagari}/u, 'hi'],
    [/\p{Script=Bengali}/u, 'bn'],
    [/\p{Script=Gujarati}/u, 'gu'],
    [/\p{Script=Gurmukhi}/u, 'pa'],
    [/\p{Script=Oriya}/u, 'or'],
    [/\p{Script=Tamil}/u, 'ta'],
    [/\p{Script=Telugu}/u, 'te'],
    [/\p{Script=Kannada}/u, 'kn'],
    [/\p{Script=Malayalam}/u, 'ml'],
    [/\p{Script=Arabic}/u, 'ur'],
  ] as const
  const suggested = fallback.toLowerCase().split('-')[0]
  if (suggested !== 'mixed' && suggested !== 'en') return suggested
  return scriptLanguage.find(([script]) => script.test(text))?.[1] ?? 'en'
}

function playbackWav(buffer: AudioBuffer, duration: number) {
  const length = Math.min(buffer.length, Math.floor(duration * buffer.sampleRate))
  if (!length) return
  const wav = new ArrayBuffer(44 + length * 2)
  const view = new DataView(wav)
  for (const [offset, label] of [[0, 'RIFF'], [8, 'WAVEfmt '], [36, 'data']] as const) {
    for (let index = 0; index < label.length; index++) view.setUint8(offset + index, label.charCodeAt(index))
  }
  view.setUint32(4, 36 + length * 2, true)
  view.setUint32(16, 16, true)
  view.setUint16(20, 1, true)
  view.setUint16(22, 1, true)
  view.setUint32(24, buffer.sampleRate, true)
  view.setUint32(28, buffer.sampleRate * 2, true)
  view.setUint16(32, 2, true)
  view.setUint16(34, 16, true)
  view.setUint32(40, length * 2, true)
  const samples = buffer.getChannelData(0)
  for (let index = 0; index < length; index++) {
    view.setInt16(44 + index * 2, Math.max(-1, Math.min(1, samples[index])) * 32767, true)
  }
  return new Blob([wav], { type: 'audio/wav' })
}

type Playback = { controller: AbortController; source?: AudioBufferSourceNode; capture?: (interrupted: boolean) => void }

type SpeechRequest = (text: string, language: string, signal: AbortSignal) => Promise<Blob>
const hostedSpeech = import.meta.env.VITE_CALLSAATHI_HOSTED_SPEECH === '1'

async function localSpeech(text: string, language: string, signal: AbortSignal) {
  const response = await fetch('/api/local-speech', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ text, language }),
    signal,
  })
  if (!response.ok) throw new Error('Speech unavailable')
  return response.blob()
}

export function useSpeech(requestSpeech: SpeechRequest) {
  const [speaking, setSpeaking] = useState(false)
  const [playing, setPlaying] = useState(false)
  const [speechError, setSpeechError] = useState('')
  const playbackTimer = useRef<number>()
  const available = typeof window.AudioContext === 'function'
  const context = useRef<AudioContext | null>(null)
  const playback = useRef<Playback | null>(null)

  function prepare() {
    if (!available) return
    try {
      context.current ??= new AudioContext()
      void context.current.resume().catch(() => {})
      return context.current
    } catch {
      // The caller can retry if the audio device could not open.
    }
  }
  function release() {
    window.clearTimeout(playbackTimer.current)
    const active = playback.current
    playback.current = null
    active?.controller.abort()
    active?.capture?.(true)
    active?.source?.stop()
    active?.source?.disconnect()
  }
  function stop() {
    release()
    setSpeaking(false)
    setPlaying(false)
  }
  function speak(text: string, language: string | null, fallback = 'en-IN', complete?: (played: boolean) => void,
    capture?: (clip: Blob) => void) {
    stop()
    setSpeechError('')
    prepare()
    const audio = context.current
    if (!audio) {
      setSpeechError('Voice playback is unavailable on this device.')
      complete?.(false)
      return
    }

    const lang = spokenLanguage(text, language, fallback)
    const active: Playback = { controller: new AbortController() }
    playback.current = active
    setSpeaking(true)
    function fail() {
      if (playback.current !== active) return
      stop()
      setSpeechError('Could not play this reply. Try replaying it.')
      complete?.(false)
    }
    playbackTimer.current = window.setTimeout(fail, 45000)

    void (async () => {
      try {
        const clip = await (hostedSpeech ? requestSpeech : localSpeech)(text, lang, active.controller.signal)
        const buffer = await audio.decodeAudioData(await clip.arrayBuffer())
        await audio.resume()
        if (playback.current !== active) return
        const source = audio.createBufferSource()
        source.buffer = buffer
        source.connect(audio.destination)
        source.onended = () => {
          source.disconnect()
          if (playback.current !== active) return
          playback.current = null
          active.capture?.(false)
          setSpeaking(false)
          setPlaying(false)
          complete?.(true)
        }
        const startedAt = audio.currentTime
        source.start()
        active.source = source
        if (capture) active.capture = interrupted => {
          const clip = playbackWav(buffer, interrupted ? audio.currentTime - startedAt : buffer.duration)
          if (clip) capture(clip)
        }
        window.clearTimeout(playbackTimer.current)
        setPlaying(true)
      } catch {
        fail()
      }
    })()
  }
  useEffect(() => () => {
    release()
    void context.current?.close().catch(() => {})
    context.current = null
  }, [])
  return { speak, prepare, stop, speaking, playing, available, speechError }
}
const formats = ['audio/webm;codecs=opus', 'audio/ogg;codecs=opus', 'audio/mp4']
export function useRecorder(keepMicrophone = false) {
  const active = useRef<{ recorder: MediaRecorder; stream: MediaStream; drained: Promise<void>; settle: () => void } | null>(null)
  const microphone = useRef<MediaStream | null>(null)
  const pending = useRef(0)
  const [recording, setRecording] = useState(false)
  const [starting, setStarting] = useState(false)
  const [duration, setDuration] = useState(0)
  const [error, setError] = useState('')
  const stop = () => {
    const capture = active.current
    if (capture?.recorder.state === 'recording') capture.recorder.stop()
    return capture?.drained
  }
  const release = () => {
    pending.current++
    const stream = microphone.current ?? active.current?.stream
    microphone.current = null
    active.current?.settle()
    active.current = null
    stream?.getTracks().forEach(track => track.stop())
  }
  const cancel = () => {
    release()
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
  useEffect(() => release, [])

  async function start(complete: (blob: Blob) => void) {
    if (!navigator.mediaDevices?.getUserMedia || typeof MediaRecorder === 'undefined') {
      setError('Microphone capture is unavailable in this browser.')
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
      stream = microphone.current?.active ? microphone.current
        : await navigator.mediaDevices.getUserMedia({ audio: {
          echoCancellation: true, noiseSuppression: true, autoGainControl: true,
        } })
      if (attempt !== pending.current) { stream.getTracks().forEach(track => track.stop()); return }
      if (keepMicrophone) microphone.current = stream
      stream.getAudioTracks().forEach(track => { track.enabled = true })
      const recorder = new MediaRecorder(stream, { mimeType })
      let settle = () => {}
      const drained = new Promise<void>(resolve => { settle = resolve })
      const capture = { recorder, stream, drained, settle }
      const chunks: Blob[] = []
      const finish = () => {
        if (attempt !== pending.current || active.current !== capture) return false
        if (keepMicrophone) capture.stream.getAudioTracks().forEach(track => { track.enabled = false })
        else capture.stream.getTracks().forEach(track => track.stop())
        active.current = null
        setRecording(false)
        return true
      }
      recorder.ondataavailable = event => { if (event.data.size) chunks.push(event.data) }
      recorder.onstop = () => {
        if (!finish()) return
        const clip = new Blob(chunks, { type: recorder.mimeType })
        try {
          if (clip.size) complete(clip)
          else setError('No audio was captured. Try again.')
        } finally { settle() }
      }
      recorder.onerror = () => {
        if (finish()) setError('Recording failed. Try again.')
        settle()
      }
      active.current = capture
      recorder.start()
      setDuration(0)
      setRecording(true)
      return stream
    } catch (error) {
      stream?.getTracks().forEach(track => track.stop())
      if (attempt !== pending.current) return
      active.current = null
      microphone.current = null
      setError(error instanceof DOMException && error.name === 'NotAllowedError'
        ? 'Microphone permission was denied. Allow access and try again.' : errorText(error))
    } finally { if (attempt === pending.current) setStarting(false) }
  }

  return { start, stop, cancel, recording, starting, duration, error, stream: recording ? active.current?.stream : undefined }
}
