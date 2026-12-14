<template>
  <div class="loader">
    <LuiSkeleton width="422px" height="120px" />
    <LuiSkeleton width="40%" height="16px" />
    <LuiSkeleton v-for="index in 4" :key="index" height="24px" />
  </div>
</template>

<script setup lang="ts">
import { LuiSkeleton } from '@luml/lui'
</script>

<style scoped>
.loader {
  display: flex;
  flex-direction: column;
  gap: 16px;
}
</style>
