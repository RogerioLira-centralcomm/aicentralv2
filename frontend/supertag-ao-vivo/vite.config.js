import { resolve } from "node:path";
import vue from "@vitejs/plugin-vue";

const here = import.meta.dirname;

// Builds the Ao vivo screen into static/cadu_connect/ao_vivo; Flask serves it at /connect/ao-vivo/<site>.
export default {
  root: here,
  base: "/static/cadu_connect/ao_vivo/",
  plugins: [vue()],
  build: {
    outDir: resolve(here, "../../aicentralv2/static/cadu_connect/ao_vivo"),
    emptyOutDir: true,
    cssCodeSplit: false,
    modulePreload: false,
    rollupOptions: {
      input: resolve(here, "src/main.js"),
      output: {
        entryFileNames: "app.js",
        chunkFileNames: "assets/[name]-[hash].js",
        assetFileNames: (asset) =>
          asset.name?.endsWith(".css") ? "app.css" : "assets/[name]-[hash][extname]",
      },
    },
  },
};
