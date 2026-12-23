<script setup>
import {computed,ref,watch,watchEffect,onUnmounted} from 'vue'
import {Check,X,Timer,Files,Folder,TriangleAlert,Search,Binary,ShieldCheck,Images,Save,Cpu,ScanSearch,GitCompareArrows,FileCheck} from 'lucide-vue-next'
import {useWorkspace,fmt,titleFor,stageFor,isAi,filename} from '../lib/model'
import {duration} from '../lib/duration'
import {vCrest,water} from '../lib/crest'
import Roll from '../parts/Roll.vue'
const ws=useWorkspace()
const task=computed(()=>ws.current)
const stats=computed(()=>task.value.stats)
const ai=computed(()=>isAi(task.value))
const steps=computed(()=>ai.value
  ?[['enumerate','查找图片',Search],['ai_load','加载模型',Cpu],['ai_extract','提取特征',ScanSearch],['ai_match','比对画面',GitCompareArrows],['save','保存结果',Save]]
  :[['enumerate','查找文件',Search],['hash','计算指纹',Binary],['verify','逐字节核验',ShieldCheck],...(task.value.config.images?[['images','识别相似图片',Images]]:[]),['save','保存结果',Save]])
const at=computed(()=>Math.max(0,steps.value.findIndex(s=>s[0]===stats.value.stage)))
const percent=computed(()=>stats.value.total?Math.min(100,Math.floor(100*stats.value.processed/stats.value.total)):null)
const unit=computed(()=>stats.value.stage==='ai_match'?'对':ai.value?'张图片':'个文件')
// The water comes down over the whole job, the number belongs to the current step.
const reveal=ref(0)
watch([at,percent],()=>{
  reveal.value=Math.max(reveal.value,(at.value+(percent.value??0)/100)/steps.value.length)
},{immediate:true})
watchEffect(()=>Object.assign(water,{running:true,front:reveal.value}))
// File names run down the page as the scanner reaches them.
const names=ref([])
watch(()=>stats.value.current,path=>{if(path)names.value=[{path,key:performance.now()},...names.value].slice(0,4)},{immediate:true})
const elapsed=ref(0)
// Sample the service clock on every snapshot and interpolate in between, so a
// throttled or minimized window never loses time.
let origin
function tick(){elapsed.value=(performance.now()-origin)/1000}
watch(()=>stats.value.elapsed,s=>{
  const sample=performance.now()-(s||0)*1000
  origin=origin===undefined?sample:Math.min(origin,sample)
  tick()
},{immediate:true})
const timer=setInterval(tick,100)
onUnmounted(()=>{clearInterval(timer);water.running=false})
</script>

<template>
  <section v-crest="'full'" class="run flood" aria-label="扫描进度">
    <div class="copy">
      <p class="tags"><span class="cut"><Folder/>{{ai?'AI 图片扫描，':''}}{{titleFor(task)}}</span></p>
      <h1 aria-live="polite">{{ws.cancelling?'正在取消扫描':stageFor(task)}}</h1>
      <div class="amount" role="progressbar" aria-label="当前阶段进度" :aria-valuenow="percent">
        <template v-if="percent!=null"><b class="figure"><Roll :value="percent"/></b><i class="figure">%</i></template>
        <template v-else><b class="figure">{{fmt(stats.found)}}</b><i>{{ai?'张图片':'个文件'}}</i></template>
      </div>
      <div class="tags num readout">
        <span><Timer/><span role="timer" aria-label="已用时间">{{duration(elapsed,true)}}</span></span>
        <span v-if="percent!=null"><Files/>{{fmt(stats.processed)}} / {{fmt(stats.total)}} {{unit}}</span>
      </div>
      <ol>
        <li v-for="([key,label,icon],i) in steps" :key="key" :class="{done:i<at,now:i===at}" :aria-current="i===at?'step':null"><component :is="i<at?Check:icon"/>{{label}}</li>
      </ol>
      <p class="tags num">
        <span><Search/>找到 {{fmt(stats.found)}} {{ai?'张':'个文件'}}</span>
        <span><FileCheck/>{{ai?'已分析 '+fmt(stats.ai_valid)+' 张':'已计算 '+fmt(stats.hashed)+' 份指纹'}}</span>
        <span><TriangleAlert/>异常 {{fmt(stats.errors)}} 项</span>
      </p>
      <button class="outline large" :disabled="ws.busy||!ws.active||ws.cancelling" @click="ws.cancel()"><X/>{{ws.cancelling?'正在取消…':'取消扫描'}}</button>
    </div>
    <div class="stream" :title="stats.current">
      <TransitionGroup name="pour"><small v-for="n in names" :key="n.key" class="cut">{{filename(n.path)}}</small></TransitionGroup>
      <small v-if="!names.length">离开这个页面，扫描会在后台继续。</small>
    </div>
  </section>
</template>

<style scoped>
.run{position:relative;min-height:calc(var(--screen) - var(--top) - var(--bottom));display:grid;align-content:end;gap:.7rem}
.copy{display:grid;gap:.55rem;justify-items:start;max-width:42rem;min-width:0}
.copy>*{max-width:100%}
h1{font-size:clamp(1.9rem,8.6vw,3.4rem)}
.amount{display:flex;align-items:baseline;gap:.5rem;margin:.2rem 0}
.amount b{font-size:clamp(5.4rem,27vw,11rem);line-height:.8}
.amount i{font-style:normal;font-size:clamp(1.5rem,6vw,3rem);font-weight:700}
.readout{font-size:1.15rem;color:var(--ink)}
ol{list-style:none;margin:.4rem 0 .2rem;padding:0;display:flex;flex-wrap:wrap;gap:.35rem}
li{display:flex;align-items:center;gap:.4rem;padding:.34rem .65rem;border-radius:var(--r);background:var(--sunk);color:var(--dim);font-size:.92rem;transition:background .4s,color .4s}
li.done{background:var(--pane);color:var(--ink)}
li.now{background:var(--ink);color:var(--on-ink);font-weight:700}
.copy button{margin-top:.35rem;width:100%;max-width:26rem}
.stream{position:relative;display:grid;align-content:start;height:3.1rem;max-width:min(30rem,100%);overflow:hidden}
.stream small{display:block;height:1.55rem}
.stream small+small{opacity:.55}
.pour-enter-active,.pour-move{transition:transform .4s var(--ease),opacity .3s}
.pour-leave-active{position:absolute;bottom:0;opacity:0}
.pour-enter-from{opacity:0;transform:translateY(-1.55rem)}
@media(max-height:680px){.amount b{font-size:4.6rem}.stream{height:1.55rem}}
</style>
