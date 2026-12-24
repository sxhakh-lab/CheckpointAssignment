import { readFileSync } from 'node:fs'
import react from '@vitejs/plugin-react'
import { defineConfig } from 'vitest/config'

const certificate = (name) => readFileSync(new URL(`../certs/${name}`, import.meta.url))

export default defineConfig(({ mode }) => {
  // `npm run dev:https`, for when the service runs with docker-compose.https.yml.
  const https = mode === 'https'

  // The server only accepts changes that come from its own origin.
  const service = {
    target: 'http://localhost:8080',
    changeOrigin: true,
    headers: { origin: https ? 'https://localhost:8443' : 'http://localhost:8080' },
  }

  return {
    plugins: [react()],
    server: {
      proxy: { '/api': service, '/auth': service },
      https: https ? { cert: certificate('localhost.pem'), key: certificate('localhost-key.pem') } : undefined,
    },
    test: { environment: 'jsdom', setupFiles: './src/test/setup.js', testTimeout: 20000 },
  }
})
