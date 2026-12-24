<template>
  <section class="admin-report-page">
    <header class="admin-page-header">
      <div><h1>问答分析</h1><p>查看回答路径和引用，定位具体问答并核对回答依据。</p></div>
    </header>
    <OperationsInsights view="questions" />
  </section>
</template>

<script setup>
import OperationsInsights from "../../components/admin/OperationsInsights.vue";
</script>
