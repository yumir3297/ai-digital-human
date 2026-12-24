<template>
  <div v-if="spot.resolution_type">
    <el-tag size="small" :type="spot.verification_result === 'passed' ? 'success' : 'info'">{{ label }}</el-tag>
    <div v-if="spot.verification_log_id">问答 #{{ spot.verification_log_id }}</div>
    <el-button v-if="spot.verification_version" size="small" text @click="$emit('verify', spot)">核对游客复问</el-button>
  </div>
  <span v-else>尚未补录</span>
</template>

<script setup>
import { computed } from "vue";

const props = defineProps({ spot: { type: Object, required: true } });
defineEmits(["verify"]);

const label = computed(() => {
  if (props.spot.verification_result === "passed") return "复验通过";
  if (props.spot.verification_result === "withdrawn") return "已撤回 · 待重新补录";
  if (props.spot.verification_result) return "复验未通过";
  if (props.spot.verification_version) return "已发布 · 待复验";
  if (props.spot.status === "resolved") return "历史补录 · 未复验";
  return "文档尚未发布";
});
</script>
