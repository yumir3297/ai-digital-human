<template>
  <section class="experience-layout">
    <header><h1>游客感受度报告</h1><p>基于问答日志与游客主动反馈，查看满意度及待优化服务。</p></header>
    <OperationsInsights />
  </section>
</template>
<script setup>
import OperationsInsights from "../../components/admin/OperationsInsights.vue";
</script>
<style scoped>
.experience-layout{display:grid;gap:12px;max-width:1280px;margin:0 auto;color:#241d16}.experience-layout>header{padding:20px;background:linear-gradient(130deg,#241d16,#3a3028);color:#fff7eb}.experience-layout h1{margin:0 0 8px}.experience-layout p{margin:0;color:#e3d9cc}
</style>
