<template>
  <section class="experience-layout">
    <header class="experience-hero">
      <div><h1>游客反馈</h1><p>按原问答发生日期归属评价。满意度只使用有效评价，覆盖率反映收到评价的问答比例。</p></div>
    </header>
    <OperationsInsights />
  </section>
</template>
<script setup>
import OperationsInsights from "../../components/admin/OperationsInsights.vue";
</script>
<style scoped>
.experience-layout { display: grid; gap: 14px; max-width: 1440px; margin: 0 auto; }
.experience-hero h1, .experience-hero p { margin: 0; }
</style>
