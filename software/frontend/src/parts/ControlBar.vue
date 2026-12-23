<script setup>
import {computed} from 'vue'
import {ScanLine,Layers,Search,Trash2,History,Palette,CircleHelp,Check,TriangleAlert,X,Undo2,ArrowUpRight,ChartPie,Square} from 'lucide-vue-next'
import {useWorkspace,size,sum,fmt,stageFor,titleFor} from '../lib/model'
import PrintGlyph from './PrintGlyph.vue'
import Roll from './Roll.vue'
const emit=defineEmits(['palette'])
const ws=useWorkspace()
const nav=[['scan','新建扫描',ScanLine],['results','检测结果',Layers],['finder','快速查找',Search],['bin','回收站',Trash2],['history','历史记录',History],['storage','存储分析',ChartPie]]
const picking=computed(()=>ws.tab==='results'&&ws.mode==='exact'&&ws.current?.status==='complete'&&ws.selected.length>0)
const choosing=computed(()=>ws.tab==='storage'&&ws.space.picked.length>0&&!ws.space.moving)
const live=computed(()=>ws.active&&!(ws.tab==='results'&&ws.current?.id===ws.active.id)?ws.active:null)
const percent=computed(()=>{const s=live.value?.stats;return s?.total?Math.min(100,Math.floor(100*s.processed/s.total)):null})
</script>

<template>
  <div class="island">
    <Transition name="shelf">
      <div v-if="ws.msg&&!ws.modal" class="shelf"><div>
        <div class="line toast" role="status" :class="{error:ws.msg.error}">
          <component :is="ws.msg.error?TriangleAlert:Check"/>
          <span class="grow wrap">{{ws.msg.text}}</span>
          <button v-if="ws.msg.moved?.length" class="lift" :disabled="ws.busy" @click="ws.undoMove()"><Undo2/>撤销</button>
          <button v-if="ws.msg.viewBin" :disabled="ws.busy" @click="ws.openBin()">查看回收站</button>
          <button class="icon" aria-label="关闭提示" @click="ws.msg=null"><X/></button>
        </div>
      </div></div>
    </Transition>
    <Transition name="shelf">
      <div v-if="picking" class="shelf"><div>
        <div class="line dock">
          <span class="grow" role="status">已选 <b class="num"><Roll :value="fmt(ws.selected.length)"/></b> 份，共 <b class="num"><Roll :value="size(sum(ws.selected))"/></b></span>
          <button :disabled="ws.busy" @click="ws.picks={}">取消选择</button>
          <button class="lift" :disabled="ws.busy||!!ws.active" @click="ws.preview()"><Trash2/>移到回收站</button>
        </div>
      </div></div>
    </Transition>
    <Transition name="shelf">
      <div v-if="choosing" class="shelf"><div>
        <div class="line dock">
          <span class="grow" role="status">已选 <b class="num"><Roll :value="fmt(ws.space.picked.length)"/></b> 个文件，共 <b class="num"><Roll :value="size(sum(ws.space.picked))"/></b></span>
          <button :disabled="ws.busy" @click="ws.space.picks={}">取消选择</button>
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
      <nav aria-label="主导航" v-flow="{hover:'button',current:'[aria-current]'}">
        <button v-for="[key,label,icon] of nav" :key="key" :aria-label="label" :title="label" :aria-current="ws.tab===key?'page':null" :disabled="ws.busy" @click="ws.navigate(key)">
          <component :is="icon"/><span>{{label}}</span>
          <em v-if="key==='bin'&&ws.bin.length" class="num" aria-hidden="true">{{ws.bin.length>99?'99+':ws.bin.length}}</em>
        </button>
      </nav>
      <div class="tools" v-flow="{hover:'button'}">
        <button aria-label="命令面板" title="命令面板 (Ctrl + K)" :disabled="ws.busy" @click="emit('palette')"><span class="num">Ctrl K</span></button>
        <button aria-label="个性化" title="个性化" :disabled="ws.busy" @click="ws.open('display')"><Palette/></button>
        <button aria-label="使用帮助" title="使用帮助" :disabled="ws.busy" @click="ws.open('help')"><CircleHelp/></button>
      </div>
    </div>
  </div>
</template>

<style scoped>
.island{
  --on-ink-tab:var(--slab);
  position:fixed;z-index:10;left:50%;bottom:1.1rem;transform:translateX(-50%);width:max-content;max-width:calc(100vw - 1.2rem);
  background:color-mix(in oklab,var(--slab) 76%,transparent);backdrop-filter:blur(24px) saturate(1.5) brightness(.62);color:var(--slab-ink);border-radius:22px;box-shadow:0 18px 50px var(--shade),0 2px 8px var(--shade),inset 0 1px 0 color-mix(in srgb,var(--slab-ink) 24%,transparent),inset 0 0 0 1px color-mix(in srgb,var(--slab-ink) 11%,transparent);
  view-transition-name:island;contain:style
}
/* Rows take the width of the navigation below instead of stretching it. */
.shelf{display:grid;grid-template-rows:1fr;width:0;min-width:100%}
.shelf>div{overflow:hidden;min-height:0}
.shelf-enter-active{transition:grid-template-rows .5s var(--ease),opacity .3s .06s}
.shelf-leave-active{transition:grid-template-rows .26s ease-in-out,opacity .14s}
.shelf-enter-from,.shelf-leave-to{grid-template-rows:0fr;opacity:0}
.line{display:flex;align-items:center;gap:.7rem;width:100%;min-height:3.3rem;padding:.55rem .6rem .35rem 1.2rem;text-align:left}
.line>span{white-space:normal}
.line>.cut{white-space:nowrap}
button{color:var(--slab-dim);padding:.45rem .8rem}
button:hover:enabled{color:var(--slab-ink);background:color-mix(in srgb,var(--slab-ink) 13%,transparent)}
.icon{width:2.2rem;height:2.2rem;padding:0}
.lift{background:var(--slab-ink);color:var(--slab);font-weight:600}
.lift:hover:enabled{background:color-mix(in oklch,var(--slab-ink) 88%,var(--a));color:var(--slab)}
.toast.error>svg{color:oklch(.8 .13 60)}
.toast.error span{max-height:7rem;overflow:auto}
.live{position:relative;border-radius:22px 22px 0 0;overflow:hidden;padding-right:1.2rem;font-weight:400}
.live i{position:absolute;left:0;right:0;bottom:0;height:2px;background:var(--slab-ink);transform-origin:left;transition:transform .4s linear}
.pulse{animation:breathe 1.6s ease-in-out infinite alternate}
@keyframes breathe{from{opacity:.4}}
.deck{display:flex;align-items:center;padding:.42rem}
nav{position:relative;display:flex;isolation:isolate}
nav button{min-height:2.95rem;border-radius:16px;padding-inline:1rem;transition:color .25s}
nav button:hover:enabled{background:none}
nav button svg{width:1.3rem;height:1.3rem;transition:transform .5s var(--spring)}
nav button:hover:enabled svg{transform:translateY(-2px)}
nav button[aria-current],nav button[aria-current]:hover:enabled{color:var(--on-ink-tab);font-weight:700}
.deck{--now:var(--foam);--over:color-mix(in srgb,var(--slab-ink) 13%,transparent);--pool:16px}
.tools{--pool:14px}.tools button:hover:enabled{background:none}
em{font-style:normal;font-size:.76rem;line-height:1;padding:.22rem .38rem;border-radius:1rem;background:var(--slab-2);color:var(--slab-ink)}
[aria-current] em{background:var(--slab);color:var(--slab-ink)}
.tools{display:flex;margin-left:.35rem;padding-left:.35rem;border-left:1px solid color-mix(in srgb,var(--slab-ink) 16%,transparent)}
.tools button{min-width:2.75rem;height:2.75rem;padding:0 .6rem;gap:.2rem;border-radius:14px}
.tools .num{font-size:.9rem}
@media(max-width:940px){nav button{padding-inline:.7rem;gap:.35rem;font-size:.92rem}.tools button{min-width:2.3rem;padding-inline:.3rem}}
@media(max-width:840px){
  nav span{display:none}
  nav button{padding-inline:1rem}
  nav button svg{width:1.3rem;height:1.3rem}
  em{position:absolute;top:.2rem;right:.2rem}
  .tools .num{font-size:.78rem}
}
@media(max-width:480px){nav button{padding-inline:.62rem}.tools button{min-width:2rem;padding:0}.line{padding-left:.9rem;gap:.35rem;font-size:.92rem}.dock svg{display:none}}
</style>
