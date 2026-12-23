<script setup>
import {computed} from 'vue'
// The track fills up to the thumb, which the system slider cannot do in theme colors.
const props=defineProps({min:{type:Number,default:0},max:{type:Number,default:100}})
const model=defineModel({type:Number})
const at=computed(()=>(model.value-props.min)/(props.max-props.min))
</script>
<template><input type="range" class="slider" :min="min" :max="max" :style="{'--at':at}" v-model.number="model"></template>
