<script setup>
import {computed,onMounted,onUnmounted,provide,reactive,ref,watch} from 'vue'
import {ChevronRight,FolderDown,TriangleAlert} from 'lucide-vue-next'
import {workspace} from './lib/model'
import {water} from './lib/crest'
import Falls from './parts/Falls.vue'
import ControlBar from './parts/ControlBar.vue'
import CommandPalette from './parts/CommandPalette.vue'
import DialogHost from './parts/DialogHost.vue'
import ScanHome from './views/ScanHome.vue'
import ResultsView from './views/ResultsView.vue'
import FinderView from './views/FinderView.vue'
import StorageView from './views/StorageView.vue'
import BinView from './views/BinView.vue'
import HistoryView from './views/HistoryView.vue'

const ws=reactive(workspace())
provide('workspace',ws)
const views={scan:ScanHome,results:ResultsView,finder:FinderView,bin:BinView,history:HistoryView,storage:StorageView}
const palette=ref(null),dragging=ref(false)
const picking=computed(()=>ws.tab==='results'&&ws.selected.length>0||ws.tab==='storage'&&ws.space.picked.length>0)
let dragTimer
// The opening. One sheet of water stays for the whole session: the print is drawn in the
// middle of the window, then the water comes down and the page pours in with it. Reading
// the stored data happens meanwhile. A click or a key skips ahead.
const calm=!ws.display.motion||matchMedia('(prefers-reduced-motion: reduce)').matches
const open=ref(false),drawn=ref(calm)
water.opening=calm?'':'draw'
const timers=[]
const later=(fn,ms)=>timers.push(setTimeout(fn,ms))
const hurry=()=>drawn.value=true
watch(()=>ws.ready&&drawn.value,go=>{
  if(!go)return
  open.value=true
  window.removeEventListener('pointerdown',hurry);window.removeEventListener('keydown',hurry)
  if(calm)return
  water.opening='pour'
  later(()=>water.opening='',1700)
})
function shortcut(e){
  if(!(e.ctrlKey||e.metaKey)||e.altKey||e.shiftKey||!ws.ready||document.querySelector('dialog[open]'))return
  const page=Object.keys(views)[e.key-1]
  if(e.key.toLowerCase()==='k')palette.value?.open()
  else if(page)ws.navigate(page)
  else return
  e.preventDefault()
}
// dragleave fires for every child, so the state simply expires when dragover stops.
function drag(e){e.preventDefault();dragging.value=true;clearTimeout(dragTimer);dragTimer=setTimeout(()=>dragging.value=false,180)}
function drop(e){e.preventDefault();dragging.value=false}
onMounted(()=>{
  if(!calm){later(hurry,1420);window.addEventListener('pointerdown',hurry);window.addEventListener('keydown',hurry)}
  ws.init();window.addEventListener('keydown',shortcut);window.addEventListener('dragover',drag);window.addEventListener('drop',drop)})
onUnmounted(()=>{
  timers.forEach(clearTimeout);window.removeEventListener('pointerdown',hurry);window.removeEventListener('keydown',hurry)
  ws.dispose();clearTimeout(dragTimer);window.removeEventListener('keydown',shortcut);window.removeEventListener('dragover',drag);window.removeEventListener('drop',drop)})
</script>

<template>
  <div v-if="ws.fatal" class="boot flood"><TriangleAlert/><h1>窗口连接失败</h1><p>{{ws.fatal}}</p><p>请关闭窗口，从快捷方式重新打开文件指纹。</p></div>
  <template v-else>
    <Falls :motion="ws.display.motion" :tone="ws.display.theme+ws.display.mode"/>
    <Transition name="hello"><div v-if="!open" class="hello flood" role="status" aria-label="正在打开文件指纹"><b v-if="!calm" aria-hidden="true"><i v-for="(c,i) in '文件指纹'" :key="i" :style="{'--i':i}">{{c}}</i></b></div></Transition>
    <template v-if="open">
    <main :class="{picking,opening:water.opening}">
      <button class="alert review" v-if="ws.reviews.length&&!(ws.tab==='history'&&ws.logMode==='review')" @click="ws.logReview()"><TriangleAlert/>有 {{ws.reviews.length}} 条操作需要人工核对，查看记录<ChevronRight/></button>
      <component :is="views[ws.tab]" :dragging="ws.tab==='scan'?dragging:undefined"/>
    </main>
    <Transition name="veil"><div v-if="dragging&&['finder','storage'].includes(ws.tab)&&ws.session.desktop" class="veil flood"><FolderDown/><h1>{{ws.tab==='storage'?'松开以分析这个文件夹':'松开以在这个文件夹中查找'}}</h1></div></Transition>
    <ControlBar :class="{opening:water.opening}" @palette="palette.open()"/>
    <CommandPalette ref="palette"/>
    <DialogHost/>
    </template>
  </template>
</template>

<style scoped>
main{position:relative;z-index:1;max-width:84rem;margin:auto;padding:2.1rem clamp(1rem,4vw,3.4rem) 7.6rem;transition:padding .4s var(--ease)}
/* Rows dissolve before they reach the control bar. */
:root:not([data-full]) main::after{content:'';position:fixed;z-index:3;inset:auto 0 0;height:6.6rem;pointer-events:none;background:linear-gradient(transparent,var(--bg) 78%)}
main.picking{padding-bottom:11rem}
.review{margin-bottom:1.4rem}
.review svg:last-child{margin-left:auto}
.boot{background:var(--deep);min-height:100dvh;display:grid;place-content:center;justify-items:center;gap:.8rem;text-align:center;padding:2rem}
.boot>svg{width:3rem;height:3rem;color:var(--warn);stroke-width:1.2}
/* The name stands below the print, see place() in Falls.vue. */
.hello{position:fixed;z-index:2;inset:calc(41dvh + min(27dvh,30vw) + clamp(1.2rem,4dvh,2.4rem)) 0 auto;display:grid;justify-items:center;pointer-events:none}
.hello b{display:flex;gap:.14em;font:900 clamp(2.4rem,min(6vw,9dvh),4.6rem)/1.15 var(--display)}
.hello i{font-style:normal;animation:letter .85s var(--ease) calc(.42s + var(--i)*85ms) both}
@keyframes letter{from{opacity:0;transform:translateY(-.7em);filter:blur(6px)}}
/* The falling water takes the letters along. */
.hello-leave-active{transition:opacity .5s .1s}
.hello-leave-active i{animation:none;transition:transform .55s cubic-bezier(.55,0,.8,.4) calc(var(--i)*38ms),opacity .4s calc(var(--i)*38ms)}
.hello-leave-to{opacity:0}
.hello-leave-to i{transform:translateY(1.5em);opacity:0}
main.opening{animation:arrive 1s var(--ease) .12s both,pour 1.15s cubic-bezier(.3,.5,.3,1) .12s both;mask:linear-gradient(#000 calc(var(--pour) - 34vh),transparent var(--pour))}
.island.opening{animation:dock 1.05s var(--ease) .38s both}
@keyframes arrive{from{transform:translateY(-3.4rem)}}
@keyframes dock{from{opacity:0;translate:0 7rem}}
.veil{position:fixed;inset:.8rem;z-index:8;display:grid;place-content:center;justify-items:center;gap:1.2rem;border-radius:var(--R);background:color-mix(in srgb,var(--deep) 72%,transparent);backdrop-filter:blur(26px) saturate(1.4);box-shadow:inset 0 0 0 1.5px color-mix(in srgb,var(--foam) 34%,transparent);pointer-events:none}
.veil svg{width:4rem;height:4rem}
.veil-enter-active,.veil-leave-active{transition:opacity .2s}.veil-enter-from,.veil-leave-to{opacity:0}
</style>
