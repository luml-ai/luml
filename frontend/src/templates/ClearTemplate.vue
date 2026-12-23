<template>
  <div class="wrapper" :style="headerStyle">
    <LayoutHeader class="header" :is-actives-visible="false" />
    <main class="page">
      <slot />
    </main>
  </div>
</template>

<script setup lang="ts">
import { computed } from 'vue'
import LayoutHeader from '@/components/layout/LayoutHeader.vue'
import { useLayout } from '@/hooks/useLayout'

const { headerSizes } = useLayout()

const headerStyle = computed(() =>
  headerSizes.value.height ? { '--clear-header-height': `${headerSizes.value.height}px` } : {},
)
</script>

<style scoped>
.header {
  position: fixed;
  top: 0;
  left: 0;
  width: 100%;
  z-index: 100;
}

.page {
  min-height: 100svh;
  padding: calc(var(--clear-header-height, 64px) + 36px) 16px 60px;
  display: flex;
  flex-direction: column;
  justify-content: center;
  align-items: center;
}

@media (max-width: 768px) {
  .page {
    padding: calc(var(--clear-header-height, 64px) + 16px) 15px 15px;
  }
}
</style>
