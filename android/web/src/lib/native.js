// The way to the Android side. Requests go through one object and come back as calls of
// fpDone; what the phone reports by itself arrives in fpEvent.
import {reactive} from 'vue'
const app=window.fpNative
const root=document.documentElement
const waiting=new Map(),heard=new Map()
let last=0
window.fpDone=(id,status,text)=>{
  const call=waiting.get(id)
  if(!call)return
  waiting.delete(id)
  let data
  try{data=JSON.parse(text)}catch{data={detail:'本机服务未能完成操作，请查看记录后重试。'};status=500}
  if(status===200)call.done(data)
  else call.fail(Object.assign(new Error(typeof data.detail==='string'?data.detail:'输入有误，请检查路径、数量和参数范围。'),{httpStatus:status}))
}
export const api=(url,body)=>new Promise((done,fail)=>{
  waiting.set(++last,{done,fail})
  app.call(last,url,body===undefined?null:JSON.stringify(body))
})
export const on=(name,fn)=>{
  if(!heard.has(name))heard.set(name,new Set())
  heard.get(name).add(fn)
  return ()=>heard.get(name).delete(fn)
}
window.fpEvent=(name,data)=>heard.get(name)?.forEach(fn=>fn(data))
const fit=css=>css&&css.split(';').forEach(v=>root.style.setProperty(...v.split(':')))
on('insets',({css})=>fit(css))
fit(app.insets())

export const feel={on:true}
export const haptic=kind=>{if(feel.on)app.haptic(kind)}
export const phone={
  access:()=>app.access(),notices:()=>app.notices(),settings:what=>app.settings(what),copy:text=>app.copy(text),
  icons:dark=>app.icons(dark),back:own=>app.back(own),painted:()=>app.painted(),task:()=>app.task()
}

// The size of the window without the keyboard. The keyboard must not move the page behind a dialog.
export const screen=reactive({w:innerWidth,h:innerHeight,keys:false})
function measure(){
  const w=innerWidth,h=innerHeight
  if(w!==screen.w||h>screen.h||!/^(input|textarea)$/i.test(document.activeElement?.tagName||''))Object.assign(screen,{w,h})
  screen.keys=h<screen.h-120
  root.style.setProperty('--screen',screen.h+'px')
  root.toggleAttribute('data-keys',screen.keys)
}
window.addEventListener('resize',measure,{passive:true})
measure()

// Phones differ a lot. A strong one gets real glass and finer water; one that cannot keep
// up falls back for the rest of the session, see drawn() below.
export const pace=reactive({still:false,rich:(navigator.deviceMemory||4)>=6&&navigator.hardwareConcurrency>=8,ratio:1.25})
if(pace.rich)pace.ratio=1.5
root.toggleAttribute('data-rich',pace.rich)
let slow=0,seen=0,spent=0
// Called with the time between two frames of the water, in milliseconds.
export function drawn(ms){
  if(ms>900)return
  seen++;spent+=ms
  if(ms>24)slow++
  // Frames beyond a tenth of a second are clear after a few of them.
  if(seen<(spent/seen>90?6:40))return
  if(slow>seen*.4){
    if(pace.ratio<=.7)pace.still=true
    pace.ratio=Math.max(.7,spent/seen>60?.7:pace.ratio*.75)
    if(pace.rich){pace.rich=false;root.removeAttribute('data-rich')}
  }
  seen=slow=spent=0
}


// Every open dialog, the newest last. The back gesture closes them one by one.
export const layers=reactive([])
const showModal=HTMLDialogElement.prototype.showModal
HTMLDialogElement.prototype.showModal=function(){
  if(this.open)return
  showModal.call(this)
  // The first field would bring up the keyboard; a sheet opens calmly instead.
  if(!this.querySelector('[data-initial]')&&/^(input|textarea)$/i.test(document.activeElement?.tagName||''))document.activeElement.blur()
  layers.push(this)
}
document.addEventListener('close',e=>{
  const at=layers.indexOf(e.target)
  if(at>=0)layers.splice(at,1)
},true)
export function dismiss(dialog=layers.at(-1),by='back'){
  if(!dialog)return
  if(dialog.dispatchEvent(Object.assign(new Event('cancel',{cancelable:true}),{by})))dialog.close()
}
