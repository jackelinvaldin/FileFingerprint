<script setup>
import {computed,nextTick,onBeforeUnmount,ref,watch} from 'vue'
import {ScanLine,Layers,Search,Trash2,History,Palette,CircleHelp,FolderPlus,ClipboardPaste,Play,Sun,Moon,SunMoon,Download,ListChecks,Fingerprint,Images,SlidersHorizontal,Activity,CornerDownLeft,HardDrive,ChartPie} from 'lucide-vue-next'
import {useWorkspace,titleFor,time,scanNote} from '../lib/model'
import {fileSymbol} from '../lib/fileTypes'
import {mark} from '../lib/point'
import MatchText from './MatchText.vue'
const ws=useWorkspace()
const dialog=ref(null),input=ref(null),list=ref(null)
const query=ref(''),index=ref(0),files=ref([]),isOpen=ref(false)
const needle=computed(()=>query.value.trim().toLowerCase())
let ticket=0,timer
const themes={ocean:'海蓝',jade:'青玉',amber:'琥珀',rose:'玫瑰',slate:'石板',aurora:'粉蓝渐变',lagoon:'薄荷蓝',sunset:'落日橙'}

// Search words include pinyin initials, so "hsz" finds 回收站 without an input method.
const commands=computed(()=>{
  const idle=!ws.active,scanPage=fn=>async()=>{await ws.go('scan',true);await nextTick();fn()}
  const rows=[
    !idle&&['查看扫描进度','ckjd progress',Activity,()=>ws.act(()=>ws.load(ws.active.id))],
    idle&&ws.roots.length&&[ws.aiScan?'开始 AI 扫描':'开始扫描','kssm start',Play,()=>ws.start()],
    idle&&['选择文件夹','xzwjj folder',FolderPlus,scanPage(()=>ws.pick())],
    idle&&['粘贴路径','ztlj path',ClipboardPaste,scanPage(()=>ws.open('path'))],
    ['新建扫描','xjsm scan',ScanLine,()=>ws.navigate('scan'),'Ctrl 1'],
    ['检测结果','jcjg results',Layers,()=>ws.navigate('results'),'Ctrl 2'],
    ['快速查找','kscz find',Search,()=>ws.navigate('finder'),'Ctrl 3'],
    ['回收站','hsz bin',Trash2,()=>ws.navigate('bin'),'Ctrl 4'],
    ['历史记录','lsjl history',History,()=>ws.navigate('history'),'Ctrl 5'],
    ['存储分析','ccfx kj cipan storage disk',ChartPie,()=>ws.navigate('storage'),'Ctrl 6'],
    ['个性化','gxh theme zt',Palette,()=>ws.open('display')],
    ['使用帮助','sybz help',CircleHelp,()=>ws.open('help')]
  ]
  if(needle.value){
    if(idle)rows.push(['切换到常规扫描','cgsm standard',Fingerprint,scanPage(()=>ws.scanMode='standard')],['切换到 AI 图片扫描','aitpsm ai',Images,scanPage(()=>ws.scanMode='ai')],['扫描设置','smsz settings',SlidersHorizontal,scanPage(()=>{ws.scanMode='standard';ws.open('settings')})])
    if(ws.current&&ws.current.status!=='running')rows.push(['导出当前结果 CSV','dc export csv',Download,()=>ws.download(ws.current.id)],['扫描详情','smxq details',ListChecks,()=>ws.act(async()=>{await ws.load(ws.current.id);ws.open('metrics')})])
    rows.push(['浅色外观','qswg light',Sun,()=>ws.adjust({mode:'light'})],['深色外观','swwg dark ss',Moon,()=>ws.adjust({mode:'dark'})],['外观跟随系统','gsxt auto',SunMoon,()=>ws.adjust({mode:'auto'})])
    for(const [key,name] of Object.entries(themes))rows.push(['主题颜色 '+name,'ztys theme '+key,Palette,()=>ws.adjust({theme:key})])
    for(const t of ws.tasks.slice(0,40))rows.push([titleFor(t),t.config.roots.join(' '),History,()=>ws.act(()=>ws.load(t.id)),null,time(t.created).slice(5,16)+'，'+scanNote(t)])
  }
  return rows.filter(Boolean).map(([label,words,icon,run,keys,note])=>({label,words,icon,run,keys,note}))
    .filter(c=>!needle.value||(c.label+' '+c.words).toLowerCase().includes(needle.value))
})
const items=computed(()=>{
  const all=commands.value.slice(0,needle.value?7:20)
  if(!needle.value)return all
  for(const f of files.value)all.push({label:f.name,note:f.path,icon:fileSymbol(f.name),file:f,run:()=>ws.finder.reveal(f)})
  const known=ws.finder.data.status!=='idle'
  all.push({label:known?'在快速查找中查看全部匹配':'在全机文件中查找',note:'“'+query.value.trim()+'”',icon:known?Search:HardDrive,run:()=>{
    ws.finder.type=''
    ws.finder.query=query.value.trim()
    if(!known)ws.finder.start({all:true})
    ws.go('finder',true)
  }})
  return all
})
watch(query,()=>{
  index.value=0
  clearTimeout(timer)
  const token=++ticket
  if(!needle.value||ws.finder.data.status==='idle'){files.value=[];return}
  timer=setTimeout(async()=>{
    try{
      const data=await ws.api('/finder?'+new URLSearchParams({q:query.value.trim(),extensions:'',page:1,limit:6}))
      if(token===ticket)files.value=data.files
    }catch{if(token===ticket)files.value=[]}
  },120)
})
watch(index,()=>nextTick(()=>list.value?.querySelector('[aria-selected=true]')?.scrollIntoView({block:'nearest'})))
function open(){
  if(ws.busy||document.querySelector('dialog[open]'))return
  query.value='';files.value=[];index.value=0;isOpen.value=true
  mark(dialog.value)
  dialog.value.showModal()
  nextTick(()=>input.value?.focus())
}
function close(){dialog.value.close()}
function run(item){
  if(!item)return
  close()
  nextTick(item.run)
}
function keys(e){
  if(e.isComposing)return
  if(e.key==='ArrowDown'||e.key==='ArrowUp'){
    e.preventDefault()
    const n=items.value.length
    index.value=(index.value+(e.key==='ArrowDown'?1:n-1))%n
  }else if(e.key==='Enter'){e.preventDefault();run(items.value[index.value])}
  else if((e.ctrlKey||e.metaKey)&&e.key.toLowerCase()==='k'){e.preventDefault();close()}
}
onBeforeUnmount(()=>{ticket++;clearTimeout(timer)})
defineExpose({open})
</script>

<template>
  <Teleport to="body">
    <dialog ref="dialog" class="palette" aria-label="命令面板" @click.self="close" @close="isOpen=false" @keydown="keys">
      <label class="ask"><Search/><input ref="input" type="text" v-model="query" role="combobox" aria-label="输入命令或文件名" placeholder="输入命令或文件名" aria-expanded="true" aria-controls="paletteList" :aria-activedescendant="'cmd'+index" autocomplete="off" spellcheck="false" maxlength="2048"></label>
      <div id="paletteList" ref="list" v-flow="{current:'[aria-selected=true]'}" class="items fades" role="listbox" aria-label="命令">
        <button v-for="(item,i) in items" :id="'cmd'+i" :key="item.file?.id||item.label+(item.note||'')" role="option" tabindex="-1" :aria-selected="i===index" @pointermove="index=i" @click="run(item)">
          <component :is="item.icon"/>
          <span class="grow"><b class="cut"><MatchText :text="item.label" :query="item.file?query:''"/></b><small v-if="item.note" class="cut">{{item.note}}</small></span>
          <small v-if="item.file">定位</small>
          <span v-if="item.keys" class="hot"><kbd v-for="k in item.keys.split(' ')" :key="k">{{k}}</kbd></span>
          <CornerDownLeft v-if="i===index" class="enter"/>
        </button>
      </div>
    </dialog>
  </Teleport>
</template>

<style scoped>
dialog.palette{width:min(40rem,calc(100vw - 2rem));margin-top:min(16vh,9rem);max-height:min(34rem,72dvh);transform-origin:50% 100%}
@starting-style{dialog.palette[open]{opacity:0;transform:translateY(3rem) scale(.94)}}
.ask{display:flex;align-items:center;gap:1rem;padding:.4rem 1.4rem;border-bottom:1px solid color-mix(in oklab,var(--ink) 12%,transparent)}
.ask svg{color:var(--dim);width:1.4rem;height:1.4rem}
.ask input{box-shadow:none!important;background:none!important;font-size:1.35rem;font-weight:600;padding:.85rem 0!important}
.items{overflow:auto;padding:.5rem;overscroll-behavior:contain}
.items button{width:100%;justify-content:flex-start;text-align:left;gap:1rem;padding:.6rem .9rem}
.items button:active{transform:none}
.items svg{color:var(--dim)}
.items b{display:block;font-weight:400}
.items small{display:block}
.items{--pool:var(--r);--now:var(--lit)}
.items [aria-selected=true]>svg:first-child{color:var(--a)}
.hot{display:flex;gap:.25rem}
.items kbd{background:color-mix(in oklab,var(--ink) 9%,transparent)}
</style>
