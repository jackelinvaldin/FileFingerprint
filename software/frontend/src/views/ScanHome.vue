<script setup>
import {computed,onUnmounted,watchEffect} from 'vue'
import {CopyCheck,Images,FolderPlus,FolderDown,ClipboardPaste,SlidersHorizontal,Folder,X,ArrowRight,ArrowUpRight,FolderX,ShieldCheck,Cpu,ScanSearch} from 'lucide-vue-next'
import {useWorkspace,fmt,size,time,titleFor,isAi,modeFor,scanNote,stageFor,lines,filename} from '../lib/model'
import {typeSummary} from '../lib/fileTypes'
import {vCrest,water} from '../lib/crest'
import PrintGlyph from '../parts/PrintGlyph.vue'
const props=defineProps({dragging:Boolean})
const ws=useWorkspace()
const over=computed(()=>props.dragging&&!ws.active&&ws.session.desktop)
const heading=computed(()=>{
  if(ws.active)return ws.aiScan?'正在扫描图片':'正在扫描文件'
  if(over.value)return '松开以添加文件夹'
  if(ws.roots.length)return '已选 '+ws.roots.length+' 个文件夹'
  return ws.aiScan?'查找相似图片':'查找重复文件'
})
const excluded=computed(()=>lines(ws.config.excludes).length)
const last=computed(()=>ws.tasks[0])
watchEffect(()=>water.rush=!!over.value)
onUnmounted(()=>water.rush=false)
</script>

<template>
  <section v-crest="'full'" class="home scanbox flood" :data-mode="ws.aiScan?'ai':'standard'">
    <div class="copy">
      <div v-flow="{hover:'button',current:'[aria-pressed=true]'}" class="segment modes" role="group" aria-label="扫描模式" :style="{'--parts':2}">
        <button :aria-pressed="!ws.aiScan" :disabled="!!ws.active||ws.busy" @click="ws.scanMode='standard'"><CopyCheck/>常规扫描</button>
        <button :aria-pressed="ws.aiScan" :disabled="!!ws.active||ws.busy" @click="ws.scanMode='ai'"><Images/>AI 图片扫描</button>
      </div>
      <h1 :key="heading" :aria-label="heading"><span v-for="(c,i) in heading" :key="i" aria-hidden="true" :style="{'--i':i}">{{c}}</span></h1>
      <p v-if="ws.active" class="lead">{{stageFor(ws.active)}}，已找到 <span class="num">{{fmt(ws.active.stats.found)}}</span> {{ws.aiScan?'张图片':'个文件'}}。</p>
      <p v-else-if="ws.aiScan" class="lead">裁剪、镜像、调过色的同源图片都能找到。</p>
      <p v-else-if="ws.roots.length" class="lead">可以继续添加，重叠的目录只扫描一次。</p>
      <p v-else class="lead">内容相同就能找到，改了文件名也一样。</p>

      <TransitionGroup v-if="ws.roots.length&&!ws.active" tag="ul" name="folder" class="folders root-list">
        <li class="line" v-for="(p,i) in ws.roots" :key="p">
          <span class="tile"><Folder/></span><span class="grow wrap"><b>{{filename(p)}}</b><small>{{p}}</small></span>
          <button class="icon" :aria-label="'移除 '+p" :disabled="ws.busy" @click="ws.roots.splice(i,1)"><X/></button>
        </li>
      </TransitionGroup>

      <div class="actions go">
        <button v-if="ws.active" class="primary large" :disabled="ws.busy" @click="ws.act(()=>ws.load(ws.active.id))">查看扫描进度<ArrowRight/></button>
        <template v-else>
          <button v-if="ws.roots.length" class="primary large" :disabled="ws.busy" @click="ws.start()"><ScanSearch/>{{ws.aiScan?'开始 AI 扫描':'开始扫描'}}</button>
          <button :class="ws.roots.length?'outline large':'primary large'" :disabled="ws.busy" @click="ws.pick()"><FolderPlus/>{{ws.roots.length?'继续添加':'选择文件夹'}}</button>
          <button class="outline large" :disabled="ws.busy" @click="ws.open('path')"><ClipboardPaste/>粘贴路径</button>
        </template>
      </div>

      <div class="options" v-if="!ws.active">
        <template v-if="ws.aiScan">
          <button class="text" :disabled="ws.busy" @click="ws.open('exclusions')"><FolderX/>排除目录<span v-if="excluded" class="accent">{{excluded}} 项</span></button>
        </template>
        <template v-else>
          <label class="row"><button role="switch" class="switch" :aria-checked="ws.config.images" aria-label="同时查找相似图片" :disabled="ws.busy" @click="ws.config.images=!ws.config.images"/>同时查找相似图片</label>
          <button class="text" :disabled="ws.busy" @click="ws.open('settings')"><SlidersHorizontal/>扫描设置<span v-if="ws.config.extensions||ws.config.types.length" class="accent">{{typeSummary(ws.config)}}</span><span v-else-if="ws.settingsActive" class="accent">已调整</span></button>
        </template>
      </div>
      <div v-if="!ws.active&&!ws.roots.length" class="tags">
        <span v-if="ws.aiScan"><Cpu/>同源判别模型 v1，在本机运行</span>
        <span><ShieldCheck/>{{ws.aiScan?'结果仅供核对，不会清理图片':'扫描只读取，不改动文件'}}</span>
        <span v-if="ws.session.desktop"><FolderDown/>可直接拖入文件夹</span>
      </div>
    </div>

    <button v-if="last&&!ws.active" class="last record" :disabled="ws.busy" @click="ws.act(()=>ws.load(last.id))">
      <span class="tile"><PrintGlyph :seed="last.id" :size="36"/></span>
      <span class="grow"><small>上次扫描，{{time(last.created).slice(5,16)}}，{{modeFor(last)}}</small><b class="cut">{{titleFor(last)}}</b></span>
      <span class="note"><b class="figure">{{last.status==='complete'&&!isAi(last)?size(last.stats.removable):''}}</b><small>{{scanNote(last)}}</small></span>
      <ArrowUpRight/>
    </button>
  </section>
</template>

<style scoped>
.home{position:relative;min-height:calc(100dvh - 9.7rem);display:grid;align-content:center;gap:2.2rem}
.copy{display:grid;justify-items:start;gap:1.1rem;min-width:0}
.copy>*{max-width:100%}
.modes{margin-bottom:.5rem}
/* Six characters fill the left half of the window, whatever its size. */
h1{font-size:clamp(3rem,7.4vw,6rem);line-height:1.04;white-space:nowrap}
h1 span{display:inline-block;white-space:pre;animation:drop .8s var(--ease) both;animation-delay:calc(var(--i)*42ms)}
@keyframes drop{from{opacity:0;transform:translateY(-.55em)}}
.lead{font-size:1.32rem;line-height:1.5;color:var(--ink)}
.go{margin-top:.5rem;gap:.7rem}
.options{display:flex;align-items:center;gap:.4rem 1.4rem;flex-wrap:wrap}
.options label{gap:.8rem;cursor:pointer}
.options .text{margin-left:-.8rem}.options label+.text{margin-left:0}
.folders{list-style:none;margin:.2rem 0 0;padding:0;width:min(36rem,100%);max-height:31vh;overflow:auto;display:grid;gap:.4rem}
.line{display:flex;align-items:center;gap:.9rem;padding:.45rem .5rem;border-radius:var(--R);background:var(--pane)}
.line .tile{width:2.7rem;height:2.7rem}
.line b,.line small{display:block;line-height:1.45}
.folder-enter-active,.folder-move{transition:all .5s var(--ease)}
.folder-leave-active{transition:all .2s;position:absolute}
.folder-enter-from{opacity:0;transform:translateY(-2rem)}
.folder-leave-to{opacity:0;transform:translateY(1rem)}
.last{justify-self:start;text-align:left;gap:1rem;width:min(36rem,100%);padding:.6rem 1.1rem .6rem .6rem;border-radius:var(--R);background:var(--sunk)}
.last b,.last small{display:block}
.last>svg{color:var(--dim);transition:transform .4s var(--ease)}
.last:hover>svg{transform:translate(2px,-2px)}
.note{text-align:right}
.note .figure{font-size:1.5rem;line-height:1.2}
@media(max-width:620px){
  .home{align-content:start}
  h1{white-space:normal}
  .modes{width:100%}
  .go button{flex:1 1 auto;padding-inline:1rem}
  .note{display:none}
}
@media(max-height:760px){
  .home{gap:1.3rem}
  h1{font-size:clamp(2.6rem,min(7.4vw,12.5vh),6rem)}
  .copy{gap:.8rem}.modes{margin-bottom:.1rem}.go{margin-top:.2rem}
}
</style>
