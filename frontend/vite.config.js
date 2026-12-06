import { defineConfig } from 'vite';
import react from '@vitejs/plugin-react';

// /api/* goes to FastAPI. API_URL is set in docker-compose; locally it's port 8000.
export default defineConfig({
  plugins: [react()],
  server: {
    host: true,
    port: 5173,
    proxy: {
      '/api': {
        target: process.env.API_URL || 'http://localhost:8000',
        rewrite: (path) => path.replace(/^\/api/, ''),
      },
    },
  },
});
