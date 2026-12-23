// Hints in the look of the app. Every title attribute in the page becomes one, so
// templates keep writing plain title="…"; keys in brackets are drawn as key caps.
const wait=420
let box,target=null,text='',timer=0,shownAt=0
const watcher=new MutationObserver(()=>{
  // Vue may write a new title while the hint is open. Take it over as well.
  const next=target?.getAttribute('title')
  if(next){text=next;target.removeAttribute('title');if(box.matches(':popover-open'))fill()}
})
function fill(){
  const keys=target.closest('button')===target&&/^(.+?) \((Ctrl \+ .|Esc|[A-Z0←→+-])\)$/.exec(text)
  box.replaceChildren(keys?keys[1]:text)
  if(keys)for(const key of keys[2].split(' + ')){const cap=document.createElement('kbd');cap.textContent=key;box.append(cap)}
}
// A hint that only repeats what can be read in full is noise.
function plain(el){
  const cut=[el,...el.querySelectorAll('.cut')].some(n=>n.scrollWidth>n.clientWidth+1)
  return !cut&&el.innerText.replace(/\s+/g,'').startsWith(text.replace(/\s+/g,''))
}
function show(){
  if(!target?.isConnected||plain(target))return
  fill()
  box.showPopover()
  const at=target.getBoundingClientRect(),own=box.getBoundingClientRect(),gap=9
  const up=at.top-own.height-gap>6
  const x=Math.max(8,Math.min(document.documentElement.clientWidth-own.width-8,at.left+at.width/2-own.width/2))
  box.style.left=x+'px'
  box.style.top=(up?at.top-own.height-gap:Math.min(innerHeight-own.height-6,at.bottom+gap))+'px'
  box.classList.toggle('below',!up)
}
function hide(){
  clearTimeout(timer)
  if(box.matches(':popover-open')){shownAt=performance.now();box.hidePopover()}
  if(!target)return
  watcher.disconnect()
  if(!target.hasAttribute('title'))target.setAttribute('title',text)
  target=null
}
function take(el,delay){
  if(el===target)return
  hide()
  if(!el||!el.getAttribute('title'))return
  target=el;text=el.getAttribute('title')
  el.removeAttribute('title')
  watcher.observe(el,{attributes:true,attributeFilter:['title']})
  // Moving on to a neighbour shows its hint at once.
  timer=setTimeout(show,performance.now()-shownAt<350?60:delay)
}
export function installTips(){
  box=document.createElement('div')
  box.className='tip float'
  box.popover='manual'
  box.setAttribute('role','tooltip')
  document.body.append(box)
  document.addEventListener('pointerover',e=>{
    if(e.pointerType==='touch')return
    if(target?.contains(e.target)&&!e.target.closest('[title]'))return
    take(e.target.closest?.('[title]'),wait)
  },{passive:true})
  document.addEventListener('pointerleave',hide)
  document.addEventListener('focusin',e=>{if(e.target.matches?.('button[title]:focus-visible'))take(e.target,wait)})
  document.addEventListener('focusout',hide)
  for(const name of ['pointerdown','keydown','wheel','scroll'])document.addEventListener(name,hide,{capture:true,passive:true})
  window.addEventListener('blur',hide)
}
