<script setup>
import {onMounted,onUnmounted,provide,reactive,ref,watch} from 'vue'
import {ChevronRight,FolderLock,TriangleAlert,TextSearch,Palette,CircleHelp,ShieldCheck} from 'lucide-vue-next'
import {workspace} from './lib/model'
import {water,crest,vCrest} from './lib/crest'
import {phone,on,layers,dismiss,screen} from './lib/native'
import {arches} from './lib/arches'
import Falls from './parts/Falls.vue'
import ControlBar from './parts/ControlBar.vue'
import CommandPalette from './parts/CommandPalette.vue'
import DialogHost from './parts/DialogHost.vue'
import FolderPicker from './parts/FolderPicker.vue'
import ScanHome from './views/ScanHome.vue'
import ResultsView from './views/ResultsView.vue'
import FinderView from './views/FinderView.vue'
import StorageView from './views/StorageView.vue'
import BinView from './views/BinView.vue'
import HistoryView from './views/HistoryView.vue'

const ws=reactive(workspace())
provide('workspace',ws)
const views={scan:ScanHome,results:ResultsView,finder:FinderView,bin:BinView,history:HistoryView,storage:StorageView}
const palette=ref(null)
// The opening. One sheet of water stays for the whole session: the print is drawn in the
// middle of the screen, then the water comes down and the page pours in with it. Reading
// the stored data happens meanwhile. A tap skips ahead.
const calm=!ws.display.motion||matchMedia('(prefers-reduced-motion: reduce)').matches
const open=ref(false),drawn=ref(calm)
water.opening=calm?'':'draw'
const timers=[]
const later=(fn,ms)=>timers.push(setTimeout(fn,ms))
const hurry=()=>drawn.value=true
watch(()=>ws.ready&&drawn.value,go=>{
  if(!go)return
  open.value=true
  window.removeEventListener('pointerdown',hurry)
  if(calm)return
  water.opening='pour'
  later(()=>water.opening='',1700)
})
// The strip behind the clock takes the color of the page once the water has scrolled past it.
const bar=ref(null),slid=ref(false)
let sight,look
watch(bar,el=>{
  look?.disconnect()
  if(!el)return
  look=new IntersectionObserver(([e])=>slid.value=!e.isIntersecting,{rootMargin:'0px 0px -60% 0px',threshold:.72})
  look.observe(el)
},{flush:'post'})
watch([crest,()=>screen.w],()=>{
  sight?.disconnect()
  const el=crest.value?.el
  if(!el||crest.value.kind==='full'){ws.past=false;return}
  const top=parseFloat(getComputedStyle(document.documentElement).getPropertyValue('--it'))||0
  sight=new IntersectionObserver(([e])=>ws.past=!e.isIntersecting&&e.boundingClientRect.top<0,{rootMargin:-top-1+'px 0px 0px 0px'})
  sight.observe(el)
},{flush:'post'})
const back=on('back',()=>{
  if(layers.length)dismiss()
  else ws.back()
})
onMounted(()=>{
  if(!calm){later(hurry,1420);window.addEventListener('pointerdown',hurry)}
  ws.init()
})
onUnmounted(()=>{timers.forEach(clearTimeout);sight?.disconnect();look?.disconnect();back();window.removeEventListener('pointerdown',hurry);ws.dispose()})
</script>

<template>
  <div v-if="ws.fatal" class="boot flood"><TriangleAlert/><h1>窗口连接失败</h1><p>{{ws.fatal}}</p><p>请从最近任务中划掉文件指纹，再重新打开。</p></div>
  <template v-else>
    <Falls :motion="ws.display.motion" :tone="ws.display.theme+ws.isDark"/>
    <i class="clock" :class="{wet:slid,on:ws.past}" aria-hidden="true"/>
    <Transition name="hello"><div v-if="!open" class="hello flood" role="status" aria-label="正在打开文件指纹"><b v-if="!calm" aria-hidden="true"><i v-for="(c,i) in '文件指纹'" :key="i" :style="{'--i':i}">{{c}}</i></b></div></Transition>
    <template v-if="open">
    <div ref="bar" class="topbar flood" :class="{opening:water.opening}">
      <span class="brand" aria-hidden="true"><svg viewBox="0 0 48 48"><path :d="arches('文件指纹')"/></svg>文件指纹</span>
      <template v-if="ws.session.access">
        <button class="icon" aria-label="命令面板" :disabled="ws.busy" @click="palette.open()"><TextSearch/></button>
        <button class="icon" aria-label="个性化" :disabled="ws.busy" @click="ws.open('display')"><Palette/></button>
        <button class="icon" aria-label="使用帮助" :disabled="ws.busy" @click="ws.open('help')"><CircleHelp/></button>
      </template>
    </div>
    <main v-if="!ws.session.access" :class="{opening:water.opening}">
      <section v-crest="'full'" class="gate flood page">
        <span class="plate"><FolderLock/></span>
        <h1>需要读取文件</h1>
        <p>查找重复文件和分析存储空间，需要允许文件指纹管理手机上的文件。</p>
        <p class="tags"><span><ShieldCheck/>全部在本机处理，软件没有联网权限</span></p>
        <button class="primary large" @click="phone.access()">前往授权<ChevronRight/></button>
      </section>
    </main>
    <template v-else>
      <main :class="{picking:ws.tab==='results'&&ws.selected.length||ws.tab==='storage'&&ws.space.picked.length,opening:water.opening}">
        <button class="alert review" v-if="ws.reviews.length&&!(ws.tab==='history'&&ws.logMode==='review')" @click="ws.logReview()"><TriangleAlert/>有 {{ws.reviews.length}} 条操作需要人工核对，查看记录<ChevronRight/></button>
        <div class="page" :key="ws.tab"><component :is="views[ws.tab]"/></div>
      </main>
      <ControlBar :class="{opening:water.opening}"/>
      <CommandPalette ref="palette"/>
      <DialogHost/>
      <FolderPicker/>
    </template>
    </template>
  </template>
</template>

<style scoped>
main{position:relative;z-index:1;max-width:84rem;margin:auto;padding:var(--top) calc(1rem + var(--ir)) var(--bottom) calc(1rem + var(--il))}
main.picking{padding-bottom:calc(var(--bottom) + 3.4rem)}
/* Rows dissolve before they reach the control bar. */
:root:not([data-full]) main::after{content:'';position:fixed;z-index:3;inset:auto 0 0;height:calc(5.6rem + var(--ib));pointer-events:none;background:linear-gradient(transparent,var(--bg) 78%)}
:root[data-keys] main::after{display:none}
/* Pages pour in from above. Only the compositor works for this. */
.page{animation:enter .42s var(--ease) both}
main.opening .page{animation-duration:.9s}
@keyframes enter{from{opacity:0;transform:translateY(-1.6rem)}}
.clock{position:fixed;z-index:6;inset:0 0 auto;height:var(--it);background:var(--deep);opacity:0;pointer-events:none;transition:opacity .2s}
.clock.wet{opacity:.9}
.clock.on{background:var(--bg);opacity:.94}
.topbar{position:absolute;z-index:2;inset:0 0 auto;display:flex;align-items:center;gap:.1rem;height:var(--top);padding:var(--it) calc(.5rem + var(--ir)) 0 calc(1rem + var(--il))}
.topbar .icon{width:2.9rem;height:2.9rem;color:var(--ink)}
.topbar .icon svg{width:1.3rem;height:1.3rem}
.brand{display:flex;align-items:center;gap:.55rem;margin-right:auto;font:900 1.12rem/1 var(--display);letter-spacing:.02em}
.brand svg{width:1.6rem;height:1.6rem;fill:none;stroke:currentColor;stroke-width:4.3;stroke-linecap:round}
.topbar.opening{animation:enter .8s var(--ease) .3s both}
.gate{min-height:calc(var(--screen) - var(--top) - var(--ib) - 1.6rem);margin-bottom:calc(2rem - var(--bottom) + var(--ib));display:grid;align-content:end;justify-items:start;gap:.9rem}
.gate h1{font-size:clamp(2.6rem,12.4vw,4.4rem)}
.gate p{font-size:1.1rem;color:var(--ink)}
.gate .tags{font-size:.95rem}
.gate .primary{width:100%;max-width:26rem;margin-top:.6rem}
.review{margin-bottom:1.2rem}
.review svg:last-child{margin-left:auto}
.boot{background:var(--deep);min-height:100dvh;display:grid;place-content:center;justify-items:center;gap:.8rem;text-align:center;padding:2rem}
.boot>svg{width:3rem;height:3rem;color:var(--warn);stroke-width:1.2}
/* The name stands below the print, see place() in Falls.vue. */
.hello{position:fixed;z-index:2;inset:calc(var(--screen)*.41 + min(var(--screen)*.27,38vw) + clamp(1.2rem,var(--screen)*.04,2.4rem)) 0 auto;display:grid;justify-items:center;pointer-events:none}
.hello b{display:flex;gap:.14em;font:900 clamp(2.4rem,min(11vw,var(--screen)*.09),4.6rem)/1.15 var(--display)}
.hello i{font-style:normal;animation:letter .85s var(--ease) calc(.42s + var(--i)*85ms) both}
@keyframes letter{from{opacity:0;transform:translateY(-.7em)}}
/* The falling water takes the letters along. */
.hello-leave-active{transition:opacity .5s .1s}
.hello-leave-active i{animation:none;transition:transform .55s cubic-bezier(.55,0,.8,.4) calc(var(--i)*38ms),opacity .4s calc(var(--i)*38ms)}
.hello-leave-to{opacity:0}
.hello-leave-to i{transform:translateY(1.5em);opacity:0}
.island.opening{animation:dock 1.05s var(--ease) .38s both}
@keyframes dock{from{opacity:0;translate:0 7rem}}
</style>
