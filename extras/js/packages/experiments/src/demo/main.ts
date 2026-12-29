import { createApp } from 'vue'
import App from './App.vue'
import { LuiServices } from '@luml/lui'
import '@luml/lui/style.css'
import { createPinia } from 'pinia'
import './assets/index.css'

const app = createApp(App)

app.use(createPinia())
app.use(LuiServices)

app.mount('#app')
