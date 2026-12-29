<template>
  <div class="not-last:border-b! border-surface">
    <LuiButton
      variant="text"
      severity="secondary"
      v-tooltip.bottom="tooltip"
      class="sidebar-tooltip-plug"
      :aria-label="label"
    >
      <component :is="icon ?? CircleQuestionMark" :size="14" />
    </LuiButton>
  </div>
</template>

<script setup lang="ts">
import type { SidebarTooltipPlugProps } from '@/components/notebooks/notebooks.interface'
import { CircleQuestionMark } from '@lucide/vue'
import { LuiButton } from '@luml/lui'

defineProps<SidebarTooltipPlugProps>()
</script>

<style scoped>
@reference "@/assets/css/index.css";

.sidebar-tooltip-plug {
  @apply flex items-center justify-center w-[54px] h-[49px] p-0;
}
</style>
