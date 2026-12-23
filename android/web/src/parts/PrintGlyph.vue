<script setup>
import {computed} from 'vue'
import {arches} from '../lib/arches'
const props=defineProps({seed:{type:String,required:true},size:{type:Number,default:44}})
const path=computed(()=>arches(props.seed))
</script>
<template><svg class="glyph" viewBox="0 0 48 48" aria-hidden="true" :style="{width:size/17+'rem',height:size/17+'rem'}"><path :d="path"/></svg></template>
<style scoped>
.glyph{display:block;flex:none;fill:none;stroke:currentColor;stroke-width:4.3;stroke-linecap:round}
</style>
