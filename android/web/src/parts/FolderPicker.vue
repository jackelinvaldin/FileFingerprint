<script setup>
import {computed,nextTick,ref,watch} from 'vue'
import {Folder,FolderOpen,ChevronRight,HardDrive,MemoryStick,CornerLeftUp,X,TriangleAlert,LoaderCircle,Download,Camera,Image as ImageIcon,FileText,Film,Music,MessageCircle} from 'lucide-vue-next'
import {useWorkspace,size,fmt,filename} from '../lib/model'
// Browses the real folders of the phone. The system picker hands out content links
// instead of paths, and the scanner works with paths.
const ws=useWorkspace()
const el=ref(null),list=ref(null),state=ref({path:'',folders:[],quick:[]}),error=ref(''),loading=ref(false)
const icons={下载:Download,相机:Camera,图片:ImageIcon,文档:FileText,影片:Film,音乐:Music}
let ticket=0
async function go(path){
  const my=++ticket
  loading.value=true;error.value=''
  try{
    const data=await ws.api('/folders?path='+encodeURIComponent(path))
    if(my!==ticket)return
    state.value=data
    await nextTick()
    list.value?.scrollTo(0,0)
  }catch(e){if(my===ticket)error.value=e.message}
  finally{if(my===ticket)loading.value=false}
}
let settled=false
function finish(path=''){
  if(settled||!ws.picker)return
  settled=true
  const {done}=ws.picker
  el.value.close()
  done(path)
}
watch(()=>ws.picker,now=>{
  if(!now)return
  settled=false
  // It continues where the last choice was made.
  go(state.value.path)
  nextTick(()=>el.value.showModal())
})
const name=computed(()=>state.value.path===state.value.root?state.value.label:filename(state.value.path))
const crumbs=computed(()=>{
  const {path,root,label}=state.value
  if(!path)return []
  const out=[{name:label,path:root}]
  let at=root
  for(const part of path.slice(root.length).split('/').filter(Boolean))out.push({name:part,path:at+='/'+part})
  return out
})
const trail=ref(null)
watch(crumbs,()=>nextTick(()=>trail.value?.scrollTo({left:trail.value.scrollWidth})))
// The back gesture leaves the folder first and the sheet last.
function cancel(e){
  e.preventDefault()
  if(e.by==='back'&&state.value.path&&!error.value)go(state.value.up)
  else finish()
}
</script>

<template>
  <Teleport to="body">
    <dialog ref="el" class="folderPicker" aria-labelledby="pickerTitle" @cancel="cancel" @click.self="finish()" @close="finish()">
      <template v-if="ws.picker">
        <div class="dialog-head"><h2 id="pickerTitle"><span class="tile"><FolderOpen/></span>{{ws.picker.title}}</h2><button class="icon" aria-label="关闭" @click="finish()"><X/></button></div>
        <nav ref="trail" aria-label="所在文件夹"><button class="text" :aria-current="state.path?null:'location'" @click="go('')">位置</button><template v-for="(c,i) in crumbs" :key="c.path"><ChevronRight/><button class="text" :aria-current="i===crumbs.length-1?'location':null" @click="go(c.path)">{{c.name}}</button></template></nav>
        <div ref="list" class="dialog-main" :aria-busy="loading">
          <div v-if="error" class="alert wrap" role="alert"><TriangleAlert/><span class="grow">{{error}}</span><button class="outline" @click="go('')">返回</button></div>
          <template v-else-if="!state.path">
            <div class="rows"><button v-for="v in state.folders" :key="v.path" @click="go(v.path)">
              <span class="tile"><HardDrive v-if="v.name==='内部存储'"/><MemoryStick v-else/></span><span class="grow"><b class="cut">{{v.name}}</b><small class="num">可用 {{size(v.free)}} / {{size(v.total)}}</small></span><ChevronRight/></button></div>
            <template v-if="state.quick?.length"><h3>常用文件夹</h3>
              <div class="quick"><button v-for="q in state.quick" :key="q.path" @click="go(q.path)"><component :is="icons[q.name]||MessageCircle"/><span class="cut">{{q.name}}</span></button></div></template>
          </template>
          <div v-else class="rows">
            <button @click="go(state.up)"><span class="tile up"><CornerLeftUp/></span><span class="grow">返回上一级</span></button>
            <button v-for="f in state.folders" :key="f.path" :class="{hidden:f.name[0]==='.'}" @click="go(f.path)"><span class="tile"><Folder/></span><span class="grow"><b class="cut">{{f.name}}</b><small>{{f.count<0?'安卓不允许读取':fmt(f.count)+' 项'}}</small></span><ChevronRight/></button>
            <p v-if="!state.folders.length" class="none">里面没有其他文件夹，可以直接选择它。</p>
          </div>
        </div>
        <div class="dialog-footer"><button class="primary" :disabled="!state.path||!!error||loading" @click="finish(state.path)"><LoaderCircle v-if="loading" class="spin"/><span class="cut">{{state.path?'选择“'+name+'”':'请先打开一个位置'}}</span></button></div>
      </template>
    </dialog>
  </Teleport>
</template>

<style scoped>
dialog.folderPicker{height:min(44rem,calc(100dvh - var(--it) - .8rem))}
nav{display:flex;align-items:center;overflow-x:auto;scrollbar-width:none;padding:0 .7rem;flex:none}
nav svg{width:.95rem;height:.95rem;color:var(--dim)}
nav button{padding:.3rem .55rem;flex:none;max-width:60vw}
nav [aria-current]{color:var(--ink);font-weight:700}
.dialog-main{padding-top:.3rem;gap:.8rem}
.rows{display:grid;grid-template-columns:minmax(0,1fr);margin-inline:-.6rem}
.rows button{justify-content:flex-start;text-align:left;gap:.9rem;padding:.5rem .6rem;border-radius:var(--R);content-visibility:auto;contain-intrinsic-size:auto 3.8rem}
.rows .tile{width:2.7rem;height:2.7rem}
.rows .up{background:none;color:var(--dim)}
.rows b{display:block;font-weight:500}.rows small{display:block}
.rows>button>svg{color:var(--dim)}
.hidden{opacity:.6}
.quick{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:.5rem}
.quick button{display:grid;justify-items:center;gap:.35rem;padding:.85rem .3rem;border-radius:var(--R);background:var(--well);min-width:0}
.quick svg{color:var(--at);width:1.4rem;height:1.4rem}
.quick span{max-width:100%}
.none{padding:1.2rem .6rem}
</style>
