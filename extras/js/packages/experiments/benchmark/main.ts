import { createApp } from 'vue'
import { createPinia } from 'pinia'
import { LuiServices } from '@luml/lui'
import '@luml/lui/style.css'
import '@/demo/assets/index.css'
import EvalsBenchmark from './EvalsBenchmark.vue'

const app = createApp(EvalsBenchmark)
app.use(createPinia())
app.use(LuiServices)
app.mount('#app')
