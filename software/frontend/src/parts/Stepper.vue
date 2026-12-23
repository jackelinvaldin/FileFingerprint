<script setup>
import {onBeforeUnmount} from 'vue'
import {Minus,Plus} from 'lucide-vue-next'
// A number field with two buttons in place of the tiny system arrows. Holding one repeats.
defineOptions({inheritAttrs:false})
const props=defineProps({min:{type:Number,default:0},step:{type:Number,default:1}})
const model=defineModel()
let timer=0
function change(way){
  model.value=Math.max(props.min,+((+model.value||0)+way*props.step).toFixed(6))
  // A button that has just been disabled never reports the release.
  if(way<0&&model.value===props.min)queueMicrotask(release)
}
function hold(way,e){
  if(e.button)return
  release();change(way)
  const again=wait=>timer=setTimeout(()=>{change(way);again(Math.max(45,wait*.86))},wait)
  timer=setTimeout(()=>again(110),380)
}
function release(){clearTimeout(timer)}
onBeforeUnmount(release)
</script>

<template>
  <div class="stepper">
    <input v-bind="$attrs" type="number" :min="min" step="any" inputmode="decimal" autocomplete="off" v-model.number="model">
    <button v-for="[way,label,icon] in [[-1,'减小',Minus],[1,'增大',Plus]]" :key="way" type="button" class="icon" tabindex="-1" :aria-label="label" :disabled="way<0&&(+model||0)<=min"
            @pointerdown.prevent="hold(way,$event)" @mousedown.prevent @pointerup="release" @pointerleave="release" @pointercancel="release" @click="e=>!e.detail&&change(way)"><component :is="icon"/></button>
  </div>
</template>

<style scoped>
.stepper{position:relative;display:flex;align-items:center;flex:1;min-width:0;padding-right:.3rem;border-radius:var(--r);background:var(--well);box-shadow:inset 0 0 0 1px var(--line);transition:box-shadow .2s}
.stepper:hover{box-shadow:inset 0 0 0 1px var(--dim)}
.stepper:focus-within{box-shadow:inset 0 0 0 1.5px var(--a),0 0 0 4px var(--halo)}
.stepper input:not([type=range],[type=checkbox]){flex:1;background:none;box-shadow:none!important;font-family:var(--num);font-size:1.08rem}
.icon{width:2.05rem;height:2.05rem;border-radius:8px}
.icon svg{width:1.05rem;height:1.05rem}
</style>
