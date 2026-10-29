import vue from '@vitejs/plugin-vue'
import { defineConfig, loadEnv } from 'vite'

// https://vite.dev/config/
export default defineConfig(({ mode }) => ({
  plugins: [vue()],
  server: {
    host: '127.0.0.1',
    proxy: { '/api': loadEnv(mode, process.cwd(), '').MED3D_API_ORIGIN || process.env.MED3D_API_ORIGIN || 'http://127.0.0.1:8000' },
  },
}))
