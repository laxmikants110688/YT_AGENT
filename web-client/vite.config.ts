import react from '@vitejs/plugin-react'
import { defineConfig } from 'vitest/config'

const backend = 'http://127.0.0.1:8765'

// https://vite.dev/config/
export default defineConfig({
  plugins: [
    react(),
    {
      name: 'local-backend-csrf-token',
      async transformIndexHtml(html) {
        try {
          const backendHtml = await (await fetch(`${backend}/`)).text()
          const token = backendHtml.match(/meta name="shorts-token" content="([^"]+)"/)?.[1]
          return token ? html.replace('__CSRF_TOKEN__', token) : html
        } catch {
          return html
        }
      },
      apply: 'serve',
    },
  ],
  server: {
    host: '127.0.0.1',
    port: 5173,
    proxy: {
      '/api': {
        target: backend,
        changeOrigin: true,
        configure: (proxy) => {
          proxy.on('proxyReq', (request) => {
            if (request.hasHeader('origin')) request.setHeader('origin', backend)
          })
        },
      },
    },
  },
  test: {
    environment: 'jsdom',
    setupFiles: './src/test/setup.ts',
    restoreMocks: true,
  },
})
