/// <reference types="vitest/config" />
import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react'
import ports from '../ports.json' with { type: 'json' }

export default defineConfig({
  plugins: [react()],
  server: {
    host: '127.0.0.1',
    port: ports.screen,
    strictPort: true, // stop with an error if the port is taken
    proxy: {
      '/api': {
        target: `http://127.0.0.1:${ports.server}`,
        changeOrigin: true
      }
    }
  },
  test: {
    environment: 'jsdom'
  }
})
