<template>
  <UICustomToast />
  <d-confirm-dialog style="width: 21.75rem" />
  <TermsAcceptanceDialog />
  <app-template>
    <RouterView />
  </app-template>
</template>

<script setup lang="ts">
import { RouterView } from 'vue-router'
import AppTemplate from './templates/AppTemplate.vue'
import { onBeforeMount } from 'vue'
import { useThemeStore } from './stores/theme'
import { useAppScrollbarFix } from './hooks/useAppScrollbarFix'
import UICustomToast from './components/ui/UICustomToast.vue'
import TermsAcceptanceDialog from './components/user/TermsAcceptanceDialog.vue'

const themeStore = useThemeStore()
useAppScrollbarFix()

onBeforeMount(() => {
  themeStore.checkTheme()
})
</script>

<style scoped></style>
