import {reactive,watch} from 'vue'
import {kinds} from './fileTypes'

const firstPage=()=>({id:null,status:'idle',roots:[],total:0,matched:0,skipped:0,files:[],page:1,limit:50})
export function createFinder({tab,api,act,chooseFolder,notice,close,modal}){
  const finder=reactive({data:firstPage(),query:'',type:'',page:1,updating:false,stopping:false,error:''})
  let revision=0, timer, disposed=false
  function invalidate(){
    revision++
    clearTimeout(timer)
    finder.updating=false
  }
  function refresh(delay=0){
    invalidate()
    if(disposed||tab.value!=='finder')return
    const version=revision
    timer=setTimeout(async()=>{
      const extensions=kinds.find(t=>t.id===finder.type)?.types.join(',')||''
      const params=new URLSearchParams({q:finder.query.trim(),extensions,page:finder.page,limit:50})
      try{
        finder.updating=true
        const data=await api('/finder?'+params)
        if(version!==revision)return
        finder.data=data
        finder.page=data.page
        finder.error=''
        if(data.status==='running')refresh(700)
        else finder.stopping=false
      }catch(e){
        if(version===revision)finder.error=e.message
      }finally{if(version===revision)finder.updating=false}
    },delay)
  }
  function start(input){
    return act(async()=>{
      const opts=typeof input==='function'?await input():input
      if(!opts)return
      invalidate()
      try{
        await api('/finder/start',opts)
        if(modal.value?.kind==='findPath')close()
        finder.page=1
        finder.stopping=false
        finder.error=''
        finder.data={...firstPage(),status:'running',all:!!opts.all,roots:opts.roots||[]}
        window.scrollTo({top:0,behavior:'instant'})
      }finally{refresh()}
    })
  }
  function pick(){
    return start(async()=>{
      const path=await chooseFolder()
      if(path)return {roots:[path]}
    })
  }
  function paste(text){
    const roots=[...new Set(text.split(/\r?\n/).map(x=>x.trim().replace(/^"|"$/g,'')).filter(Boolean))]
    if(!roots.length||roots.length>20||roots.some(x=>!/^[a-z]:[\\/]/i.test(x))){
      return notice('请填写本机文件夹的完整路径，每行一个，最多 20 个。',true)
    }
    return start({roots})
  }
  function cancel(){
    return act(async()=>{
      invalidate()
      try{
        await api('/finder/'+encodeURIComponent(finder.data.id)+'/cancel',{})
        finder.stopping=true
      }finally{refresh()}
    })
  }
  function reset(){
    Object.assign(finder,{data:firstPage(),query:'',type:'',page:1,stopping:false,error:''})
    invalidate()
  }
  function clear(){
    return act(async()=>{
      await api('/finder/clear',{})
      reset()
    })
  }
  function reveal(file){
    return act(()=>api('/finder/files/'+encodeURIComponent(file.id)+'/reveal',{}))
  }
  function page(n){
    finder.page=n
    refresh()
    window.scrollTo({top:0,behavior:'instant'})
  }
  function dispose(){disposed=true;invalidate()}
  watch(tab,()=>refresh(),{flush:'sync'})
  watch([()=>finder.query,()=>finder.type],()=>{
    finder.page=1
    if(finder.data.status!=='idle')refresh(180)
  },{flush:'sync'})
  return Object.assign(finder,{start,pick,paste,cancel,clear,reset,refresh,reveal,pageTo:page,dispose})
}
