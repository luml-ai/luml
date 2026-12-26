<template>
  <UICustomToast />
  <d-confirm-dialog style="width: 21.75rem" />
  <app-template>
    <RouterView />
  </app-template>
</template>

<script setup lang="ts">
import { RouterView } from 'vue-router'
import { useToast } from 'primevue'
import AppTemplate from './templates/AppTemplate.vue'
import { onBeforeMount, watch } from 'vue'
import { useThemeStore } from './stores/theme'
import { useOrganizationStore } from './stores/organization'
import { useOrbitsStore } from './stores/orbits'
import { useAppScrollbarFix } from './hooks/useAppScrollbarFix'
import UICustomToast from './components/ui/UICustomToast.vue'
import { simpleErrorToast } from './lib/primevue/data/toasts'

const themeStore = useThemeStore()
const organizationStore = useOrganizationStore()
const orbitsStore = useOrbitsStore()
const toast = useToast()
useAppScrollbarFix()

function showWait(waitMessage: string | null) {
  if (waitMessage) toast.add(simpleErrorToast(waitMessage))
}

watch(() => organizationStore.detailsWaitMessage, showWait)
watch(() => orbitsStore.detailsWaitMessage, showWait)

onBeforeMount(() => {
  themeStore.checkTheme()
})
</script>

<style scoped></style>
