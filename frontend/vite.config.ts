import react from '@vitejs/plugin-react'
import { defineConfig } from 'vite'

// The app always calls the API at /api/... (same origin as the page).
// In dev, Vite forwards /api to FastAPI; in Docker, nginx does the same.
// Same-origin means no CORS preflights and no hard-coded API host in the bundle.
export default defineConfig({
  plugins: [react()],
  server: {
    port: 5173,
    proxy: {
      '/api': {
        target: process.env.API_PROXY_TARGET ?? 'http://localhost:8000',
        changeOrigin: true,
        rewrite: (path) => path.replace(/^\/api/, ''),
      },
    },
  },
})
