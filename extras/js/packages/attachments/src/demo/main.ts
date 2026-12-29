import { createApp } from 'vue'
import App from './App.vue'
import { LuiServices } from '@luml/lui'
import './assets/index.css'
import '@luml/lui/style.css'

const app = createApp(App)

app.use(LuiServices)

app.mount('#app')
