import { createApp } from 'vue'
import { createPinia } from 'pinia'
import { initPrimeVue } from '@/demo/lib/primevue'
import '@/demo/assets/index.css'
import EvalsBenchmark from './EvalsBenchmark.vue'

const app = createApp(EvalsBenchmark)
app.use(createPinia())
initPrimeVue(app)
app.mount('#app')
