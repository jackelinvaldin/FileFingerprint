<script setup>
import {computed,onMounted,ref,watch} from 'vue'
import {Plus,TriangleAlert,X,SlidersHorizontal,FolderX,ClipboardPaste,CircleHelp,Palette,Trash2,RotateCcw,Eraser,ListChecks,FolderSearch,ChartPie,FileSearch,ExternalLink,Share2,FolderOpen,Copy,Fingerprint} from 'lucide-vue-next'
import {useWorkspace,configDefault,fmt,size,sum,filename,titleFor,statusName,stamp,placeOf} from '../lib/model'
import {duration} from '../lib/duration'
import {fileSymbol} from '../lib/fileTypes'
import Pick from './Pick.vue'
import Stepper from './Stepper.vue'
import Slider from './Slider.vue'
import TypePicker from './TypePicker.vue'
import Personalize from './Personalize.vue'
import HelpGuide from './HelpGuide.vue'
const ws=useWorkspace()
const headings={settings:'扫描设置',exclusions:'排除目录',path:'粘贴文件夹路径',help:'使用帮助',display:'个性化',plan:'移到回收站？',restore:'还原文件',restoreAll:'还原所有文件？',purge:'彻底删除文件？',emptyBin:'清空回收站？',clear:'清空全部记录？',findPath:'粘贴查找路径',spacePath:'粘贴分析路径',spaceMove:'移到回收站？',metrics:'扫描详情',file:'文件'}
const symbols={settings:SlidersHorizontal,exclusions:FolderX,path:ClipboardPaste,help:CircleHelp,display:Palette,plan:Trash2,restore:RotateCcw,restoreAll:RotateCcw,purge:Trash2,emptyBin:Trash2,clear:Eraser,findPath:FolderSearch,spacePath:ChartPie,spaceMove:Trash2,metrics:ListChecks,file:FileSearch}
function within(path){ws.close();ws.scanFolder(path.slice(0,path.lastIndexOf('/')))}
const units=[[1,'B'],[1024,'KB'],[1048576,'MB'],[1073741824,'GB']]
const strategies=[['prefilter','先按大小筛选（推荐）','只对大小相同的文件计算指纹'],['full','全量计算指纹','用作对照实验，耗时更长']]
const sheets=['settings','help','display','metrics']
const el=ref(null),shown=ref(null)
let timer
// The last content stays in place while the dialog animates away.
watch(()=>ws.modal,(now)=>{
  clearTimeout(timer)
  if(now){shown.value=now}
  else timer=setTimeout(()=>shown.value=null,300)
})
onMounted(()=>ws.dialog=el.value)
const modal=computed(()=>ws.modal||shown.value)
const kind=computed(()=>modal.value?.kind)
const locked=computed(()=>ws.busy||!ws.modal)
const clearBlocked=computed(()=>ws.reviews.some(o=>o.kind!=='recycle'))
const stats=computed(()=>ws.stats)
const singles=computed(()=>[modal.value?.item].flat().filter(f=>f?.single).length)
const facts=computed(()=>{
  const task=ws.current,s=stats.value
  if(!task)return []
  return ws.aiResult?[['状态',statusName[task.status]],['扫描方式','AI 图片扫描'],['判别模型','同源判别模型 v1'],['特征提取','MobileNetV2'],['找到图片',fmt(s.found)+' 张'],['成功分析',fmt(s.ai_valid)+' 张'],['复用特征',fmt(s.ai_cached)+' 张'],['跳过图片',fmt(s.ai_skipped)+' 张'],['AI 推荐',fmt(s.ai_pairs)+' 对'],['运行时间',duration(s.elapsed)],['异常记录',fmt(s.errors)+' 条']]
  :[['状态',statusName[task.status]],['扫描方式',task.config.strategy==='full'?'全量指纹':'大小预筛选'],['最小文件',size(task.config.min_size)],['文件类型',task.config.extensions||'全部'],['图片比对',task.config.images?'开启':'关闭'],['计算指纹',fmt(s.hashed)+' 份'],['运行时间',duration(s.elapsed)],['逻辑读取量',size(s.read_bytes)],['采样峰值内存',size(s.peak_memory)],['异常记录',fmt(s.errors)+' 条']]
})
</script>

<template>
  <dialog ref="el" aria-labelledby="dialogTitle" :class="{sheet:sheets.includes(kind)}" @cancel.prevent="!ws.busy&&ws.close()" @click.self="!ws.busy&&ws.close()">
    <template v-if="modal">
      <div class="dialog-head"><h2 id="dialogTitle"><span class="tile"><component :is="symbols[kind]"/></span>{{headings[kind]}}</h2><button aria-label="关闭对话框" class="icon" @click="ws.close()" :disabled="locked"><X/></button></div>
      <div class="dialog-main fades" :key="kind">
        <template v-if="kind==='settings'">
          <TypePicker :draft="ws.draft" @change="change=>Object.assign(ws.draft,change)"/>
          <div class="field"><b>最小文件大小</b><div class="row"><Stepper v-model="ws.draft.min" aria-label="最小文件大小"/><Pick class="unit" v-model="ws.draft.unit" :options="units" label="大小单位"/></div></div>
        </template>
        <div v-if="kind==='settings'||kind==='exclusions'" class="field">
          <div class="row"><label for="excludes" class="grow"><b>排除路径</b></label><button class="text accent" :disabled="locked" @click="ws.pick(true)"><Plus/>选择目录</button></div>
          <textarea id="excludes" v-model="ws.draft.excludes" spellcheck="false" placeholder="每行填写一个完整路径"></textarea><small>两种扫描模式都将跳过这些目录。</small>
        </div>
        <template v-if="kind==='settings'">
          <div class="field"><b>检测策略</b><Pick v-model="ws.draft.strategy" :options="strategies" label="检测策略"/><small>两种策略都会核验 SHA-256 和文件内容。</small></div>
          <label class="field" v-if="ws.draft.images"><span class="row"><b class="grow">图片最大汉明距离</b><b class="num">{{ws.draft.distance}}</b></span><Slider :max="32" v-model="ws.draft.distance" aria-label="图片最大汉明距离"/><small>数值越小，筛选越严格。默认值为 6。</small></label>
        </template>
        <label v-if="kind==='path'" class="field">每行一个文件夹<textarea data-initial spellcheck="false" :style="{'--rows':4}" v-model="ws.paste" placeholder="例如 /storage/emulated/0/Download"></textarea><small>可以从文件管理器复制路径，粘贴到这里。</small></label>
        <label v-if="kind==='findPath'" class="field">每行一个文件夹<textarea data-initial spellcheck="false" :style="{'--rows':4}" v-model="ws.paste" placeholder="例如 /storage/emulated/0/Download"></textarea><small>可以从文件管理器复制路径，粘贴到这里。</small></label>
        <label v-if="kind==='spacePath'" class="field">每行一个文件夹<textarea data-initial spellcheck="false" :style="{'--rows':4}" v-model="ws.paste" placeholder="例如 /storage/emulated/0"></textarea><small>可以从文件管理器复制路径，粘贴到这里。</small></label>
        <template v-if="kind==='spaceMove'">
          <p class="lead">已选 <b class="num">{{fmt(ws.space.picked.length)}}</b> 个文件，共 <b class="num">{{size(sum(ws.space.picked))}}</b>。请核对以下路径。</p>
          <div class="recycleList fades">
            <div class="wrap" v-for="f in ws.space.picked" :key="f.id"><component :is="fileSymbol(f.name)"/><span><b>{{f.name}}</b><small>{{placeOf(f.path)}}</small></span></div>
          </div>
          <p class="bad">这些文件可能没有其他副本，请确认不再需要。</p>
          <p>文件将移到本软件的回收站，可以随时还原。彻底删除后才会释放空间。大文件需要先计算指纹，会多花一些时间。</p>
        </template>
        <template v-if="kind==='file'">
          <div class="about"><span class="tile"><component :is="fileSymbol(modal.item.name)"/></span><div class="grow wrap"><b>{{modal.item.name}}</b><small class="num"><template v-if="modal.item.size!=null">{{size(modal.item.size)}}</template><template v-if="modal.item.mtime">，修改于 {{stamp(modal.item.mtime)}}</template></small></div></div>
          <p class="wrap path">{{modal.item.path}}</p>
          <div class="does">
            <button :disabled="ws.busy" @click="ws.openFile(modal.item.path)"><ExternalLink/>打开</button>
            <button :disabled="ws.busy" @click="ws.openFile(modal.item.path,true)"><Share2/>分享</button>
            <button :disabled="ws.busy" @click="ws.reveal(modal.item.path)"><FolderOpen/>定位</button>
            <button @click="ws.copyPath(modal.item.path)"><Copy/>复制路径</button>
          </div>
          <button class="outline" :disabled="ws.busy||!!ws.active" @click="within(modal.item.path)"><Fingerprint/>在所在文件夹查找重复文件</button>
        </template>
        <Personalize v-if="kind==='display'"/>
        <HelpGuide v-if="kind==='help'"/>
        <template v-if="kind==='plan'&&ws.plan">
          <p class="lead">已选 <b class="num">{{ws.plan.count}}</b> 份文件，共 <b class="num">{{size(ws.plan.bytes)}}</b>。请核对以下路径。</p>
          <div class="recycleList fades">
            <div class="wrap" v-for="item in ws.plan.items" :key="item.file.id"><component :is="fileSymbol(item.file.name)"/><span><b>{{item.file.name}}</b><small>{{placeOf(item.file.path)}}</small></span></div>
          </div>
          <p>文件将移到本软件的回收站，仍占用存储空间，可以随时还原。</p>
        </template>
        <template v-if="kind==='clear'">
          <p>将清空 {{ws.tasks.length}} 次扫描、全部图片标记、AI 学习样本、识别结果和特征缓存，以及 {{ws.ops.length}} 条操作记录，同时清除快速查找和存储分析的结果。记录清空后无法找回。</p>
          <p v-if="clearBlocked" class="bad">请先在“需核查”中检查未完成的操作。</p><p v-else>清空记录不会删除文件。回收站中的文件仍可还原。</p>
        </template>
        <template v-if="kind==='restore'">
          <div class="wrap"><b>原位置</b><p>{{modal.item.original}}</p></div>
          <label class="field">新文件名（可选）<input data-initial autocomplete="off" spellcheck="false" v-model="ws.rename" placeholder="含扩展名，留空按原名还原"></label><p>同名文件不会被覆盖。发生冲突时，请换一个名称。</p>
        </template>
        <template v-if="['restoreAll','emptyBin','purge'].includes(kind)">
          <div v-if="kind==='purge'" class="wrap"><b>{{filename(modal.item.original)}}</b> <span class="num">{{size(modal.item.size)}}</span><p>{{modal.item.original}}</p></div>
          <template v-else>
            <p class="lead">本软件回收站中共有 <b class="num">{{fmt(modal.item.length)}}</b> 份文件，共 <b class="num">{{size(sum(modal.item))}}</b>。</p>
            <details><summary>核对文件列表</summary>
              <div class="recycleList fades"><div v-for="f in modal.item" :key="f.id" class="wrap">{{f.original}}</div></div>
            </details>
          </template>
          <p v-if="kind==='restoreAll'">将按原名还原到原位置。遇到同名文件会跳过，可稍后单独改名还原。</p>
          <template v-else>
            <p class="bad">{{kind==='purge'?'这份文件':'回收站内的所有文件'}}将被彻底删除，无法撤销。</p>
            <p v-if="singles">{{kind==='purge'?'它':'其中 '+fmt(singles)+' 份'}}来自存储分析，没有核对过其他副本，删除后无法找回。</p>
            <p v-if="kind!=='purge'||!singles">删除前会再次核对另一份副本。无法确认内容一致的文件将留在回收站。</p>
          </template>
          <div v-if="ws.busy&&Array.isArray(modal.item)" role="status" class="batch"><i :style="{transform:'scaleX('+ws.progress/modal.item.length+')'}"/><small class="num">已检查 {{ws.progress}} / {{modal.item.length}} 份</small></div>
        </template>
        <template v-if="kind==='metrics'&&ws.current">
          <div><h3>{{titleFor(ws.current)}}</h3><p v-for="root in ws.current.config.roots" :key="root" class="wrap">{{root}}</p></div>
          <dl><div v-for="[k,v] in facts" :key="k"><dt>{{k}}</dt><dd class="wrap num">{{v}}</dd></div></dl>
          <p v-if="ws.aiResult">计时包含查找图片、提取特征、匹配和保存结果。匹配分用于排序，不能作为清理依据。</p>
          <p v-else>运行时间从扫描开始算到结果写入本机数据库。读取量统计指纹计算和内容核验，不含图片解码。内存包含程序本身开销。</p>
          <details><summary>排除目录（含系统默认项）</summary><p class="wrap" v-for="x in ws.current.config.excludes" :key="x">{{x}}</p></details>
        </template>
      </div>
      <div v-if="ws.msg&&(ws.msg.error||kind==='file')" class="alert wrap modalError" :class="{fine:!ws.msg.error}" role="alert"><component :is="ws.msg.error?TriangleAlert:ListChecks"/><span class="grow">{{ws.msg.text}}</span></div>
      <div v-if="!['help','display','metrics','file'].includes(kind)" class="dialog-footer">
        <button v-if="kind==='settings'" class="text" @click="Object.assign(ws.draft,configDefault())" :disabled="locked">恢复默认</button>
        <button v-else class="outline" @click="ws.close()" :disabled="locked">取消</button>
        <button v-if="kind==='settings'||kind==='exclusions'" class="primary" :disabled="locked" @click="ws.saveConfig()">应用设置</button>
        <button v-if="kind==='path'" class="primary" :disabled="locked||!ws.paste.trim()" @click="ws.submitPaste()">添加文件夹</button>
        <button v-if="kind==='findPath'" class="primary" :disabled="locked||!ws.paste.trim()" @click="ws.finder.paste(ws.paste)">开始查找</button>
        <button v-if="kind==='spacePath'" class="primary" :disabled="locked||!ws.paste.trim()" @click="ws.space.paste(ws.paste)">开始分析</button>
        <button v-if="kind==='spaceMove'" class="primary" :disabled="locked||!ws.space.picked.length" @click="ws.space.move()">确认移到回收站</button>
        <button v-if="kind==='plan'" class="primary" :disabled="locked" @click="ws.execute()">{{ws.busy?'正在核对并回收…':'确认移到回收站'}}</button>
        <button v-if="kind==='restore'||kind==='restoreAll'" class="primary" :disabled="locked" @click="ws.manageBin()">{{ws.busy?'正在还原…':kind==='restore'?'确认还原':'确认全部还原'}}</button>
        <button v-if="kind==='purge'||kind==='emptyBin'" class="destructive" :disabled="locked" @click="ws.manageBin()">{{ws.busy?'正在核对…':kind==='purge'?'确认彻底删除':'确认清空回收站'}}</button>
        <button v-if="kind==='clear'" class="destructive" :disabled="locked||clearBlocked" @click="ws.clearHistory()">确认清空</button>
      </div>
    </template>
  </dialog>
</template>

<style scoped>
.unit{width:6.2rem;flex:none}
.lead b{color:var(--ink);font-size:1.45rem;font-weight:700}
.recycleList{display:grid;gap:.2rem;max-height:17rem;overflow:auto;border-radius:var(--r);background:var(--well);padding:.5rem}
.recycleList>div{display:flex;gap:.8rem;padding:.45rem .6rem;font-size:.95rem}
.recycleList svg{color:var(--dim);margin-top:.25rem}
.recycleList small{display:block}
.modalError{width:auto;margin:0 1.25rem 1rem}
.fine{background:var(--wash);color:var(--at)}
.about{display:flex;align-items:center;gap:1rem}
.about b,.about small{display:block}
.path{font-size:.92rem}
.does{display:grid;grid-template-columns:repeat(4,1fr);gap:.4rem}
.does button{display:grid;justify-items:center;gap:.45rem;padding:.9rem 0;border-radius:var(--R);background:var(--well);font-size:.92rem}
.does svg{width:1.4rem;height:1.4rem;color:var(--at)}
.batch{display:grid;gap:.4rem}
.batch i{height:4px;border-radius:4px;background:var(--band);transform-origin:left;transition:transform .3s}
dl{display:grid;grid-template-columns:1fr 1fr;gap:1.1rem 1rem}
dt{color:var(--dim);font-size:.88rem}dd{font-size:1.25rem;font-weight:600}
</style>
