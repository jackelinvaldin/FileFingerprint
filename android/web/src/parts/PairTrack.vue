<script setup>
import {computed} from 'vue'
// One tick per pair around the current one: which are judged, and how.
const props=defineProps({pairs:Array,index:Number})
const emit=defineEmits(['go'])
const span=41
const ticks=computed(()=>{
  const from=Math.max(0,Math.min(props.index-(span>>1),props.pairs.length-span))
  return props.pairs.slice(from,from+span).map((p,i)=>({at:from+i,decision:p.decision}))
})
</script>
<template>
  <div class="pairTrack" aria-hidden="true">
    <button v-for="t in ticks" :key="t.at" tabindex="-1" :class="[t.decision,{on:t.at===index}]" :title="'第 '+(t.at+1)+' 对'" @click="emit('go',t.at)"/>
  </div>
</template>
<style scoped>
.pairTrack{display:flex;justify-content:center;align-items:center;height:2rem;min-width:0;overflow:hidden}
button{flex:0 1 11px;min-width:3px;height:100%;padding:0;border-radius:0;background:none}
button::before{content:'';position:absolute;left:50%;top:50%;width:3px;height:.65rem;border-radius:3px;background:var(--line);transform:translate(-50%,-50%);transition:height .45s var(--spring),background .25s}
button:hover::before{height:1.1rem;background:var(--dim)}
.similar::before{background:var(--a)}
.different::before{background:var(--bad)}
.on::before{height:1.7rem;background:var(--ink)}
.on.similar::before{background:var(--a)}.on.different::before{background:var(--bad)}
</style>
