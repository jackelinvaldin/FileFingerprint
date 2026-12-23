<script setup>
import {computed,ref,watch} from 'vue'
import {ChevronDown,Download,History,Image as ImageIcon,RotateCcw,Search,Trash2,ArrowRight,Archive,ScanSearch,ListChecks,TriangleAlert,Clock,Folder,MousePointerClick} from 'lucide-vue-next'
import {useWorkspace,isAi,scanNote,kindName,fmt,size,time,titleFor,filename,statusName} from '../lib/model'
import {duration} from '../lib/duration'
import {vCrest} from '../lib/crest'
import PhotoPreview from '../parts/PhotoPreview.vue'
import PrintGlyph from '../parts/PrintGlyph.vue'
const ws=useWorkspace()
const parts=[['tasks','扫描任务',ScanSearch],['ops','操作记录',ListChecks],['review','需核查',TriangleAlert]]
const isTasks=computed(()=>ws.logMode==='tasks')
const openLog=ref(null),count=ref(30),batchCount=ref(15)
const images=ref([]),totalPhotos=ref(0),failure=ref(''),loading=ref(false)
let ticket=0
const today=new Date().toLocaleDateString('sv-SE')
const yesterday=new Date(Date.now()-864e5).toLocaleDateString('sv-SE')
const days=computed(()=>{
  const grouped=new Map()
  for(const item of ws.logList.slice(0,count.value)){
    const key=item.created.slice(0,10)
    if(!grouped.has(key))grouped.set(key,[])
    grouped.get(key).push(item)
  }
  return [...grouped].map(([key,items])=>{
    const [y,m,d]=key.split('-').map(Number)
    return {key,items,name:key===today?'今天':key===yesterday?'昨天':m+' 月 '+d+' 日',note:(key===today||key===yesterday?m+' 月 '+d+' 日，':y+' 年，')+'周'+'日一二三四五六'[new Date(y,m-1,d).getDay()]}
  })
})
const symbol=kind=>kind==='restore'?RotateCcw:kind==='purge'?Trash2:Archive
async function toggle(item){
  const request=++ticket
  openLog.value=openLog.value===item.id?null:item.id
  images.value=[];failure.value='';batchCount.value=15;loading.value=false
  if(!openLog.value||!isTasks.value||item.status!=='complete')return
  loading.value=true
  try{
    const data=await ws.pictures(item.id)
    if(ticket===request){images.value=data.files;totalPhotos.value=data.total}
  }catch(e){if(ticket===request)failure.value=e.message}
  finally{if(ticket===request)loading.value=false}
}
watch(()=>[ws.logMode,ws.historyQuery],()=>{openLog.value=null;count.value=30;ticket++})
</script>

<template>
  <section class="history">
    <header v-crest class="crest flood">
    <div class="head">
      <div class="title grow"><span class="plate"><History/></span><div class="grow"><h1>历史记录</h1><p class="tags"><span><MousePointerClick/>点击一条记录，展开查看明细</span></p></div></div>
      <div class="actions">
        <button v-if="!isTasks" class="outline" @click="ws.download()" :disabled="ws.busy||!ws.ops.length"><Download/>导出全部操作</button>
        <button class="text" :disabled="ws.busy||!!ws.active||(!ws.tasks.length&&!ws.ops.length)" @click="ws.open('clear')"><Trash2/>清空记录</button>
      </div>
    </div>
    <div class="head">
      <div v-flow="{hover:'button',current:'[aria-pressed=true]'}" class="segment" role="group" aria-label="记录分类" :style="{'--parts':3}"><button v-for="[key,label,icon] in parts" :key="key" :aria-pressed="ws.logMode===key" @click="ws.logMode=key"><component :is="icon"/>{{label}}<span v-if="key==='review'&&ws.reviews.length" class="num bad">{{ws.reviews.length}}</span></button></div>
      <label class="search"><Search/><input type="search" autocomplete="off" spellcheck="false" aria-label="搜索历史" placeholder="搜索路径、日期或模式" v-model="ws.historyQuery"></label>
    </div>
    </header>
    <div v-if="!ws.logList.length" class="empty"><History/><h2>{{ws.historyQuery?'没有符合条件的记录':ws.logMode==='review'?'没有需要核查的操作':'暂时没有记录'}}</h2>
      <button v-if="ws.historyQuery" class="outline" @click="ws.historyQuery=''">清空搜索</button>
      <button v-else-if="isTasks" class="outline" @click="ws.go('scan',true)">新建扫描<ArrowRight/></button></div>
    <div v-else v-flow="{hover:'.log',current:'.log.open'}" class="days" :key="ws.logMode">
      <section v-for="day in days" :key="day.key" class="day">
        <header><h2>{{day.name}}</h2><small>{{day.note}}</small></header>
        <div class="entries">
          <article v-for="(item,i) in day.items" :key="item.id" class="log rise" :class="{open:item.id===openLog}" :style="{'--i':i}">
            <button class="logLabel" :aria-expanded="item.id===openLog" @click="toggle(item)">
              <span v-if="isTasks" class="tile"><PrintGlyph :seed="item.id" :size="36"/></span>
              <span v-else class="tile"><component :is="symbol(item.kind)"/></span>
              <span class="grow"><b class="cut">{{isTasks?titleFor(item):kindName[item.kind]||item.kind}}</b>
                <small class="tags num"><span><Clock/>{{time(item.created).slice(11,16)}}</span><span>{{isTasks?(isAi(item)?'AI 图片扫描':'常规扫描'):item.success+' / '+item.items.length+' 份成功'}}</span></small></span>
              <span class="end"><b class="figure" v-if="isTasks?item.status==='complete'&&!isAi(item):true">{{size(isTasks?item.stats.removable:item.bytes)}}</b><small v-if="isTasks" class="num">{{scanNote(item)}}</small></span>
              <ChevronDown class="fold"/>
            </button>
            <Transition name="unfold">
              <div v-if="item.id===openLog" class="unfolded"><div>
                <div class="detail">
                  <template v-if="isTasks">
                    <p class="wrap" v-for="r in item.config.roots" :key="r">{{r}}</p>
                    <small v-if="isAi(item)" class="num">找到 {{fmt(item.stats.found)}} 张图片，已分析 {{fmt(item.stats.ai_valid)}} 张，{{fmt(item.stats.errors)}} 条异常<span v-if="item.stats.elapsed!=null" class="scanElapsed">，耗时 {{duration(item.stats.elapsed)}}</span></small>
                    <small v-else class="num">{{fmt(item.stats.found)}} 个文件，{{fmt(item.stats.redundant)}} 份多余副本，{{fmt(item.stats.errors)}} 条异常<span v-if="item.stats.elapsed!=null" class="scanElapsed">，耗时 {{duration(item.stats.elapsed)}}</span></small>
                    <small v-if="loading">正在读取图片列表…</small><p v-if="failure" class="wrap bad">{{failure}}</p>
                    <div v-if="images.length" class="recentPictures">
                      <PhotoPreview v-for="photo in images.slice(0,6)" :key="photo.id" :file="photo" :files="images" variant="thumb"/>
                      <button class="text accent" @click="ws.showGallery(item.id)" :disabled="ws.busy"><ImageIcon/>查看 {{totalPhotos}} 张图片</button>
                    </div>
                    <div class="actions"><button class="primary" :disabled="ws.busy" @click="ws.act(()=>ws.load(item.id))">查看结果<ArrowRight/></button><button class="outline" :disabled="ws.busy||item.status==='running'" @click="ws.download(item.id)"><Download/>CSV</button></div>
                  </template>
                  <template v-else>
                    <div v-for="o in item.items.slice(0,batchCount)" :key="o.id" class="logItem wrap">
                      <b>{{filename(o.original||o.source)}}</b><small class="num">{{size(o.size)}}<span :class="{bad:o.state!=='complete'}">{{statusName[o.state]||o.state}}</span></small>
                      <p>{{o.original||o.source}}</p><p v-if="o.target">目标 {{o.target}}</p>
                      <p v-if="o.error" class="bad">{{o.error}}</p>
                    </div>
                    <button class="outline" v-if="item.items.length>batchCount" @click="batchCount+=15">显示更多文件<ChevronDown/></button>
                  </template>
                </div>
              </div></div>
            </Transition>
          </article>
        </div>
      </section>
      <button class="more outline" v-if="ws.logList.length>count" @click="count+=30">显示更早的记录<ChevronDown/></button>
    </div>
  </section>
</template>

<style scoped>
.history{display:grid;gap:1.2rem}
.crest{margin-bottom:1.8rem}
.history>*{min-width:0}
.day{display:grid;grid-template-columns:11rem minmax(0,1fr);gap:1.5rem;padding-bottom:2.2rem}
.day>header{position:sticky;top:1.4rem;align-self:start;padding-top:.7rem}
.day>header h2{font-size:2.1rem;line-height:1.15}
.entries{display:grid;gap:.25rem}
.log{border-radius:var(--R)}
.logLabel{width:100%;text-align:left;gap:1rem;padding:.75rem 1rem;border-radius:var(--R)}
.logLabel:active:enabled{transform:none}
.logLabel .tile{transition:background .3s,color .3s}
.open .logLabel .tile{background:var(--deep);color:var(--foam)}
.logLabel b,.end small{display:block}
.end .figure{font-size:1.55rem;line-height:1.1}
.end{text-align:right}
.fold{color:var(--dim);transition:transform .4s var(--ease)}
.open .fold{transform:rotate(180deg)}
.unfolded{display:grid;grid-template-rows:1fr}
.unfolded>div{overflow:hidden;min-height:0}
.unfold-enter-active{transition:grid-template-rows .45s var(--ease),opacity .3s .05s}
.unfold-leave-active{transition:grid-template-rows .25s ease-in-out,opacity .15s}
.unfold-enter-from,.unfold-leave-to{grid-template-rows:0fr;opacity:0}
.detail{display:grid;gap:.6rem;justify-items:start;padding:.2rem 1.2rem 1.3rem 4.5rem}
.recentPictures{display:flex;flex-wrap:wrap;align-items:center;gap:.5rem;margin-top:.3rem}
.detail .actions{margin-top:.5rem}
.logItem{width:100%;padding:.4rem 0}
.logItem small{margin-left:.8rem}.logItem small span{margin-left:.6rem}
.logItem p{font-size:.88rem}
@media(max-width:860px){
  .day{grid-template-columns:minmax(0,1fr);gap:.5rem}
  .day>header{position:static;display:flex;align-items:baseline;gap:.8rem}
  .detail{padding-left:1.2rem}
}
</style>
