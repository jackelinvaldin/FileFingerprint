import {reactive,shallowRef} from 'vue'
// The page tells the curtain where to end: its header carries v-crest.
// 'full' covers the window, 'flat' ends in a straight edge, otherwise strands hang over.
export const crest=shallowRef(null)
export const vCrest={
  mounted(el,{value}){crest.value={el,kind:value||'fringe'}},
  updated(el,{value}){if(crest.value?.el===el&&crest.value.kind!==(value||'fringe'))crest.value={el,kind:value||'fringe'}},
  beforeUnmount(el){if(crest.value?.el===el)crest.value=null}
}
// A running scan brings the water down step by step; a folder held above the window rushes it.
export const water=reactive({running:false,front:0,rush:false,
  // The opening: 'draw' while the print appears in the middle, 'pour' while the water
  // comes down and carries it to its place, '' for the rest of the session.
  opening:''})
