<script setup>
import {computed,nextTick,ref,useId} from 'vue'
import {Check,ChevronDown} from 'lucide-vue-next'
// A list to choose one value from. It replaces the system select, whose list
// ignores the theme. The list is a popover, so no container can clip it.
const props=defineProps({
  options:{type:Array,required:true},  // [value, label, note?]
  label:{type:String,required:true}
})
const model=defineModel({required:true})
const id=useId(),list=ref(null),open=ref(false),at=ref(0)
const chosen=computed(()=>props.options.findIndex(([value])=>value===model.value))
let typed='',typing=0
function toggled(e){
  open.value=e.newState==='open'
  if(open.value)at.value=Math.max(0,chosen.value)
}
function choose(i){
  if(props.options[i])model.value=props.options[i][0]
  list.value.hidePopover()
}
function show(i=chosen.value){
  if(!open.value)list.value.showPopover()
  nextTick(()=>at.value=Math.max(0,i))
}
function keys(e){
  if(e.ctrlKey||e.metaKey)return
  const last=props.options.length-1,step={ArrowDown:1,ArrowUp:-1}[e.key]
  if(step){if(open.value)at.value=Math.max(0,Math.min(last,at.value+step));else show()}
  else if(open.value&&(e.key==='Home'||e.key==='End'))at.value=e.key==='Home'?0:last
  else if(open.value&&(e.key==='Enter'||e.key===' '))choose(at.value)
  else if(open.value&&e.key==='Tab'){choose(at.value);return}
  else if(e.key.length===1&&e.key!==' '){
    clearTimeout(typing);typed+=e.key.toLowerCase();typing=setTimeout(()=>typed='',600)
    const found=props.options.findIndex(([,label])=>label.toLowerCase().startsWith(typed))
    if(found>=0)show(found)
  }
  else return
  e.preventDefault();e.stopPropagation()
}
</script>

<template>
  <div class="pick" :style="{anchorName:'--'+id}">
    <button type="button" class="pickButton" role="combobox" aria-haspopup="listbox" :popovertarget="id" :aria-label="label" :aria-expanded="open" :aria-controls="id" :aria-activedescendant="open?id+at:null" @keydown="keys">
      <span class="cut">{{options[chosen]?.[1]}}</span><ChevronDown/>
    </button>
    <!-- Pressing an option must not take the focus away from the button. -->
    <div :id="id" ref="list" popover class="float pickList" role="listbox" :aria-label="label" :style="{positionAnchor:'--'+id}" v-flow="{current:'.at'}" @beforetoggle="toggled" @pointerdown.prevent @mousedown.prevent>
      <button v-for="([value,text,note],i) in options" :id="id+i" :key="value" type="button" role="option" tabindex="-1" :class="{at:i===at}" :aria-selected="i===chosen" @pointermove="at=i" @click.stop.prevent="choose(i)">
        <span class="grow"><b>{{text}}</b><small v-if="note">{{note}}</small></span><Check/>
      </button>
    </div>
  </div>
</template>

<style scoped>
.pick{min-width:0;width:100%}
.pickButton{width:100%;justify-content:space-between;padding:.62rem .7rem .62rem .85rem;background:var(--well);box-shadow:inset 0 0 0 1px var(--line);font-weight:400}
.pickButton:hover:enabled{box-shadow:inset 0 0 0 1px var(--dim)}
.pickButton:active:enabled{transform:none}
.pickButton:is(:focus-visible,[aria-expanded=true]):enabled{outline:0;box-shadow:inset 0 0 0 1.5px var(--a),0 0 0 4px var(--halo)}
.pickButton svg{color:var(--dim);transition:transform .5s var(--ease)}
.pickButton[aria-expanded=true] svg{transform:rotate(180deg)}
.pickList{
  min-width:max(anchor-size(width),6rem);max-width:min(24rem,calc(100vw - 2rem));max-height:min(20rem,60dvh);overflow:auto;
  position-area:block-end span-inline-end;position-try-fallbacks:flip-block,flip-inline,flip-block flip-inline;margin-block:.45rem;
  --pool:var(--r);--now:var(--lit)
}
.pickList>button{display:flex;width:100%;justify-content:flex-start;text-align:left;gap:.8rem;padding:.55rem .7rem;animation:rise .4s var(--ease) both}
.pickList>button:active:enabled{transform:none}
.pickList b,.pickList small{display:block}
.pickList b{font-weight:400}
.pickList [aria-selected=true] b{font-weight:700}
.pickList svg{color:var(--at);opacity:0}
.pickList [aria-selected=true] svg{opacity:1}
</style>
