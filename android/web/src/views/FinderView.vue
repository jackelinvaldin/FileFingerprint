<script setup>
import {computed,ref} from 'vue'
import {Search,FolderOpen,ClipboardPaste,HardDrive,Trash2,FolderSearch,RotateCw,Square,Ellipsis,ChevronLeft,ChevronRight,X,SearchX,TriangleAlert,Files,ListFilter,EyeOff,ArrowRight,LayoutGrid} from 'lucide-vue-next'
import {useWorkspace,fmt,stamp,size,titleOf,placeOf,isImage} from '../lib/model'
import {kinds,fileSymbol} from '../lib/fileTypes'
import {vCrest} from '../lib/crest'
import PhotoPreview from '../parts/PhotoPreview.vue'
import MatchText from '../parts/MatchText.vue'
const ws=useWorkspace()
const finder=ws.finder
const input=ref(null),scopeButton=ref(null)
const data=computed(()=>finder.data)
const idle=computed(()=>data.value.status==='idle')
const running=computed(()=>data.value.status==='running')
const pages=computed(()=>Math.max(1,Math.ceil(data.value.matched/data.value.limit)))
const scope=computed(()=>data.value.all?'手机上的全部文件':data.value.roots.map(titleOf).join('、'))
const rows=computed(()=>data.value.files.map(f=>({...f,inFinder:true,canPreview:isImage(f.name)})))
const photos=computed(()=>rows.value.filter(f=>f.canPreview))
const hasFilter=computed(()=>!!(finder.query.trim()||finder.type))
const status=computed(()=>({running:'正在查找',complete:'已完成',cancelled:'已停止',failed:'查找中断'})[data.value.status])
function focus(){
  input.value?.focus({preventScroll:true})
}
function clearFilter(){
  finder.query=''
  finder.type=''
  focus()
}
function submitSearch(event){
  if(event.isComposing)return
  input.value?.blur()
  if(!idle.value)finder.refresh()
}
const folder=f=>placeOf(f.path.slice(0,-f.name.length-1))
function repeat(){finder.start(data.value.all?{all:true}:{roots:[...data.value.roots]})}
</script>

<template>
<section class="finder">
  <header v-crest class="crest flood">
  <div class="head">
    <div class="title grow">
      <span class="plate"><Search/></span>
      <div class="grow"><h1>快速查找</h1>
      <p v-if="idle">按文件名或路径查找，单个文件和重复副本都能找到。</p>
      <p v-else class="tags" :title="data.roots.join('、')"><span class="wrap"><HardDrive/>{{scope}}</span></p></div>
    </div>
    <div v-if="!idle" class="actions">
      <button v-if="running" class="outline" :disabled="ws.busy||!data.id||finder.stopping" @click="finder.cancel"><Square/>{{finder.stopping?'正在停止…':'停止查找'}}</button>
      <button v-else class="outline" :disabled="ws.busy" @click="repeat"><RotateCw/>重新查找</button>
      <button class="text" :disabled="ws.busy" @click="finder.clear"><Trash2/>清除结果</button>
    </div>
  </div>

  <div class="box">
    <label class="omni">
      <Search/>
      <input ref="input" type="search" autocomplete="off" spellcheck="false" aria-label="搜索全部文件" enterkeyhint="search" placeholder="搜索文件名或路径" v-model="finder.query" maxlength="2048"
        @keydown.esc.prevent="finder.query=''" @keydown.enter.prevent="submitSearch">
      <i v-if="running" class="sweep" aria-hidden="true"/>
    </label>
    <div class="chips" role="group" aria-label="查找文件类型">
      <button class="chip" :aria-pressed="!finder.type" @click="finder.type=''"><LayoutGrid/>全部类型</button>
      <button v-for="k in kinds" :key="k.id" class="chip" :aria-pressed="finder.type===k.id" @click="finder.type=finder.type===k.id?'':k.id"><component :is="k.icon"/>{{k.label}}</button>
      <button v-if="!idle&&hasFilter" class="text accent" @click="clearFilter"><X/>重置筛选</button>
    </div>
  </div>
  </header>

  <div v-if="finder.error||data.error" class="alert wrap" role="alert"><TriangleAlert/><span class="grow">{{finder.error||data.error}}</span>
    <button v-if="finder.error" class="outline" @click="finder.refresh()">重试</button>
  </div>
  <div v-if="idle" class="scopes">
    <button ref="scopeButton" class="scope lead rise flood" aria-label="查找全部文件" :disabled="ws.busy" @click="finder.start({all:true})">
      <span class="plate"><HardDrive/></span><span class="grow"><b>查找全部文件</b><small>遍历手机存储和存储卡，跳过受保护目录和回收站。</small></span><ArrowRight class="go"/>
    </button>
    <div class="rise" style="--i:3">
      <button class="scope" :disabled="ws.busy" @click="finder.pick"><span class="tile"><FolderOpen/></span><b>选择文件夹</b></button>
      <button class="scope" :disabled="ws.busy" @click="ws.open('findPath')"><span class="tile"><ClipboardPaste/></span><b>粘贴路径</b></button>
      <button class="scope" v-if="ws.roots.length" :title="ws.roots.join('、')" :disabled="ws.busy" @click="finder.start({roots:[...ws.roots]})"><span class="tile"><FolderSearch/></span><b>在已选的 {{ws.roots.length}} 个文件夹中查找</b></button>
    </div>
  </div>
  <template v-else>
    <div class="facts">
      <p role="status" class="tags"><b>{{status}}</b><span v-if="hasFilter"><ListFilter/>匹配 <b class="num">{{fmt(data.matched)}}</b> 个</span><span><Files/>共 <b class="num">{{fmt(data.total)}}</b> 个文件</span><span v-if="data.skipped" title="受保护、不可访问的目录和文件，以及链接等"><EyeOff/>跳过 <span class="num">{{fmt(data.skipped)}}</span> 项</span></p>
      <small v-if="running" class="cut" :title="data.current">{{data.current||'正在读取文件列表…'}}</small>
    </div>
    <div v-if="rows.length" v-flow="{hover:'.findEntry'}" class="list">
      <article class="findEntry rise" v-for="(f,i) in rows" :key="f.id" :style="{'--i':i}">
        <PhotoPreview v-if="f.canPreview" :file="f" :files="photos" variant="thumb"/>
        <span v-else class="tile"><component :is="fileSymbol(f.name)"/></span>
        <button class="findInfo grow" :disabled="ws.busy" @click="ws.showFile(f)">
          <b class="cut" dir="auto"><MatchText :text="f.name" :query="finder.query"/></b>
          <small class="cut num">{{size(f.size)}}，{{stamp(f.mtime)}}</small>
          <small class="cut"><MatchText :text="folder(f)" :query="finder.query"/></small>
        </button>
        <Ellipsis class="dots" aria-hidden="true"/>
      </article>
    </div>
    <div class="empty" v-else-if="!running">
      <SearchX/><h2>{{hasFilter?'没有匹配的文件':'没有找到可访问的文件'}}</h2>
      <p v-if="hasFilter">试试其他关键词，或点上方的“重置筛选”。</p>
      <button v-else class="outline" @click="finder.clear" :disabled="ws.busy">更换范围</button>
    </div>
    <div v-if="pages>1" class="pager">
      <button class="outline" @click="finder.pageTo(data.page-1)" :disabled="data.page<=1"><ChevronLeft/>上一页</button>
      <span class="num">{{fmt(data.page)}} / {{fmt(pages)}}</span>
      <button class="outline" @click="finder.pageTo(data.page+1)" :disabled="data.page>=pages">下一页<ChevronRight/></button>
    </div>
  </template>
</section>
</template>

<style scoped>
.finder{display:grid;gap:1.2rem}
.crest{margin-bottom:1.6rem}
.finder>*{min-width:0}
.box{display:grid;gap:.9rem}
.omni{position:relative;display:flex;align-items:center;overflow:hidden;border-radius:var(--R)}
.omni>svg{position:absolute;left:1.1rem;width:1.45rem;height:1.45rem;color:var(--on-ink);pointer-events:none;z-index:1}
.omni input{font-size:1.2rem;font-weight:600;padding:1rem 1rem 1rem 3.4rem!important;border-radius:var(--R)!important;background:var(--ink);color:var(--on-ink);box-shadow:none}
.omni input::placeholder{color:var(--on-ink);opacity:.72;font-weight:400}
.omni input:focus{box-shadow:inset 0 0 0 3px var(--flow)}
.sweep{position:absolute;left:0;bottom:0;height:3px;width:32%;background:var(--band);animation:sweep 1.5s ease-in-out infinite alternate}
@keyframes sweep{from{transform:translateX(-30%)}to{transform:translateX(245%)}}
.scopes{display:grid;grid-template-columns:minmax(0,1fr);gap:.8rem;min-height:14.5rem}
.scopes>div{display:grid;gap:.8rem}
.scope{justify-content:flex-start;text-align:left;gap:1rem;padding:1.1rem 1.4rem;border-radius:var(--R);background:var(--pane);white-space:normal}
.scope b{font-size:1.1rem}
.scope :is(.tile,.plate) svg{transition:transform .5s var(--spring)}
.scope:hover:enabled{box-shadow:0 2px 8px var(--shade)}
.scope:hover:enabled :is(.tile,.plate) svg{transform:translateY(-3px)}
.scope.lead{display:grid;grid-template-columns:minmax(0,1fr) auto;align-content:space-between;align-items:end;min-height:13rem;padding:1.4rem;background:linear-gradient(140deg,var(--deep) 40%,color-mix(in oklab,var(--deep) 45%,var(--flow)));width:100%;height:100%}
.lead .plate{grid-column:1/-1}
.lead b{display:block;font:900 clamp(1.8rem,3.4vw,2.7rem)/1.2 var(--display);margin-bottom:.3rem}
.lead .go{width:2rem;height:2rem;transition:transform .45s var(--ease)}
.lead:hover .go{transform:translateX(6px)}
.facts p b{color:var(--ink)}
.facts small{display:block}
.list{display:grid;grid-template-columns:minmax(0,1fr);gap:.15rem}
.findEntry{display:flex;align-items:center;gap:.2rem;padding:.3rem 0;border-radius:var(--R)}
.findInfo{display:grid;grid-template-columns:minmax(0,1fr);justify-items:start;justify-content:stretch;gap:0;text-align:left;padding:.35rem .6rem;white-space:normal}
.findInfo:active:enabled{transform:none;background:var(--pane)}
.findInfo>*{display:block;max-width:100%}
.findInfo b{font-weight:500}
.dots{color:var(--dim);margin-right:.3rem;pointer-events:none}
.chips{flex-wrap:nowrap;overflow-x:auto;scrollbar-width:none;margin-inline:-1rem;padding-inline:1rem}
.chips>*{flex:none}
@media(min-width:700px){.scopes{grid-template-columns:7fr 5fr}.chips{flex-wrap:wrap}}
</style>
