<script setup>
import {computed,onBeforeUnmount,onMounted,ref,watch} from 'vue'
import {vertex,fragment} from '../lib/falls'
import {crest,water} from '../lib/crest'
import {pace,drawn,screen,phone,layers} from '../lib/native'

const props=defineProps({
  motion:{type:Boolean,default:true},
  tone:String                     // changes with the theme, only used to read the colors again
})
const canvas=ref(null),frame=ref(null),plain=ref(false),dead=ref(false)
const full=computed(()=>!crest.value||crest.value.kind==='full')
let gl,program,at={},pending=0,last=0,clock=11,observer,box={w:1,h:1},edge=0,begun=false
// The opening is timed in seconds since its first frame.
let born=-1
const DRAW=1.25
const live={crest:0,hang:0,calm:1,front:0,rush:0,speed:0,x:0,y:0,force:0,mx:0,my:0,mh:1,mark:0}
const pointer={x:-400,y:-400,force:0}
const drops=[0,1,2].map(()=>({x:0,y:0,at:-9e9}))
// How far down the page the text starts. The big print takes the room above it.
let room=0
function place(){
  const {w,h}=box,tall=h>w*1.1
  // Must agree with .hello in App.vue, which puts the name below.
  if(water.opening==='draw')return {mx:w/2,my:h*.41,mh:Math.min(h*.27,w*.38),mark:1}
  if(!full.value)return {mx:w*.8,my:edge*.62,mh:Math.max(150,edge*.72),mark:tall?.2:.32}
  if(!tall){
    const mh=Math.min(h*.425,w*.275)
    return {mx:w*.755,my:mh+h*.032,mh,mark:w<900?.62:1}
  }
  // On a phone it stands above the heading and shrinks when more is listed below. With
  // hardly any room left it steps back behind the text instead of disappearing.
  const top=skin+44,free=room-top-14
  if(free<130)return {mx:w*.8,my:h*.3,mh:Math.min(h*.2,w*.5),mark:.24}
  const mh=Math.min(free/2,w*.49)
  return {mx:w*.56,my:top+free/2,mh,mark:1}
}
let skin=0
const reduced=matchMedia('(prefers-reduced-motion: reduce)')
const still=()=>!props.motion||reduced.matches
// Work pages let the water run for a moment, then hold the exposure. The open fall
// rests as well once nobody has touched the screen for a while.
const AWAKE=14e3
let settle=0,awake=0,fast=false

// Resolve any CSS color, oklch() included, to numbers the shader can use.
function rgb(value){
  const pad=document.createElement('canvas')
  pad.width=pad.height=1
  const ctx=pad.getContext('2d',{willReadFrequently:true})
  ctx.fillStyle=value
  ctx.fillRect(0,0,1,1)
  return [...ctx.getImageData(0,0,1,1).data].slice(0,3).map(n=>n/255)
}
function colors(){
  if(!gl)return
  const style=getComputedStyle(frame.value)
  gl.uniform3fv(at.deep,rgb(style.backgroundColor))
  gl.uniform3fv(at.flow,rgb(style.color))
  gl.uniform3fv(at.foam,rgb(style.outlineColor))
  // Draw at once: a theme change is captured in this very frame.
  cancelAnimationFrame(pending)
  draw(performance.now())
}
function setup(){
  gl=canvas.value.getContext('webgl',{alpha:true,antialias:false,premultipliedAlpha:true,powerPreference:'low-power'})
  if(!gl)return false
  program=gl.createProgram()
  for(const [kind,text] of [[gl.VERTEX_SHADER,vertex],[gl.FRAGMENT_SHADER,fragment]]){
    const shader=gl.createShader(kind)
    gl.shaderSource(shader,text);gl.compileShader(shader);gl.attachShader(program,shader)
  }
  gl.bindAttribLocation(program,0,'p')
  gl.linkProgram(program)
  if(!gl.getProgramParameter(program,gl.LINK_STATUS)){console.warn('Water shader unavailable',gl.getProgramInfoLog(program));gl=null;return false}
  gl.useProgram(program)
  gl.bindBuffer(gl.ARRAY_BUFFER,gl.createBuffer())
  gl.bufferData(gl.ARRAY_BUFFER,new Float32Array([-1,-1,3,-1,-1,3]),gl.STATIC_DRAW)
  gl.enableVertexAttribArray(0)
  gl.vertexAttribPointer(0,2,gl.FLOAT,false,0,0)
  for(const name of ['size','ratio','crest','hang','calm','front','rush','time','rock','drag','drops[0]','mark','birth','deep','flow','foam'])at[name]=gl.getUniformLocation(program,name)
  return true
}
function measure(){
  if(!frame.value)return
  const {clientWidth:w,clientHeight:h}=frame.value,el=crest.value?.el
  if(!w||!h)return
  box={w,h}
  // Layout positions, since the page may still be travelling in the opening.
  const down=n=>{let y=0;for(let e=n;e;e=e.offsetParent)y+=e.offsetTop;return y}
  const low=el?down(el)+el.offsetHeight:0
  skin=parseFloat(getComputedStyle(document.documentElement).getPropertyValue('--it'))||0
  // Content that is centered or at the end of its grid starts below the top of the section.
  room=full.value&&el?.firstElementChild?down(el.firstElementChild):0
  edge=full.value?h+90:low
  frame.value.style.setProperty('--edge',edge+'px')
  if(!gl)return
  const ratio=Math.min(pace.ratio,window.devicePixelRatio||1),pw=Math.round(w*ratio),ph=Math.round(h*ratio)
  if(canvas.value.width!==pw||canvas.value.height!==ph){
    canvas.value.width=pw;canvas.value.height=ph
    // Resizing clears the bitmap, so draw at once instead of flashing.
    cancelAnimationFrame(pending)
    draw(performance.now())
  }else wake()
}
// Frames are only drawn while something moves.
function wake(){if(gl&&!pending&&!document.hidden)pending=requestAnimationFrame(draw)}
function draw(t){
  pending=0
  const gap=t-last,dt=Math.min(.05,Math.max(0,gap/1000)||.016)
  if(fast)drawn(gap)
  last=t;fast=false
  let moving=0
  const ease=(key,to,speed,scale=1)=>{
    if(still()||!begun&&key!=='front'){live[key]=to;return}
    const value=live[key]+(to-live[key])*(1-Math.exp(-speed*dt)),gap=Math.abs(to-value)/scale
    live[key]=gap<.001?to:value
    moving=Math.max(moving,live[key]===to?0:gap)
  }
  const band=!full.value
  ease('crest',edge,5.2,400)
  ease('hang',band&&crest.value.kind!=='flat'?84:0,6,60)
  ease('calm',band?.24:1,4)
  const drawing=water.opening==='draw'
  if(drawing&&!begun)live.front=-.35
  ease('front',drawing?-.35:water.running?.12+.88*water.front:1.25,water.running?2.2:water.opening?1.9:1.5)
  ease('rush',water.rush?1:0,6)
  // Two time constants: the gap between them is the drag the water feels.
  ease('x',pointer.x,9,100);ease('y',pointer.y,9,100)
  ease('force',pointer.force,4)
  const goal=place()
  // Drawn by the clock, so a slow start of the page cannot rush it.
  if(drawing&&born<0)born=t
  const birth=born<0||still()?1:Math.min(1,(t-born)/1000/DRAW)
  if(birth<1)moving=1
  ease('mx',goal.mx,3.6,200);ease('my',goal.my,3.6,200);ease('mh',goal.mh,3.6,200);ease('mark',goal.mark,4)
  begun=true
  const flowing=!still()&&!!water.opening||!still()&&!layers.length&&!pace.still&&(water.running||t<(band?settle:awake))
  ease('speed',flowing?water.rush?2.6:water.running?1.5:1:0,flowing?3:2.2,10)
  clock+=dt*live.speed
  gl.viewport(0,0,canvas.value.width,canvas.value.height)
  gl.uniform2f(at.size,box.w,box.h)
  gl.uniform1f(at.ratio,canvas.value.width/box.w)
  for(const key of ['crest','hang','calm','front','rush'])gl.uniform1f(at[key],live[key])
  gl.uniform3f(at.rock,live.x,live.y,live.force)
  gl.uniform1f(at.time,clock)
  const pull=(a,b)=>Math.max(-46,Math.min(46,(a-b)*.32))
  gl.uniform2f(at.drag,pull(pointer.x,live.x),pull(pointer.y,live.y))
  gl.uniform3fv(at['drops[0]'],drops.flatMap(o=>{
    const age=(t-o.at)/1000
    if(age<2.5)moving=1
    return [o.x,o.y,Math.max(0,Math.min(9,age))]
  }))
  gl.uniform2f(at.birth,birth,drawing||water.opening?1:0)
  gl.uniform4f(at.mark,live.mx,live.my,live.mh,live.mark)
  gl.drawArrays(gl.TRIANGLES,0,3)
  if(moving||live.speed>.002){fast=true;wake()}
}
function run(ms=1800){settle=performance.now()+ms;awake=performance.now()+AWAKE;wake()}
function move(e){
  if(still()||pace.still||!gl)return
  pointer.x=e.clientX;pointer.y=e.clientY+window.scrollY
  // Jump instead of flying in when the pointer enters the window.
  if(!live.force){live.x=pointer.x;live.y=pointer.y}
  awake=performance.now()+AWAKE
  const inside=pointer.y<edge&&!document.querySelector('dialog[open]')
  // Controls stay calm: the water only yields where nothing covers it.
  pointer.force=inside&&!e.target.closest?.('button,input,label,select,textarea,summary,.segment,.record,.island')?(full.value?1:.6):0
  if(inside&&!full.value)settle=performance.now()+900
  if(full.value||inside||live.force)wake()
}
// While a list moves, every frame belongs to the list.
function scrolled(){settle=0;pointer.force=0}
function lift(e){if(e.pointerType==='touch'){pointer.force=0;wake()}}
function press(e){
  if(still()||pace.still||!gl||!(e.clientY+window.scrollY<edge&&!document.querySelector('dialog[open]')))return
  const drop=drops.reduce((a,b)=>a.at<b.at?a:b)
  Object.assign(drop,{x:e.clientX,y:e.clientY+window.scrollY,at:performance.now()})
  run(2400)
}
function resume(){run()}
function leave(){pointer.force=0;wake()}
function lost(e){dead.value=true;e.preventDefault();cancelAnimationFrame(pending);pending=0;gl=null}
function restored(){dead.value=false;if(setup()){colors();wake()}}

watch(crest,(now,before)=>{
  if(before?.el){observer?.unobserve(before.el);if(before.el.firstElementChild)observer?.unobserve(before.el.firstElementChild)}
  const page=document.querySelector('main')
  if(page)observer?.observe(page)
  if(now?.el){observer?.observe(now.el);if(now.el.firstElementChild)observer?.observe(now.el.firstElementChild)}
  document.documentElement.toggleAttribute('data-full',full.value)
  measure();run()
},{flush:'post'})
watch(()=>[water.front,water.running,water.rush,water.opening,props.motion],()=>run(600))
watch(()=>props.tone,colors,{flush:'post'})
watch(()=>[screen.w,screen.h,pace.ratio],measure,{flush:'post'})
watch(()=>layers.length,n=>n||run(900))
onMounted(()=>{
  document.documentElement.toggleAttribute('data-full',full.value)
  if(!setup())plain.value=true
  // The splash screen of Android goes as soon as something is there to see.
  requestAnimationFrame(()=>requestAnimationFrame(phone.painted))
  observer=new ResizeObserver(measure)
  observer.observe(frame.value)
  const page=document.querySelector('main')
  if(page)observer.observe(page)
  if(crest.value?.el){observer.observe(crest.value.el);if(crest.value.el.firstElementChild)observer.observe(crest.value.el.firstElementChild)}
  measure()
  if(!gl)return
  canvas.value.addEventListener('webglcontextlost',lost)
  canvas.value.addEventListener('webglcontextrestored',restored)
  colors()
  window.addEventListener('pointermove',move,{passive:true})
  window.addEventListener('pointerdown',press,{passive:true})
  document.addEventListener('pointerleave',leave)
  window.addEventListener('pointerup',lift,{passive:true});window.addEventListener('pointercancel',lift,{passive:true})
  window.addEventListener('scroll',scrolled,{passive:true})
  document.addEventListener('visibilitychange',wake)
  window.addEventListener('focus',resume)
})
onBeforeUnmount(()=>{
  cancelAnimationFrame(pending)
  observer?.disconnect()
  document.documentElement.removeAttribute('data-full')
  canvas.value?.removeEventListener('webglcontextlost',lost)
  window.removeEventListener('pointermove',move)
  window.removeEventListener('pointerdown',press)
  document.removeEventListener('pointerleave',leave)
  window.removeEventListener('pointerup',lift);window.removeEventListener('pointercancel',lift)
  window.removeEventListener('scroll',scrolled)
  document.removeEventListener('visibilitychange',wake)
  window.removeEventListener('focus',resume)
  gl?.getExtension('WEBGL_lose_context')?.loseContext()
})
</script>

<template>
  <div ref="frame" class="falls" :class="{full}" aria-hidden="true"><i v-if="plain||dead"/><canvas v-if="!plain" ref="canvas"/></div>
</template>

<style scoped>
/* The three colors are carried by ordinary properties, so any CSS color works. */
.falls{position:absolute;z-index:0;inset:0 0 auto;height:var(--screen);overflow:hidden;contain:strict;pointer-events:none;background-color:var(--deep);background-clip:text;color:var(--flow);outline:0 solid var(--foam)}
.falls.full{height:100%;min-height:var(--screen)}
canvas{position:absolute;inset:0;width:100%;height:100%;display:block}
i{position:absolute;inset:0 0 auto;height:var(--edge);background:linear-gradient(100deg,var(--deep) 40%,var(--flow))}
</style>
