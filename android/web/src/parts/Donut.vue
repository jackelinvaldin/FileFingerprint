<script setup>
import {computed,onBeforeUnmount,ref,shallowRef,watch} from 'vue'
// A ring of shares. Opening a folder unfolds its slice into the whole ring; going back
// folds the ring into that slice again. The list beside it carries the same data as text.
const props=defineProps({
  slices:{type:Array,required:true},   // {id, value, color, open?}
  total:{type:Number,required:true},
  from:{type:Object,default:null},     // {into: id} or {out: id}
  scene:{type:String,required:true},   // changes when the ring shows something else
  hot:{type:String,default:''},
  still:Boolean,
  label:{type:String,required:true}
})
const emit=defineEmits(['hot','open'])
const TAU=Math.PI*2,R=188,r=120,soft=5,gap=1.6
const parts=shallowRef([])
let frame=0,last=''
const calm=()=>props.still||matchMedia('(prefers-reduced-motion: reduce)').matches||document.hidden
const goal=computed(()=>{
  let at=0
  return props.slices.filter(s=>s.value>0).map(s=>{const a=at;at+=TAU*s.value/(props.total||1);return {...s,a,b:Math.min(TAU,at)}})
})
function play(list,done,ms=820){
  cancelAnimationFrame(frame)
  if(calm()){parts.value=done;return}
  const begin=performance.now()
  const step=now=>{
    const t=Math.min(1,(now-begin)/ms),k=t<1?1-Math.pow(1-t,4):1
    if(t>=1){parts.value=done;return}
    parts.value=list.map(p=>({...p,a:p.a0+(p.a-p.a0)*k,b:p.b0+(p.b-p.b0)*k,o:p.o0==null?1:p.o0+(p.o-p.o0)*Math.min(1,t*2.4)}))
    frame=requestAnimationFrame(step)
  }
  parts.value=list.map(p=>({...p,a:p.a0,b:p.b0,o:p.o0??1}))
  frame=requestAnimationFrame(step)
}
watch(goal,next=>{
  const now=parts.value.filter(p=>!p.ghost),changed=props.scene!==last,move=props.from
  last=props.scene
  const side=(p,edge)=>p.b<=edge.a+1e-6?0:TAU
  if(changed&&move?.into){
    const door=now.find(p=>p.id===move.into)
    if(door){
      const map=x=>door.a+x*(door.b-door.a)/TAU
      return play([
        ...now.filter(p=>p!==door).map(p=>({...p,key:'old'+p.id,ghost:true,a0:p.a,b0:p.b,a:side(p,door),b:side(p,door)})),
        {...door,key:'door',ghost:true,a0:door.a,b0:door.b,a:0,b:TAU},
        ...next.map(p=>({...p,a0:map(p.a),b0:map(p.b),o0:0,o:1}))
      ],next)
    }
  }
  if(changed&&move?.out){
    const door=next.find(p=>p.id===move.out)
    if(door){
      const map=x=>door.a+x*(door.b-door.a)/TAU
      return play([
        ...next.map(p=>p===door?{...p,a0:0,b0:TAU}:{...p,a0:side(p,door),b0:side(p,door)}),
        ...now.map(p=>({...p,key:'old'+p.id,ghost:true,a0:p.a,b0:p.b,a:map(p.a),b:map(p.b),o0:1,o:0}))
      ],next)
    }
  }
  if(changed)return play(next.map(p=>({...p,a0:0,b0:0})),next,1000)
  const old=new Map(now.map(p=>[p.id,p])),ids=new Set(next.map(p=>p.id))
  play([
    ...next.map((p,i)=>{const o=old.get(p.id),at=o?0:i?old.get(next[i-1].id)?.b??p.a:0;return {...p,a0:o?.a??at,b0:o?.b??at}}),
    ...now.filter(p=>!ids.has(p.id)).map(p=>({...p,key:'old'+p.id,ghost:true,a0:p.a,b0:p.b,a:p.b,b:p.b}))
  ],next)
},{immediate:true})
const at=(radius,angle)=>(200+radius*Math.sin(angle)).toFixed(2)+' '+(200-radius*Math.cos(angle)).toFixed(2)
// Corners are rounded by an outline of the same color, so the shape is drawn that much smaller.
function shape(p){
  const span=p.b-p.a
  if(span<=1e-4)return ''
  const half=soft/2
  if(span>=TAU-1e-3)return `M${at(R,0)}A${R} ${R} 0 1 1 ${at(R,TAU-.0001)}ZM${at(r,0)}A${r} ${r} 0 1 0 ${at(r,TAU-.0001)}Z`
  const O=R-half,I=r+half,mid=(p.a+p.b)/2
  const oa=Math.min(mid,p.a+(half+gap)/O),ob=Math.max(mid,p.b-(half+gap)/O),ia=Math.min(mid,p.a+(half+gap)/I),ib=Math.max(mid,p.b-(half+gap)/I)
  return `M${at(O,oa)}A${O} ${O} 0 ${ob-oa>Math.PI?1:0} 1 ${at(O,ob)}L${at(I,ib)}A${I} ${I} 0 ${ib-ia>Math.PI?1:0} 0 ${at(I,ia)}Z`
}
// Parts that lead nowhere only show their share in the middle.
const tap=p=>p.open?emit('open',p.id):emit('hot',props.hot===p.id?'':p.id)
const thin=p=>(p.b-p.a)*r<soft+gap*2
const lift=p=>props.hot===p.id&&!p.ghost?`translate(${(7*Math.sin((p.a+p.b)/2)).toFixed(1)}px,${(-7*Math.cos((p.a+p.b)/2)).toFixed(1)}px)`:''
onBeforeUnmount(()=>cancelAnimationFrame(frame))
</script>

<template>
  <figure class="donut">
    <svg viewBox="0 0 400 400" role="img" :aria-label="label">
      <circle cx="200" cy="200" :r="(R+r)/2" class="bed" :stroke-width="R-r"/>
      <path v-for="p in parts" :key="p.key||p.id" :d="shape(p)" :style="{fill:p.color,stroke:p.color,strokeWidth:thin(p)?.6:p.b-p.a>=TAU-1e-3?0:soft,opacity:(p.o??1)*(hot&&hot!==p.id&&!p.ghost?.32:1),transform:lift(p)}" :class="{open:p.open}" fill-rule="evenodd"
        @click="!p.ghost&&tap(p)"/>
    </svg>
    <figcaption><slot/></figcaption>
  </figure>
</template>

<style scoped>
.donut{position:relative;display:grid;container-type:inline-size}
svg{width:100%;height:auto;overflow:visible;display:block}
.bed{fill:none;stroke:color-mix(in oklab,var(--ink) 5%,transparent)}
path{stroke-linejoin:round;transition:transform .5s var(--spring),opacity .25s}
path.open{cursor:pointer}
figcaption{position:absolute;inset:21%;display:grid;place-content:center;justify-items:center;text-align:center;pointer-events:none}
</style>
