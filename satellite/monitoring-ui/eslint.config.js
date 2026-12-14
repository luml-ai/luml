import pluginVue from 'eslint-plugin-vue'
import { defineConfigWithVueTs, vueTsConfigs } from '@vue/eslint-config-typescript'
import skipFormatting from '@vue/eslint-config-prettier/skip-formatting'
import path from 'path'
import { fileURLToPath } from 'url'

const __dirname = path.dirname(fileURLToPath(import.meta.url))

export default defineConfigWithVueTs(
  {
    name: 'app/files-to-lint',
    files: ['**/*.{ts,mts,tsx,vue}'],
  },

  {
    name: 'app/files-to-ignore',
    ignores: [
      '**/dist/**',
      '**/dist-ssr/**',
      '**/coverage/**',
      '**/tests/**',
      '**/__tests__/**',
      'public/**',
      'eslint.config.js',
    ],
  },

  pluginVue.configs['flat/essential'],
  vueTsConfigs.strict,
  skipFormatting,

  {
    name: 'app/component-name-exceptions',
    files: ['src/main.ts'],
    rules: {
      'vue/multi-word-component-names': 'off',
    },
  },

  {
    rules: {
      'no-restricted-imports': ['error', { patterns: ['primevue', 'primevue/*', '@primevue/*'] }],
    },
    languageOptions: {
      parserOptions: {
        tsconfigRootDir: __dirname,
      },
    },
  },
)
