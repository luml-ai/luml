<template>
  <Dialog v-model:visible="visible" :pt="dialogPt" position="right" :draggable="false">
    <template #header>
      <div class="flex items-center gap-2">
        <template v-if="props.icon">
          <props.icon :size="20" color="var(--p-primary-color)" />
        </template>
        <h3 class="">{{ props.title }}</h3>
      </div>
    </template>
    <template #closeicon>
      <X :size="14" />
    </template>
    <template #default>
      <slot></slot>
    </template>
    <template #footer>
      <slot name="footer"></slot>
    </template>
  </Dialog>
</template>

<script setup lang="ts">
import type { LucideIcon } from '@lucide/vue'
import { computed } from 'vue'
import { Dialog, type DialogPassThroughOptions } from 'primevue'
import { X } from '@lucide/vue'

interface Props {
  title: string
  icon?: LucideIcon
  wide?: boolean
}

const props = defineProps<Props>()

const dialogPt = computed<DialogPassThroughOptions>(() => ({
  mask: {
    class: ['pt-22 pb-8', props.wide ? 'pr-[clamp(0px,100vw-560px,1rem)]' : 'px-4'],
  },
  root: {
    class: [
      'w-full h-full max-h-full! m-0!',
      props.wide ? 'max-w-[max(560px,50vw)]' : 'max-w-[462px]',
    ],
  },
  header: {
    class: 'text-lg font-medium uppercase',
  },
}))

const visible = defineModel<boolean>('visible', { default: false })
</script>

<style></style>
