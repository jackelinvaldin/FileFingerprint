<script setup>
import {computed, nextTick, onBeforeUnmount, ref, watch} from 'vue'
import {useWorkspace, isImage} from '../lib/model'
import {haptic} from '../lib/native'
import {ChevronLeft, ChevronRight, ImageOff, Maximize2, X, ZoomIn, ZoomOut, Share2, ExternalLink} from 'lucide-vue-next'

const props = defineProps({
  file: {type: Object, required: true},
  files: {type: Array, default: () => []},
  variant: {type: String, default: 'thumb'}
})

const ws = useWorkspace()
function src(f, size){
  const id = encodeURIComponent(f.id)
  if(f.inFinder)return '/api/finder/files/' + id + '/image?size=' + size
  return (f.inBin ? '/api/bin/' + id + '/image' : '/api/images/' + id) + '?size=' + size
}
const smallFailed = ref(false), trigger = ref(null), viewer = ref(null), stage = ref(null)
const items = ref([]), index = ref(0), current = computed(() => items.value[index.value])
const image = ref(''), ready = ref(false), failure = ref(''), resolution = ref('')
// The picture is moved without Vue, one style per frame. zoom only feeds the buttons.
const zoom = ref(1), picture = ref(null), slide = ref(null), bare = ref(false)
let x = 0, y = 0, scaleNow = 1, controller, observer, clearing
const strip = ref(null)
// Up to 21 neighbours are enough to browse. A gallery can hold thousands.
const near = computed(() => {
  const from = Math.max(0, Math.min(index.value - 10, items.value.length - 21))
  return items.value.slice(from, from + 21).map((f, i) => ({f, at: from + i}))
})
const calm = () => document.documentElement.classList.contains('still') || matchMedia('(prefers-reduced-motion: reduce)').matches
watch([() => props.file.id, () => props.file.inBin], () => { smallFailed.value = false })

function reset(){
  zoom.value = scaleNow = 1
  x = y = 0
  paint(true)
}
function disposeImage(){
  controller?.abort()
  if (image.value) URL.revokeObjectURL(image.value)
  image.value = ''
  ready.value = false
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
    && isImage(f.name)
    && (!f.availability || (f.inBin ? f.availability === 'isolated' : ['original', 'restored'].includes(f.availability))))
  items.value = group.some(f => f.id === props.file.id) ? group : [props.file]
  const start = items.value.findIndex(f => f.id === props.file.id)
  index.value = start
  await nextTick()
  if(!viewer.value) return
  viewer.value.showModal()
  bare.value = false
  observer = new ResizeObserver(() => pan(x, y))
  observer.observe(stage.value)
  load(start)
  // The picture leaves its thumbnail and lands on the stage.
  const from = trigger.value.getBoundingClientRect(), to = stage.value.getBoundingClientRect()
  if(calm() || !from.width) return
  slide.value.animate([
    {transform:'translate(' + (from.x + from.width/2 - to.x - to.width/2) + 'px,' + (from.y + from.height/2 - to.y - to.height/2) + 'px) scale(' + Math.max(from.width/to.width, from.height/to.height) + ')', opacity:.4},
    {transform:'none', opacity:1}
  ], {duration:380, easing:'cubic-bezier(.22,1,.36,1)'})
}
function closed(){
  clearTimeout(single)
  fingers.clear()
  act = null
  observer?.disconnect()
  controller?.abort()
  // Keep the picture until the closing transition has finished.
  clearing = setTimeout(() => { settle(); disposeImage(); items.value = [] }, 260)
  trigger.value?.focus({preventScroll:true})
}
onBeforeUnmount(() => {clearTimeout(clearing); observer?.disconnect(); disposeImage()})

function paint(smooth){
  const el = picture.value
  if(!el) return
  el.style.transition = smooth && !calm() ? '' : 'none'
  el.style.transform = scaleNow === 1 && !x && !y ? '' : 'translate(' + x + 'px,' + y + 'px) scale(' + scaleNow + ')'
}
function pan(left, top, smooth){
  if(!stage.value || !picture.value) return
  const maxX = Math.max(0, (picture.value.clientWidth * scaleNow - stage.value.clientWidth) / 2)
  const maxY = Math.max(0, (picture.value.clientHeight * scaleNow - stage.value.clientHeight) / 2)
  x = Math.min(maxX, Math.max(-maxX, left))
  y = Math.min(maxY, Math.max(-maxY, top))
  paint(smooth)
}
// Keeps the spot (cx, cy), measured from the middle of the stage, under the fingers.
function zoomTo(next, cx = 0, cy = 0, smooth = false, low = 1){
  const old = scaleNow
  scaleNow = Math.max(low, Math.min(8, next))
  pan(cx + (x - cx) * scaleNow/old, cy + (y - cy) * scaleNow/old, smooth)
}
function scale(factor){zoomTo(scaleNow * factor, 0, 0, true); zoom.value = scaleNow}
const middle = (px, py) => {const b = stage.value.getBoundingClientRect(); return [px - b.x - b.width/2, py - b.y - b.height/2]}

// One finger pans a zoomed picture, turns the pages sideways or pulls the picture away
// downwards. Two fingers zoom.
const fingers = new Map()
let act = null, tap = null, single
function down(e){
  if(e.button) return
  fingers.set(e.pointerId, e)
  stage.value.setPointerCapture(e.pointerId)
  if(fingers.size === 2) begin()
  else if(fingers.size === 1) act = {kind:scaleNow > 1 ? 'pan' : '', sx:e.clientX, sy:e.clientY, ox:x, oy:y, t:e.timeStamp}
}
function begin(){
  settle()
  const [a, b] = [...fingers.values()], [cx, cy] = middle((a.clientX + b.clientX)/2, (a.clientY + b.clientY)/2)
  act = {kind:'pinch', far:Math.hypot(a.clientX - b.clientX, a.clientY - b.clientY), from:scaleNow, cx, cy}
}
function move(e){
  if(!fingers.has(e.pointerId) || !act) return
  fingers.set(e.pointerId, e)
  if(act.kind === 'pinch'){
    if(fingers.size < 2) return
    const [a, b] = [...fingers.values()], [cx, cy] = middle((a.clientX + b.clientX)/2, (a.clientY + b.clientY)/2)
    x += cx - act.cx; y += cy - act.cy; act.cx = cx; act.cy = cy
    zoomTo(act.from * Math.hypot(a.clientX - b.clientX, a.clientY - b.clientY) / act.far, cx, cy, false, .8)
    return
  }
  const dx = e.clientX - act.sx, dy = e.clientY - act.sy
  if(act.kind === 'pan') return pan(act.ox + dx, act.oy + dy)
  if(!act.kind){
    if(Math.hypot(dx, dy) < 9) return
    act.kind = Math.abs(dx) > Math.abs(dy) ? 'turn' : dy > 0 ? 'pull' : 'none'
  }
  slide.value.style.transition = 'none'
  if(act.kind === 'turn'){
    const end = dx > 0 ? !index.value : index.value === items.value.length - 1
    slide.value.style.transform = 'translateX(' + dx * (end ? .28 : 1) + 'px)'
  }else if(act.kind === 'pull'){
    const d = Math.max(0, dy)
    slide.value.style.transform = 'translate(' + dx * .6 + 'px,' + d + 'px) scale(' + Math.max(.6, 1 - d/1400) + ')'
    viewer.value.style.setProperty('--fade', Math.max(.25, 1 - d/520))
  }
}
function settle(){
  if(!slide.value) return
  slide.value.style.transition = ''
  slide.value.style.transform = ''
  viewer.value.style.removeProperty('--fade')
}
async function turn(step){
  const to = index.value + step
  if(to < 0 || to >= items.value.length) return settle()
  haptic('tick')
  const el = slide.value, width = stage.value.clientWidth
  if(!calm()) await el.animate([{}, {transform:'translateX(' + -step * width + 'px)'}], {duration:130, easing:'ease-out'}).finished.catch(() => {})
  el.style.transition = 'none'
  el.style.transform = ''
  load(to)
  if(!calm()) el.animate([{transform:'translateX(' + step * width * .4 + 'px)', opacity:0}, {transform:'none', opacity:1}], {duration:240, easing:'cubic-bezier(.22,1,.36,1)'})
}
function up(e){
  if(!fingers.delete(e.pointerId) || !act) return
  const {kind, sx, sy, t} = act, dx = e.clientX - sx, dy = e.clientY - sy, speed = 1 / Math.max(1, e.timeStamp - t)
  if(kind === 'pinch'){
    if(scaleNow < 1.02) reset()
    zoom.value = scaleNow
    const [rest] = fingers.values()
    act = rest ? {kind:scaleNow > 1 ? 'pan' : 'none', sx:rest.clientX, sy:rest.clientY, ox:x, oy:y, t:e.timeStamp} : null
    return
  }
  act = null
  if(e.type !== 'pointerup') return settle()
  if(kind === 'turn') return Math.abs(dx) > stage.value.clientWidth * .24 || Math.abs(dx) * speed > .5 ? turn(dx > 0 ? -1 : 1) : settle()
  if(kind === 'pull') return dy > 130 || dy > 40 && dy * speed > .7 ? viewer.value.close() : settle()
  if(kind === 'none' || Math.hypot(dx, dy) > 9) return
  // Two taps zoom to that spot, one shows only the picture.
  clearTimeout(single)
  if(tap && e.timeStamp - tap.t < 300 && Math.hypot(e.clientX - tap.x, e.clientY - tap.y) < 40){
    tap = null
    if(scaleNow > 1) reset()
    else zoomTo(2.5, ...middle(e.clientX, e.clientY), true)
    zoom.value = scaleNow
  }else{
    tap = {t:e.timeStamp, x:e.clientX, y:e.clientY}
    if(!failure.value) single = setTimeout(() => bare.value = !bare.value, 300)
  }
}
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
          aria-haspopup="dialog" @click.stop.prevent="open">
    <img v-if="!smallFailed" :src="src(file, variant)" :alt="file.name" loading="lazy" decoding="async" draggable="false" @error="smallFailed=true">
    <span v-else class="unavailable"><ImageOff/><span v-if="variant!=='thumb'">无法预览</span></span>
  </button>
  <Teleport to="body">
    <dialog v-if="current" ref="viewer" class="photo-viewer" :class="{bare}" :aria-label="'图片预览 '+current.name" @keydown.stop="key" @close="closed">
      <div class="photo-top">
        <div aria-live="polite" class="grow">
          <h3 class="cut" :title="current.name">{{current.name}}</h3>
          <small class="cut" :title="current.path"><span v-if="resolution" class="num">{{resolution}}，</span>{{current.inBin?'原位置 ':''}}{{current.path}}</small>
        </div>
        <template v-if="!current.inBin">
          <button class="icon" type="button" aria-label="分享图片" :disabled="ws.busy" @click="ws.openFile(current.path,true)"><Share2/></button>
          <button class="icon" type="button" aria-label="用其他应用打开" :disabled="ws.busy" @click="ws.openFile(current.path)"><ExternalLink/></button>
        </template>
        <button class="icon" type="button" aria-label="关闭预览" @click="viewer.close()"><X/></button>
      </div>
      <div ref="stage" class="photo-stage" @pointerdown="down" @pointermove="move" @pointerup="up" @pointercancel="up">
        <div ref="slide" class="slide">
          <div v-if="failure" class="photo-feedback" role="alert"><ImageOff/><p>{{failure}}</p><button type="button" class="outline" @pointerdown.stop @click="load(index)">重试</button></div>
          <template v-else>
            <img v-if="!ready" class="rough" :key="'r'+current.id" :src="src(current,'gallery')" alt="" draggable="false">
            <img v-if="image" ref="picture" :key="current.id" :src="image" :alt="current.name" draggable="false" @load="ready=true" @error="failure='图片暂时无法显示，请重试。'">
          </template>
        </div>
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
.picture-trigger{display:flex;overflow:hidden;flex:none;padding:0;border-radius:var(--r);background:var(--sunk);color:var(--dim)}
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
  inset:0;width:100vw;height:100dvh;max-height:none;border-radius:0;background:oklch(.165 .008 250 / var(--fade,1));color:var(--ink);box-shadow:none;backdrop-filter:none;
  opacity:0;transform:none;transition:opacity .2s,overlay .2s allow-discrete,display .2s allow-discrete
}
.photo-viewer[open]{opacity:1;transform:none;animation:arrive .22s}
.photo-viewer::backdrop{background:none}
.photo-top,.photo-tools{position:absolute;z-index:1;inset:0 0 auto;display:flex;align-items:center;gap:.2rem;padding:calc(.4rem + var(--it)) .5rem 1.4rem 1rem;background:linear-gradient(oklch(.12 .008 250 / .82),transparent);transition:opacity .2s,transform .3s var(--ease)}
.photo-tools{inset:auto 0 0;padding:1.4rem .7rem calc(.5rem + var(--ib));background:linear-gradient(transparent,oklch(.12 .008 250 / .88) 60%);flex-wrap:wrap;justify-content:space-between}
.bare .photo-top{opacity:0;transform:translateY(-30%);pointer-events:none}
.bare .photo-tools{opacity:0;transform:translateY(30%);pointer-events:none}
.photo-top h3,.photo-top small{display:block}
.photo-top .icon{color:var(--ink)}
.photo-stage{position:absolute;inset:0;overflow:hidden;touch-action:none;user-select:none}
.slide{position:absolute;inset:0;display:grid;grid-template:minmax(0,1fr) / minmax(0,1fr);place-items:center;transition:transform .32s var(--ease);will-change:transform}
.slide>img{grid-area:1/1;width:auto;height:auto;max-width:100%;max-height:100%;pointer-events:none;transition:transform .28s var(--ease)}
.slide>.rough{width:100%;height:100%;object-fit:contain}
.photo-feedback{position:relative;z-index:2}
@keyframes arrive{from{opacity:0}}
.set{display:flex;align-items:center}
.set span{min-width:3.4rem;text-align:center}
.zoom{margin-left:auto}
.film{order:-1;flex:1 0 100%;min-width:0;display:flex;gap:.35rem;overflow-x:auto;scrollbar-width:none;padding:.3rem 0}
.film button{flex:none;width:2.9rem;height:2.9rem;padding:0;overflow:hidden;border-radius:8px;opacity:.5;background:var(--sunk);transition:opacity .2s}
.film button:first-child{margin-left:auto}.film button:last-child{margin-right:auto}
.film [aria-current]{opacity:1;box-shadow:0 0 0 2px var(--ink)}
.film img{object-fit:cover}
</style>
