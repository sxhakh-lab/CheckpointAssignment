import react from '@vitejs/plugin-react'
import { defineConfig } from 'vitest/config'

// The server only accepts changes that come from its own origin.
const service = {
  target: 'http://localhost:8080',
  changeOrigin: true,
  headers: { origin: 'http://localhost:8080' },
}

export default defineConfig({
  plugins: [react()],
  server: { proxy: { '/api': service, '/auth': service } },
  test: { environment: 'jsdom', setupFiles: './src/test/setup.js', testTimeout: 20000 },
})
