<script setup>
import {computed, nextTick, onBeforeUnmount, ref, watch} from 'vue'
import {ChevronLeft, ChevronRight, ImageOff, LoaderCircle, Maximize2, X, ZoomIn, ZoomOut} from 'lucide-vue-next'

const props = defineProps({
  file: {type: Object, required: true},
  files: {type: Array, default: () => []},
  variant: {type: String, default: 'thumb'}
})

function src(f, size){
  const id = encodeURIComponent(f.id)
  if(f.inFinder)return '/api/finder/files/' + id + '/image?size=' + size
  return (f.inBin ? '/api/bin/' + id + '/image' : '/api/images/' + id) + '?size=' + size
}
const smallFailed = ref(false), trigger = ref(null), viewer = ref(null), stage = ref(null)
const items = ref([]), index = ref(0), current = computed(() => items.value[index.value])
const image = ref(''), failure = ref(''), resolution = ref('')
const zoom = ref(1), x = ref(0), y = ref(0), grabbed = ref(false), picture = ref(null)
let controller, observer, drag, clearing
const strip = ref(null)
// Up to 21 neighbours are enough to browse. A gallery can hold thousands.
const near = computed(() => {
  const from = Math.max(0, Math.min(index.value - 10, items.value.length - 21))
  return items.value.slice(from, from + 21).map((f, i) => ({f, at: from + i}))
})
const calm = () => document.documentElement.classList.contains('still') || matchMedia('(prefers-reduced-motion: reduce)').matches
watch([() => props.file.id, () => props.file.inBin], () => { smallFailed.value = false })

function reset(){
  zoom.value = 1
  x.value = y.value = 0
  endDrag()
}
function disposeImage(){
  controller?.abort()
  if (image.value) URL.revokeObjectURL(image.value)
  image.value = ''
}
async function load(i){
  if(i < 0 || i >= items.value.length) return
  disposeImage()
  index.value = i
  reset()
  failure.value = resolution.value = ''
  nextTick(() => strip.value?.querySelector('[aria-current]')?.scrollIntoView({block:'nearest', inline:'center', behavior: calm() ? 'instant' : 'smooth'}))
  controller = new AbortController()
  const {signal} = controller
  try {
    const response = await fetch(src(current.value, 'large'), {signal, cache:'no-store'})
    if(!response.ok){
      const info = await response.json().catch(() => ({}))
      if(!signal.aborted) failure.value = info.detail || '图片已不可用，请刷新后重试。'
      return
    }
    const blob = await response.blob()
    if(signal.aborted) return
    resolution.value = response.headers.get('X-Image-Width') + ' × ' + response.headers.get('X-Image-Height')
    image.value = URL.createObjectURL(blob)
  } catch {
    if(!signal.aborted) failure.value = '暂时无法打开图片，请重试。'
  }
}
async function open(){
  clearTimeout(clearing)
  observer?.disconnect()
  // The parent may pass a whole group, including non-images or removed files.
  const group = props.files.filter(f => Boolean(f.inFinder) === Boolean(props.file.inFinder) && Boolean(f.inBin) === Boolean(props.file.inBin)
    && /\.(jpe?g|tiff?|gif|png|webp|bmp)$/i.test(f.name)
    && (!f.availability || (f.inBin ? f.availability === 'isolated' : ['original', 'restored'].includes(f.availability))))
  items.value = group.some(f => f.id === props.file.id) ? group : [props.file]
  const start = items.value.findIndex(f => f.id === props.file.id)
  index.value = start
  await nextTick()
  if(!viewer.value) return
  viewer.value.showModal()
  observer = new ResizeObserver(() => pan(x.value, y.value))
  observer.observe(stage.value)
  load(start)
  // The picture leaves its thumbnail and lands on the stage.
  const from = trigger.value.getBoundingClientRect(), to = stage.value.getBoundingClientRect()
  if(calm() || !from.width) return
  stage.value.animate([
    {transform:'translate(' + (from.x + from.width/2 - to.x - to.width/2) + 'px,' + (from.y + from.height/2 - to.y - to.height/2) + 'px) scale(' + Math.max(from.width/to.width, from.height/to.height) + ')', opacity:.4},
    {transform:'none', opacity:1}
  ], {duration:460, easing:'cubic-bezier(.22,1,.36,1)'})
}
function closed(){
  observer?.disconnect()
  controller?.abort()
  // Keep the picture until the closing transition has finished.
  clearing = setTimeout(() => { disposeImage(); items.value = [] }, 260)
  trigger.value?.focus({preventScroll:true})
}
onBeforeUnmount(() => {clearTimeout(clearing); observer?.disconnect(); disposeImage()})

function pan(left, top){
  if(!stage.value || !picture.value) return
  const maxX = Math.max(0, (picture.value.clientWidth * zoom.value - stage.value.clientWidth) / 2)
  const maxY = Math.max(0, (picture.value.clientHeight * zoom.value - stage.value.clientHeight) / 2)
  x.value = Math.min(maxX, Math.max(-maxX, left))
  y.value = Math.min(maxY, Math.max(-maxY, top))
}
function scale(factor, point){
  if(!picture.value || !stage.value) return
  const box = stage.value.getBoundingClientRect()
  const cx = point ? point.clientX - box.x - box.width/2 : 0
  const cy = point ? point.clientY - box.y - box.height/2 : 0
  const old = zoom.value
  zoom.value = Math.max(1, Math.min(8, old * factor))
  pan(cx + (x.value - cx) * zoom.value/old, cy + (y.value - cy) * zoom.value/old)
}
function startDrag(e){
  if(e.button !== 0 || !picture.value || zoom.value <= 1) return
  drag = {id:e.pointerId, dx:e.clientX - x.value, dy:e.clientY - y.value}
  stage.value.setPointerCapture(e.pointerId)
  grabbed.value = true
}
function move(e){
  if(drag?.id === e.pointerId) pan(e.clientX - drag.dx, e.clientY - drag.dy)
}
function endDrag(){drag = null; grabbed.value = false}
function key(e){
  if(e.ctrlKey || e.metaKey || e.altKey) return
  switch(e.key){
    case 'ArrowLeft': load(index.value - 1); break
    case 'ArrowRight': load(index.value + 1); break
    case '+': case '=': scale(1.25); break
    case '-': scale(0.8); break
    case '0': reset(); break
    default: return
  }
  e.preventDefault()
}
</script>

<template>
  <button ref="trigger" type="button" class="picture-trigger" :class="'picture-'+variant" :aria-label="'预览 '+file.name"
          aria-haspopup="dialog" :title="smallFailed?'预览不可用，点击查看原因':'点击预览 '+file.name" @click.stop.prevent="open">
    <img v-if="!smallFailed" :src="src(file, variant)" :alt="file.name" loading="lazy" decoding="async" draggable="false" @error="smallFailed=true">
    <span v-else class="unavailable"><ImageOff/><span v-if="variant!=='thumb'">无法预览</span></span>
  </button>
  <Teleport to="body">
    <dialog v-if="current" ref="viewer" class="photo-viewer" :aria-label="'图片预览 '+current.name" @keydown.stop="key" @close="closed">
      <div class="photo-top">
        <div aria-live="polite" class="grow">
          <h3 class="cut" :title="current.name">{{current.name}}</h3>
          <small class="cut" :title="current.path">{{current.inBin?'原位置 ':''}}{{current.path}}</small>
        </div>
        <small v-if="resolution" class="num">{{resolution}}</small>
        <button class="icon" type="button" autofocus aria-label="关闭预览" title="关闭预览 (Esc)" @click="viewer.close()"><X/></button>
      </div>
      <div ref="stage" class="photo-stage" :class="{zoomed:zoom>1, grabbed}"
           @wheel.prevent="scale(Math.exp(-Math.sign($event.deltaY)*0.18), $event)"
           @dblclick="zoom>1 ? reset() : scale(2, $event)" @pointerdown="startDrag" @pointermove="move"
           @pointerup="endDrag" @pointercancel="endDrag" @lostpointercapture="endDrag">
        <div v-if="failure" class="photo-feedback" role="alert"><ImageOff/><p>{{failure}}</p><button type="button" class="outline" @click="load(index)">重试</button></div>
        <img v-else-if="image" ref="picture" :key="current.id" :src="image" :alt="current.name" draggable="false"
             :style="{transform:'translate('+x+'px,'+y+'px) scale('+zoom+')'}" @error="failure='图片暂时无法显示，请重试。'">
        <div v-else class="photo-feedback" role="status"><LoaderCircle class="spin"/>正在加载图片…</div>
      </div>
      <div class="photo-tools">
        <div v-if="items.length>1" class="set">
          <button type="button" class="icon" :disabled="!index" title="上一张 (←)" aria-label="上一张" @click="load(index-1)"><ChevronLeft/></button>
          <span aria-live="polite" class="num">{{index+1}} / {{items.length}}</span>
          <button type="button" class="icon" :disabled="index===items.length-1" title="下一张 (→)" aria-label="下一张" @click="load(index+1)"><ChevronRight/></button>
        </div>
        <div v-if="items.length>1" ref="strip" class="film" aria-hidden="true">
          <button v-for="{f,at} in near" :key="f.id" type="button" tabindex="-1" :aria-current="at===index?'true':null" @click="load(at)"><img :src="src(f,'thumb')" alt="" loading="lazy" decoding="async" draggable="false"></button>
        </div>
        <div v-if="image&&!failure" class="set zoom">
          <button type="button" class="icon" :disabled="zoom<=1" aria-label="缩小" title="缩小 (-)" @click="scale(0.8)"><ZoomOut/></button>
          <span class="num">{{Math.round(zoom*100)}}%</span>
          <button type="button" class="icon" :disabled="zoom>=8" aria-label="放大" title="放大 (+)" @click="scale(1.25)"><ZoomIn/></button>
          <button type="button" class="icon" title="适应窗口 (0)" aria-label="适应窗口" @click="reset"><Maximize2/></button>
        </div>
      </div>
    </dialog>
  </Teleport>
</template>

<style scoped>
.picture-trigger{display:flex;overflow:hidden;flex:none;cursor:zoom-in;padding:0;border-radius:var(--r);background:var(--sunk);color:var(--dim)}
.picture-thumb{height:3.4rem;width:3.4rem}
.picture-compare{width:100%;height:14rem}
.picture-gallery{width:100%}
/* The real proportions replace 4:3 as soon as the picture is known. */
.picture-gallery img{height:auto;aspect-ratio:auto 4/3;max-height:34rem}
.picture-gallery .unavailable{aspect-ratio:4/3}
img{display:block;width:100%;height:100%;object-fit:contain;transition:transform .6s var(--ease)}
:is(.picture-thumb,.picture-gallery) img{object-fit:cover}
.picture-trigger:is(:hover,:focus-visible) img{transform:scale(1.05)}
.unavailable,.photo-feedback{display:grid;place-items:center;align-content:center;gap:.6rem;text-align:center;width:100%;height:100%;white-space:normal}
dialog.photo-viewer{
  --ink:oklch(.96 .005 250);--dim:oklch(.76 .012 250);--sunk:oklch(.32 .012 250);--line:oklch(.4 .012 250);--pane:oklch(.24 .01 250);
  width:100vw;height:100dvh;max-height:none;border-radius:0;background:oklch(.165 .008 250);color:var(--ink);box-shadow:none;transform:none
}
.photo-viewer[open]{transform:none}
@starting-style{dialog.photo-viewer[open]{opacity:0;transform:none}}
.photo-top,.photo-tools{display:flex;align-items:center;gap:1.2rem;padding:.9rem 1.4rem;position:relative;z-index:1}
.photo-top h3,.photo-top small{display:block}
.photo-stage{flex:1;min-height:0;display:grid;grid-template:minmax(0,1fr) / minmax(0,1fr);place-items:center;overflow:hidden;touch-action:none;user-select:none}
.photo-stage.zoomed{cursor:grab}
.photo-stage.grabbed{cursor:grabbing}
.photo-stage img{width:auto;height:auto;max-width:100%;max-height:100%;pointer-events:none;animation:arrive .3s var(--ease);transition:transform .2s var(--ease)}
.photo-stage.grabbed img{transition:none}
@keyframes arrive{from{opacity:0}}
.photo-tools{min-height:5rem;justify-content:space-between}
.set{display:flex;align-items:center;gap:.2rem}
.set span{min-width:3.7rem;text-align:center}
.zoom{margin-left:auto}
.film{flex:1;min-width:0;display:flex;gap:.35rem;overflow-x:auto;scrollbar-width:none;padding:.3rem}
.film button{flex:none;width:3.1rem;height:3.1rem;padding:0;overflow:hidden;border-radius:8px;opacity:.45;background:var(--sunk);transition:opacity .25s,width .4s var(--ease)}
.film button:first-child{margin-left:auto}.film button:last-child{margin-right:auto}
.film button:hover{opacity:.85}
.film [aria-current]{opacity:1;width:4.4rem}
.film img{object-fit:cover}
@media(max-width:720px){.film,.photo-top>small{display:none}.photo-top,.photo-tools{padding-inline:.8rem}}
</style>
