<script setup>
import {computed} from 'vue'
import {ListChecks,Undo2,Trash2,Clock,Folder,ShieldCheck,Files,Pin,Ellipsis} from 'lucide-vue-next'
import {useWorkspace,stamp,positionOf,placeOf,statusName,available,isImage,size,fmt} from '../lib/model'
import PhotoPreview from './PhotoPreview.vue'
import PrintGlyph from './PrintGlyph.vue'
const props=defineProps({group:Object,full:Boolean,large:Boolean})
const ws=useWorkspace()
const roots=computed(()=>ws.current.config.roots)
const locked=computed(()=>ws.busy||!!ws.active)
const live=computed(()=>props.group.files.filter(available))
const photos=computed(()=>live.value.filter(f=>isImage(f.name)))
const chosen=computed(()=>ws.marked(props.group).length)
const last=f=>!ws.picks[f.id]&&chosen.value===props.group.live-1
const times=computed(()=>live.value.map(f=>f.mtime))
const age=f=>{
  if(live.value.length<2||new Set(times.value).size<2||!available(f))return ''
  return f.mtime===Math.min(...times.value)?'最早':f.mtime===Math.max(...times.value)?'最新':''
}
// The copies differ only in where they live, so fade the part of the path they share.
const shown=f=>props.full?placeOf(f.path):positionOf(f.path,roots.value)
const shared=computed(()=>{
  const all=props.group.files.map(f=>shown(f).split('/').slice(0,-1))
  let n=0
  while(all[0]&&n<all[0].length&&all.every(p=>p[n]===all[0][n]))n++
  return n
})
const parts=f=>{const p=shown(f).split('/');return [p.slice(0,shared.value).map(s=>s+'/').join(''),p.slice(shared.value).join('/')]}
</script>

<template>
  <div class="inspector">
    <header v-if="large">
      <PhotoPreview v-if="photos.length" :file="photos[0]" :files="photos" variant="compare"/>
      <span v-else class="mark"><PrintGlyph :seed="group.sha" :size="80"/></span>
      <div class="grow"><h2 class="wrap">{{(live[0]||group.files[0]).name}}</h2>
        <p class="tags num"><span><Files/>{{fmt(group.count)}} 份内容完全相同</span><span>每份 {{size(group.size)}}</span></p></div>
    </header>
    <div class="groupActions">
      <small v-if="group.live>1">{{chosen?'已选 '+fmt(chosen)+' 份，将移到回收站':'勾选要移到回收站的副本'}}</small>
      <small v-else>本组已处理。</small>
      <button v-if="group.live>1" class="text accent" :disabled="locked" @click="ws.choose(group)"><component :is="chosen?Undo2:ListChecks"/>{{chosen?'取消本组选中':'选中多余副本'}}</button>
      <button v-else-if="group.files.some(f=>f.availability==='isolated')" class="text accent" :disabled="locked" @click="ws.openBin()"><Trash2/>打开回收站</button>
    </div>
    <section v-for="f in group.files" :key="f.id" class="copy" :class="{picked:ws.picks[f.id],handled:!available(f)}">
      <PhotoPreview v-if="photos.includes(f)" :file="f" :files="photos" variant="thumb"/>
      <button v-else class="tile" :aria-label="'打开或分享 '+f.name" :disabled="ws.busy||!available(f)" @click="ws.showFile({...f,size:group.size})"><PrintGlyph :seed="group.sha" :size="34"/></button>
      <label class="grow">
        <span class="grow">
          <b class="wrap name">{{f.name}}</b>
          <small class="path wrap" :title="f.path"><Folder/><span>{{parts(f)[0]}}</span>{{parts(f)[1]}}</small>
          <small class="num when"><Clock/>{{stamp(f.mtime)}}<em v-if="age(f)">{{age(f)}}</em></small>
        </span>
        <small v-if="!available(f)" class="state">{{statusName[f.availability]||f.availability}}</small>
        <small v-else-if="last(f)" class="state keep" title="每组至少保留一份"><Pin/>最后一份</small>
        <input v-else class="pickFile" type="checkbox" :checked="!!ws.picks[f.id]" :aria-label="'选择 '+f.path" :disabled="locked" @change="ws.toggle(group,f)">
      </label>
      <div v-if="available(f)" class="more"><button v-if="group.live>1&&!last(f)" class="only text accent" :disabled="locked" :aria-label="'只留这份 '+f.path" @click="ws.keepOnly(group,f)">只留这份</button><button class="only text" :disabled="ws.busy" :aria-label="'打开或分享 '+f.name" @click="ws.showFile({...f,size:group.size})"><Ellipsis/>打开与分享</button></div>
    </section>
    <button v-if="group.files.length<group.count" class="outline" :disabled="locked" @click="ws.moreMembers(group)">显示更多文件（{{fmt(group.files.length)}} / {{fmt(group.count)}}）</button>
    <footer>
      <details><summary>查看 SHA-256 指纹</summary><code>{{group.sha}}</code><p><ShieldCheck/> 文件已经逐字节核验，移到回收站前会再次检查。</p></details>
    </footer>
  </div>
</template>

<style scoped>
.inspector{display:grid;gap:.45rem}
header{display:flex;align-items:center;gap:1.4rem;margin-bottom:.8rem}
.mark{display:grid;place-items:center;width:7rem;height:7rem;border-radius:var(--R);background:var(--deep);color:var(--foam);flex:none}
header :deep(.picture-compare){width:9.5rem;height:7rem}
header h2{font-family:var(--text);font-weight:700;line-height:1.35;margin-bottom:.4rem}
small svg,footer p svg{width:1em;height:1em;vertical-align:-.13em;margin-right:.35em}
.groupActions{display:flex;align-items:center;justify-content:space-between;gap:1rem;min-height:2.6rem}
.copy{position:relative;display:flex;flex-wrap:wrap;align-items:center;gap:.9rem;padding:.7rem .9rem;border-radius:var(--R);background:var(--bg);transition:background .25s,opacity .25s}
.copy>.tile{width:2.9rem;height:2.9rem;padding:0;transition:background .25s,color .25s}
.copy label{flex:1 1 60%;display:flex;align-items:center;gap:1rem;min-width:0;cursor:pointer}
.copy label:has(.state){cursor:default}
.copy label>.grow>*{display:block}
.path{color:var(--ink)}
.path span{color:var(--dim);opacity:.85}
.when em{font-style:normal;margin-left:.6rem;color:var(--at)}
.name{transition:color .25s;background:linear-gradient(var(--bad),var(--bad)) 0 56%/0 1.5px no-repeat;transition:background-size .4s var(--ease),color .25s;width:fit-content}
.picked{background:var(--bad-wash)}
.picked .name{background-size:100% 1.5px;color:var(--bad)}
.picked>.tile{background:var(--bad);color:var(--bad-wash)}
.handled{opacity:.62}
.state{white-space:nowrap}
.keep{color:var(--good);font-weight:600}
.more{display:flex;flex-basis:100%;margin:-.5rem 0 -.35rem 2.9rem}
.only{min-height:2.5rem;padding:.3rem .7rem;font-size:.9rem}
footer{display:flex;align-items:flex-start;justify-content:space-between;gap:1rem;margin-top:.7rem}
footer p{font-size:.88rem;margin-top:.3rem}
@media(max-width:699px){.copy{padding:.6rem .7rem;gap:.7rem}.groupActions{padding-inline:.2rem}}
</style>
