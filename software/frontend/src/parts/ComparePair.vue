<script setup>
import {ref} from 'vue'
import {Columns2,SplitSquareHorizontal} from 'lucide-vue-next'
import {size,positionOf} from '../lib/model'
import PhotoPreview from './PhotoPreview.vue'
// Two ways to judge one pair: next to each other, or laid on top with a divider to drag.
defineProps({pair:Object,roots:Array,full:Boolean})
const overlay=ref(false),split=ref(50)
const src=f=>'/api/images/'+encodeURIComponent(f.id)+'?size=compare'
</script>

<template>
  <div class="comparePair">
    <div class="photos rise" :key="pair.a.id+pair.b.id" v-if="!overlay">
      <figure v-for="f in [pair.a,pair.b]" :key="f.id"><PhotoPreview :file="f" :files="[pair.a,pair.b]" variant="compare"/></figure>
    </div>
    <div v-else class="wipe" :style="{'--split':split+'%'}">
      <img :src="src(pair.b)" :alt="pair.b.name" draggable="false"><img class="upper" :src="src(pair.a)" :alt="pair.a.name" draggable="false">
      <i aria-hidden="true"/>
      <input type="range" min="0" max="100" step=".5" v-model.number="split" aria-label="滑动对比分界线" @keydown.stop>
    </div>
    <div class="captions">
      <div v-for="f in [pair.a,pair.b]" :key="f.id"><b class="cut" :title="f.name">{{f.name}}</b><small class="cut" :title="f.path"><span class="num">{{size(f.size)}}</span><template v-if="full||positionOf(f.path,roots)!==f.name">{{full?f.path:positionOf(f.path,roots)}}</template></small></div>
    </div>
    <div class="how" role="group" aria-label="对比方式">
      <button class="icon" :aria-pressed="!overlay" aria-label="并排对比" title="并排对比" @click="overlay=false"><Columns2/></button>
      <button class="icon" :aria-pressed="overlay" aria-label="滑动对比" title="滑动对比，适合尺寸相近的图片" @click="overlay=true"><SplitSquareHorizontal/></button>
    </div>
  </div>
</template>

<style scoped>
.comparePair{position:relative;display:grid;gap:.8rem}
.photos{display:grid;grid-template-columns:1fr 1fr;gap:.8rem}
.photos figure{min-width:0}
.photos :deep(.picture-compare),.wipe{height:clamp(12rem,calc(100dvh - 40.5rem),32rem)}
.wipe{position:relative;border-radius:var(--r);overflow:hidden;background:var(--sunk);animation:swell .4s var(--ease)}
.wipe img{position:absolute;inset:0;width:100%;height:100%;object-fit:contain;user-select:none}
.upper{clip-path:inset(0 calc(100% - var(--split)) 0 0);background:var(--sunk)}
.wipe i{position:absolute;top:0;bottom:0;left:var(--split);width:2px;margin-left:-1px;background:var(--slab-ink);box-shadow:0 0 0 1px var(--shade)}
.wipe i::after{content:'';position:absolute;top:50%;left:50%;width:2.2rem;height:2.2rem;margin:-1.1rem;border-radius:50%;background:var(--slab);border:2px solid var(--slab-ink)}
.wipe input{position:absolute;inset:0;width:100%;height:100%;margin:0;opacity:0;cursor:ew-resize}
.wipe:has(input:focus-visible){outline:2px solid var(--a);outline-offset:2px}
.captions{display:grid;grid-template-columns:1fr 1fr;gap:.8rem;padding-right:5.6rem}
.captions>div{min-width:0}
.captions b,.captions small{display:block}
.captions .num{margin-right:.7rem}
.how{position:absolute;right:0;bottom:0;display:flex;background:var(--sunk);border-radius:var(--r);padding:3px}
.how button{width:2.3rem;height:2.2rem;border-radius:8px}
.how button[aria-pressed=true]{background:var(--pane);color:var(--ink)}
@media(max-width:620px){.photos :deep(.picture-compare),.wipe{height:11rem}.captions{padding-right:0;padding-bottom:2.8rem}}
</style>
