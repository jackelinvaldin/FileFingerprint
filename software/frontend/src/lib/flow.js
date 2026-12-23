// Everything here moves like water: a highlight that pours from one item to the next,
// wheel scrolling that glides to rest, and buttons that fill from the pointer's edge.
const reduced=matchMedia('(prefers-reduced-motion: reduce)')
const calm=()=>reduced.matches||document.documentElement.classList.contains('still')

// One highlight per list. Its leading edge runs ahead and the trailing edge follows,
// so it stretches on the way and can change direction at any moment.
class Pool{
  constructor(host,kind){
    this.host=host
    this.el=document.createElement('i')
    this.el.className='pool '+kind
    this.el.setAttribute('aria-hidden','true')
    host.append(this.el)
    this.at=null;this.target=null;this.frame=0
    this.step=this.step.bind(this)
  }
  // Offsets ignore transforms, so rows may still be arriving.
  box(item){
    let l=0,t=0,el=item
    while(el&&el!==this.host){l+=el.offsetLeft;t+=el.offsetTop;el=el.offsetParent}
    return [l,t,l+item.offsetWidth,t+item.offsetHeight]
  }
  to(item,from){
    if(!item?.isConnected){this.target=null;this.show(false);return}
    const goal=this.box(item),shown=this.el.classList.contains('on'),same=item===this.target
    if(!goal[2])return
    if(!this.at||calm()||same&&!this.frame)this.at=[...goal]
    else if(!shown)this.at=[...goal]
    // Coming from outside, the highlight opens at the edge the pointer crossed.
    if(!shown&&from!=null&&!calm()){const y=Math.max(goal[1],Math.min(goal[3],from));this.at=[goal[0],y,goal[2],y]}
    this.goal=goal;this.target=item
    this.show(true)
    this.paint()
    if(!this.frame&&this.at.some((v,i)=>v!==goal[i])){this.last=performance.now();this.frame=requestAnimationFrame(this.step)}
  }
  show(on){if(on!==this.el.classList.contains('on'))this.el.classList.toggle('on',on)}
  step(now){
    this.frame=0
    const dt=Math.min(.04,Math.max(.001,(now-this.last)/1000));this.last=now
    let moving=false
    for(const axis of [0,1]){
      const a=axis,b=axis+2,forward=this.goal[a]+this.goal[b]>this.at[a]+this.at[b]
      for(const i of [a,b]){
        const gap=this.goal[i]-this.at[i]
        if(Math.abs(gap)<.3){this.at[i]=this.goal[i];continue}
        this.at[i]+=gap*(1-Math.exp(-dt*((i===b)===forward?23:11.5)))
        moving=true
      }
    }
    this.paint()
    if(moving)this.frame=requestAnimationFrame(this.step)
  }
  paint(){
    const [l,t,r,b]=this.at,style=this.el.style
    style.transform=`translate(${l}px,${t}px)`
    style.width=Math.max(0,r-l)+'px';style.height=Math.max(0,b-t)+'px'
  }
  remove(){cancelAnimationFrame(this.frame);this.el.remove()}
}
// v-flow="{hover:'.row',current:'.row.open'}"
const lists=new WeakMap()
export const vFlow={
  mounted(host,{value:{hover,current}}){
    host.classList.add('flowing')
    const over=hover&&new Pool(host,'over'),now=current&&new Pool(host,'now')
    let pointed=null
    const find=()=>current?host.querySelector(current):null
    const place=()=>{
      const chosen=find()
      now?.to(chosen)
      if(pointed&&(!pointed.isConnected||pointed===chosen))over?.to(pointed=null)
      else if(pointed)over?.to(pointed)
    }
    const enter=e=>{
      if(e.pointerType==='touch')return
      const item=e.target.closest(hover)
      if(!item||!host.contains(item)||item===pointed)return
      if(item.disabled||item===find()){pointed=null;over.to(null);return}
      const box=host.getBoundingClientRect()
      pointed=item
      over.to(item,e.clientY-box.top-host.clientTop+host.scrollTop)
    }
    const leave=()=>{pointed=null;over.to(null)}
    if(over){host.addEventListener('pointerover',enter);host.addEventListener('pointerleave',leave)}
    const size=new ResizeObserver(place)
    size.observe(host)
    // The highlights live inside the list; their own changes must not wake this again.
    const own=n=>n===over?.el||n===now?.el
    const change=new MutationObserver(list=>{if(list.some(m=>!own(m.target)&&(m.type!=='childList'||[...m.addedNodes,...m.removedNodes].some(n=>!own(n)))))place()})
    change.observe(host,{subtree:true,childList:true,attributes:true,attributeFilter:['class','aria-pressed','aria-current','aria-selected']})
    place()
    lists.set(host,()=>{
      size.disconnect();change.disconnect();over?.remove();now?.remove()
      host.removeEventListener('pointerover',enter);host.removeEventListener('pointerleave',leave)
    })
  },
  beforeUnmount(host){lists.get(host)?.();lists.delete(host)}
}

// A mouse wheel jumps in notches. Turn every notch into a target and glide there.
// Touchpads already scroll smoothly and keep the browser's own handling.
const glides=new Map()
let running=0,before=0
function scroller(el,down){
  for(;el&&el!==document.body&&el!==document.documentElement;el=el.parentElement){
    if(el.scrollHeight<=el.clientHeight+1)continue
    const style=getComputedStyle(el)
    if(!/auto|scroll/.test(style.overflowY))continue
    const room=down?el.scrollHeight-el.clientHeight-el.scrollTop>1:el.scrollTop>0
    if(room)return el
    if(style.overscrollBehaviorY!=='auto'||el.closest('dialog'))return null
  }
  return document.querySelector('dialog[open]')?null:document.scrollingElement
}
// One notch is 120 units, divided by the display scale in some WebView2 versions.
const whole=n=>Math.abs(n/120-Math.round(n/120))<.02&&Math.round(n/120)!==0
const notched=n=>whole(n)||whole(n*devicePixelRatio)
function wheel(e){
  if(e.defaultPrevented||e.ctrlKey||e.shiftKey||e.deltaMode||!e.deltaY||e.deltaX||!notched(e.wheelDeltaY)||calm())return
  const el=scroller(e.target,e.deltaY>0)
  if(!el)return
  e.preventDefault()
  const most=el.scrollHeight-el.clientHeight,known=glides.get(el),at=known?.at??el.scrollTop
  glides.set(el,{at,to:Math.max(0,Math.min(most,(known?.to??at)+e.deltaY))})
  if(!running){before=performance.now();running=requestAnimationFrame(glide)}
}
function glide(now){
  const dt=Math.min(.04,Math.max(.001,(now-before)/1000));before=now
  for(const [el,state] of glides){
    // Someone else moved the page: a scrollbar, the keyboard, a new view.
    if(!el.isConnected||state.set!==undefined&&Math.abs(el.scrollTop-state.set)>2){glides.delete(el);continue}
    state.at+=(state.to-state.at)*(1-Math.exp(-dt*10.5))
    if(Math.abs(state.to-state.at)<.4)state.at=state.to
    el.scrollTop=state.at
    state.set=el.scrollTop
    if(state.at===state.to)glides.delete(el)
  }
  running=glides.size?requestAnimationFrame(glide):0
}
// Tells a button where the pointer came in or went out; the fill starts and ends there.
function edge(e){
  const button=e.target.closest?.('button,summary')
  if(!button||button.contains(e.relatedTarget))return
  const box=button.getBoundingClientRect()
  button.style.setProperty('--hx',e.clientX-box.left+'px')
  button.style.setProperty('--hy',e.clientY-box.top+'px')
}
export function installFlow(app){
  app.directive('flow',vFlow)
  window.addEventListener('wheel',wheel,{passive:false})
  document.addEventListener('pointerover',edge,{passive:true})
  document.addEventListener('pointerout',edge,{passive:true})
}
