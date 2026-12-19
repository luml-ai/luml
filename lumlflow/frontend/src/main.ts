import { createApp } from 'vue'
import { createPinia } from 'pinia'
import App from '@/app/App.vue'
import { overflowTooltip } from '@/directives/overflow-tooltip'
import router from '@/router'
import '@/assets/css/index.css'
import { LuiServices, vTooltip } from '@luml/lui'
import '@luml/lui/style.css'
import '@luml/experiments/style.css'
import '@luml/attachments/style.css'

const app = createApp(App)

app.use(LuiServices)
app.use(createPinia())
app.use(router)

app.directive('tooltip', vTooltip)
app.directive('overflow-tooltip', overflowTooltip)

app.mount('#app')
