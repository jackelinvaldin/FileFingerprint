<script setup>
import {computed} from 'vue'
const props=defineProps({text:{type:String,required:true},query:{type:String,default:''}})
const parts=computed(()=>{
  const q=props.query.trim().toLowerCase(),lower=props.text.toLowerCase()
  const at=q?lower.indexOf(q):-1
  // Case folding can change the length of a few letters, then offsets no longer line up.
  if(at<0||lower.length!==props.text.length)return [props.text]
  return [props.text.slice(0,at),props.text.slice(at,at+q.length),props.text.slice(at+q.length)]
})
</script>
<template>{{parts[0]}}<mark v-if="parts.length>1">{{parts[1]}}</mark>{{parts[2]}}</template>
