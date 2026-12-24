<template>
  <section class="admin-report-page">
    <header class="admin-page-header">
      <div><h1>游客反馈</h1><p>看收到多少评价、游客不满意在哪里，再逐条复盘。</p></div>
    </header>
    <OperationsInsights view="feedback" />
  </section>
</template>
<script setup>
import OperationsInsights from "../../components/admin/OperationsInsights.vue";
</script>
