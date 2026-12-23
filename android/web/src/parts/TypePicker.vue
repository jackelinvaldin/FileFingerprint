<script setup>
import {computed} from 'vue'
import {kinds,extensionsOf} from '../lib/fileTypes'
const props=defineProps({draft:Object})
const emit=defineEmits(['change'])
const types=computed(()=>props.draft.types)
const formats=computed(()=>extensionsOf(props.draft))
function toggle(id){
  if(!id)return emit('change',{types:[],extensions:''})
  emit('change',{types:types.value.includes(id)?types.value.filter(t=>t!==id):[...types.value,id]})
}
</script>
<template>
  <section class="types" aria-labelledby="chooseTypes">
    <h3 id="chooseTypes">文件类型</h3>
    <div class="chips">
      <button class="chip" :aria-pressed="!formats" aria-label="全部类型" @click="toggle()">全部类型</button>
      <button v-for="k of kinds" :key="k.id" class="chip" :aria-pressed="types.includes(k.id)" :aria-label="k.label" :title="k.types.join('、')" @click="toggle(k.id)"><component :is="k.icon"/>{{k.label}}</button>
    </div>
    <input autocomplete="off" spellcheck="false" aria-label="自定义扩展名" :value="draft.extensions" placeholder="自定义扩展名，如 pdf, jpg" maxlength="250" @input="emit('change',{extensions:$event.target.value})">
    <details v-if="formats">
      <summary>将扫描 {{formats.split(',').length}} 种格式，查看范围</summary>
      <small class="wrap">{{formats.split(',').join('、')}}</small>
    </details>
    <small v-else>支持多选，未指定类型时扫描全部文件。</small>
  </section>
</template>
<style scoped>.types{display:grid;gap:.75rem}</style>
