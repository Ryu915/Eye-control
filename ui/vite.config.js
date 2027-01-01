import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react'

export default defineConfig({
  plugins: [react()],
  // The Python engine only accepts connections from this port.
  server: { port: 5191, strictPort: true },
})
