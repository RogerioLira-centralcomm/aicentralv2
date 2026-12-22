import {defineConfig} from 'vite';
import {resolve} from 'node:path';

export default defineConfig({
  publicDir: false,
  // Untitled UI includes TSX modules without a React binding. The automatic
  // runtime keeps those components renderable alongside our existing imports.
  esbuild: {jsx: 'automatic'},
  // Source files are bundled directly; there are no source maps to report
  // errors against, and enabling the lookup only produces misleading warnings.
  build: {
    sourcemap: false,
    // Lazy chunks (one per screen, and the Ao vivo 3D view) load by a relative import; Vite's preload hints would point at /assets/ at the
    // site root, where nothing is served, and fail with 404.
    modulePreload: false,
    emptyOutDir: false,
    cssCodeSplit: false,
    outDir: resolve('aicentralv2/static/cadu_connect/react'),
    rollupOptions: {
      input: resolve('frontend/reports-v1/app-entry.js'),
      output: {
        entryFileNames: 'app.js',
        chunkFileNames: 'assets/[name]-[hash].js',
        assetFileNames: asset => asset.name?.endsWith('.css') ? 'app.css' : 'assets/[name]-[hash][extname]',
        manualChunks(id) {
          // Vite's import helper would land in the entry, and the other chunks would then load the entry again (see app-entry.js).
          if (id.includes('vite/preload-helper')) return 'react-vendor';
          if (id.includes('/node_modules/react/') || id.includes('/node_modules/react-dom/') || id.includes('/node_modules/scheduler/')) return 'react-vendor';
        },
      },
    },
  },
  resolve: {
    dedupe: ['react', 'react-dom'],
  },
});
