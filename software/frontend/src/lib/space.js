import {reactive,computed,watch} from 'vue'
import {AppWindow,Shapes} from 'lucide-vue-next'
import {kinds} from './fileTypes'

// The first six kinds are shared with the finder. app/storage.py uses the same order.
export const spaceKinds=[...kinds,{id:'app',label:'程序与系统',icon:AppWindow},{id:'other',label:'其他',icon:Shapes}]
export const kindOf=Object.fromEntries(spaceKinds.map((k,i)=>[k.id,{...k,slot:i}]))
export const ages=[[0,'不限时间'],[182,'半年未修改'],[365,'一年未修改'],[1095,'三年未修改']]
// The eight chart hues keep one order, which is what tells neighbours apart for every
// kind of color vision. A theme only decides where the circle starts.
const start={ocean:0,slate:0,amber:1,sunset:1,jade:2,lagoon:2,rose:4,aurora:4}
export const hue=(slot,theme)=>'var(--s'+((slot+(start[theme]||0))%8+1)+')'
export function share(part,whole){
  const p=whole?100*part/whole:0
  return !part?'0%':p<.1?'<0.1%':p>=99.95?'100%':p.toFixed(1)+'%'
}

const blank=()=>({id:'',status:'idle',roots:[],files:0,folders:0,view:null,percent:null})
const noFiles=()=>({files:[],listed:0,total:0,size:0})
export function createSpace({tab,api,act,chooseFolder,notice,close,modal,sync}){
  const space=reactive({data:blank(),drives:[],places:[],node:0,limit:60,from:null,panel:'items',kind:'',days:0,
    large:noFiles(),picks:{},moving:null,stopping:false,loading:false,error:''})
  const picked=computed(()=>Object.values(space.picks))
  let revision=0,fileTicket=0,timer,moveTimer,disposed=false
  function invalidate(){revision++;clearTimeout(timer);space.loading=false}
  async function drives(){try{space.drives=await api('/storage/drives')}catch(e){space.error=e.message}}
  // How the ring should move is decided by the step just taken, see Donut.vue.
  function refresh(delay=0,from=null){
    invalidate()
    if(disposed||tab.value!=='storage')return
    const version=revision
    const fetchNow=async()=>{
      try{
        space.loading=true
        const before=space.data.status
        const data=await api('/storage?'+new URLSearchParams({node:space.node,limit:space.limit}))
        if(version!==revision)return
        space.from=from
        space.data=data
        space.error=''
        if(data.status==='idle'){space.node=0;space.picks={};await drives();return}
        if(data.status==='running')refresh(650)
        else{
          space.stopping=false
          if(before!=='complete'&&before!==data.status||!space.places.length)api('/storage/places?job='+data.id).then(p=>{if(space.data.id===data.id)space.places=p}).catch(()=>{})
          if(before==='running'&&space.panel==='files')files()
        }
      }catch(e){if(version===revision)space.error=e.message}
      finally{if(version===revision)space.loading=false}
    }
    if(delay)timer=setTimeout(fetchNow,delay)
    else return fetchNow()
  }
  async function files(more=false){
    const ticket=++fileTicket,id=space.data.id
    if(!id)return
    const params=new URLSearchParams({job:id,node:space.node,kind:space.kind,days:space.days,offset:more?space.large.files.length:0,limit:50})
    try{
      const data=await api('/storage/files?'+params)
      if(ticket!==fileTicket)return
      if(more)data.files=space.large.files.concat(data.files)
      space.large=data
    }catch(e){if(ticket===fileTicket)notice(e.message,true)}
  }
  function start(input){
    return act(async()=>{
      const opts=typeof input==='function'?await input():input
      if(!opts)return
      invalidate()
      try{
        await api('/storage/start',opts)
        if(modal.value?.kind==='spacePath')close()
        Object.assign(space,{node:0,limit:60,panel:'items',kind:'',days:0,places:[],picks:{},stopping:false,error:'',large:noFiles(),from:null,
          data:{...blank(),status:'running',all:!!opts.all,roots:opts.roots||[]}})
        window.scrollTo({top:0,behavior:'instant'})
      }finally{refresh()}
    })
  }
  const pick=()=>start(async()=>{const path=await chooseFolder();return path&&{roots:[path]}})
  function paste(text){
    const roots=[...new Set(text.split(/\r?\n/).map(x=>x.trim().replace(/^"|"$/g,'')).filter(Boolean))]
    if(!roots.length||roots.length>20||roots.some(x=>!/^[a-z]:([\\/]|$)/i.test(x)))return notice('请填写本机磁盘或文件夹的完整路径，每行一个，最多 20 个。',true)
    return start({roots:roots.map(x=>x.length===2?x+'\\':x)})
  }
  const repeat=()=>start(space.data.all?{all:true}:{roots:[...space.data.roots]})
  function cancel(){
    return act(async()=>{await api('/storage/'+encodeURIComponent(space.data.id)+'/cancel',{});space.stopping=true;refresh()})
  }
  function reset(){
    invalidate();fileTicket++
    Object.assign(space,{data:blank(),places:[],node:0,limit:60,panel:'items',kind:'',days:0,picks:{},large:noFiles(),stopping:false,error:'',from:null})
  }
  const clear=()=>act(async()=>{await api('/storage/clear',{});reset();await drives()})
  async function go(node){
    if(node==null||node===space.node&&space.data.view?.node===node)return
    const crumbs=space.data.view?.crumbs||[],up=crumbs.findIndex(c=>c.node===node)
    // Going up, the ring folds back into the part it came from.
    const from=up>=0?{out:'d'+crumbs[up+1]?.node}:{into:'d'+node}
    space.node=node;space.limit=60
    await Promise.all([refresh(0,from),space.panel==='files'&&files()])
  }
  const more=()=>{space.limit=Math.min(5000,space.limit*3);return refresh()}
  function show(panel,kind=space.kind){
    space.panel=panel;space.kind=kind
    if(panel==='files')files()
  }
  const reveal=id=>act(()=>api('/storage/reveal',{job:space.data.id,id}))
  function toggle(file){
    if(space.picks[file.id])delete space.picks[file.id]
    else if(picked.value.length>=200)notice('一次最多移动 200 个文件。',true)
    else space.picks[file.id]={id:file.id,name:file.name,path:file.path,size:file.size}
  }
  async function follow(){
    clearTimeout(moveTimer)
    try{
      const state=await api('/storage/move')
      if(state.status==='running'){space.moving=state;moveTimer=setTimeout(follow,220);return}
      space.moving=null
      if(state.status==='idle')return
      await sync()
      for(const r of state.results)if(r.ok)delete space.picks[r.id]
      const done=state.results.filter(r=>r.ok),failed=state.results.find(r=>!r.ok)
      if(space.panel==='files')files()
      const ids=new Set(done.map(r=>r.entry)),tail=state.status==='cancelled'?'，其余已停止':''
      if(failed)notice('已移到回收站 '+done.length+' 个，'+(state.count-done.length)+' 个未移动。'+failed.error,true)
      else notice('已移到回收站 '+done.length+' 个文件'+tail+'，彻底删除后释放空间',false,true,ids)
    }catch(e){space.moving=null;notice(e.message,true)}
  }
  function move(){
    return act(async()=>{
      const state=await api('/storage/move',{job:space.data.id,ids:picked.value.map(f=>f.id),confirm:'移到回收站'})
      close();space.moving=state;follow()
    })
  }
  const stopMoving=()=>api('/storage/move/stop',{}).catch(e=>notice(e.message,true))
  // After an undo the same rows are ordinary files again.
  function reload(){if(tab.value==='storage'&&space.panel==='files'&&space.data.id)files()}
  function dispose(){disposed=true;invalidate();clearTimeout(moveTimer)}
  watch(tab,()=>refresh(),{flush:'sync'})
  return Object.assign(space,{picked,start,pick,paste,repeat,cancel,clear,reset,go,more,show,files,reveal,toggle,move,stopMoving,reload,refresh,dispose})
}
