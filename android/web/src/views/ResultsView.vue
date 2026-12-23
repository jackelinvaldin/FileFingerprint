<script setup>
import {computed,nextTick,onMounted,onUnmounted,ref,watch} from 'vue'
import {Download,ListChecks,FolderTree,TriangleAlert,Search,ChevronLeft,ChevronRight,ChevronDown,WandSparkles,CircleCheck,ImageOff,ArrowRight,Folder,CalendarDays,Timer,Files,CopyCheck,Images,Image as ImageIcon,Layers,Sparkles,HardDrive,CopyMinus,ArrowDownWideNarrow,Undo2} from 'lucide-vue-next'
import {useWorkspace,fmt,size,time,titleFor,isAi,statusName,available,isImage,positionOf,placeOf} from '../lib/model'
import {duration} from '../lib/duration'
import {fileSymbol} from '../lib/fileTypes'
import PrintGlyph from '../parts/PrintGlyph.vue'
import Roll from '../parts/Roll.vue'
import PhotoPreview from '../parts/PhotoPreview.vue'
import Pick from '../parts/Pick.vue'
import Slider from '../parts/Slider.vue'
import CopyInspector from '../parts/CopyInspector.vue'
import PairStage from '../parts/PairStage.vue'
import AiAssist from '../parts/AiAssist.vue'
import {vCrest} from '../lib/crest'
import ScanRun from './ScanRun.vue'

const ws=useWorkspace()
const task=computed(()=>ws.current)
const done=computed(()=>task.value?.status==='complete')
const full=ref(false)
const categories=computed(()=>{
  if(ws.aiResult)return [['ai','AI 匹配',Sparkles],['gallery','图片预览',ImageIcon],['errors','异常记录',TriangleAlert]]
  return [['exact','完全重复',CopyCheck],['gallery','图片预览',ImageIcon],['images','相似图片',Images],...(task.value?.has_ai?[['ai','旧版 AI 结果',Sparkles]]:[]),['errors','异常记录',TriangleAlert]]
})
const title=computed(()=>done.value?(ws.aiResult?'AI 扫描结果':'检测结果'):(ws.aiResult?'AI 扫描':'扫描')+statusName[task.value.status])

// Master and detail side by side on a wide window, unfolded in place on a narrow one.
const query=matchMedia('(min-width: 1000px)'),wide=ref(query.matches)
const resize=()=>wide.value=query.matches
const open=ref(null),list=ref(null)
const group=computed(()=>ws.groups.find(g=>g.id===open.value))
watch(()=>ws.groups,rows=>{
  if(!rows.some(g=>g.id===open.value))open.value=wide.value?rows[0]?.id??null:null
},{immediate:true})
watch(wide,v=>{if(v&&!group.value)open.value=ws.groups[0]?.id??null})
watch(()=>task.value?.id,()=>full.value=false)
function focus(g){open.value=!wide.value&&open.value===g.id?null:g.id}
const lead=g=>ws.search.trim()?g.files[0]:(g.files.find(f=>available(f)&&isImage(f.name))||g.files.find(available)||g.files[0])
const photosOf=g=>g.files.filter(f=>available(f)&&isImage(f.name))
const spare=g=>(g.count-1)*g.size
const pips=g=>{
  const n=Math.min(g.count,8),marked=ws.marked(g).length
  return Array.from({length:n},(_,i)=>i>=n-Math.min(marked,n-1)?'out':i>=Math.max(g.live,1)?'gone':'')
}

function keys(e){
  if(e.ctrlKey||e.metaKey||e.altKey||document.querySelector('dialog[open]')||ws.mode!=='exact'||!ws.groups.length)return
  if(e.target.closest?.('input,textarea,select,[contenteditable]'))return
  if(e.key==='ArrowDown'||e.key==='ArrowUp'){
    const i=ws.groups.findIndex(g=>g.id===open.value)
    const next=ws.groups[Math.min(ws.groups.length-1,Math.max(0,i+(e.key==='ArrowDown'?1:-1)))]
    if(!next)return
    e.preventDefault()
    open.value=next.id
    nextTick(()=>{
      const el=list.value?.querySelector('[aria-expanded=true]')
      el?.focus({preventScroll:true});el?.scrollIntoView({block:'nearest'})
    })
  }else if(e.key.toLowerCase()==='x'&&group.value?.live>1&&!ws.active){
    e.preventDefault()
    ws.choose(group.value)
  }
}

// Segment width is reclaimable space, fill is how much of it is already marked.
const strip=computed(()=>{
  const rows=ws.groups.map(g=>({id:g.id,name:lead(g).name,bytes:spare(g),share:g.count>1?ws.marked(g).length/(g.count-1):0})).filter(r=>r.bytes)
  const rest=ws.counts.removable-rows.reduce((n,r)=>n+r.bytes,0)
  return {rows,rest:rest>0?rest:0}
})
const menu=ref(null)
function auto(rule){menu.value.open=false;ws.autoPick(rule)}
function outside(e){if(menu.value?.open&&!menu.value.contains(e.target))menu.value.open=false}
// Waterfall: picture i always stays in column i % n, so loading more never reshuffles.
const tile=ref(11),wall=ref(null),room=ref(0)
const columns=computed(()=>{
  const n=Math.max(1,Math.min(10,Math.floor((room.value+.7)/(tile.value+.7))||2))
  return Array.from({length:n},(_,c)=>ws.galleryList.map((f,i)=>({f,i})).filter(({i})=>i%n===c))
})
const sizer=new ResizeObserver(([e])=>room.value=e.contentRect.width/parseFloat(getComputedStyle(document.documentElement).fontSize))
watch(wall,(el,old)=>{if(old)sizer.unobserve(old);if(el)sizer.observe(el)},{flush:'post'})
const folderOf=f=>positionOf(f.path,task.value.config.roots).split('/').slice(0,-1).join('/')||titleFor(task.value)
onMounted(()=>{query.addEventListener('change',resize);window.addEventListener('keydown',keys);document.addEventListener('pointerdown',outside)})
onUnmounted(()=>{sizer.disconnect();query.removeEventListener('change',resize);window.removeEventListener('keydown',keys);document.removeEventListener('pointerdown',outside)})
</script>

<template>
  <section v-if="!task" v-crest="'full'" class="empty blank flood">
    <span class="plate"><Layers/></span><h1>还没有检测结果</h1><p>选好文件夹，扫描完成后在这里核对。</p>
    <button class="primary large" @click="ws.go('scan',true)">新建扫描<ArrowRight/></button>
  </section>
  <ScanRun v-else-if="task.status==='running'" :key="task.id"/>
  <section v-else class="report">
    <header v-crest class="crest flood">
      <div class="head">
        <div class="title grow">
          <span class="plate"><PrintGlyph :seed="task.id" :size="50"/></span>
          <div class="grow">
            <h1>{{title}}</h1>
            <p class="tags"><span class="wrap"><Folder/>{{titleFor(task)}}</span><span class="num"><CalendarDays/>{{time(task.created)}}</span><span class="scanElapsed num" v-if="ws.stats.elapsed!=null"><Timer/>耗时 {{duration(ws.stats.elapsed)}}</span><span v-if="ws.aiResult&&done" class="num"><Images/>推荐 {{fmt(ws.stats.ai_pairs)}} 对，已分析 {{fmt(ws.stats.ai_valid)}} 张<template v-if="ws.stats.ai_skipped">，跳过 {{fmt(ws.stats.ai_skipped)}} 张</template></span></p>
          </div>
        </div>
        <div class="actions">
          <button class="text" v-if="done&&ws.mode!=='errors'" :aria-pressed="full" @click="full=!full"><FolderTree/>完整路径</button>
          <button class="outline" @click="ws.open('metrics')"><ListChecks/>扫描详情</button>
          <button class="outline" :disabled="ws.busy" @click="ws.download(task.id)"><Download/>导出 CSV</button>
        </div>
      </div>
      <div v-if="done&&!ws.aiResult&&ws.mode==='exact'" class="summary">
        <span class="big"><b class="figure"><Roll :value="size(ws.stats.removable)"/></b><small><HardDrive/>多余容量</small></span>
        <span><b class="figure"><Roll :value="fmt(ws.stats.found)"/></b><small><Files/>扫描文件</small></span>
        <span><b class="figure"><Roll :value="fmt(ws.stats.groups)"/></b><small><Layers/>重复组</small></span>
        <span><b class="figure"><Roll :value="fmt(ws.stats.redundant)"/></b><small><CopyMinus/>多余副本</small></span>
      </div>
    </header>

    <div v-if="!done" class="alert"><TriangleAlert/>
      <span class="grow wrap">{{ws.stats.ai_error||ws.stats.storage_error||(ws.aiResult?'本次扫描未完成，没有保存匹配结果。':'任务未完成，部分结果不能用于清理。请重新扫描。')}}</span>
      <button v-if="ws.aiResult" class="outline" :disabled="ws.busy||!!ws.active" @click="ws.newAiScan()">返回 AI 扫描</button>
      <button v-else class="outline" @click="ws.go('scan',true)">新建扫描</button>
    </div>

    <div class="resultTools">
      <div v-flow="{hover:'button',current:'[aria-pressed=true]'}" class="segment" role="group" aria-label="结果分类" :style="{'--parts':categories.length}">
        <button v-for="[key,label,icon] in categories" :key="key" :aria-pressed="ws.mode===key" :disabled="ws.busy||(key!=='errors'&&!done)" @click="ws.switchMode(key)"><component :is="icon"/>{{label}}<span v-if="key==='errors'&&ws.stats.errors" class="num bad">{{ws.stats.errors}}</span></button>
      </div>
      <template v-if="ws.mode==='exact'&&ws.stats.groups">
        <label class="search"><Search/><input type="search" autocomplete="off" spellcheck="false" v-model="ws.search" placeholder="搜索文件名或路径" aria-label="搜索文件名或路径"></label>
        <Pick v-model="ws.sort" class="sort" label="重复组排序" :options="[['size','容量优先'],['count','数量优先'],['name','名称排序']]"/>
        <details ref="menu" class="menu" @toggle="menu?.open&&menu.querySelector('.pop').scrollIntoView({block:'nearest',behavior:'smooth'})">
          <summary class="summaryButton" aria-label="自动勾选"><WandSparkles/>自动勾选</summary>
          <div v-flow="{hover:'button'}" class="pop float">
            <small>为本页每组保留一份，勾选其余副本：</small>
            <button :disabled="ws.busy||!!ws.active" @click="auto('oldest')"><CalendarDays/>保留最早修改的</button>
            <button :disabled="ws.busy||!!ws.active" @click="auto('newest')"><Timer/>保留最近修改的</button>
            <button :disabled="ws.busy||!!ws.active" @click="auto('shortest')"><FolderTree/>保留路径最短的</button>
            <button class="off" :disabled="ws.busy" @click="menu.open=false;ws.clearPage()"><Undo2/>取消本页勾选</button>
          </div>
        </details>
      </template>
      <template v-if="ws.mode==='gallery'">
        <label class="search"><Search/><input type="search" autocomplete="off" spellcheck="false" v-model="ws.galleryQuery" placeholder="搜索图片名或路径" aria-label="搜索图片名或路径"></label>
        <label class="zoom row"><small>缩略图大小</small><Slider :min="7" :max="22" v-model="tile" aria-label="缩略图大小"/></label>
      </template>
    </div>

    <div :key="ws.mode" class="resultPanel" :aria-busy="!!ws.loading">
      <div v-if="ws.resultError" class="alert" role="alert"><TriangleAlert/><span class="wrap">{{ws.resultError}}</span><button class="outline" @click="ws.fetchSection()">重新加载</button></div>
      <div v-else-if="ws.loading&&ws.loading!=='more'" class="waiting" :class="ws.mode" role="status" :aria-label="({gallery:'正在读取图片',exact:'正在整理重复组',images:'正在比对相似图片',errors:'正在读取异常记录'})[ws.mode]">
        <i v-for="n in ws.mode==='gallery'?10:6" :key="n" class="bone"/>
      </div>

      <template v-else-if="ws.mode==='exact'">
        <div v-if="!ws.groups.length" class="empty">
          <component :is="ws.search?Search:done?CircleCheck:TriangleAlert"/>
          <h2>{{ws.search?'没有符合条件的文件':done?'未发现完全重复的文件':'没有可用的重复组'}}</h2>
          <p v-if="ws.stats.errors">有 {{ws.stats.errors}} 条异常，请查看异常记录。</p>
          <button v-if="ws.search" class="outline" @click="ws.search=''">清空搜索</button>
          <button v-else class="outline" @click="ws.go('scan',true)">返回扫描</button>
        </div>
        <template v-else>
          <div v-if="strip.rows.length" class="strip" aria-hidden="true">
            <button v-for="r in strip.rows" :key="r.id" tabindex="-1" :class="{on:r.id===open}" :style="{flexGrow:r.bytes}" :title="r.name+'，可腾出 '+size(r.bytes)" @click="open=r.id"><i :style="{transform:'scaleX('+r.share+')'}"/></button>
            <span v-if="strip.rest" :style="{flexGrow:strip.rest}" :title="'其他各页，可腾出 '+size(strip.rest)"/>
          </div>
          <p v-if="ws.search" class="matches">匹配 {{fmt(ws.counts.total)}} 组，共 {{fmt(ws.counts.redundant)}} 份多余副本，合计 {{size(ws.counts.removable)}}。其他组的勾选不变。</p>
          <div class="desk">
            <div v-flow="{hover:'.group',current:'.group.expanded'}" class="groups" ref="list">
              <article v-for="(g,i) in ws.groups" :key="g.id" class="group rise" :class="{expanded:open===g.id}" :style="{'--i':i}">
                <div class="groupTop">
                  <PhotoPreview v-if="isImage(lead(g).name)&&available(lead(g))" :file="lead(g)" :files="photosOf(g)" variant="thumb"/>
                  <span v-else class="tile sign"><PrintGlyph :seed="g.sha" :size="42"/></span>
                  <button class="groupSelect" :aria-expanded="open===g.id" aria-controls="inspector" @click="focus(g)">
                    <span class="grow"><b class="cut" :title="lead(g).name">{{lead(g).name}}</b>
                      <small class="num">{{fmt(g.count)}} 份，每份 {{size(g.size)}}<span v-if="ws.marked(g).length" class="chosen">已选 {{fmt(ws.marked(g).length)}} 份</span><span v-else-if="g.live<2" class="handled">已处理</span></small></span>
                    <span class="gain"><b class="figure">{{size(spare(g))}}</b><span class="pips"><i v-for="(p,n) in pips(g)" :key="n" :class="p"/></span></span>
                  </button>
                </div>
                <div v-if="!wide&&open===g.id" id="inspector" class="inline"><CopyInspector :group="g" :full="full"/></div>
              </article>
            </div>
            <aside v-if="wide&&group" id="inspector" class="pane"><CopyInspector :key="group.id" :group="group" :full="full" large/></aside>
          </div>
          <div class="pager" v-if="ws.maxPage>1"><button class="outline" aria-label="上一页" :disabled="ws.pg<=1" @click="ws.changePage(ws.pg-1)"><ChevronLeft/>上一页</button><span class="num">{{ws.pg}} / {{ws.maxPage}}</span><button class="outline" aria-label="下一页" :disabled="ws.pg>=ws.maxPage" @click="ws.changePage(ws.pg+1)">下一页<ChevronRight/></button></div>
        </template>
      </template>

      <template v-else-if="ws.mode==='gallery'">
        <div v-if="!ws.galleryList.length" class="empty"><ImageOff/><h2>{{ws.galleryQuery?'没有匹配的图片':'本次扫描没有可预览的图片'}}</h2></div>
        <template v-else>
          <p class="matches">共 {{fmt(ws.photoTotal)}} 张图片，点击查看大图。</p>
          <div ref="wall" class="gallery">
            <div v-for="(column,c) in columns" :key="c">
              <figure v-for="{f,i} in column" :key="f.id" class="rise" :style="{'--i':i%48}">
                <PhotoPreview :file="f" :files="ws.galleryList" variant="gallery"/>
                <figcaption><b class="cut" :title="f.name">{{f.name}}</b><small class="cut" :title="f.path">{{full?placeOf(f.path):folderOf(f)}}</small></figcaption>
              </figure>
            </div>
          </div>
        </template>
        <button v-if="ws.galleryList.length<ws.photoTotal" class="more outline" :disabled="!!ws.loading" @click="ws.fetchSection(true)">{{ws.loading==='more'?'正在加载…':'显示更多'}}<ChevronDown/></button>
      </template>

      <AiAssist v-else-if="ws.mode==='ai'" :task="task" :api="ws.api" :full="full" :disabled="ws.busy||!!ws.active" @scan="ws.newAiScan()"/>
      <PairStage v-else-if="ws.mode==='images'" :full="full"/>
      <template v-else>
        <div v-if="!ws.errors.length" class="empty"><CircleCheck/><h2>未记录异常</h2></div>
        <div v-else class="errors">
          <div v-for="(e,i) in ws.errors" :key="e.id" class="rise wrap" :style="{'--i':i}"><span class="tile"><component :is="fileSymbol(e.path||'')"/></span><div class="grow"><b>{{e.message}}</b><p>{{placeOf(e.path||'')}}</p></div></div>
          <p v-if="ws.stats.errors>ws.errors.length">界面显示前 {{ws.errors.length}} 条，完整记录可导出 CSV。</p>
        </div>
      </template>
    </div>
  </section>
</template>

<style scoped>
.report{display:grid;gap:1.2rem}
.report>*{min-width:0}
.crest{margin-bottom:1.3rem}
.blank{min-height:calc(var(--screen) - var(--top) - var(--bottom));align-content:end;padding:0;max-width:none}
.blank p{font-size:1.1rem}
.summary{display:flex;flex-wrap:wrap;gap:.8rem 3.2rem;align-items:flex-end}
.summary>span{display:grid;gap:.45rem}
.summary b{font-size:2.6rem}
.summary .big b{font-size:clamp(3.6rem,7.4vw,6.4rem);line-height:.8}
.summary small{display:flex;align-items:center;gap:.4rem}
.resultTools{display:flex;align-items:center;gap:.7rem;flex-wrap:wrap;scroll-margin-top:1rem}
.resultTools .segment{margin-right:auto;flex:0 1 auto}
.sort{width:8.6rem}
.zoom{flex:0 1 15rem}.zoom small{white-space:nowrap}
.menu{position:relative}
.pop{scroll-margin-bottom:calc(var(--bottom) + .3rem)}
.menu[open]>summary{margin:0}
.summaryButton{display:flex;align-items:center;gap:.5rem;color:var(--ink);padding:.62rem 1rem;border-radius:var(--r);background:var(--well);box-shadow:inset 0 0 0 1px var(--line);transition:box-shadow .2s}
.summaryButton:hover{box-shadow:inset 0 0 0 1px var(--dim)}
.pop{position:absolute;z-index:4;right:0;top:calc(100% + .5rem);width:17rem;display:grid;animation:swell .32s var(--ease);transform-origin:100% 0}
.pop small{padding:.4rem .7rem .5rem}
.pop button{justify-content:flex-start;padding:.6rem .7rem}
.pop{--pool:var(--r);--over:var(--lit)}
.pop .off{color:var(--dim)}
.resultPanel{animation:rise .5s var(--ease)}
.strip{display:flex;gap:3px;height:2.5rem;margin-bottom:1.2rem}
.strip>*{flex:1 1 0;min-width:5px;padding:0;border-radius:4px;background:var(--wash);overflow:hidden;transform:none!important;box-shadow:none}
.strip>*:first-child{border-radius:10px 4px 4px 10px}
.strip>*:last-child{border-radius:4px 10px 10px 4px}
.strip span{background:var(--sunk)}
.strip button::before{content:'';position:absolute;inset:auto 0 0;height:4px;background:var(--a);opacity:.35;transition:height .4s var(--ease),opacity .3s}
.strip button:hover::before{height:35%}
.strip button.on::before{height:100%;opacity:.3}
.strip i{position:absolute;inset:0;background:var(--band);transform-origin:left;transition:transform .55s var(--ease)}
.matches{margin-bottom:.9rem}
.desk{display:grid;grid-template-columns:minmax(0,1fr);gap:1.6rem;align-items:start}
.groups{display:grid;gap:.25rem}
.group{border-radius:var(--R);min-width:0}
.groups :deep(.now){box-shadow:0 2px 8px var(--shade)}
.groupTop{display:flex;align-items:center;padding:.55rem .4rem .55rem .7rem}
.sign{transition:background .3s,color .3s}
.expanded .sign{background:var(--deep);color:var(--foam)}
.groupSelect{flex:1;min-width:0;gap:1rem;text-align:left;padding:.45rem .6rem .45rem .9rem;white-space:normal}
.groupSelect:active:enabled{transform:none}
.groupSelect b,.groupSelect small{display:block}
.groupSelect .gain .figure{font-size:1.55rem;line-height:1}
.chosen,.handled{margin-left:.7rem;color:var(--bad)}
.handled{color:var(--good)}
.gain{display:grid;justify-items:end;gap:.35rem}
.pips{display:flex;gap:3px}
.pips i{width:.42rem;height:.42rem;border-radius:50%;background:var(--a);transition:background .3s,transform .5s var(--spring)}
.pips .out{background:none;box-shadow:inset 0 0 0 1.5px var(--bad);transform:scale(.9)}
.pips .gone{background:var(--line)}
.inline{padding:.2rem 1.1rem 1.1rem;animation:rise .4s var(--ease)}
.waiting{display:grid;gap:.6rem}
.waiting i{height:4.4rem;border-radius:var(--R)}
.waiting.images{grid-template-columns:1fr 1fr}.waiting.images i{height:18rem}.waiting.images i:nth-child(n+3){display:none}
.waiting.gallery{grid-template-columns:repeat(auto-fill,minmax(11rem,1fr));gap:1rem}.waiting.gallery i{height:14rem}.waiting.gallery i:nth-child(3n+2){height:9rem}
.gallery{display:flex;gap:.7rem;align-items:flex-start}
.gallery>div{flex:1 1 0;min-width:0;display:grid;gap:1.2rem}
.gallery figure{min-width:0}
.gallery figcaption{padding:.5rem .2rem 0}
.gallery figcaption>*{display:block}
.errors{display:grid;gap:.3rem}
.errors>div{display:flex;gap:1rem;padding:.9rem 1.1rem;border-radius:var(--r);background:var(--pane)}
.errors .tile{background:var(--warn-wash);color:var(--warn)}
@media(min-width:1000px){
  .desk{grid-template-columns:minmax(0,5fr) minmax(0,7fr)}
  .pane{position:sticky;top:1.2rem;max-height:calc(100dvh - 7.6rem);overflow:auto;background:var(--pane);border-radius:var(--R);padding:1.5rem 1.6rem;animation:swell .4s var(--ease)}
}
@media(max-width:699px){
  .summary{gap:.9rem 1.7rem}.summary .big{width:100%}.summary b{font-size:2.1rem}.summary .big b{font-size:clamp(3.6rem,17vw,5.4rem)}
  .resultTools{gap:.6rem}
  .resultTools .segment{width:100%}.resultTools .segment button{min-height:2.75rem}
  .menu,.sort{flex:1;width:auto}.summaryButton{width:100%;min-height:2.9rem;justify-content:center}
  .pop{width:min(19rem,calc(100vw - 2rem))}.pop button{min-height:3rem}
  .groups{margin-inline:-.6rem}
  .groupTop{padding:.4rem .6rem}
  .title+.actions{flex-wrap:nowrap}
  .title+.actions>button{padding-inline:.5rem;gap:.4rem;font-size:.95rem}
  .groupSelect{padding-left:.75rem;gap:.7rem}
  .groupSelect .gain .figure{font-size:1.35rem}
  .chosen,.handled{margin-left:.5rem}
  .inline{padding:.1rem .6rem .8rem}
  .strip{height:2.1rem;margin-bottom:.9rem}
  .waiting.images{grid-template-columns:1fr 1fr}.waiting.images i{height:12rem}
}
</style>
