import { fileURLToPath, URL } from 'node:url'
import { defineConfig } from 'vite'
import vue from '@vitejs/plugin-vue'
import vueDevTools from 'vite-plugin-vue-devtools'
import dts from 'vite-plugin-dts'
import { dependencies, peerDependencies } from './package.json'

const externals = [...Object.keys(peerDependencies), ...Object.keys(dependencies)]

const bundledForBrowser = new Set(['@lucide/vue', 'zod', '@vue-flow/core', '@vue-flow/background'])

// https://vite.dev/config/
export default defineConfig(({ mode }) => {
  const browser = mode === 'browser-global'
  const external = browser ? externals.filter((name) => !bundledForBrowser.has(name)) : externals
  return {
    plugins: [
      vue(),
      vueDevTools({ appendTo: '/src/demo/main.ts' }),
      !browser &&
        dts({
          entryRoot: 'src',
          outDir: 'dist',
          tsconfigPath: './tsconfig.build.json',
        }),
    ],
    resolve: {
      alias: {
        '@': fileURLToPath(new URL('./src', import.meta.url)),
      },
    },
    build: {
      emptyOutDir: !browser,
      sourcemap: !!process.env.LUML_BUILD_SOURCEMAP,
      lib: {
        formats: [browser ? 'umd' : 'es'],
        entry: fileURLToPath(new URL('./src/index.ts', import.meta.url)),
        name: 'luml-experiments',
        fileName: (format) => `luml-experiments.${format}.js`,
      },
      rollupOptions: {
        external: (id) =>
          !id.endsWith('.css') && external.some((name) => id === name || id.startsWith(`${name}/`)),
        output: {
          globals: {
            vue: 'Vue',
            '@luml/lui': 'Lui',
            'vee-validate': 'VeeValidate',
            pinia: 'Pinia',
            arquero: 'aq',
            '@vueuse/core': 'VueUse',
            'js-yaml': 'jsyaml',
            jszip: 'JSZip',
            '@sqlite.org/sqlite-wasm': 'sqlite3InitModule',
            uuid: 'uuid',
            'plotly.js-cartesian-dist-min': 'Plotly',
            axios: 'axios',
          },
        },
      },
    },
    // root: fileURLToPath(new URL('./src/demo', import.meta.url)),
  }
})
