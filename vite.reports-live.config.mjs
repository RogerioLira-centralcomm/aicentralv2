import {defineConfig, mergeConfig} from 'vite';
import {resolve} from 'node:path';
import reports from './vite.reports.config.mjs';

// The public link of Ao vivo, beside the Reports bundle and built after it (npm run build:reports). A separate build keeps
// the CSS order of app.css untouched.
const config = mergeConfig(reports, defineConfig({}));
config.build.rollupOptions.input = resolve('frontend/reports-v1/public-live-entry.js');
config.build.rollupOptions.output.entryFileNames = 'public-live.js';
config.build.rollupOptions.output.assetFileNames = asset => asset.name?.endsWith('.css') ? 'public-live.css' : 'assets/[name]-[hash][extname]';
// Vite's import helper would land in the entry, and the other chunks would then load the entry again (see public-live-entry.js).
const chunks = config.build.rollupOptions.output.manualChunks;
config.build.rollupOptions.output.manualChunks = id => id.includes('vite/preload-helper') ? 'react-vendor' : chunks(id);
export default config;
