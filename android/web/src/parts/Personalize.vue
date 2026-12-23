<script setup>
import {SunMoon,Sun,Moon,Waves,Sparkles,Volume2,Vibrate} from 'lucide-vue-next'
import {useWorkspace} from '../lib/model'
const ws=useWorkspace()
const colors={ocean:'海蓝',jade:'青玉',amber:'琥珀',rose:'玫瑰',slate:'石板',aurora:'粉蓝渐变',lagoon:'薄荷蓝',sunset:'落日橙'}
const modes=[['auto','跟随系统',SunMoon],['light','浅色',Sun],['dark','深色',Moon]]
const scales=[[100,'标准'],[112,'大号'],[125,'特大']]
const switches=[['motion','滑动与过渡动画','水流、页面转场和数字滚动',Waves],['fireworks','点击烟花','点击时溅开一圈水花',Sparkles],['sound','点击音效','短促的提示音，在本机合成',Volume2],['haptic','触感反馈','点击和操作完成时轻轻振动',Vibrate]]
</script>

<template>
  <section aria-label="主题颜色">
    <h3>主题颜色</h3>
    <div v-flow="{hover:'button',current:'[aria-pressed=true]'}" class="colorChoices">
      <button v-for="(name,key) in colors" :key="key" :data-color="key" :aria-pressed="ws.display.theme===key" :aria-label="name"
              @click="key!==ws.display.theme&&ws.adjust({theme:key})">
        <span class="swatch"><i v-for="n in 5" :key="n"/></span><small>{{name}}</small>
      </button>
    </div>
  </section>
  <section aria-label="外观">
    <h3>外观</h3>
    <div v-flow="{hover:'button',current:'[aria-pressed=true]'}" class="segment" :style="{'--parts':3}">
      <button v-for="[key,name,icon] in modes" :key="key" :aria-pressed="ws.display.mode===key" @click="key!==ws.display.mode&&ws.adjust({mode:key})"><component :is="icon"/>{{name}}</button>
    </div>
  </section>
  <section aria-label="文字大小">
    <h3>文字大小</h3>
    <div v-flow="{hover:'button',current:'[aria-pressed=true]'}" class="segment fontChoices" :style="{'--parts':3}">
      <button v-for="[n,text] in scales" :key="n" :aria-pressed="ws.display.scale===n" :style="{fontSize:n*.0095+'rem'}" @click="n!==ws.display.scale&&ws.adjust({scale:n})">{{text}}</button>
    </div>
  </section>
  <section class="preferences">
    <div v-for="[key,name,note,icon] in switches" :key="key">
      <span class="tile"><component :is="icon"/></span>
      <span class="grow"><b>{{name}}</b><small>{{note}}</small></span>
      <button class="switch" role="switch" v-bind="{['data-'+({sound:'audio'}[key]||key)+'-toggle']:''}" :aria-checked="ws.display[key]" :aria-label="name" @click="ws.adjust({[key]:!ws.display[key]})"/>
    </div>
  </section>
  <small>设置自动保存在本机。关闭动画或启用系统的“减少动态效果”时，烟花会暂停。</small>
</template>

<style scoped>
section{display:grid;gap:.8rem}
.colorChoices{display:grid;grid-template-columns:repeat(4,minmax(0,1fr));gap:.5rem}
.colorChoices button{display:grid;justify-items:center;gap:.4rem;padding:.8rem .2rem .55rem;border-radius:14px;transition:transform .35s var(--ease)}
.colorChoices{--pool:14px;--over:var(--pane)}
.colorChoices :deep(.now){background:var(--pane);box-shadow:inset 0 0 0 2px var(--a)}
/* A small fall in the colors of the theme. */
.swatch{display:flex;justify-content:space-evenly;width:min(4.4rem,100%);height:3.9rem;border-radius:var(--r);background:var(--deep);overflow:hidden}
.swatch i{width:9%;border-radius:0 0 4px 4px;background:linear-gradient(var(--flow),var(--foam));transition:transform .6s var(--ease);transform-origin:top;transform:scaleY(.5)}
.swatch i:nth-child(2){transform:scaleY(.82)}.swatch i:nth-child(3){transform:scaleY(.36)}.swatch i:nth-child(4){transform:scaleY(.94)}.swatch i:nth-child(5){transform:scaleY(.64)}
.colorChoices button:hover .swatch i,.colorChoices [aria-pressed=true] .swatch i{transform:scaleY(1)}
.colorChoices [aria-pressed=true] small{color:var(--ink);font-weight:600}
.preferences{gap:1.1rem}
.preferences>div{display:flex;align-items:center;gap:1rem}
.preferences .tile{width:2.7rem;height:2.7rem}
.preferences b,.preferences small{display:block}
</style>
