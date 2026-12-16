import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react'

// The design lab lives under /design-lab/* routes (BrowserRouter basename).
// Base stays '/' so the sandbox preview can serve the app from the root of
// port 3000 while React Router owns the /design-lab/* path space.
export default defineConfig({
  plugins: [react()],
  base: '/',
  server: {
    host: '0.0.0.0',
    port: 3000,
    strictPort: true,
  },
  build: {
    outDir: 'dist',
    sourcemap: false,
    rollupOptions: {
      output: {
        manualChunks: undefined,
      },
    },
  },
})
