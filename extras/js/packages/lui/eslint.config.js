import { defineConfigWithVueTs, vueTsConfigs } from '@vue/eslint-config-typescript'
import pluginVue from 'eslint-plugin-vue'
import skipFormatting from '@vue/eslint-config-prettier/skip-formatting'

export default defineConfigWithVueTs(
  ...pluginVue.configs['flat/essential'],
  vueTsConfigs.recommended,
  {
    rules: {
      'no-restricted-imports': ['error', { patterns: ['primevue', 'primevue/*', '@primevue/*'] }],
      'no-restricted-syntax': [
        'error',
        {
          selector: 'ImportExpression[source.value=/^(primevue($|\\/)|@primevue\\/)/i]',
          message: 'Dynamic imports from PrimeVue are prohibited.',
        },
      ],
    },
  },
  skipFormatting,
)
