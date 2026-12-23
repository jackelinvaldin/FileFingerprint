<script setup>
import {computed,ref} from 'vue'
import {Check,ChevronDown} from 'lucide-vue-next'
// A list to choose one value from. It opens as a sheet within reach of the thumb.
const props=defineProps({
  options:{type:Array,required:true},  // [value, label, note?]
  label:{type:String,required:true}
})
const model=defineModel({required:true})
const el=ref(null),open=ref(false)
const chosen=computed(()=>props.options.findIndex(([value])=>value===model.value))
function show(){open.value=true;el.value.showModal()}
function choose(value){model.value=value;el.value.close()}
</script>

<template>
  <div class="pick">
    <button type="button" class="pickButton" aria-haspopup="dialog" :aria-label="label+'，'+(options[chosen]?.[1]||'')" :aria-expanded="open" @click="show">
      <span class="cut">{{options[chosen]?.[1]}}</span><ChevronDown/>
    </button>
    <Teleport to="body">
      <dialog ref="el" class="pickSheet" :aria-label="label" @click.self="el.close()" @close="open=false">
        <div class="dialog-head"><h2>{{label}}</h2></div>
        <div class="dialog-main" role="listbox" :aria-label="label">
          <button v-for="[value,text,note] in options" :key="value" type="button" role="option" :aria-selected="value===model" @click="choose(value)">
            <span class="grow"><b>{{text}}</b><small v-if="note">{{note}}</small></span><Check/>
          </button>
        </div>
      </dialog>
    </Teleport>
  </div>
</template>

<style scoped>
.pick{min-width:0;width:100%}
.pickButton{width:100%;min-height:2.9rem;justify-content:space-between;padding:.62rem .7rem .62rem .85rem;background:var(--well);box-shadow:inset 0 0 0 1px var(--line);font-weight:400}
.pickButton svg{color:var(--dim)}
.pickSheet .dialog-main{gap:.1rem;padding-inline:.7rem}
.pickSheet .dialog-head h2{font-size:1.25rem}
.pickSheet .dialog-main button{justify-content:flex-start;text-align:left;gap:.8rem;min-height:3.2rem;padding:.55rem .8rem;border-radius:var(--R);white-space:normal}
b,small{display:block}
b{font-weight:400;font-size:1.05rem}
[aria-selected=true]{background:var(--lit)}
[aria-selected=true] b{font-weight:700}
.pickSheet button svg{color:var(--at);opacity:0}
.pickSheet [aria-selected=true] svg{opacity:1}
</style>
