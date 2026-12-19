import './assets/main.css'
import { createApp } from 'vue'
import { createPinia } from 'pinia'

import App from './App.vue'
import { LuiServices, vTooltip } from '@luml/lui'
import { initTheme } from './lib/theme'

initTheme()

const app = createApp(App)

app.use(createPinia())
app.use(LuiServices)
app.directive('tooltip', vTooltip)

app.mount('#app')
