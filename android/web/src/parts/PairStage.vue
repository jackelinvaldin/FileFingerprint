<script setup>
import {computed,onMounted,onUnmounted} from 'vue'
import {Check,ChevronLeft,ChevronRight,ImageOff,Undo2,X} from 'lucide-vue-next'
import {useWorkspace,fmt} from '../lib/model'
import ComparePair from './ComparePair.vue'
import Slider from './Slider.vue'
import PairTrack from './PairTrack.vue'
defineProps({full:Boolean})
const ws=useWorkspace()
const pairs=computed(()=>ws.similar.pairs)
const marked=computed(()=>pairs.value.filter(p=>p.decision).length)
const step=n=>ws.pairIndex=Math.max(0,Math.min(pairs.value.length-1,ws.pairIndex+n))
function keys(e){
  if(e.ctrlKey||e.altKey||e.metaKey||e.shiftKey||ws.busy||!ws.pair||document.querySelector('dialog[open]')||e.target.closest?.('input,select,textarea'))return
  const key=e.key.toLowerCase()
  if(key==='arrowleft')step(-1)
  else if(key==='arrowright')step(1)
  else if(key==='s')ws.review('similar')
  else if(key==='d')ws.review('different')
  else if(key==='u'&&ws.pair.decision)ws.review('')
  else return
  e.preventDefault()
}
onMounted(()=>window.addEventListener('keydown',keys))
onUnmounted(()=>window.removeEventListener('keydown',keys))
</script>

<template>
  <div v-if="!ws.current.config.images" class="empty"><ImageOff/><h2>本次未开启图片比对</h2><button class="outline" @click="ws.go('scan',true)">返回扫描</button></div>
  <div v-else class="stage">
    <div class="tune">
      <p>已标记 <span class="num">{{fmt(marked)}} / {{fmt(pairs.length)}}</span> 对。标记仅供参考，不会移动文件。</p>
      <label class="row"><small>最大汉明距离</small><Slider :max="32" v-model="ws.distance" aria-label="最大汉明距离" :disabled="ws.busy" @change="ws.fetchSection()"/><b class="num">{{ws.distance}}</b></label>
    </div>
    <p v-if="ws.similar.truncated" class="alert">最多展示 2000 对候选，请缩小距离或扫描范围。</p>
    <div v-if="!ws.pair" class="empty"><ImageOff/><h2>没有找到相似图片</h2><p>已提取 {{ws.similar.images}} 张图片的特征，完全重复的图片单独归组。</p></div>
    <article v-else class="compare">
      <header>
        <div class="score num"><strong>{{ws.pair.distance}}</strong><small>汉明距离，满分 64，越小越像</small></div>
        <PairTrack :pairs="pairs" :index="ws.pairIndex" @go="i=>ws.pairIndex=i"/>
        <div class="row num"><button class="icon" aria-label="上一对" title="上一对 (←)" :disabled="ws.busy||!ws.pairIndex" @click="step(-1)"><ChevronLeft/></button>{{fmt(ws.pairIndex+1)}} / {{fmt(pairs.length)}}<button class="icon" aria-label="下一对" title="下一对 (→)" :disabled="ws.busy||ws.pairIndex>=pairs.length-1" @click="step(1)"><ChevronRight/></button></div>
      </header>
      <ComparePair v-swipe="step" :pair="ws.pair" :roots="ws.current.config.roots" :full="full"/>
      <footer>
        <b class="grow">{{ws.pair.decision==='similar'?'已标记为相似':ws.pair.decision==='different'?'已标记为不同':'这两张图片相似吗？'}}</b>
        <button v-if="ws.pair.decision" class="text" title="撤销 (U)" :disabled="ws.busy" @click="ws.review('')"><Undo2/>撤销</button>
        <button class="outline" title="不同 (D)" :disabled="ws.busy" @click="ws.review('different')"><X/>不同</button>
        <button class="primary" title="确认相似 (S)" :disabled="ws.busy" @click="ws.review('similar')"><Check/>确认相似</button>
      </footer>
    </article>
  </div>
</template>

<style scoped>
.stage{display:grid;gap:1rem}
.tune{display:flex;align-items:center;justify-content:space-between;flex-wrap:wrap;gap:.5rem 2rem}
.tune label{flex:0 1 22rem}.tune small{white-space:nowrap}.tune b{min-width:1.6rem;text-align:right}
</style>
<style src="./compare.css"></style>
