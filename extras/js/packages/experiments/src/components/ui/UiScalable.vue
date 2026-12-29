<template>
  <slot></slot>
  <LuiDialog
    v-model:visible="scaled"
    :header="title.toUpperCase()"
    style="width: 100vw; height: 100dvh; max-width: none; max-height: none; border-radius: 0"
  >
    <template #close-icon>
      <Minimize2 :size="14" />
    </template>
    <slot name="scaled"></slot>
  </LuiDialog>
</template>

<script setup lang="ts">
import { LuiDialog } from '@luml/lui'
import { Minimize2 } from '@lucide/vue'

type Props = {
  title: string
}

defineProps<Props>()

const scaled = defineModel<boolean>('modelValue')
</script>
