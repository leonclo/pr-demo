import tailwindcss from '@tailwindcss/vite'
import react from '@vitejs/plugin-react'
import { defineConfig } from 'vite'

// Built into ../app/static and served by FastAPI. `npm run dev` proxies /api to the uvicorn dev server.
export default defineConfig({
  plugins: [react(), tailwindcss()],
  build: { outDir: '../app/static', emptyOutDir: true },
  server: { proxy: { '/api': 'http://localhost:8000' } },
})
