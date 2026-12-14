import type { App } from 'vue'
import PrimeVue from 'primevue/config'
import { dPreset } from './preset'
import ToastService from 'primevue/toastservice'
import { ConfirmationService } from 'primevue'

export const initPrimeVue = (app: App) => {
  app.use(PrimeVue, {
    theme: {
      preset: dPreset,
      options: {
        darkModeSelector: '[data-theme="dark"]',
      },
    },
  })

  app.use(ToastService)
  app.use(ConfirmationService)
}
