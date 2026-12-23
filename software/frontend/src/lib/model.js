import {installFeedback} from './feedback'
import {extensionsOf,splitTypes} from './fileTypes'
import {createFinder} from './finder'
import {createSpace} from './space'
import {mark} from './point'
import {ref,computed,reactive,nextTick,watch,inject} from 'vue'

export const useWorkspace=()=>inject('workspace')
export const isImage=name=>/\.(jpe?g|png|bmp|webp|tiff?|gif)$/i.test(name)
export const lines=text=>text.split(/\r?\n/).filter(Boolean)

export const statusName={running:'扫描中',complete:'已完成',cancelled:'已取消',failed:'失败',interrupted:'已中断',recycled:'旧版已移至系统回收站',isolated:'已移到回收站',restored:'已还原',renamed:'已改名还原',purged:'已彻底删除',original:'原位置',prepared:'待核对',review:'需核查',rejected:'已拒绝',skipped:'已跳过'}
export const stageName={enumerate:'正在查找文件',hash:'正在计算文件指纹',verify:'正在逐字节核验',images:'正在识别相似图片',ai_load:'正在加载本机 AI 模型',ai_extract:'正在提取图片特征',ai_match:'正在比对画面内容',save:'正在保存结果',complete:'扫描完成',cancelled:'已取消',failed:'执行失败'}
export const isAi=t=>t?.config?.mode==='ai'
export const stageFor=t=>isAi(t)&&t.stats.stage==='enumerate'?'正在查找图片':stageName[t.stats.stage]||'正在准备扫描'
export const modeFor=t=>isAi(t)?'AI 图片扫描':'常规扫描'
export const scanNote=t=>t.status!=='complete'?statusName[t.status]:isAi(t)?fmt(t.stats.ai_pairs)+' 对推荐':fmt(t.stats.groups)+' 组重复'
export const kindName={bin:'移到回收站',recycle:'旧版移至系统回收站',isolate:'旧版移入',restore:'还原文件',purge:'彻底删除',plan:'清理计划'}
export const fmt=n=>(n||0).toLocaleString('zh-CN')
export function size(n=0){
  if(!n)return '0 B'
  const i=Math.min(Math.floor(Math.log(n)/Math.log(1024)),5)
  return Number((n/1024**i).toFixed(i?2:0))+' '+['B','KB','MB','GB','TB','PB'][i]
}
export const stamp=ns=>new Date(Number(ns)/1e6).toLocaleString('zh-CN',{hour12:false})
export const time=t=>t?.replace('T',' ')
export const filename=p=>p.split(/[\\/]/).filter(Boolean).pop()
export const titleFor=t=>filename(t.config.roots[0])+(t.config.roots.length>1?' 等 '+t.config.roots.length+' 个文件夹':'')
export const available=f=>['restored','original'].includes(f.availability)
export function positionOf(path,roots){
  const base=roots.find(r=>path.toLowerCase().startsWith(r.toLowerCase()+'\\'))
  if(!base)return path
  return (roots.length>1?filename(base)+'\\':'')+path.slice(base.length+1)
}
export const sum=items=>items.reduce((n,f)=>n+f.size,0)
export const configDefault=()=>({excludes:'',min:0,unit:1024,types:[],extensions:'',images:true,strategy:'prefilter',distance:6})
// The server writes the saved look on the root element, see app/look.py. Starting from it
// keeps the first frame in the right colors.
const first=document.documentElement
export function workspace(){
  const tab=ref('scan'), mode=ref('exact'), logMode=ref('tasks'), busy=ref(false), ready=ref(false), fatal=ref('')
  const session=ref({}), display=reactive({scale:+first.dataset.scale||100,motion:!first.classList.contains('still'),sound:true,fireworks:true,theme:first.dataset.theme||'ocean',mode:first.dataset.look||'auto'}), modal=ref(null), dialog=ref(null), msg=ref(null)
  const tasks=ref([]), current=ref(null), groups=ref([]), errors=ref([]), bin=ref([]),progress=ref(0), ops=ref([])
  const roots=ref([]), paste=ref(''), config=reactive(configDefault()), draft=reactive(configDefault())
  const settingsActive=computed(()=>!!(config.excludes||config.min||config.types.length||config.extensions||config.strategy==='full'||config.distance!==6))
  const picks=ref({}), plan=ref(null), rename=ref(''), cancelling=ref(false)
  const search=ref(''), sort=ref('size'), pg=ref(1), historyQuery=ref('')
  const galleryList=ref([]), galleryQuery=ref(''), photoTotal=ref(0)
  const counts=ref({total:0,redundant:0,removable:0}), loading=ref(''), resultError=ref('')
  const scanMode=ref('standard')
  const aiResult=computed(()=>isAi(current.value))
  const aiScan=computed(()=>active.value?isAi(active.value):scanMode.value==='ai')
  function newAiScan(){
    if(active.value||busy.value)return
    scanMode.value='ai'
    return go('scan',true)
  }
  const similar=ref({pairs:[],images:0}), distance=ref(6), pairIndex=ref(0)
  const pair=computed(()=>similar.value.pairs[pairIndex.value])
  const active=computed(()=>tasks.value.find(t=>t.status==='running'))
  const stats=computed(()=>current.value?.stats||{})
  const selected=computed(()=>Object.values(picks.value))
  const selectedGroups=computed(()=>{
    const selectedByGroup=new Map()
    for(const file of selected.value){
      if(!selectedByGroup.has(file.group))selectedByGroup.set(file.group,[])
      selectedByGroup.get(file.group).push(file.id)
    }
    return selectedByGroup
  })
  const reviews=computed(()=>ops.value.filter(o=>['review','prepared'].includes(o.state)))
  const match=(v,q)=>v.toLowerCase().includes(q.trim().toLowerCase())
  const logList=computed(()=>{
    const q=historyQuery.value
    if(logMode.value==='tasks')return tasks.value.filter(t=>match(modeFor(t)+titleFor(t)+t.config.roots.join(' ')+time(t.created)+statusName[t.status],q))
    const batches=new Map()
    for(const o of logMode.value==='review'?reviews.value:ops.value){
      const key=o.batch||o.id
      if(!batches.has(key))batches.set(key,{...o,id:key,items:[],success:0,bytes:0})
      const batch=batches.get(key)
      batch.items.push(o)
      if(o.state==='complete'){batch.success++;batch.bytes+=o.size}
    }
    return [...batches.values()].filter(batch=>batch.items.some(o=>match([o.original,o.source,o.target,time(o.created),kindName[o.kind],statusName[o.state],o.error].join(' '),q)))
  })
  const maxPage=computed(()=>Math.max(1,Math.ceil(counts.value.total/(counts.value.limit||12))))
  let requestId=0, queryTimer, resetting=false
  function invalidate(){
    clearTimeout(queryTimer)
    requestId++
    loading.value='';resultError.value=''
  }
  function schedule(section,delay){
    if(resetting||mode.value!==section||current.value?.status!=='complete')return
    invalidate()
    loading.value=section
    if(section==='exact')pg.value=1
    queryTimer=setTimeout(()=>fetchSection(),delay)
  }
  watch(search,()=>schedule('exact',180),{flush:'sync'})
  watch(sort,()=>schedule('exact',0),{flush:'sync'})
  watch(galleryQuery,()=>schedule('gallery',180),{flush:'sync'})
  watch(()=>display.scale,n=>document.documentElement.style.fontSize=(17*n/100)+'px',{immediate:true})
  watch(()=>display.motion,v=>document.documentElement.classList.toggle('still',!v))
  watch(()=>display.theme,v=>document.documentElement.dataset.theme=v,{immediate:true})
  const dark=window.matchMedia('(prefers-color-scheme: dark)'),calm=window.matchMedia('(prefers-reduced-motion: reduce)')
  function paint(){
    document.documentElement.dataset.mode=display.mode==='auto'?(dark.matches?'dark':'light'):display.mode
  }
  watch(()=>display.mode,paint,{immediate:true})
  dark.addEventListener('change',paint)
  // The title bar of the window belongs to the water as well.
  const caption=()=>window.pywebview?.api?.tint?.(display.theme,first.dataset.mode)?.catch?.(()=>{})
  const stopCaption=watch(()=>[display.theme,display.mode],caption,{flush:'post'})
  dark.addEventListener('change',caption)
  // One place for every page-level change. The browser snapshots both states,
  // so shared elements (the print, the control bar) travel instead of blinking.
  function morph(change){
    if(!ready.value||!display.motion||calm.matches||document.hidden||!document.startViewTransition){change();return nextTick()}
    const main=document.querySelector('main'),before=main?.getBoundingClientRect().top||0
    const view=document.startViewTransition(async()=>{
      change()
      await nextTick()
      const top=main?.getBoundingClientRect().top||0,root=document.documentElement.style
      root.setProperty('--from',before-top+'px')
      root.setProperty('--seen',Math.max(0,-top)+'px')
    })
    view.ready.catch(()=>{});view.finished.catch(()=>{})
    return view.updateCallbackDone
  }
  let removeFeedback,saving=Promise.resolve()
  const wanted={}
  const scroll=new Map()
  let timer,pollTimer,focusBefore,stopped=false
  function notice(text,error=false,viewBin=false,moved=null){
    clearTimeout(timer)
    msg.value={text,error,viewBin,moved}
    if(!error)timer=setTimeout(()=>msg.value=null,moved?.length?9000:4600)
  }
  async function api(url,body){
    const res=await fetch('/api'+url,{method:body===undefined?'GET':'POST',headers:{'Content-Type':'application/json','X-Session':session.value.token||''},body:body===undefined?undefined:JSON.stringify(body)})
    const data=await res.json().catch(()=>({detail:'本机服务未能完成操作，请查看记录后重试。'}))
    if(!res.ok)throw Object.assign(new Error(typeof data.detail==='string'?data.detail:'输入有误，请检查路径、数量和参数范围。'),{httpStatus:res.status})
    return data
  }
  async function act(fn){
    if(busy.value)return
    busy.value=true
    try{await fn()}catch(e){notice(e.message,true)}finally{busy.value=false}
  }
  function open(kind,item){
    focusBefore=document.activeElement
    msg.value=null; paste.value=''; rename.value='';progress.value=0
    if(kind==='settings'||kind==='exclusions')Object.assign(draft,config)
    modal.value={kind,item}
    nextTick(()=>{dialog.value?.showModal();dialog.value?.querySelector('[data-initial]')?.focus()})
  }
  function close(){
    dialog.value?.close();modal.value=null;msg.value=null
    nextTick(()=>focusBefore?.isConnected&&focusBefore.focus({preventScroll:true}))
  }
  async function storage(){
    const [q,o]=await Promise.all([api('/bin'),api('/operations')])
    bin.value=q;ops.value=o
  }
  function resetView(){
    invalidate()
    resetting=true
    mode.value=aiResult.value?'ai':'exact';pg.value=1;search.value='';sort.value='size';galleryList.value=[];galleryQuery.value='';picks.value={}
    groups.value=[];errors.value=[];counts.value={total:0,redundant:0,removable:0};photoTotal.value=0
    distance.value=current.value?.config.distance??6;similar.value={pairs:[],images:0};pairIndex.value=0
    resetting=false
  }
  async function fetchSection(append=false){
    const task=current.value
    if(!task||task.status==='running')return
    invalidate()
    const my=requestId,section=mode.value,base='/scans/'+task.id
    const pending=()=>my===requestId&&current.value?.id===task.id&&section===mode.value
    const isComplete=task.status==='complete'
    loading.value=append?'more':section
    try{
      if(section==='exact'&&isComplete){
        const params=new URLSearchParams({page:pg.value,sort:sort.value,q:search.value})
        const {groups:rows,...totals}=await api(base+'/results?'+params)
        if(pending()){groups.value=rows;counts.value=totals}
      }else if(section==='gallery'&&isComplete){
        const offset=append?galleryList.value.length:0
        const data=await api(base+'/gallery?'+new URLSearchParams({offset,q:galleryQuery.value,limit:48}))
        if(pending()){
          galleryList.value=append?galleryList.value.concat(data.files):data.files
          photoTotal.value=data.total
        }
      }else if(section==='images'&&isComplete&&task.config.images){
        const data=await api(base+'/similar?distance='+distance.value)
        if(pending()){similar.value=data;pairIndex.value=0}
      }else if(section==='errors'){
        const rows=await api(base+'/errors')
        if(pending())errors.value=rows
      }
    }catch(e){if(pending())resultError.value=e.message}
    finally{if(pending())loading.value=''}
  }
  function changePage(index){
    if(index<1||index>maxPage.value)return
    pg.value=index
    document.querySelector('.resultTools')?.scrollIntoView({block:'start'})
    fetchSection()
  }
  async function refresh(){
    await storage()
    space.reload()
    if(current.value)await fetchSection()
  }
  function go(name,top=false){
    const settle=()=>window.scrollTo({top:top?0:scroll.get(name)||0,behavior:'instant'})
    if(tab.value===name){settle();return nextTick()}
    scroll.set(tab.value,window.scrollY)
    return morph(()=>{tab.value=name;nextTick(settle)})
  }
  async function load(id,section){
    const task=tasks.value.find(t=>t.id===id)
    if(!task)throw Error('该扫描记录已清除。')
    const reset=current.value?.id!==id
    current.value=task
    if(reset)resetView()
    if(section){mode.value=section;galleryQuery.value=''}
    else if(isAi(task))mode.value=task.status==='complete'||task.status==='running'?'ai':'errors'
    go('results',true)
    if(task.status!=='running')await fetchSection()
  }
  function navigate(name){
    if(busy.value)return
    if(name!==tab.value||msg.value?.viewBin)msg.value=null
    if(name==='results'&&active.value&&active.value.id!==current.value?.id)return act(()=>load(active.value.id))
    if(name==='results'&&!current.value&&tasks.value.length)return act(()=>load(tasks.value[0].id))
    const moved=go(name)
    if(name==='history'||name==='bin')act(storage)
    return moved
  }
  function logReview(){logMode.value='review';historyQuery.value='';go('history',true)}
  function addPaths(paths,exclude=false){
    const list=exclude?draft.excludes.split(/\r?\n/).filter(Boolean):[...roots.value]
    const key=s=>s.replaceAll('/','\\').replace(/\\+$/,'').toLowerCase()
    for(const s of paths){
      const p=s?.trim().replace(/^"|"$/g,'')
      if(!p||list.some(x=>key(x)===key(p)))continue
      if(!/^[a-z]:[\\/]/i.test(p))throw Error('请填写完整的本机文件夹路径，例如 D:\\课程资料。')
      list.push(p)
    }
    if(list.length>(exclude?100:20))throw Error(exclude?'最多排除 100 个目录。':'一次最多扫描 20 个文件夹。')
    if(exclude)draft.excludes=list.join('\n')
    else roots.value=list
  }
  function submitPaste(){
    try{addPaths(paste.value.split(/\r?\n/));close()}catch(e){notice(e.message,true)}
  }
  async function native(){
    if(!session.value.desktop)return
    for(let i=0;i<30;i++){if(window.pywebview?.api)return window.pywebview.api;await new Promise(r=>setTimeout(r,100))}
    throw Error('窗口正在连接，请稍后再试。')
  }
  async function chooseFolder(){
    const bridge=await native()
    const data=bridge?await bridge.pick_folder():await api('/pick-folder',{})
    return data.path
  }
  const finder=createFinder({tab,api,act,chooseFolder,notice,close,modal})
  const space=createSpace({tab,api,act,chooseFolder,close,modal,sync:storage,
    notice:(text,error,viewBin,ids)=>notice(text,error,viewBin,ids?bin.value.filter(f=>ids.has(f.id)):null)})
  // Continue from a folder of the storage page with a search for duplicates.
  function scanFolder(path){
    if(active.value)return notice('请等待当前扫描完成。',true)
    try{roots.value=[];addPaths([path]);scanMode.value='standard';go('scan',true)}catch(e){notice(e.message,true)}
  }
  function pick(exclude=false){
    act(async()=>{
      const path=await chooseFolder()
      if(path)addPaths([path],exclude)
    })
  }
  function saveConfig(){
    if(draft.min===''||draft.min<0||!Number.isSafeInteger(Math.round(draft.min*draft.unit)))return notice('请输入有效的最小文件大小。',true)
    const custom=splitTypes(draft.extensions)
    if((draft.extensions.trim()&&!custom.length)||custom.some(s=>!/^[\p{L}\p{N}_+-]{1,40}$/u.test(s)))
      return notice('扩展名请用逗号或空格分隔，例如 jpg, pdf。',true)
    const dirs=draft.excludes.split(/\r?\n/).map(v=>v.trim().replace(/^"|"$/g,'')).filter(Boolean)
    if(dirs.some(p=>!/^[a-z]:[\\/]/i.test(p))||dirs.length>100)return notice('排除项需填写完整的本机路径，最多 100 行。',true)
    Object.assign(config,draft,{extensions:[...new Set(custom)].join(', '),excludes:dirs.join('\n')});close()
  }
  async function poll(){
    clearTimeout(pollTimer)
    if(stopped||!active.value)return
    const id=active.value.id
    let delay=15
    try{
      const task=await api('/scans/'+id+'/progress?wait=true')
      const n=tasks.value.findIndex(t=>t.id===id)
      if(n<0||stopped)return
      const apply=()=>{
        tasks.value[n]=task
        if(current.value?.id!==id)return
        current.value=task
        if(isAi(task)&&!['running','complete'].includes(task.status))mode.value='errors'
      }
      // The finished print shrinks into the title of its own report.
      if(task.status!=='running'&&tab.value==='results'&&current.value?.id===id)await morph(apply)
      else apply()
      if(task.status!=='running'){
        cancelling.value=false
        if(tab.value!=='results'||current.value?.id!==id)notice(modeFor(task)+statusName[task.status]+'，可在历史记录查看。')
        else window.scrollTo(0,0)
        if(current.value?.id===id)await fetchSection()
      }
    }catch(e){delay=800;notice(e.message,true)}
    if(active.value&&!stopped&&active.value.id===id)pollTimer=setTimeout(poll,delay)
  }
  function start(){
    act(async()=>{
      const target={mode:scanMode.value,roots:roots.value,excludes:config.excludes.split(/\r?\n/).filter(Boolean)}
      const data=await api('/scans',aiScan.value?{...target,images:true}:{...target,
        min_size:Math.round(config.min*config.unit),extensions:extensionsOf(config),images:config.images,strategy:config.strategy,distance:config.distance})
      if(modal.value)close()
      tasks.value=await api('/scans');await load(data.id)
      cancelling.value=false
      if(active.value)poll()
    })
  }
  function cancel(){
    act(async()=>{const d=await api('/scans/'+active.value.id+'/cancel',{});cancelling.value=d.ok})
  }
  const marked=g=>selectedGroups.value.get(g.id)||[]
  const selection=(g,f)=>({id:f.id,size:g.size,group:g.id})
  const availableIds=g=>api('/scans/'+current.value.id+'/groups/'+g+'/available')
  function toggle(g,f){
    if(busy.value||!available(f))return
    if(picks.value[f.id])delete picks.value[f.id]
    else if(marked(g).length<g.live-1)picks.value[f.id]=selection(g,f)
  }
  function choose(g){
    act(async()=>{
      const next={...picks.value}
      const clear=marked(g)
      if(clear.length)clear.forEach(id=>delete next[id])
      else{
        const ids=g.count>g.files.length||search.value.trim()?await availableIds(g.id):g.files.filter(available).map(f=>f.id)
        for(const id of ids.slice(1))next[id]=selection(g,{id})
      }
      picks.value=next
    })
  }
  // Keep exactly this copy and mark every other available one.
  function keepOnly(g,file){
    act(async()=>{
      const ids=g.count>g.files.length?await availableIds(g.id):g.files.filter(available).map(f=>f.id)
      const next={...picks.value}
      for(const id of ids){if(id===file.id)delete next[id];else next[id]=selection(g,{id})}
      picks.value=next
    })
  }
  const rules={oldest:(a,b)=>a.mtime-b.mtime,newest:(a,b)=>b.mtime-a.mtime,shortest:(a,b)=>a.path.length-b.path.length}
  // Applies one keeping rule to the groups on this page. Nothing moves until the plan is confirmed.
  function autoPick(rule){
    act(async()=>{
      const next={...picks.value}
      let skipped=0,copies=0
      for(const g of groups.value){
        if(g.live<2)continue
        if(g.count>500){skipped++;continue}
        let files=g.files
        while(files.length<g.count){
          const extra=await api('/scans/'+current.value.id+'/groups/'+g.id+'/members?'+new URLSearchParams({offset:files.length,q:search.value}))
          if(!extra.length)throw Error('文件列表有变化，请重新打开结果。')
          files=files.concat(extra)
        }
        const live=files.filter(available).sort((a,b)=>a.path<b.path?-1:1).sort(rules[rule])
        delete next[live[0].id]
        for(const f of live.slice(1)){next[f.id]=selection(g,f);copies++}
      }
      picks.value=next
      notice('本页已勾选 '+copies+' 份副本，每组保留一份。'+(skipped?skipped+' 组超过 500 份，请单独核对。':''))
    })
  }
  function clearPage(){
    const ids=new Set(groups.value.map(g=>g.id))
    picks.value=Object.fromEntries(Object.entries(picks.value).filter(([,f])=>!ids.has(f.group)))
  }
  function moreMembers(g){
    act(async()=>{
      const params=new URLSearchParams({offset:g.files.length,q:search.value})
      const extra=await api('/scans/'+current.value.id+'/groups/'+g.id+'/members?'+params)
      if(!extra.length)throw Error('文件列表有变化，请重新打开结果。')
      g.files.push(...extra)
    })
  }
  function preview(){
    act(async()=>{
      const selections=[]
      for(const [id,targets] of selectedGroups.value){
        const group=groups.value.find(g=>g.id===id)
        let keeper=group?.files.find(f=>available(f)&&!picks.value[f.id])?.id
        if(!keeper)keeper=(await availableIds(id)).find(fid=>!picks.value[fid])
        if(!keeper)throw Error('组内可用文件有变化，请取消选择后重新核对。')
        selections.push({keeper,targets})
      }
      plan.value=await api('/plans',{task:current.value.id,selections})
      open('plan')
    })
  }
  function execute(){
    act(async()=>{
      let results
      const before=new Set(bin.value.map(f=>f.id))
      try{results=await api('/plans/'+plan.value.id+'/execute',{confirm:'移到回收站'})}
      catch(e){await storage();throw e}
      close();picks.value={}
      await refresh()
      const failed=results.filter(x=>!x.ok)
      const count=results.length-failed.length
      if(failed.length)notice('已移到回收站 '+count+' 份，'+failed.length+' 份未处理。'+(failed.find(f=>f.error?.includes('整批'))||failed[0]).error,true)
      else notice('已移到回收站 '+count+' 份文件',false,true,bin.value.filter(f=>!before.has(f.id)))
    })
  }
  // Undo is an ordinary verified restore of exactly the files that just moved.
  function undoMove(){
    const moved=msg.value?.moved
    if(!moved?.length)return
    act(async()=>{
      let done=0,failure=''
      for(const file of moved){
        try{
          const result=await api('/bin/'+encodeURIComponent(file.id)+'/restore',{path:file.path,rename:null})
          if(!result.ok)throw Error(result.error||'操作未完成，请核对文件状态。')
          done++
        }catch(e){
          failure||=filename(file.original)+'，'+e.message
          if(!e.httpStatus||e.httpStatus>=500)break
        }
      }
      await refresh()
      if(failure)notice('已撤销 '+done+' 份，'+(moved.length-done)+' 份仍在回收站。'+failure,true)
      else notice('已撤销，'+done+' 份文件回到原位置')
    })
  }
  function clearHistory(){
    act(async()=>{
      await api('/history/clear',{confirm:'清空全部记录'})
      clearTimeout(pollTimer)
      close();finder.reset();space.reset()
      tasks.value=[];ops.value=[];current.value=null;groups.value=[];errors.value=[]
      resetView();plan.value=null;historyQuery.value='';logMode.value='tasks';scroll.clear()
      roots.value=[];paste.value='';scanMode.value='standard';Object.assign(config,configDefault())
      go('history',true)
      await storage()
      notice('记录已清空，文件和回收站未改动。')
    })
  }
  function manageBin(){
    act(async()=>{
      const {kind,item}=modal.value
      const restoring=kind==='restore'||kind==='restoreAll'
      const all=Array.isArray(item)
      const files=all?item:[item]
      const action=restoring?'还原':'彻底删除'
      let done=0,firstError='',restored=''
      progress.value=0
      for(const file of files){
        const body=restoring?{path:file.path,rename:all?null:rename.value||null}:{path:file.path,confirm:'彻底删除'}
        try{
          const result=await api('/bin/'+encodeURIComponent(file.id)+(restoring?'/restore':'/purge'),body)
          if(!result.ok)throw Error(result.error||'操作未完成，请核对文件状态。')
          if(restoring)restored=result.path
          done++
        }catch(e){
          if(!all){
            await storage()
            throw e
          }
          firstError ||= filename(file.original)+'，'+e.message
          // When the service cannot confirm an operation, stop the batch.
          if(!e.httpStatus||e.httpStatus>=500)break
        }
        progress.value++
      }
      close()
      await refresh()
      if(firstError)notice('已'+action+' '+done+' 份，'+(files.length-done)+' 份未完成。'+firstError,true)
      else notice(restoring&&!all?'已还原至 '+restored:'已'+action+' '+done+' 份文件')
    })
  }
  function openBin(){navigate('bin')}
  const pictures=id=>api('/scans/'+id+'/gallery?limit=6')
  function showGallery(id){
    act(()=>load(id,'gallery'))
  }
  function switchMode(name){
    if(busy.value||name===mode.value)return
    mode.value=name
    fetchSection()
  }
  function review(decision){
    act(async()=>{
      const p=pair.value
      const r=await api('/scans/'+current.value.id+'/review',{a:p.a.id,b:p.b.id,decision})
      p.decision=r.decision
    })
  }
  function download(id){
    act(async()=>{
      const bridge=await native()
      if(bridge){
        const r=await bridge.export_report(id||null)
        if(r.error)throw Error(r.error)
        if(r.path)notice('报告已保存至 '+r.path)
      }else location.href='/api/export'+(id?'?task='+id:'')
    })
  }
  function adjust(change){
    // A view transition applies the change a frame later, so what gets saved is tracked apart from what is shown.
    const before={...wanted}
    Object.assign(wanted,change)
    const next={...wanted},apply=()=>Object.assign(display,change)
    const root=document.documentElement
    if(('theme' in change||'mode' in change)&&document.startViewTransition&&display.motion&&!calm.matches){
      mark(root)
      root.classList.add('recolor')
      const view=document.startViewTransition(async()=>{apply();await nextTick()})
      view.ready.catch(()=>{})
      view.finished.catch(()=>{}).then(()=>root.classList.remove('recolor'))
    }else apply()
    // Settings show at once and are written in the order they were made.
    saving=saving.then(()=>api('/display',next)).catch(e=>{Object.assign(wanted,before);Object.assign(display,before);notice('设置未能保存。'+e.message,true)})
  }
  function onDrop(e){
    if(modal.value||busy.value||!['finder','scan','storage'].includes(tab.value))return
    if(!e.detail?.length||e.detail.some(s=>!s))return notice('未能读取拖入的路径，请使用“选择文件夹”。',true)
    if(tab.value==='finder'){
      if(finder.data.status!=='running')finder.paste(e.detail.join('\n'))
      return
    }
    if(tab.value==='storage'){
      if(space.data.status!=='running')space.paste(e.detail.join('\n'))
      return
    }
    if(active.value)return
    try{addPaths(e.detail)}catch(err){notice(err.message,true)}
  }
  async function init(){
    try{
      const entry=location.hash.slice(1)
      if(entry){await api('/bootstrap',{token:entry});history.replaceState(null,'',location.pathname)}
      session.value=await api('/session')
      Object.assign(display,session.value.display);Object.assign(wanted,session.value.display)
      removeFeedback=installFeedback(display)
      tasks.value=await api('/scans')
      await storage()
      if(active.value){scanMode.value=isAi(active.value)?'ai':'standard';await load(active.value.id);poll()}
      window.addEventListener('fp-folders',onDrop)
      ready.value=true
    }catch(e){fatal.value=e.message}
  }
  function dispose(){stopped=true;invalidate();finder.dispose();space.dispose();removeFeedback?.();dark.removeEventListener('change',paint);dark.removeEventListener('change',caption);stopCaption();clearTimeout(pollTimer);clearTimeout(timer);window.removeEventListener('fp-folders',onDrop)}
  return {morph,keepOnly,autoPick,clearPage,undoMove,notice,api,scanMode,aiResult,aiScan,newAiScan,finder,space,scanFolder,tab,mode,logMode,busy,ready,fatal,session,display,modal,dialog,msg,tasks,current,groups,errors,bin,progress,ops,roots,paste,config,draft,settingsActive,
    picks,plan,rename,cancelling,search,sort,pg,historyQuery,similar,distance,pairIndex,pair,active,stats,selected,
    galleryList,galleryQuery,photoTotal,reviews,logList,counts,loading,resultError,maxPage,changePage,fetchSection,act,open,close,go,load,navigate,logReview,submitPaste,pick,saveConfig,start,cancel,
    toggle,moreMembers,marked,choose,preview,execute,clearHistory,manageBin,openBin,pictures,showGallery,switchMode,review,download,adjust,init,dispose}
}
