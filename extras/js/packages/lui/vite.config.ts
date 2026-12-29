import { defineConfig } from 'vite'
import vue from '@vitejs/plugin-vue'
import { dependencies, peerDependencies } from './package.json'

export default defineConfig({
  plugins: [vue()],
  optimizeDeps: { entries: ['index.html', 'src/codeEditor.ts', 'src/MarkdownValue.vue'] },
  build: {
    lib: { entry: 'src/index.ts', formats: ['es'], fileName: 'index', cssFileName: 'lui' },
    rollupOptions: { external: Object.keys({ ...dependencies, ...peerDependencies }) },
  },
})
