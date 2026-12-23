<script setup>
import {computed} from 'vue'
import {ScanLine,Layers,Search,Trash2,History,Check,TriangleAlert,X,Undo2,ArrowUpRight,ChartPie,Square,Share2} from 'lucide-vue-next'
import {useWorkspace,size,sum,fmt,stageFor,titleFor} from '../lib/model'
import PrintGlyph from './PrintGlyph.vue'
import Roll from './Roll.vue'
const ws=useWorkspace()
const nav=[['scan','新建扫描','扫描',ScanLine],['results','检测结果','结果',Layers],['finder','快速查找','查找',Search],['bin','回收站','回收站',Trash2],['history','历史记录','历史',History],['storage','存储分析','存储',ChartPie]]
const picking=computed(()=>ws.tab==='results'&&ws.mode==='exact'&&ws.current?.status==='complete'&&ws.selected.length>0)
const choosing=computed(()=>ws.tab==='storage'&&ws.space.picked.length>0&&!ws.space.moving)
const live=computed(()=>ws.active&&!(ws.tab==='results'&&ws.current?.id===ws.active.id)?ws.active:null)
const percent=computed(()=>{const s=live.value?.stats;return s?.total?Math.min(100,Math.floor(100*s.processed/s.total)):null})
</script>

<template>
  <div class="island">
    <Transition name="shelf">
      <div v-if="ws.msg&&!ws.modal" class="shelf"><div>
        <div class="line toast" role="status" :class="{error:ws.msg.error,two:ws.msg.moved?.length||ws.msg.viewBin||ws.msg.share}">
          <component :is="ws.msg.error?TriangleAlert:Check"/>
          <span class="grow wrap">{{ws.msg.text}}</span>
          <button v-if="ws.msg.moved?.length" class="lift" :disabled="ws.busy" @click="ws.undoMove()"><Undo2/>撤销</button>
          <button v-if="ws.msg.viewBin" :disabled="ws.busy" @click="ws.openBin()">查看回收站</button>
          <button v-if="ws.msg.share" class="lift" :disabled="ws.busy" @click="ws.openFile(ws.msg.share,true)"><Share2/>分享</button>
          <button class="icon" aria-label="关闭提示" @click="ws.msg=null"><X/></button>
        </div>
      </div></div>
    </Transition>
    <Transition name="shelf">
      <div v-if="picking" class="shelf"><div>
        <div class="line dock">
          <span class="grow" role="status">已选 <b class="num"><Roll :value="fmt(ws.selected.length)"/></b> 份 <b class="num"><Roll :value="size(sum(ws.selected))"/></b></span>
          <button :disabled="ws.busy" @click="ws.picks={}">取消</button>
          <button class="lift" :disabled="ws.busy||!!ws.active" @click="ws.preview()"><Trash2/>移到回收站</button>
        </div>
      </div></div>
    </Transition>
    <Transition name="shelf">
      <div v-if="choosing" class="shelf"><div>
        <div class="line dock">
          <span class="grow" role="status">已选 <b class="num"><Roll :value="fmt(ws.space.picked.length)"/></b> 个 <b class="num"><Roll :value="size(sum(ws.space.picked))"/></b></span>
          <button :disabled="ws.busy" @click="ws.space.picks={}">取消</button>
          <button class="lift" :disabled="ws.busy||!!ws.active||ws.space.data.status==='running'" @click="ws.open('spaceMove')"><Trash2/>移到回收站</button>
        </div>
      </div></div>
    </Transition>
    <Transition name="shelf">
      <div v-if="ws.space.moving" class="shelf"><div>
        <div class="line live" role="status">
          <Trash2/><span class="grow cut">正在核对并移动 {{ws.space.moving.name}}</span>
          <span class="num">{{ws.space.moving.done}} / {{ws.space.moving.count}}</span>
          <button @click="ws.space.stopMoving()"><Square/>停止</button>
          <i :style="{transform:'scaleX('+(ws.space.moving.total?ws.space.moving.bytes/ws.space.moving.total:0)+')'}"/>
        </div>
      </div></div>
    </Transition>
    <Transition name="shelf">
      <div v-if="live" class="shelf"><div>
        <button class="line live" :disabled="ws.busy" @click="ws.act(()=>ws.load(live.id))">
          <PrintGlyph :seed="live.id" :size="26" class="pulse"/>
          <span class="grow cut">{{stageFor(live)}}，{{titleFor(live)}}</span>
          <span v-if="percent!=null" class="num">{{percent}}%</span>查看进度<ArrowUpRight/>
          <i :style="{transform:'scaleX('+(percent??0)/100+')'}"/>
        </button>
      </div></div>
    </Transition>
    <div class="deck">
      <nav aria-label="主导航" v-flow="{current:'[aria-current]'}">
        <button v-for="[key,label,short,icon] of nav" :key="key" :aria-label="label" :aria-current="ws.tab===key?'page':null" :disabled="ws.busy" @click="ws.navigate(key)">
          <component :is="icon"/><span>{{short}}</span>
          <em v-if="key==='bin'&&ws.bin.length" class="num" aria-hidden="true">{{ws.bin.length>99?'99+':ws.bin.length}}</em>
        </button>
      </nav>
    </div>
  </div>
</template>

<style scoped>
.island{
  --on-ink-tab:var(--slab);
  position:fixed;z-index:10;left:calc(.6rem + var(--il));right:calc(.6rem + var(--ir));bottom:calc(.45rem + var(--ib));max-width:34rem;margin:auto;
  background:color-mix(in oklab,var(--slab) 97%,transparent);color:var(--slab-ink);border-radius:24px;box-shadow:0 8px 26px var(--shade),inset 0 0 0 1px color-mix(in srgb,var(--slab-ink) 12%,transparent);
  contain:layout style;will-change:transform
}
:root[data-rich] .island{background:color-mix(in oklab,var(--slab) 78%,transparent);backdrop-filter:blur(18px) saturate(1.5) brightness(.62)}
/* While typing, the keyboard needs the room. */
:root[data-keys] .island{display:none}
/* Rows take the width of the navigation below instead of stretching it. */
.shelf{display:grid;grid-template-rows:1fr}
.shelf>div{overflow:hidden;min-height:0}
.shelf-enter-active{transition:grid-template-rows .5s var(--ease),opacity .3s .06s}
.shelf-leave-active{transition:grid-template-rows .26s ease-in-out,opacity .14s}
.shelf-enter-from,.shelf-leave-to{grid-template-rows:0fr;opacity:0}
.line{display:flex;align-items:center;gap:.4rem;width:100%;min-height:3.4rem;padding:.55rem .55rem .3rem 1rem;text-align:left;font-size:.95rem}
.line>span{white-space:normal}
.line>.cut{white-space:nowrap}
button{color:var(--slab-dim);padding:.45rem .7rem;min-height:2.6rem}
button:hover:enabled{color:var(--slab-ink);background:color-mix(in srgb,var(--slab-ink) 13%,transparent)}
.icon{width:2.6rem;height:2.6rem;padding:0}
.lift{background:var(--slab-ink);color:var(--slab);font-weight:600}
.lift:hover:enabled{background:color-mix(in oklch,var(--slab-ink) 88%,var(--a));color:var(--slab)}
/* The text gets a row of its own, the actions follow below it. */
.toast.two{flex-wrap:wrap;row-gap:.1rem}
.toast.two>.wrap{flex:1 1 calc(100% - 6rem)}
.toast.two>button:not(.icon){order:2}
.toast.two>.icon{order:1}
.toast.two>.icon+*,.toast.two>.wrap+button{margin-left:auto}
.toast.two>.wrap+.icon{margin-left:0}
.toast.error>svg{color:oklch(.8 .13 60)}
.toast.error span{max-height:7rem;overflow:auto}
.live{position:relative;border-radius:24px 24px 0 0;overflow:hidden;padding-right:1.2rem;font-weight:400}
.live i{position:absolute;left:0;right:0;bottom:0;height:2px;background:var(--slab-ink);transform-origin:left;transition:transform .4s linear}
.pulse{animation:breathe 1.6s ease-in-out infinite alternate}
@keyframes breathe{from{opacity:.4}}
.deck{padding:.35rem;--now:var(--foam);--pool:18px}
nav{position:relative;display:grid;grid-template-columns:repeat(6,minmax(0,1fr));isolation:isolate}
nav button{display:grid;justify-items:center;align-content:center;gap:.16rem;min-height:3.35rem;padding:0;border-radius:18px;font-size:.74rem;line-height:1.2;transition:color .25s}
nav svg{width:1.42rem;height:1.42rem}
nav button[aria-current]{color:var(--on-ink-tab);font-weight:700}
nav button:active:enabled svg{transform:translateY(-2px)}
em{position:absolute;top:.28rem;left:59%;font-style:normal;font-size:.66rem;line-height:1;padding:.2rem .32rem;border-radius:1rem;background:var(--slab-2);color:var(--slab-ink)}
[aria-current] em{background:var(--slab);color:var(--slab-ink)}
@media(max-height:480px){nav button{min-height:2.7rem;grid-auto-flow:column;gap:.4rem;font-size:.85rem}em{position:static}}
</style>
