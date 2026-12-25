import { defineConfig, loadEnv } from 'vite'
import vue from '@vitejs/plugin-vue'

export default defineConfig(({ mode }) => {
  const port = Number(loadEnv(mode, '.', 'FRONTCRAFT_API_PORT').FRONTCRAFT_API_PORT ?? '8000')
  if (!Number.isInteger(port) || port < 1 || port > 65535) throw new Error('Invalid FRONTCRAFT_API_PORT')
  return {
    plugins: [vue()],
    server: {
      cors: false,
      proxy: { '/api/': { target: `http://127.0.0.1:${port}`, changeOrigin: false } },
    },
  }
})
