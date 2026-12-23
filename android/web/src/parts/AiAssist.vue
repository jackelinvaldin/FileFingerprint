<script setup>
import {computed,nextTick,onBeforeUnmount,onMounted,ref,shallowRef,watch} from 'vue'
import {Check,ChevronLeft,ChevronRight,RotateCcw,ArrowDownWideNarrow,TriangleAlert,Undo2,FolderPlus,Plus,X,Images} from 'lucide-vue-next'
import {fmt,positionOf,size,isAi} from '../lib/model'
import {mark} from '../lib/point'
import ComparePair from './ComparePair.vue'
import PairTrack from './PairTrack.vue'
import AiChoose from './AiChoose.vue'

const props=defineProps({
  task:{type:Object,required:true},api:{type:Function,required:true},
  full:Boolean,disabled:Boolean
})
const emit=defineEmits(['scan'])
const panel=ref(null)
function focusCompare(){
  nextTick(()=>{
    const el=panel.value
    if(!el||document.querySelector('dialog[open]'))return
    const r=el.getBoundingClientRect()
    if(r.top<0||r.bottom>innerHeight-12){
      const reduced=document.documentElement.classList.contains('still')||matchMedia('(prefers-reduced-motion: reduce)').matches
      window.scrollBy({top:r.top-14,behavior:reduced?'instant':'smooth'})
    }
  })
}
function chosen(data,a,b){
  failure.value=''
  update(data)
  index.value=Math.max(0,pairs.value.findIndex(p=>p.a.id===a&&p.b.id===b||p.a.id===b&&p.b.id===a))
  focusCompare()
}
const view=shallowRef(null),index=ref(0),pending=ref(''),failure=ref('')
const confirm=ref(null),learningSwitch=ref(null),resetButton=ref(null)
const status=computed(()=>view.value?.status||'loading')
const standalone=computed(()=>isAi(props.task))
const learning=computed(()=>view.value?.learning)
const samples=computed(()=>learning.value.similar+learning.value.different)
const pairs=computed(()=>view.value?.pairs||[])
const pair=computed(()=>pairs.value[index.value])
const marked=computed(()=>pairs.value.filter(p=>p.decision).length)
const canSort=computed(()=>pairs.value.some((p,i,all)=>i>0&&p.score>all[i-1].score))
const score=n=>Number(n.toFixed(1))
const adjustment=computed(()=>score(pair.value.score-pair.value.base))
const valid=computed(()=>Math.max(0,view.value.total-view.value.skipped))
const heading=computed(()=>{
  if(status.value!=='complete')return '未能读取 AI 匹配结果'
  if(standalone.value&&!props.task.stats.found)return '没有找到可识别的图片'
  if(!valid.value)return '没有可用的图片'
  return valid.value<2?'可比对的图片不足两张':'没有找到相似图片'
})
const pairKey=p=>p.a.id<p.b.id?p.a.id+'/'+p.b.id:p.b.id+'/'+p.a.id
let revision=0
function invalidate(){return ++revision}
function update(data){
  let next=0
  if(pair.value&&data.pairs?.length){
    // Preserve a review session's order. An automatic reshuffle could move the
    // current photo behind unseen pairs after the user marks it "different".
    const key=pairKey(pair.value)
    const previous=new Map(pairs.value.map((p,i)=>[pairKey(p),i]))
    const rows=new Array(previous.size)
    for(const p of data.pairs){
      const order=previous.get(pairKey(p))
      if(order==null)rows.push(p)
      else rows[order]=p
    }
    const visible=rows.filter(Boolean)
    const pos=visible.findIndex(p=>pairKey(p)===key)
    next=pos<0?Math.min(index.value,visible.length-1):pos
    data={...data,pairs:visible}
  }
  view.value=data
  index.value=next
}
async function request(action='',body){
  if(pending.value)return
  const token=invalidate()
  pending.value=action||'load'
  failure.value=''
  try{
    const result=await props.api('/scans/'+props.task.id+'/ai'+(action?'/'+action:''),body)
    if(token!==revision)return
    update(result)
    if(body?.reset)confirm.value?.close()
  }catch(err){
    if(token!==revision)return
    failure.value=err.message||'连接失败，请重试。'
  }finally{
    if(token===revision)pending.value=''
  }
}
function review(decision){
  const {a,b}=pair.value
  request('review',{a:a.id,b:b.id,decision})
}
function sortPairs(){
  view.value={...view.value,pairs:[...pairs.value].sort((a,b)=>b.score-a.score)}
  index.value=0
}
function move(event){
  if(event.ctrlKey||event.altKey||event.metaKey||event.shiftKey||pending.value||!pair.value||document.querySelector('dialog[open]')||event.target.closest?.('input,select,textarea'))return
  const key=event.key.toLowerCase()
  if(key==='arrowleft'||key==='arrowright')index.value=Math.max(0,Math.min(pairs.value.length-1,index.value+(key==='arrowleft'?-1:1)))
  else if(key==='s')review('similar')
  else if(key==='d')review('different')
  else if(key==='u'&&pair.value.decision)review('')
  else return
  event.preventDefault()
}
function restoreFocus(){
  if(resetButton.value&&!resetButton.value.disabled)resetButton.value.focus({preventScroll:true})
  else learningSwitch.value?.focus({preventScroll:true})
}
watch(()=>props.task.id,()=>{
  invalidate()
  confirm.value?.close()
  view.value=null;index.value=0;pending.value=''
  request()
},{immediate:true})
function ask(){mark(confirm.value);confirm.value.showModal()}
onMounted(()=>window.addEventListener('keydown',move))
onBeforeUnmount(()=>{invalidate();window.removeEventListener('keydown',move)})
</script>

<template>
  <section ref="panel" class="aiAssist" :data-status="status" aria-label="AI 匹配结果">
    <div v-if="failure" class="alert" role="alert">
      <TriangleAlert/><span class="grow wrap">{{failure}}</span><button class="outline" :disabled="!!pending" @click="request()">重新加载</button>
    </div>
    <div v-if="!view&&!failure" class="bones" role="status" aria-label="正在读取 AI 识别记录"><i class="bone"/><i class="bone"/></div>
    <template v-if="view">
      <div v-if="!pair||status!=='complete'" class="empty">
        <Images/>
        <h2 aria-live="polite">{{heading}}</h2>
        <p v-if="status!=='complete'" role="alert">{{view.error||'请重新扫描这个文件夹。'}}</p>
        <p v-else-if="!valid&&task.stats.errors">请查看异常记录，检查文件格式或读取权限。</p>
        <p v-else-if="valid<2">请添加包含至少两张图片的文件夹。</p>
        <p v-else>已分析 {{fmt(valid)}} 张图片，可以自选两张进行对比。</p>
        <button class="primary" :disabled="!!pending||disabled" @click="emit('scan')"><FolderPlus/>返回 AI 扫描</button>
      </div>
      <article v-else class="compare aiCompare">
        <header>
          <div class="score aiScore num">
            <strong>{{score(pair.score)}}</strong>
            <small :title="'按画面特征和学习偏好计算，分数越高越值得核对。基础分 '+score(pair.base)"><b>{{pair.manual?'自选对比':'匹配分'}}</b>，满分 100<span v-if="learning.enabled&&adjustment" class="accent">学习调整 {{adjustment>0?'+':''}}{{adjustment}}</span></small>
          </div>
          <PairTrack :pairs="pairs" :index="index" @go="i=>pending||(index=i)"/>
          <div class="row num" aria-label="图片对翻页">
            <button class="icon" aria-label="上一对" title="上一对 (←)" :disabled="!!pending||!index" @click="index--"><ChevronLeft/></button>
            <span aria-live="polite">{{fmt(index+1)}} / {{fmt(pairs.length)}}</span>
            <button class="icon" aria-label="下一对" title="下一对 (→)" :disabled="!!pending||index>=pairs.length-1" @click="index++"><ChevronRight/></button>
          </div>
        </header>
        <ComparePair v-swipe="n=>pending||(index=Math.max(0,Math.min(pairs.length-1,index+n)))" :pair="pair" :roots="task.config.roots" :full="full"/>
        <footer>
          <div class="grow" role="status">
            <b>{{pair.decision==='similar'?'已标记为相似':pair.decision==='different'?'已标记为不同':'这两张图片相似吗？'}}</b>
            <small v-if="pair.learned&&pair.decision" class="learned">{{learning.enabled?'已用于学习':'样本已保留'}}</small>
          </div>
          <button class="text" title="撤销 (U)" v-if="pair.decision" @click="review('')" :disabled="!!pending"><Undo2/>撤销</button>
          <button class="outline" title="不同 (D)" @click="review('different')" :disabled="!!pending"><X/>不同</button>
          <button class="primary" title="确认相似 (S)" @click="review('similar')" :disabled="!!pending"><Check/>确认相似</button>
        </footer>
      </article>
      <footer v-if="status==='complete'&&(pair||valid>1)" class="aiBottom">
        <small class="grow" v-if="pair">已标记 <span class="num">{{fmt(marked)}} / {{fmt(pairs.length)}}</span> 对<span v-if="view.truncated">，仅展示前 2,000 对推荐</span>。<span v-if="standalone" :title="view.model+' 提取画面特征。匹配分仅供人工核对。'">由{{view.matcher}}比对，仅供核对。</span><span v-else>旧版 AI 结果，汉明距离 {{pair.distance}} / 64。</span></small>
        <small class="grow" v-else>也可以自己选两张图片，教 AI 如何判断。</small>
        <button class="text accent" v-if="canSort" :disabled="!!pending" @click="sortPairs"><ArrowDownWideNarrow/>按新分数排序</button>
        <AiChoose :task="task" :api="api" :disabled="!!pending||disabled" @chosen="chosen"/>
        <button v-if="pair" class="text" :disabled="!!pending||disabled" @click="emit('scan')"><Plus/>新建 AI 扫描</button>
      </footer>
      <div class="aiLearning">
        <button class="switch" ref="learningSwitch" role="switch" aria-label="AI 学习" :aria-checked="learning.enabled" :disabled="!!pending"
                @click="request('learning',{enabled:!learning.enabled})"></button>
        <div class="grow"><h3>AI 学习</h3><small>{{learning.enabled?'用你在这里的标记调整推荐顺序。':'已暂停学习，按基础分推荐。'}}</small></div>
        <div class="learnStats" aria-live="polite">
          <span class="ratio" aria-hidden="true"><i :style="{flexGrow:learning.similar}"/><i :style="{flexGrow:learning.different}"/></span>
          <small class="num">已学 <b>{{fmt(samples)}}</b> 对，相似 {{fmt(learning.similar)}}，不同 {{fmt(learning.different)}}</small>
        </div>
        <button class="text" ref="resetButton" :disabled="!!pending||!samples" @click="ask"><RotateCcw/>重置学习</button>
      </div>
      <Teleport to="body">
        <dialog ref="confirm" aria-label="重置 AI 学习" @keydown.stop @cancel="pending&&$event.preventDefault()" @close="restoreFocus">
          <div class="dialog-head"><h2>重置 AI 学习？</h2></div>
          <div class="dialog-main">
            <p>将清除本机全部 {{fmt(samples)}} 对学习样本，恢复基础评分。图片和人工标记都会保留。此操作无法撤销。</p>
            <p v-if="failure" role="alert" class="bad">{{failure}}</p>
          </div>
          <div class="dialog-footer">
            <button autofocus class="outline" :disabled="!!pending" @click="confirm.close()">取消</button>
            <button class="destructive" :disabled="!!pending" @click="request('learning',{reset:true})">确认重置</button>
          </div>
        </dialog>
      </Teleport>
    </template>
  </section>
</template>

<style scoped>
.aiAssist{display:grid;gap:1rem}
.aiAssist>*{min-width:0}
.bones{display:grid;grid-template-columns:1fr 1fr;gap:.8rem}.bones i{height:14rem;border-radius:var(--R)}
.score .accent{margin-left:.8rem}
.learned{margin-left:.8rem}
.aiBottom{display:flex;align-items:center;flex-wrap:wrap;gap:.3rem .6rem}
.aiBottom .grow{flex:1 1 20rem}
.aiLearning{display:flex;align-items:center;flex-wrap:wrap;gap:.7rem 1.2rem;padding:1rem 1.2rem;border-radius:var(--R);background:var(--sunk)}
.aiLearning .grow{flex:1 1 13rem}
.aiLearning .switch{background:var(--line)}.aiLearning .switch[aria-checked=true]{background:var(--ink)}
.aiLearning small{display:block}
.ratio{display:flex;gap:3px;height:5px;min-width:9rem}
.ratio i{flex:0 1 0;border-radius:3px;background:var(--a);transition:flex-grow .6s var(--ease)}
.ratio i+i{background:var(--bad)}
</style>
<style src="./compare.css"></style>
