<script setup>
import {computed,onMounted,reactive,ref,watch} from 'vue'
import {ChartPie,HardDrive,FolderOpen,ClipboardPaste,Square,RotateCw,ArrowLeftRight,Folder,Timer,LocateFixed,Fingerprint,ChevronRight,ChevronDown,Shapes,FileStack,List,Lock,TriangleAlert,ArrowRight,FileQuestion,MemoryStick,MapPin,Ellipsis,Settings2} from 'lucide-vue-next'
import {useWorkspace,fmt,size,stamp,filename,titleOf,placeOf} from '../lib/model'
import {fileSymbol} from '../lib/fileTypes'
import {spaceKinds,kindOf,ages,hue,share} from '../lib/space'
import {phone} from '../lib/native'
import {duration} from '../lib/duration'
import {vCrest} from '../lib/crest'
import Donut from '../parts/Donut.vue'
import Pick from '../parts/Pick.vue'
import Roll from '../parts/Roll.vue'
const ws=useWorkspace()
const space=ws.space
const data=computed(()=>space.data),view=computed(()=>data.value.view)
const idle=computed(()=>data.value.status==='idle'),running=computed(()=>data.value.status==='running')
const hot=ref('')
const scope=computed(()=>data.value.all?'整台设备':data.value.roots.map(titleOf).join('、'))
const crumbName=c=>c.name?titleOf(c.name):data.value.all?'整台设备':'全部'
const title=r=>r.label||(r.name.includes('/')?titleOf(r.name):r.name)

// Slices. Up to seven parts get a hue, everything smaller is gathered. Hues follow the
// order around the ring; while sizes still change, a part keeps the hue it was given.
const slots=reactive({scene:'',given:{}})
const volume=computed(()=>view.value?.volume)
const whole=computed(()=>volume.value?Math.max(volume.value.total,view.value.size):view.value?.size||0)
const hidden=computed(()=>volume.value?Math.max(0,volume.value.used-view.value.size):0)
const colorOf=slot=>hue(slot,ws.display.theme)
const top=computed(()=>(view.value?.items||[]).filter(r=>r.size>0&&r.size>=whole.value*.002).slice(0,7))
watch([top,()=>view.value?.node,()=>data.value.id,running],()=>{
  const scene=data.value.id+':'+view.value?.node
  const live=running.value&&slots.scene===scene,given={}
  if(live)for(const r of top.value)if(r.id in slots.given)given[r.id]=slots.given[r.id]
  const taken=new Set(Object.values(given))
  for(const r of top.value)if(!(r.id in given)){let s=0;while(taken.has(s))s++;taken.add(s);given[r.id]=s}
  slots.scene=scene;slots.given=given
},{immediate:true,flush:'sync'})
const parts=computed(()=>{
  if(!view.value)return []
  const list=top.value.map(r=>({id:r.id,name:title(r),value:r.size,color:colorOf(slots.given[r.id]??0),open:!r.file,row:r,slot:slots.given[r.id]??0})).sort((a,b)=>a.slot-b.slot)
  const rest=view.value.size-list.reduce((n,p)=>n+p.value,0)
  if(rest>0)list.push({id:'rest',name:'其余 '+fmt(view.value.count-list.length)+' 项',value:rest,color:'var(--rest)'})
  if(hidden.value)list.push({id:'hidden',name:running.value?'尚未分析':'应用与系统',value:hidden.value,color:'color-mix(in oklab,var(--rest) 55%,var(--bg))'})
  if(volume.value)list.push({id:'free',name:'可用空间',value:volume.value.free,color:'var(--free)'})
  return list
})
const kindRows=computed(()=>(view.value?.kinds||[]).map(k=>({...k,...kindOf[k.id],color:k.id==='other'?'var(--rest)':colorOf(kindOf[k.id].slot)})))
const kindParts=computed(()=>kindRows.value.map(k=>({id:k.id,name:k.label,value:k.size,color:k.color,open:true})))
const kindList=computed(()=>kindRows.value.filter(k=>k.files).sort((a,b)=>b.size-a.size))
const byKind=computed(()=>space.panel!=='items')
const slices=computed(()=>byKind.value?kindParts.value:parts.value)
const total=computed(()=>byKind.value?view.value.size:whole.value)
const scene=computed(()=>data.value.id+':'+view.value?.node+(byKind.value?'k':''))
const lit=computed(()=>hot.value||(space.panel==='files'?space.kind:''))
const focus=computed(()=>slices.value.find(s=>s.id===lit.value))
const colors=computed(()=>Object.fromEntries(parts.value.map(p=>[p.id,p.color])))
const biggest=computed(()=>view.value?.items[0]?.size||1)
const used=computed(()=>volume.value?volume.value.used/volume.value.total:0)
const summary=computed(()=>slices.value.map(s=>s.name+' '+share(s.value,total.value)).join('，'))
const basis=computed(()=>volume.value?'占存储容量':'占此文件夹')
function openSlice(id){
  if(byKind.value)space.show('files',space.kind===id&&space.panel==='files'?'':id)
  else space.go(parts.value.find(p=>p.id===id)?.row.node)
}
const panels=[['items','内容',List],['kinds','类型',Shapes],['files','大文件',FileStack]]
const kindOptions=[['','全部类型'],...spaceKinds.map(k=>[k.id,k.label])]
watch([()=>space.kind,()=>space.days],()=>{if(space.panel==='files')space.files()})
watch(()=>view.value?.node,()=>hot.value='')
const join=r=>r.name[0]==='/'?r.name:view.value.path+'/'+r.name
const mean=d=>d.used/d.total
onMounted(()=>{if(idle.value&&!space.drives.length)space.refresh()})
</script>

<template>
<section class="space">
  <header v-crest class="crest flood">
    <div class="head">
      <div class="title grow">
        <span class="plate"><ChartPie/></span>
        <div class="grow"><h1>存储分析</h1>
          <p v-if="idle">看清空间用在哪里，找出占地方的大文件。</p>
          <p v-else class="tags" :title="data.roots.join('、')"><span class="wrap"><HardDrive/>{{scope}}</span><span v-if="data.elapsed" class="extra"><Timer/>耗时 {{duration(data.elapsed)}}</span></p>
        </div>
      </div>
      <dl v-if="view">
        <template v-if="volume"><div><dt>已用</dt><dd class="num"><Roll :value="size(volume.used)"/></dd></div><div><dt>可用</dt><dd class="num">{{size(volume.free)}}</dd></div><div class="extra"><dt>总容量</dt><dd class="num">{{size(volume.total)}}</dd></div></template>
        <template v-else><div><dt>占用空间</dt><dd class="num"><Roll :value="size(view.size)"/></dd></div><div v-if="view.disk"><dt>占{{view.disk.letter}}</dt><dd class="num">{{share(view.size,view.disk.total)}}</dd></div></template>
        <div><dt>文件</dt><dd class="num">{{fmt(view.files)}}</dd></div>
        <div class="extra"><dt>文件夹</dt><dd class="num">{{fmt(view.folders)}}</dd></div>
      </dl>
      <div v-if="!idle" class="actions">
        <button v-if="running" class="outline" :disabled="ws.busy||!data.id||space.stopping" @click="space.cancel"><Square/>{{space.stopping?'正在停止…':'停止分析'}}</button>
        <button v-else class="outline" :disabled="ws.busy||!!space.moving" @click="space.repeat"><RotateCw/>重新分析</button>
        <button class="text" :disabled="ws.busy||!!space.moving" @click="space.clear"><ArrowLeftRight/>更换范围</button>
      </div>
    </div>
    <div v-if="idle" class="actions">
      <button class="primary large" :disabled="ws.busy" @click="space.start({all:true})"><ChartPie/>分析整台设备</button>
      <button class="outline large" :disabled="ws.busy" @click="space.pick"><FolderOpen/>选择文件夹</button>
      <button class="outline large" :disabled="ws.busy" @click="ws.open('spacePath')"><ClipboardPaste/>粘贴路径</button>
    </div>
  </header>

  <div v-if="space.error||data.error" class="alert wrap" role="alert"><TriangleAlert/><span class="grow">{{space.error||data.error}}</span><button v-if="space.error" class="outline" @click="space.refresh()">重试</button></div>

  <template v-if="idle">
    <h2 v-if="space.drives.length">选择一个位置</h2>
    <div class="drives" v-flow="{hover:'.drive'}">
      <button v-for="(d,i) in space.drives" :key="d.path" class="drive rise" :style="{'--i':i}" :disabled="ws.busy" :aria-label="'分析 '+d.label" @click="space.start({roots:[d.path]})">
        <svg class="gauge" viewBox="0 0 80 80" aria-hidden="true"><circle cx="40" cy="40" r="32"/><circle cx="40" cy="40" r="32" pathLength="100" :class="{full:mean(d)>.9}" :stroke-dasharray="100*mean(d)+' 100'"/><text x="40" y="41">{{Math.round(100*mean(d))}}%</text></svg>
        <span class="grow"><b class="cut"><component :is="d.removable?MemoryStick:HardDrive"/>{{d.label}}</b>
          <span class="num">已用 {{size(d.used)}} / {{size(d.total)}}</span>
          <small :class="{bad:mean(d)>.9}"><TriangleAlert v-if="mean(d)>.9"/>{{mean(d)>.9?'空间不足，仅剩 ':'可用 '}}{{size(d.free)}}</small></span>
        <ArrowRight class="go"/>
      </button>
    </div>
    <p class="note">分析只读取文件名、大小和修改时间，不读取文件内容，也不会改动文件。</p>
  </template>

  <template v-else-if="view">
    <div v-if="running" class="progress" role="status">
      <i :class="{sweep:data.percent==null}" :style="data.percent==null?null:{transform:'scaleX('+data.percent/100+')'}"/>
      <span class="num">{{data.percent==null?'正在分析':'已分析 '+data.percent+'%'}}，{{fmt(data.files)}} 个文件</span><small class="cut grow">{{data.current}}</small>
    </div>
    <div class="where">
      <nav aria-label="所在文件夹"><template v-for="(c,i) in view.crumbs" :key="c.node"><ChevronRight v-if="i"/><button :aria-current="i===view.crumbs.length-1?'location':null" class="text" :title="c.name" @click="space.go(c.node)"><span class="cut">{{crumbName(c)}}</span></button></template></nav>
      <div v-if="view.path" class="actions">
        <button class="text accent" :disabled="ws.busy" @click="space.reveal(view.path)"><LocateFixed/>定位</button>
        <button v-if="!view.system" class="text accent" :disabled="ws.busy||!!ws.active" @click="ws.scanFolder(view.path)"><Fingerprint/>在此查重</button>
      </div>
    </div>

    <div class="board">
      <div class="ring">
        <Donut :slices="slices" :total="total" :from="byKind?null:space.from" :scene="scene" :hot="lit" :still="!ws.display.motion" :label="(byKind?'文件类型占比：':'空间占比：')+summary" @hot="hot=$event" @open="openSlice">
          <template v-if="focus"><b class="figure">{{share(focus.value,total)}}</b><span class="cut">{{focus.name}}</span><small class="num">{{size(focus.value)}}</small></template>
          <template v-else-if="volume&&!byKind"><b class="figure">{{share(volume.used,volume.total)}}</b><span>已用空间</span><small class="num">{{size(volume.used)}} / {{size(volume.total)}}</small></template>
          <template v-else><b class="figure small">{{size(view.size)}}</b><span>{{byKind?'全部文件':'占用空间'}}</span><small class="num">{{fmt(view.files)}} 个文件</small></template>
        </Donut>
        <ul v-if="!byKind&&(volume||parts.some(p=>p.id==='rest'))" class="legend">
          <li v-for="p in parts.filter(p=>['rest','hidden','free'].includes(p.id))" :key="p.id" @click="hot=hot===p.id?'':p.id"><i :style="{background:p.color}"/>{{p.name}}<b class="num">{{share(p.value,total)}}</b></li>
        </ul>
        <p v-if="!running&&volume&&hidden" class="note apps">“应用与系统”由安卓管理，软件不能读取其中的文件。<button class="text accent" @click="phone.settings('storage')"><Settings2/>系统存储设置</button></p>
      </div>

      <div class="side">
        <div class="segment" :style="{'--parts':3}" role="group" aria-label="查看方式" v-flow="{hover:'button',current:'[aria-pressed=true]'}">
          <button v-for="[key,label,icon] in panels" :key="key" :aria-pressed="space.panel===key" @click="space.show(key,key==='files'?space.kind:'')"><component :is="icon"/>{{label}}</button>
        </div>

        <template v-if="space.panel==='items'">
          <p class="cap"><span>{{fmt(view.count)}} 项，按占用排列</span><span>{{basis}}</span></p>
          <div v-if="view.items.length" v-flow="{hover:'.entry'}" class="list">
            <article v-for="r in view.items" :key="r.id" class="entry" :class="{file:r.file,lit:lit===r.id}">
              <component :is="r.file?'div':'button'" class="main" :aria-label="r.file?null:'打开 '+title(r)+'，'+size(r.size)+'，'+share(r.size,whole)" @click="r.file||space.go(r.node)">
                <span class="mark" :style="{'--tone':colors[r.id]||'var(--rest)'}"><component :is="r.file?fileSymbol(r.name):r.label?HardDrive:Folder"/></span>
                <span class="grow"><b class="cut" :title="title(r)" dir="auto">{{title(r)}}</b>
                  <span class="bar"><i :style="{transform:'scaleX('+r.size/biggest+')',background:colors[r.id]||'var(--rest)'}"/></span></span>
                <span class="amount num">{{size(r.size)}}<small>{{r.denied?'无法读取':r.file?kindOf[r.kind].label:fmt(r.files)+' 个文件'}}</small></span>
                <b class="part num">{{share(r.size,whole)}}</b>
                <ChevronRight v-if="!r.file" class="go"/><span v-else class="go"/>
              </component>
              <button v-if="r.file" class="icon" :aria-label="'打开或分享 '+title(r)" :disabled="ws.busy" @click="ws.showFile({name:r.name,path:join(r),size:r.size})"><Ellipsis/></button>
            </article>
          </div>
          <div v-else-if="!running" class="empty"><Folder/><h2>{{view.denied?'无法读取这个文件夹':'这里没有文件'}}</h2><p v-if="view.denied">安卓不允许其他应用查看其中的内容。</p></div>
          <button v-if="view.count>view.items.length&&view.items.length<5000" class="more outline" @click="space.more()">显示更多，还有 {{fmt(view.count-view.items.length)}} 项<ChevronDown/></button>
        </template>

        <template v-else-if="space.panel==='kinds'">
          <p class="cap"><span>点一种类型，查看其中的大文件</span><span>占此范围</span></p>
          <div v-flow="{hover:'.entry'}" class="list">
            <article v-for="k in kindList" :key="k.id" class="entry">
              <button class="main" @click="space.show('files',k.id)">
                <span class="mark" :style="{'--tone':k.color}"><component :is="k.icon"/></span>
                <span class="grow"><b>{{k.label}}</b><span class="bar"><i :style="{transform:'scaleX('+k.size/(kindList[0].size||1)+')',background:k.color}"/></span></span>
                <span class="amount num">{{size(k.size)}}<small>{{fmt(k.files)}} 个文件</small></span>
                <b class="part num">{{share(k.size,view.size)}}</b><ChevronRight class="go"/>
              </button>
            </article>
          </div>
        </template>

        <template v-else>
          <div class="filters"><Pick v-model="space.kind" :options="kindOptions" label="文件类型"/><Pick v-model="space.days" :options="ages" label="修改时间"/></div>
          <p class="cap"><span>共 {{fmt(space.large.total)}} 个，合计 {{size(space.large.size)}}<template v-if="space.large.total>space.large.listed">，列出最大的 {{fmt(space.large.listed)}} 个</template></span></p>
          <div v-if="space.large.files.length" v-flow="{hover:'.entry'}" class="list">
            <article v-for="f in space.large.files" :key="f.id" class="entry file" :class="{gone:f.state==='gone'}">
              <label class="main">
                <input v-if="f.state==='ready'" type="checkbox" :checked="!!space.picks[f.id]" :disabled="ws.busy||!!space.moving||running" :aria-label="'选择 '+f.name" @change="space.toggle(f);$event.target.checked=!!space.picks[f.id]">
                <span v-else class="lock" :title="f.state==='gone'?'文件已移走或删除':'受保护的文件，仅供查看'"><FileQuestion v-if="f.state==='gone'"/><Lock v-else/></span>
                <span class="mark" :style="{'--tone':kindRows[kindOf[f.kind].slot].color}"><component :is="fileSymbol(f.name)"/></span>
                <span class="grow"><b class="cut" :title="f.name" dir="auto">{{f.name}}</b><small class="cut" :title="f.path">{{placeOf(f.path)}}</small></span>
                <span class="amount num">{{size(f.size)}}<small>{{f.state==='gone'?'已移走':stamp(f.mtime).split(' ')[0]}}</small></span>
              </label>
              <button class="icon" :aria-label="'打开或分享 '+f.name" :disabled="ws.busy||f.state==='gone'" @click="ws.showFile(f)"><Ellipsis/></button>
            </article>
          </div>
          <div v-else-if="!running" class="empty"><FileStack/><h2>没有符合条件的文件</h2><button v-if="space.kind||space.days" class="outline" @click="space.kind='';space.days=0">重置筛选</button></div>
          <button v-if="space.large.files.length<space.large.listed" class="more outline" @click="space.files(true)">显示更多<ChevronDown/></button>
        </template>
      </div>
    </div>

    <section v-if="view.node===0&&space.panel==='items'&&space.places.length" class="places">
      <h2>值得留意的位置</h2>
      <div v-flow="{hover:'.place'}">
        <component :is="p.node==null?'div':'button'" v-for="p in space.places" :key="p.path" class="place" @click="p.node!=null&&space.go(p.node)">
          <MapPin/><span class="grow"><b>{{p.label}}</b><small>{{p.note}}</small></span><b class="num">{{size(p.size)}}</b><ChevronRight v-if="p.node!=null" class="go"/><span v-else class="go"/>
        </component>
      </div>
    </section>
  </template>
</section>
</template>

<style scoped>
.space{display:grid;gap:1.2rem}
.space>*{min-width:0}
.crest{margin-bottom:1.3rem}
.crest h1{white-space:nowrap}
dl{display:flex;flex-wrap:wrap;gap:.6rem 1.5rem;margin-inline:auto .4rem;padding:.5rem 1rem;border-radius:var(--R);background:var(--sunk)}
dt{color:var(--dim);font-size:.88rem}
dd{font-size:1.5rem;font-weight:600;line-height:1.3}
.drives{display:grid;grid-template-columns:repeat(auto-fit,minmax(max(20rem,40%),1fr));gap:.4rem}
.drive{justify-content:flex-start;text-align:left;gap:1.3rem;padding:1.1rem 1.2rem;border-radius:var(--R);white-space:normal}
.drive .grow{display:grid;gap:.15rem}
.drive b{display:flex;align-items:center;gap:.5rem;font-size:1.15rem}
.drive small{display:flex;align-items:center;gap:.35rem}
.gauge{width:6.4rem;height:6.4rem;stroke:none}
.gauge circle{fill:none;stroke:var(--free);stroke-width:11}
.gauge circle+circle{stroke:var(--a);transform:rotate(-90deg);transform-origin:center;animation:fill 1.1s var(--ease) both calc(var(--i)*90ms)}
.gauge .full{stroke:var(--bad)}
.gauge text{fill:var(--ink);font:700 17px var(--num);font-stretch:80%;text-anchor:middle;dominant-baseline:middle}
@keyframes fill{from{stroke-dasharray:0 100}}
.go{width:1.3rem;height:1.3rem;color:var(--dim);flex:none;transition:transform .4s var(--ease)}
button:hover>.go{transform:translateX(4px)}
.note{font-size:.92rem;color:var(--dim)}
.progress{position:relative;display:flex;align-items:center;gap:1rem;padding-bottom:.6rem;overflow:hidden}
.progress::before{content:'';position:absolute;inset:auto 0 0;height:4px;border-radius:4px;background:var(--sunk)}
.progress i{position:absolute;inset:auto 0 0;height:4px;border-radius:4px;background:var(--band);transform-origin:left;transition:transform .6s linear}
.progress .sweep{width:32%;animation:sweep 1.5s ease-in-out infinite alternate}
@keyframes sweep{from{transform:translateX(-30%)}to{transform:translateX(245%)}}
.where{display:flex;align-items:center;justify-content:space-between;gap:.5rem 1rem;flex-wrap:wrap;min-height:2.7rem}
.where nav{display:flex;align-items:center;flex-wrap:wrap;min-width:0;margin-left:-.7rem}
.where nav svg{color:var(--dim);width:1rem;height:1rem}
.where nav button{padding:.4rem .7rem;font-size:1.08rem;max-width:20rem}
.where [aria-current]{color:var(--ink);font-weight:700}
.board{display:grid;grid-template-columns:minmax(0,5fr) minmax(0,7fr);gap:1.6rem 3rem;align-items:start}
.ring{position:sticky;top:1.4rem;display:grid;gap:1.1rem;justify-items:center}
.ring .donut{width:min(100%,27rem,max(19rem,100dvh - 25rem))}
.ring .figure{font-size:clamp(1.9rem,15cqi,4rem)}
.ring .figure.small{font-size:clamp(1.3rem,9.8cqi,3.1rem)}
.donut :deep(figcaption)>span{margin-top:.45rem;max-width:min(13rem,54cqi);font-weight:600}
.legend{display:flex;flex-wrap:wrap;justify-content:center;gap:.3rem 1.3rem;margin:0;padding:0;list-style:none;font-size:.92rem;color:var(--dim)}
.legend li{display:flex;align-items:center;gap:.45rem}
.legend i{width:.8rem;height:.8rem;border-radius:.25rem}
.legend b{color:var(--ink)}
.side{display:grid;gap:.8rem;min-width:0}
.cap{display:flex;justify-content:space-between;gap:1rem;font-size:.9rem;padding-inline:.7rem 4rem}
.list{display:grid;grid-template-columns:minmax(0,1fr)}
.entry{display:flex;align-items:center;border-radius:var(--R);transition:opacity .25s}
.main{display:flex;align-items:center;gap:.9rem;flex:1;min-width:0;padding:.55rem .3rem .55rem .7rem;border-radius:var(--R);text-align:left;white-space:normal;justify-content:flex-start}
.main:is(button):active:enabled{transform:none}
label.main{cursor:pointer}
.main .grow>*{display:block}
.mark{display:grid;place-items:center;width:2.5rem;height:2.5rem;border-radius:var(--r);flex:none;color:var(--ink);background:color-mix(in oklab,var(--tone) 24%,transparent);box-shadow:inset 0 -3px 0 var(--tone);overflow:hidden;transition:background .25s}
.lit .mark{background:color-mix(in oklab,var(--tone) 45%,transparent)}
.bar{height:5px;margin-top:.35rem;border-radius:5px;overflow:hidden}
.bar i{display:block;height:100%;min-width:3px;border-radius:5px;transform-origin:left;transition:transform .7s var(--ease)}
.amount{text-align:right;white-space:nowrap;min-width:6.4rem}
.amount small{display:block}
.part{width:4.1rem;text-align:right;font-size:1.05rem}
.lock{display:grid;place-items:center;width:1.4rem;color:var(--dim)}
.gone{opacity:.55}
.filters{display:grid;grid-template-columns:1fr 1fr;gap:.6rem}
.places{display:grid;gap:.7rem;margin-top:1.4rem}
.places>div{display:grid;grid-template-columns:repeat(auto-fit,minmax(24rem,1fr));gap:.1rem 1.2rem}
.place{display:flex;justify-content:flex-start;align-items:center;gap:.9rem;padding:.65rem .8rem;border-radius:var(--R);text-align:left;white-space:normal}
.place>svg:first-child{color:var(--at)}
.place small{display:block}
@media(max-width:1440px){.extra{display:none}}
@media(max-width:980px){.board{grid-template-columns:minmax(0,1fr)}.ring{position:static}.ring .donut{width:min(100%,20rem)}}
@media(max-width:699px){
  dl{order:3;margin:0;width:100%;justify-content:space-between;gap:.4rem 1rem;padding:.6rem 1rem}
  dd{font-size:1.25rem}
  .drives,.places>div{grid-template-columns:minmax(0,1fr)}
  .drive{padding:.7rem .2rem;gap:1rem}.gauge{width:5.4rem;height:5.4rem}
  .where{display:grid;gap:0}
  .where nav{flex-wrap:nowrap;overflow-x:auto;scrollbar-width:none}
  .where nav button{flex:none;max-width:60vw}
  .where .actions{margin-left:-.7rem}
  .segment button{min-height:2.75rem}
  .main{gap:.75rem;padding:.6rem 0}
  .amount{min-width:0;font-size:.98rem}
  .part{width:3.4rem;font-size:1rem}
  .cap{padding-inline:0}
  .entry>.icon{margin-right:-.6rem}
  .place{padding:.6rem 0}
}
.apps{display:grid;justify-items:center;text-align:center}
</style>
