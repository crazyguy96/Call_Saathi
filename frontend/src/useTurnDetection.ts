import { useEffect, type RefObject } from 'react'

export function useTurnDetection(
  stream: MediaStream | undefined,
  meter: RefObject<HTMLDivElement>,
  prepare: () => AudioContext | undefined,
  finish: () => void,
  pause: (reason: string) => void,
) {
  useEffect(() => {
    if (!stream) return
    const audio = prepare()
    if (!audio) {
      pause('Microphone monitoring is unavailable on this device.')
      return
    }
    const source = audio.createMediaStreamSource(stream)
    const analyser = audio.createAnalyser()
    analyser.fftSize = 1024
    source.connect(analyser)
    const samples = new Float32Array(analyser.fftSize)
    const target = meter.current
    const started = performance.now()
    let voicedFrames = 0
    let firstVoice = 0
    let lastVoice = 0

    const timer = window.setInterval(() => {
      analyser.getFloatTimeDomainData(samples)
      let energy = 0
      for (const sample of samples) energy += sample * sample
      const level = Math.sqrt(energy / samples.length)
      target?.style.setProperty('--voice-level', Math.min(1, level * 8).toFixed(2))
      const now = performance.now()
      if (level >= 0.014) {
        if (++voicedFrames >= 2) {
          firstVoice ||= now
          lastVoice = now
        }
      } else {
        voicedFrames = 0
      }
      if (lastVoice && (now - lastVoice >= 850 || now - firstVoice >= 24000)) {
        window.clearInterval(timer)
        finish()
      } else if (!lastVoice && now - started >= 12000) {
        window.clearInterval(timer)
        pause('No speech was detected.')
      }
    }, 50)
    return () => {
      window.clearInterval(timer)
      source.disconnect()
      analyser.disconnect()
      target?.style.removeProperty('--voice-level')
    }
  }, [stream])
}
