import { spawn } from 'node:child_process'
import { existsSync } from 'node:fs'
import { join } from 'node:path'
import { createInterface } from 'node:readline'
import { fileURLToPath } from 'node:url'

const path = '/api/local-speech'
const model = 'onnx-community/Kokoro-82M-v1.0-ONNX'
const voice = { voice: 'af_heart', speed: 1.08 }

function speechChunks(text) {
  const chunks = []
  let chunk = ''
  for (const word of text.split(' ')) {
    if (chunk && chunk.length + word.length > 240) {
      chunks.push(chunk)
      chunk = ''
    }
    chunk = chunk ? chunk + ' ' + word : word
  }
  if (chunk) chunks.push(chunk)
  return chunks
}

function pcmWave(parts) {
  const sampleRate = parts[0].sampling_rate
  const byteLength = parts.reduce((size, part) => size + part.audio.length * 2, 0)
  const wav = Buffer.alloc(44 + byteLength)
  wav.write('RIFF', 0)
  wav.writeUInt32LE(36 + byteLength, 4)
  wav.write('WAVEfmt ', 8)
  wav.writeUInt32LE(16, 16)
  wav.writeUInt16LE(1, 20) // Signed PCM, mono, 16-bit.
  wav.writeUInt16LE(1, 22)
  wav.writeUInt32LE(sampleRate, 24)
  wav.writeUInt32LE(sampleRate * 2, 28)
  wav.writeUInt16LE(2, 32)
  wav.writeUInt16LE(16, 34)
  wav.write('data', 36)
  wav.writeUInt32LE(byteLength, 40)
  let offset = 44
  for (const part of parts) {
    for (const sample of part.audio) {
      wav.writeInt16LE(Math.round(Math.max(-1, Math.min(1, sample)) * 32767), offset)
      offset += 2
    }
  }
  return wav
}

function regionalSpeech() {
  const data = process.env.CALLSAATHI_VOICE_DIR || fileURLToPath(new URL('../data/voice/', import.meta.url))
  const python = join(data, 'venv', 'bin', 'python')
  const script = fileURLToPath(new URL('./regional-speech.py', import.meta.url))
  let worker
  let sequence = 0
  const pending = new Map()

  function start() {
    if (worker) return worker
    if (!existsSync(python)) throw new Error('Regional voice runtime is not installed')
    const child = spawn(python, ['-B', script], {
      stdio: ['pipe', 'pipe', 'inherit'],
      env: { ...process.env, HF_HOME: join(data, 'huggingface'), HF_HUB_OFFLINE: '1',
        HF_HUB_DISABLE_IMPLICIT_TOKEN: '1', HF_HUB_DISABLE_TELEMETRY: '1' },
    })
    worker = child
    const stopped = () => {
      if (worker !== child) return
      worker = undefined
      for (const request of pending.values()) request.reject(new Error('Regional voice unavailable'))
      pending.clear()
    }
    child.on('error', stopped)
    child.on('exit', stopped)
    child.stdin.on('error', stopped)
    createInterface({ input: child.stdout }).on('line', line => {
      let reply
      try {
        reply = JSON.parse(line)
      } catch {
        child.kill()
        return
      }
      const request = pending.get(reply.id)
      if (!request) return
      pending.delete(reply.id)
      if (reply.error) request.reject(new Error('Regional voice generation failed'))
      else {
        const pcm = Buffer.from(reply.audio, 'base64')
        request.resolve({
          audio: new Float32Array(pcm.buffer, pcm.byteOffset, pcm.length / 4),
          sampling_rate: reply.sampleRate,
        })
      }
    })
    return child
  }

  return {
    warm() { if (existsSync(python)) start() },
    close() { worker?.kill() },
    generate(text, language) {
      const child = start()
      const id = ++sequence
      return new Promise((resolve, reject) => {
        pending.set(id, { resolve, reject })
        child.stdin.write(JSON.stringify({ id, text, language }) + '\n')
      })
    },
  }
}

export function localSpeech() {
  let engine
  let active = 0
  const regional = regionalSpeech()

  function load() {
    engine ??= import('kokoro-js').then(({ KokoroTTS }) => KokoroTTS.from_pretrained(model, {
      dtype: 'q8',
      device: 'cpu',
    })).catch(error => {
      engine = undefined
      throw error
    })
    return engine
  }

  async function speak(req, res, next) {
    if (req.url !== path) return next()
    if (req.method !== 'POST') {
      res.writeHead(405, { Allow: 'POST' }).end()
      return
    }
    if (!req.headers['content-type']?.startsWith('application/json')) {
      res.writeHead(415).end()
      return
    }
    if (active >= 2) {
      res.writeHead(503).end()
      return
    }

    active++
    try {
      req.setEncoding('utf8')
      let body = ''
      for await (const part of req.iterator({ destroyOnReturn: false })) {
        body += part
        if (body.length > 8192) {
          res.writeHead(413).end()
          return
        }
      }
      let input
      try {
        input = JSON.parse(body)
      } catch {
        res.writeHead(400).end()
        return
      }
      const { text, language = 'en' } = input ?? {}
      if (typeof text !== 'string' || !text.trim() || text.length > 2000 ||
          typeof language !== 'string' || !/^[a-z]{2,8}$/.test(language)) {
        res.writeHead(400).end()
        return
      }
      const tts = language === 'en' ? await load() : null
      const parts = []
      for (const chunk of speechChunks(text.replace(/\s+/g, ' ').trim())) {
        if (res.destroyed) return
        parts.push(tts ? await tts.generate(chunk, voice) : await regional.generate(chunk, language))
      }
      res.writeHead(200, { 'Content-Type': 'audio/wav', 'Cache-Control': 'no-store' })
        .end(pcmWave(parts))
    } catch {
      if (!res.destroyed && !res.headersSent) res.writeHead(503).end()
    } finally {
      active--
    }
  }

  function configure(server) {
    server.middlewares.use(speak)
    void load().catch(() => {})
    regional.warm()
    const close = () => regional.close()
    process.once('exit', close)
    server.httpServer?.once('close', () => {
      process.removeListener('exit', close)
      close()
    })
  }

  return { name: 'callsaathi-local-speech', configureServer: configure, configurePreviewServer: configure }
}
