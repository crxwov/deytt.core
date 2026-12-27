import path from 'path';
import { defineConfig } from 'vite';
import react from '@vitejs/plugin-react';
import { generateSeoPages } from './scripts/generate-seo-pages.mjs';

function seoPagesPlugin() {
  let resolvedBase = '/';
  return {
    name: 'deytt-seo-pages',
    configResolved(config) {
      resolvedBase = config.base;
    },
    closeBundle() {
      if (resolvedBase === '/') generateSeoPages();
    }
  };
}

export default defineConfig({
  plugins: [react(), seoPagesPlugin()],
  resolve: {
    alias: {
      '@': path.resolve(__dirname, './src')
    }
  },
  server: {
    port: 4174,
    strictPort: true
  },
  worker: {
    format: 'es'
  },
  build: {
    outDir: 'dist',
    emptyOutDir: true,
    rollupOptions: {
      input: {
        site: path.resolve(__dirname, 'index.html'),
        telegram: path.resolve(__dirname, 'tg/index.html')
      },
      output: {
        manualChunks: {
          'vendor-react': ['react', 'react-dom'],
          'vendor-motion': ['framer-motion'],
        }
      }
    }
  }
});
