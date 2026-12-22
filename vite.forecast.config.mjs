import {defineConfig} from 'vite';
import {resolve} from 'node:path';

// The public link of a Previsão report: only the report, without the Reports application around it.
export default defineConfig({
  publicDir: false,
  esbuild: {jsx: 'automatic'},
  build: {
    sourcemap: false,
    modulePreload: false,
    emptyOutDir: true,
    cssCodeSplit: false,
    outDir: resolve('aicentralv2/static/cadu_connect/forecast'),
    rollupOptions: {
      input: resolve('frontend/reports-v1/forecast-public.jsx'),
      output: {entryFileNames: 'app.js', assetFileNames: asset => asset.name?.endsWith('.css') ? 'app.css' : 'assets/[name]-[hash][extname]', inlineDynamicImports: true},
    },
  },
  resolve: {dedupe: ['react', 'react-dom']},
});
