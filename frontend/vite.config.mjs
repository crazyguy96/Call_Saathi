import { fileURLToPath } from 'node:url'
import { defineConfig } from 'vite'
import { localSpeech } from './local-speech.mjs'

const proxy = { '/api': { target: process.env.CALLSAATHI_API_TARGET || 'http://127.0.0.1:8000', changeOrigin: false } }

export default defineConfig({
  plugins: [localSpeech()],
  publicDir: fileURLToPath(new URL('../demo_assets', import.meta.url)),
  server: { host: '127.0.0.1', proxy },
  preview: { host: '127.0.0.1', proxy },
})
