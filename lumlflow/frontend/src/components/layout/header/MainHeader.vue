<template>
  <header
    class="flex items-center justify-between px-4 py-3 bg-(--p-content-hover-background) border-b border-(--p-divider-border-color)"
  >
    <div class="flex items-center gap-6">
      <router-link :to="{ path: '/', query: directoryQuery }">
        <img :src="currentLogo" alt="Logo" class="w-[175px] h-7" />
      </router-link>
    </div>
    <div class="flex items-center gap-4">
      <div class="flex items-center gap-2">
        <LuiButton
          href="https://github.com/luml-ai/luml"
          target="_blank"
          rel="noopener noreferrer"
          class="relative font-normal! p-2! text-color! hover:text-muted-color! hover:bg-transparent! active:bg-transparent! no-underline!"
          variant="text"
        >
          <GithubIcon :size="14" />
          GitHub
        </LuiButton>
        <LuiButton
          href="https://docs.luml.ai"
          target="_blank"
          rel="noopener noreferrer"
          class="relative font-normal! p-2! text-color! hover:text-muted-color! hover:bg-transparent! active:bg-transparent! no-underline!"
          variant="text"
        >
          <File :size="14" />
          Docs
        </LuiButton>
      </div>
      <ThemeToggle />
      <ApiKeyButton />
    </div>
  </header>
</template>

<script setup lang="ts">
import { File } from '@lucide/vue'
import { GithubIcon } from '@/components/icons/github-icon'
import { LuiButton } from '@luml/lui'
import { useRoute } from 'vue-router'
import logo from '@/assets/img/logo.svg'
import logoDark from '@/assets/img/logo-dark.svg'
import ApiKeyButton from './ApiKeyButton.vue'
import ThemeToggle from '@/components/theme/ThemeToggle.vue'
import { useThemeStore } from '@/store/theme'
import { THEME } from '@/store/theme/theme.const'
import { computed } from 'vue'

const themeStore = useThemeStore()
const route = useRoute()

const directoryQuery = computed(() => {
  const directory = route.query.directory
  return typeof directory === 'string' && directory ? { directory } : {}
})

const currentLogo = computed(() => {
  return themeStore.theme === THEME.DARK ? logo : logoDark
})
</script>

<style scoped></style>
