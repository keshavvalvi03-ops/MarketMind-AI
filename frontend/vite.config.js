import { defineConfig, loadEnv } from 'vite';
import react from '@vitejs/plugin-react';
import fs from 'node:fs';
import path from 'node:path';

function resolveBackendTarget(mode) {
  const env = loadEnv(mode, __dirname, '');
  if (env.VITE_PROXY_TARGET) return env.VITE_PROXY_TARGET;
  if (globalThis.process?.env?.VITE_PROXY_TARGET) return globalThis.process.env.VITE_PROXY_TARGET;

  // Match BACKEND_PORT from the repo root .env when running alongside Docker Compose.
  try {
    const rootEnv = fs.readFileSync(path.resolve(__dirname, '..', '.env'), 'utf8');
    const match = rootEnv.match(/^BACKEND_PORT\s*=\s*(\d+)/m);
    if (match) return `http://localhost:${match[1]}`;
  } catch {
    /* root .env not present; fall back to default */
  }
  return 'http://localhost:8001';
}

export default defineConfig(({ mode }) => ({
  plugins: [react()],
  resolve: {
    alias: { '@': path.resolve(__dirname, 'src') },
  },
  server: {
    port: 5173,
    // Lets the app call relative "/api/v1/..." in dev without CORS round-trips.
    proxy: {
      '/api': {
        target: resolveBackendTarget(mode),
        changeOrigin: true,
        timeout: 0,
        proxyTimeout: 0,
      },
    },
  },
}));
