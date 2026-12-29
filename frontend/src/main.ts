import './assets/main.css'
import { LuiServices, vTooltip } from '@luml/lui'
import '@luml/lui/style.css'
import '@luml/experiments/style.css'
import '@luml/attachments/style.css'
import { createApp } from 'vue'
import { createPinia } from 'pinia'

import App from './App.vue'
import router from './router'

import { installExtensions } from '@/extensions'
import { extensions } from '@/extensions/registry'

import VueApexCharts from 'vue3-apexcharts'

const app = createApp(App)

app.use(LuiServices)
app.directive('tooltip', vTooltip)
const pinia = createPinia()
app.use(pinia)
installExtensions(app, router, pinia, extensions)
app.use(router)

app.component('apexchart', VueApexCharts)

app.mount('#app')
