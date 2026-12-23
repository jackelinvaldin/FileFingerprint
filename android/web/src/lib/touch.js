// Gestures of the hand: sheets are pulled down, pairs are swiped, a long press explains.
import {dismiss,haptic} from './native'
const calm=()=>document.documentElement.classList.contains('still')||matchMedia('(prefers-reduced-motion: reduce)').matches

// A sheet follows the finger from its heading and leaves when it is let go far or fast enough.
let pull=null
function down(e){
  if(e.button||e.target.closest('button,input,label'))return
  const head=e.target.closest('.dialog-head'),box=head?.closest('dialog')
  if(!box?.open)return
  pull={box,id:e.pointerId,y:e.clientY,at:e.clientY,time:e.timeStamp,speed:0}
}
function move(e){
  if(pull?.id!==e.pointerId)return
  const dt=e.timeStamp-pull.time
  if(dt>0)pull.speed=.6*pull.speed+.4*(e.clientY-pull.at)/dt
  pull.at=e.clientY;pull.time=e.timeStamp
  pull.box.style.animation='none';pull.box.style.transition='none'
  pull.box.style.transform=`translateY(${Math.max(0,e.clientY-pull.y)}px)`
}
function up(e){
  if(pull?.id!==e.pointerId)return
  const {box,y,at,speed}=pull,far=at-y
  pull=null
  if(!box.style.transform)return
  box.style.transition=''
  if(e.type==='pointerup'&&(far>box.offsetHeight*.32||far>30&&speed>.55)){
    // A busy dialog refuses to close and slides back.
    dismiss(box,'pull')
    requestAnimationFrame(()=>{box.style.transform='';box.style.animation=box.open?'none':''})
  }else requestAnimationFrame(()=>box.style.transform='')
}
document.addEventListener('close',e=>{if(e.target.style)e.target.style.animation=''},true)

// v-swipe="n=>..." with -1 for the previous and 1 for the next. The content follows a little.
export const vSwipe={
  mounted(el,{value}){
    el.swipe=value
    el.style.touchAction='pan-y'
    let start=null
    el.addEventListener('pointerdown',e=>{start=e.isPrimary&&!e.target.closest('input')?{x:e.clientX,y:e.clientY,t:e.timeStamp,go:false}:null},{passive:true})
    el.addEventListener('pointermove',e=>{
      if(!start||!e.isPrimary)return
      const x=e.clientX-start.x
      if(!start.go&&Math.abs(x)<14)return
      start.go=true
      el.style.transition='none';el.style.transform=`translateX(${x*.45}px)`
    },{passive:true})
    const end=e=>{
      if(!start?.go){start=null;return}
      const x=e.clientX-start.x,fast=Math.abs(x)/(e.timeStamp-start.t)>.5
      start=null
      el.style.transition=calm()?'':'transform .3s var(--ease)';el.style.transform=''
      if(e.type==='pointerup'&&(Math.abs(x)>el.offsetWidth*.22||fast&&Math.abs(x)>34)){haptic('tick');el.swipe(x>0?-1:1)}
      // The press that ends a swipe is not a tap on the picture.
      el.addEventListener('click',stop,{capture:true,once:true})
      setTimeout(()=>el.removeEventListener('click',stop,true),60)
    }
    const stop=e=>{e.preventDefault();e.stopPropagation()}
    el.addEventListener('pointerup',end);el.addEventListener('pointercancel',end)
  },
  updated(el,{value}){el.swipe=value}
}

// Names and paths that are cut off show in full while a finger rests on them.
let box,timer
// Older versions of the WebView have no popovers. They simply show no hints.
function hide(){clearTimeout(timer);if(box.showPopover&&box.matches(':popover-open'))box.hidePopover()}
function hold(e){
  const el=e.target.closest?.('[title]')
  if(e.target.closest?.('input:not([type=checkbox],[type=range]),textarea'))return
  e.preventDefault()
  const text=el?.getAttribute('title')?.replace(/ \([^()]{1,10}\)$/,'')
  if(!text||!box.showPopover)return
  hide()
  box.textContent=text
  box.showPopover()
  haptic('hold')
  const at=el.getBoundingClientRect(),own=box.getBoundingClientRect()
  box.style.left=Math.max(8,Math.min(innerWidth-own.width-8,at.left+at.width/2-own.width/2))+'px'
  box.style.top=(at.top-own.height-10>40?at.top-own.height-10:at.bottom+10)+'px'
  timer=setTimeout(hide,3200)
}
export function installTouch(app){
  app.directive('swipe',vSwipe)
  box=document.createElement('div')
  box.className='tip float';box.popover='manual';box.setAttribute('role','tooltip')
  if(box.showPopover)document.body.append(box)
  document.addEventListener('contextmenu',hold)
  for(const name of ['pointerdown','scroll'])document.addEventListener(name,()=>hide(),{capture:true,passive:true})
  document.addEventListener('pointerdown',down,{passive:true})
  document.addEventListener('pointermove',move,{passive:true})
  document.addEventListener('pointerup',up,{passive:true})
  document.addEventListener('pointercancel',up,{passive:true})
}
