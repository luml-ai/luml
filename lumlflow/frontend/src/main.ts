import { createApp } from 'vue'
import { createPinia } from 'pinia'
import { PrimeVueProvider } from '@/app/providers/prime-vue'
import { ConfirmationService, Tooltip, ToastService } from 'primevue'
import App from '@/app/App.vue'
import { overflowTooltip } from '@/directives/overflow-tooltip'
import router from '@/router'
import '@/assets/css/index.css'
import { LuiServices } from '@luml/lui'
import '@luml/lui/style.css'
import '@luml/experiments/style.css'
import '@luml/attachments/style.css'

const app = createApp(App)

app.use(LuiServices)
app.use(createPinia())
app.use(router)
app.use(PrimeVueProvider)
app.use(ConfirmationService)
app.use(ToastService)

app.directive('tooltip', Tooltip)
app.directive('overflow-tooltip', overflowTooltip)

app.mount('#app')
