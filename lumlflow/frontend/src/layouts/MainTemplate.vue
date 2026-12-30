<template>
  <div class="fixed w-full h-full overflow-hidden flex flex-col" :class="{ 'p-4 pt-0': !isFlow }">
    <MainHeader :class="{ 'mb-6 -mx-4': !isFlow }" />
    <main class="flex-1 overflow-y-auto flex flex-col">
      <router-view />
    </main>
  </div>
</template>

<script setup lang="ts">
import { computed } from 'vue'
import { useRoute } from 'vue-router'
import { ROUTE_NAMES } from '@/router/router.const'
import MainHeader from '@/components/layout/header/MainHeader.vue'

const route = useRoute()
const isFlow = computed(() => route.name === ROUTE_NAMES.WORKSPACE_FLOW)
</script>

<style scoped></style>
