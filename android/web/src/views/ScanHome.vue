<script setup>
import {computed} from 'vue'
import {CopyCheck,Images,FolderPlus,ClipboardPaste,SlidersHorizontal,Folder,X,ArrowRight,ArrowUpRight,FolderX,ShieldCheck,Cpu,ScanSearch} from 'lucide-vue-next'
import {useWorkspace,fmt,size,time,titleFor,isAi,modeFor,scanNote,stageFor,lines,titleOf,placeOf} from '../lib/model'
import {typeSummary} from '../lib/fileTypes'
import {vCrest} from '../lib/crest'
import PrintGlyph from '../parts/PrintGlyph.vue'
const ws=useWorkspace()
const heading=computed(()=>{
  if(ws.active)return ws.aiScan?'正在扫描图片':'正在扫描文件'
  if(ws.roots.length)return '已选 '+ws.roots.length+' 个文件夹'
  return ws.aiScan?'查找相似图片':'查找重复文件'
})
const excluded=computed(()=>lines(ws.config.excludes).length)
const last=computed(()=>ws.tasks[0])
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
          <span class="tile"><Folder/></span><span class="grow wrap"><b>{{titleOf(p)}}</b><small>{{placeOf(p)}}</small></span>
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
      </div>
    </div>

    <button v-if="last&&!ws.active" class="last record" :disabled="ws.busy" @click="ws.act(()=>ws.load(last.id))">
      <span class="tile"><PrintGlyph :seed="last.id" :size="36"/></span>
      <span class="grow"><small class="cut">上次扫描 {{time(last.created).slice(5,16)}}</small><b class="cut">{{titleFor(last)}}</b></span>
      <span class="note"><b class="figure">{{last.status==='complete'&&!isAi(last)?size(last.stats.removable):''}}</b><small>{{scanNote(last)}}</small></span>
      <ArrowUpRight/>
    </button>
  </section>
</template>

<style scoped>
/* The print has the upper part of the screen, see place() in Falls.vue. The work sits
   below, where the thumb is. */
.home{position:relative;min-height:calc(var(--screen) - var(--top) - var(--bottom));display:grid;align-content:end;gap:1.3rem}
.copy{display:grid;justify-items:start;gap:.85rem;min-width:0}
.copy>*{max-width:100%}
.modes{width:100%;max-width:26rem;margin-bottom:.35rem}
.modes button{min-height:2.75rem}.modes :deep(svg){display:block}
h1{font-size:clamp(2.6rem,12.4vw,5rem);line-height:1.04;white-space:nowrap}
h1 span{display:inline-block;white-space:pre;animation:drop .6s var(--ease) both;animation-delay:calc(var(--i)*34ms)}
@keyframes drop{from{opacity:0;transform:translateY(-.55em)}}
.lead{font-size:1.12rem;line-height:1.5;color:var(--ink)}
.go{width:100%;max-width:30rem;margin-top:.35rem;gap:.6rem}
.go button{flex:1 1 auto;padding-inline:1rem;font-size:1.08rem;min-height:3.4rem}
.go button+button+button,.go .primary:not(:nth-last-child(2)){flex-basis:40%}
.go .primary:nth-last-child(3){flex-basis:100%}
.options{display:flex;align-items:center;gap:.2rem 1.4rem;flex-wrap:wrap}
.options label{gap:.8rem;min-height:2.75rem}
.options .text{margin-left:-.7rem}
.folders{list-style:none;margin:0;padding:0;width:min(36rem,100%);max-height:calc(var(--screen)*.3);overflow:auto;overscroll-behavior:contain;display:grid;gap:.4rem;border-radius:var(--R)}
.line{display:flex;align-items:center;gap:.8rem;padding:.4rem .3rem .4rem .5rem;border-radius:var(--R);background:var(--pane)}
.line .tile{width:2.6rem;height:2.6rem}
.line b,.line small{display:block;line-height:1.4}
.folder-enter-active,.folder-move{transition:transform .45s var(--ease),opacity .3s}
.folder-leave-active{transition:opacity .16s;position:absolute}
.folder-enter-from{opacity:0;transform:translateY(-1.4rem)}
.folder-leave-to{opacity:0}
.last{text-align:left;gap:.9rem;width:min(36rem,100%);padding:.55rem 1rem .55rem .55rem;border-radius:var(--R);background:var(--sunk)}
.last .grow{min-width:0}.last b,.last small{display:block}
.last>svg{color:var(--dim)}
.note{text-align:right}
.note .figure{font-size:1.3rem;line-height:1.2}
.note small{white-space:nowrap}
</style>
