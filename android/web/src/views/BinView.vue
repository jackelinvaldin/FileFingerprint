<script setup>
import {computed,ref,watch} from 'vue'
import {Search,RotateCcw,Trash2,ChevronDown,ArrowRight,ShieldCheck,Files,Folder,Clock} from 'lucide-vue-next'
import {useWorkspace,filename,placeOf,fmt,size,sum,time,isImage} from '../lib/model'
import {fileSymbol} from '../lib/fileTypes'
import {vCrest} from '../lib/crest'
import PhotoPreview from '../parts/PhotoPreview.vue'
import Roll from '../parts/Roll.vue'
const ws=useWorkspace()
const locked=computed(()=>ws.busy||!!ws.active)
const query=ref(''),limit=ref(40)
const needle=computed(()=>query.value.trim().toLowerCase())
const rows=computed(()=>ws.bin.filter(q=>q.original.toLowerCase().includes(needle.value)).map(item=>{
  const name=filename(item.original)
  return {item,name,photo:isImage(name)?{id:item.id,name,path:item.original,inBin:true}:null}
}))
const photos=computed(()=>rows.value.map(row=>row.photo).filter(Boolean))
watch(query,()=>limit.value=40)
</script>

<template>
  <section v-if="!ws.bin.length" v-crest="'full'" class="empty blank flood">
    <span class="plate"><Trash2/></span>
    <h1>回收站是空的</h1><p>移入的文件会显示在这里，可在彻底删除前还原。</p>
    <button v-if="ws.tasks.length" class="primary large" @click="ws.navigate('results')" :disabled="ws.busy">查看检测结果<ArrowRight/></button>
    <button v-else class="primary large" @click="ws.navigate('scan')" :disabled="ws.busy">新建扫描<ArrowRight/></button>
  </section>
  <section v-else class="binView">
    <header v-crest class="crest flood">
    <div class="head">
      <div class="title grow">
        <span class="plate"><Trash2/></span>
        <div class="grow"><h1>回收站</h1>
        <p class="tags"><span><ShieldCheck/>独立于相册和系统的回收站</span></p></div>
      </div>
      <div v-if="!needle" class="actions">
        <button v-if="ws.bin.length>1" class="outline" @click="ws.open('restoreAll',ws.bin.slice())" :disabled="locked"><RotateCcw/>全部还原</button>
        <button class="text bad" @click="ws.open('emptyBin',ws.bin.slice())" :disabled="locked"><Trash2/>清空回收站</button>
      </div>
    </div>
    <div class="head tally">
      <p><b class="figure"><Roll :value="size(sum(rows.map(r=>r.item)))"/></b><span class="tags"><span><Files/>{{needle?'匹配':'共'}} {{fmt(rows.length)}} 份文件，彻底删除后才会释放空间</span></span></p>
      <label class="search"><Search/><input type="search" autocomplete="off" spellcheck="false" v-model="query" placeholder="搜索文件名或原路径" aria-label="搜索回收站"></label>
    </div>
    </header>
    <div v-if="rows.length" v-flow="{hover:'.binEntry'}" class="list">
      <TransitionGroup name="out">
        <article class="binEntry flowIn" v-for="{item,name,photo} in rows.slice(0,limit)" :key="item.id">
          <PhotoPreview v-if="photo" :file="photo" :files="photos" variant="thumb"/>
          <span v-else class="tile"><component :is="fileSymbol(name)"/></span>
          <div class="grow">
            <h3 class="cut" :title="name" dir="auto">{{name}}</h3>
            <small class="wrap" :title="item.original">{{placeOf(item.original)}}</small>
            <small class="num brief">{{size(item.size)}}，{{item.single?'单个文件，':''}}移入于 {{time(item.created).slice(5,16)}}</small>
          </div>
          <div class="meta num">{{size(item.size)}}<small>{{item.single?'单个文件，':''}}移入于 {{time(item.created).slice(0,16)}}</small></div>
          <div class="actions">
            <button class="text accent" @click="ws.open('restore',item)" :disabled="locked"><RotateCcw/>还原</button>
            <button class="text bad" @click="ws.open('purge',item)" :disabled="locked">彻底删除</button>
          </div>
        </article>
      </TransitionGroup>
      <button v-if="rows.length>limit" class="more outline" @click="limit+=40">显示更多<ChevronDown/></button>
    </div>
    <div v-else class="empty"><Search/><h2>没有符合条件的文件</h2><button class="outline" @click="query=''">清空搜索</button></div>
  </section>
</template>

<style scoped>
.binView{display:grid;gap:1rem}
.blank{min-height:calc(var(--screen) - var(--top) - var(--bottom));align-content:end;padding:0;max-width:none}
.blank p{font-size:1.1rem}
.tally{align-items:flex-end}
.tally .figure{display:block;font-size:clamp(3.6rem,17vw,6.5rem);line-height:.85;color:var(--ink);margin-bottom:.7rem}
.list{position:relative;display:grid;grid-template-columns:minmax(0,1fr);gap:.15rem}
.binEntry{display:flex;align-items:center;gap:1rem;padding:.6rem .7rem;border-radius:var(--R);transition:opacity .25s,transform .45s var(--ease)}
.binEntry small{display:block}
.meta{text-align:right;white-space:nowrap}
.binEntry .actions{flex-wrap:nowrap}
.out-leave-active{position:absolute;width:100%}
.out-leave-to{opacity:0;transform:translateX(3rem)}
.out-enter-from{opacity:0;transform:translateY(-.8rem)}
@media(min-width:761px){.brief{display:none!important}}
@media(max-width:760px){.meta{display:none}.binEntry{flex-wrap:wrap;gap:.1rem .8rem;padding:.6rem 0}.binEntry>.grow{flex-basis:60%}.binEntry .actions{margin-left:auto}}
</style>
