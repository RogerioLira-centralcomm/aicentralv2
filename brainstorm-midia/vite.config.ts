import { defineConfig } from 'vite';

// Gera um único módulo (modelo/dist/quadro.js + quadro.css) que cada cliente carrega.
// Os dados continuam fora do bundle: modelo/solucoes.js e clientes/<id>/dados.js.
export default defineConfig({
  // a Motion lê process.env.NODE_ENV; em modo biblioteca o Vite não substitui sozinho
  define: { 'process.env.NODE_ENV': JSON.stringify('production') },
  build: {
    outDir: 'modelo/dist',
    emptyOutDir: true,
    sourcemap: true,
    target: 'es2020',
    lib: {
      entry: 'src/main.ts',
      formats: ['es'],
      fileName: () => 'quadro.js',
      cssFileName: 'quadro'
    }
  }
});
