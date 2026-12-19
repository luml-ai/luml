<template>
  <LuiToast class="notifications" />
  <LuiConfirmDialog style="width: 21.75rem" />
  <app-template>
    <RouterView />
  </app-template>
</template>

<script setup lang="ts">
import { LuiConfirmDialog, LuiToast } from '@luml/lui'
import { RouterView } from 'vue-router'
import AppTemplate from './templates/AppTemplate.vue'
import { onBeforeMount } from 'vue'
import { useThemeStore } from './stores/theme'

const themeStore = useThemeStore()

onBeforeMount(() => {
  themeStore.checkTheme()
})
</script>

<style>
.lui-toasts.notifications {
  top: 80px;
}

@media (max-width: 768px) {
  .lui-toasts.notifications {
    right: 5px;
  }
}
</style>
