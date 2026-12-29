<template>
  <div class="wrapper">
    <LuiSkeleton style="height: 300px; width: 100%"></LuiSkeleton>
    <LuiSkeleton style="height: 300px; width: 100%"></LuiSkeleton>
  </div>
</template>

<script setup lang="ts">
import { LuiSkeleton } from '@luml/lui'
</script>

<style scoped>
.wrapper {
  display: grid;
  grid-template-columns: repeat(2, 1fr);
  gap: 20px;
  margin-bottom: 20px;
}
</style>
