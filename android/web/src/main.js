import {createApp} from 'vue'
import './style/tokens.css'
import './style/base.css'
import './style/phone.css'
import './lib/native'
import App from './App.vue'
import {vFlow} from './lib/flow'
import {installTouch} from './lib/touch'

const app=createApp(App)
app.directive('flow',vFlow)
installTouch(app)
app.mount('#app')
