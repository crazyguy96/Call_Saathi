import { fileURLToPath } from 'node:url'
import { defineConfig } from 'vite'
import { localSpeech } from './local-speech.mjs'

const proxy = { '/api': { target: process.env.CALLSAATHI_API_TARGET || 'http://127.0.0.1:8000', changeOrigin: false } }

const configuredBackend = process.env.VITE_API_BASE_URL?.trim()
if (process.env.VITE_CALLSAATHI_NETLIFY === '1' && configuredBackend) {
  const backend = URL.canParse(configuredBackend) ? new URL(configuredBackend) : null
  if (!backend || backend.protocol !== 'https:' || backend.username || backend.password ||
      backend.pathname !== '/' || backend.search || backend.hash) {
    throw new Error('Set VITE_API_BASE_URL to the HTTPS origin of the live CallSaathi backend.')
  }
}

export default defineConfig({
  plugins: [localSpeech()],
  publicDir: fileURLToPath(new URL('../demo_assets', import.meta.url)),
  server: { host: '127.0.0.1', proxy },
  preview: { host: '127.0.0.1', proxy },
})
