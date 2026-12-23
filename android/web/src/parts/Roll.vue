<script setup>
// Figures pour in digit by digit; afterwards only the digits that changed fall again.
import {computed} from 'vue'
const props=defineProps({value:{type:[String,Number],required:true}})
const digits=computed(()=>[...String(props.value)].map((char,i,all)=>({char,i,key:all.length-i+char})))
</script>
<template><span class="roll" role="img" :aria-label="String(value)"><span v-for="d in digits" :key="d.key" :style="{'--n':d.i}">{{d.char}}</span></span></template>
<style scoped>
.roll{display:inline-block;white-space:pre}
.roll>span{display:inline-block;animation:digit .6s var(--ease) both;animation-delay:calc(var(--n)*28ms)}
@keyframes digit{from{opacity:0;transform:translateY(-.62em) scaleY(1.25)}}
</style>
