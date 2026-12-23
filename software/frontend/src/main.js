import {createApp} from 'vue'
import './style/tokens.css'
import './style/base.css'
import App from './App.vue'
import {installFlow} from './lib/flow'
import {installTips} from './lib/tips'

const app=createApp(App)
installFlow(app)
app.mount('#app')
installTips()
