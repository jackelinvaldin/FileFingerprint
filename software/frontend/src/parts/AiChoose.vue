<script setup>
import {computed,nextTick,onBeforeUnmount,ref,watch} from 'vue'
import {ChevronLeft,ChevronRight,ImageOff,Images,LoaderCircle,Plus,Search,X} from 'lucide-vue-next'
import {fmt,positionOf} from '../lib/model'
import {mark} from '../lib/point'

const props=defineProps({task:{type:Object,required:true},api:{type:Function,required:true},disabled:Boolean})
const emit=defineEmits(['chosen'])
const launcher=ref(null),dialog=ref(null),list=ref(null)
const query=ref(''),files=ref([]),selected=ref([]),failed=ref(new Set())
const page=ref(1),total=ref(0),loading=ref(false),saving=ref(false)
const error=ref(''),loadError=ref('')
const limit=24
const pages=computed(()=>Math.max(1,Math.ceil(total.value/limit)))
const picked=f=>selected.value.findIndex(item=>item.id===f.id)
let request=0,timer

function invalidate(){
  clearTimeout(timer)
  return ++request
}
function open(){
  query.value=''
  selected.value=[]
  error.value=''
  failed.value.clear()
  mark(dialog.value)
  dialog.value.showModal()
  load(1)
}
function close(){
  invalidate()
  dialog.value?.close()
  files.value=[]
  selected.value=[]
  saving.value=loading.value=false
}
function load(n,delay=0){
  const token=invalidate()
  page.value=n
  loading.value=true
  loadError.value=''
  files.value=[]
  if(n===1)total.value=0
  timer=setTimeout(async()=>{
    try{
      const params=new URLSearchParams({q:query.value.trim(),offset:(n-1)*limit,limit})
      const data=await props.api('/scans/'+props.task.id+'/gallery?'+params)
      if(request!==token)return
      files.value=data.files
      total.value=data.total
      await nextTick()
      if(token===request)list.value?.scrollTo(0,0)
    }catch(e){
      if(token===request)loadError.value=e.message||'暂时无法读取图片，请重试。'
    }finally{
      if(token===request)loading.value=false
    }
  },delay)
}
function toggle(file){
  if(saving.value)return
  const i=picked(file)
  if(i>=0)selected.value.splice(i,1)
  else if(selected.value.length<2)selected.value.push(file)
  error.value=''
}
async function compare(){
  if(props.disabled||saving.value||selected.value.length!==2)return
  const [a,b]=selected.value.map(file=>file.id)
  const task=props.task.id
  saving.value=true
  error.value=''
  try{
    const data=await props.api('/scans/'+task+'/ai/pair',{a,b})
    if(task!==props.task.id||!dialog.value?.open)return
    emit('chosen',data,a,b)
    close()
  }catch(e){
    if(task===props.task.id)error.value=e.message||'暂时无法比对这两张图片。'
  }finally{
    if(task===props.task.id)saving.value=false
  }
}
watch(query,()=>{if(dialog.value?.open)load(1,180)},{flush:'sync'})
watch(()=>props.task.id,close)
onBeforeUnmount(invalidate)
</script>
<template>
  <button ref="launcher" class="text accent aiChoose" aria-haspopup="dialog" :disabled="disabled" @click="open"><Images/>自选两张</button>
  <Teleport to="body">
    <dialog ref="dialog" class="aiChooseDialog" aria-label="自选两张图片" @keydown.stop
      @cancel.prevent="!saving&&close()" @close="launcher?.focus({preventScroll:true})">
      <div class="dialog-head">
        <h2>自选两张图片</h2>
        <button class="icon" aria-label="关闭选图" :disabled="saving" @click="close"><X/></button>
      </div>
      <div class="tools">
        <label class="search"><Search/><input v-model="query" type="search" autocomplete="off" spellcheck="false" maxlength="2048" aria-label="搜索图片名或路径"
          placeholder="搜索图片名或路径" autofocus :disabled="saving"></label>
        <small v-if="!loadError&&!loading">共 {{fmt(total)}} 张</small>
        <div v-if="pages>1" class="row num">
          <button class="icon" aria-label="上一页" :disabled="loading||saving||page===1" @click="load(page-1)"><ChevronLeft/></button>
          <span>{{fmt(page)}} / {{fmt(pages)}}</span>
          <button class="icon" aria-label="下一页" :disabled="loading||saving||page===pages" @click="load(page+1)"><ChevronRight/></button>
        </div>
      </div>
      <div class="choiceList fades" ref="list" :aria-busy="loading">
        <div v-if="loading" class="choiceGrid" role="status" aria-label="正在读取图片"><i v-for="n in 12" :key="n" class="bone"/></div>
        <p v-else-if="loadError" role="alert" class="wrap">{{loadError}} <button class="outline" @click="load(page)">重试</button></p>
        <p v-else-if="!files.length" role="status">{{query?'没有匹配的图片':'本次扫描没有可选图片'}}</p>
        <div v-else class="choiceGrid">
          <button v-for="f in files" :key="f.id" class="aiChoice" :aria-pressed="picked(f)>=0"
            :disabled="saving||(selected.length===2&&picked(f)<0)" :aria-label="'选择 '+f.name"
            :title="f.path" @click="toggle(f)">
            <span class="image">
              <ImageOff v-if="failed.has(f.id)" aria-label="预览不可用"/>
              <img v-else :src="'/api/images/'+encodeURIComponent(f.id)+'?size=thumb'" alt="" loading="lazy"
                decoding="async" draggable="false" @error="failed.add(f.id)">
              <b v-if="picked(f)>=0" class="num">{{picked(f)+1}}</b>
            </span>
            <span class="cut">{{f.name}}</span>
            <small class="cut" v-if="positionOf(f.path,task.config.roots)!==f.name">{{positionOf(f.path,task.config.roots)}}</small>
          </button>
        </div>
      </div>
      <p v-if="error" class="wrap bad oops" role="alert">{{error}}</p>
      <div class="dialog-footer">
        <span class="sr" role="status">已选 {{selected.length}} / 2</span>
        <div class="slots">
          <template v-for="n in [0,1]" :key="n">
            <button v-if="selected[n]" class="slot" :disabled="saving" :aria-label="'取消选择 '+selected[n].name" :title="'取消选择 '+selected[n].name" @click="toggle(selected[n])"><img :src="'/api/images/'+encodeURIComponent(selected[n].id)+'?size=thumb'" alt=""><X/></button>
            <span v-else class="slot" aria-hidden="true"><Plus/></span>
          </template>
        </div>
        <button class="primary" :disabled="disabled||saving||selected.length!==2" @click="compare">
          <LoaderCircle v-if="saving" class="spin"/>{{saving?'正在比对…':'对比这两张'}}
        </button>
      </div>
    </dialog>
  </Teleport>
</template>
<style scoped>
.aiChooseDialog{width:min(56rem,calc(100vw - 2rem));height:min(46rem,calc(100dvh - 2rem))}
.tools{display:flex;align-items:center;flex-wrap:wrap;gap:.7rem 1rem;padding:.4rem 1.7rem .9rem}
.tools .row{margin-left:auto}
.choiceList{flex:1;min-height:0;overflow:auto;padding:.3rem 1.7rem 1rem}
.choiceGrid{display:grid;grid-template-columns:repeat(auto-fill,minmax(8.6rem,1fr));gap:.9rem}
.choiceGrid .bone{height:8.4rem}
.aiChoice{display:grid;gap:.1rem;justify-content:stretch;align-content:start;text-align:left;padding:0;min-width:0}
.image{position:relative;display:grid;place-items:center;height:7rem;border-radius:var(--r);overflow:hidden;background:var(--sunk);margin-bottom:.35rem;transition:box-shadow .2s}
.image img{width:100%;height:100%;object-fit:cover}
.aiChoice:hover:enabled .image{box-shadow:0 0 0 2px var(--line)}
.aiChoice[aria-pressed=true] .image{box-shadow:0 0 0 3px var(--a)}
.image b{position:absolute;right:.4rem;top:.4rem;width:1.7rem;height:1.7rem;border-radius:50%;display:grid;place-items:center;background:var(--a);color:var(--on-ink);animation:swell .4s var(--spring)}
.oops{padding:.2rem 1.7rem}
.dialog-footer{background:var(--well)}
.slots{display:flex;gap:.6rem;margin-right:auto}
.slot{position:relative;display:grid;place-items:center;width:4.4rem;height:3.3rem;padding:0;border-radius:var(--r);overflow:hidden;color:var(--dim);box-shadow:inset 0 0 0 1.5px var(--line)}
.slot img{width:100%;height:100%;object-fit:cover;animation:swell .4s var(--ease)}
.slot img+svg{position:absolute;padding:.2rem;width:1.5rem;height:1.5rem;border-radius:50%;background:var(--slab);color:var(--slab-ink);opacity:0;transition:opacity .2s}
.slot:is(:hover,:focus-visible) img+svg{opacity:1}
.sr{position:absolute;clip-path:inset(50%);width:1px;height:1px;overflow:hidden}
</style>
