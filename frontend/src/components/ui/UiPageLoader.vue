<template>
  <div
    class="page-loader"
    :style="{
      height: `calc(100vh - ${headerSizes.height}px)`,
    }"
  >
    <LuiProgressSpinner></LuiProgressSpinner>
  </div>
</template>

<script setup lang="ts">
import { LuiProgressSpinner } from '@luml/lui'
import { useLayout } from '@/hooks/useLayout'

const { headerSizes } = useLayout()
</script>

<style scoped>
.page-loader {
  width: 100%;
  display: flex;
  justify-content: center;
  align-items: center;
}
</style>
