<script setup lang="ts">
import { ChevronDown } from '@lucide/vue'
import LuiButton from './LuiButton.vue'
import LuiMenu from './LuiMenu.vue'
import type { MenuItem } from './menu'
import type { Severity } from './types'

defineProps<{
  model: readonly MenuItem[]
  label?: string
  ariaLabel?: string
  menuLabel?: string
  severity?: Severity | 'help'
  variant?: 'outlined' | 'text'
  size?: 'small' | 'large'
  disabled?: boolean
  loading?: boolean
  rounded?: boolean
  fluid?: boolean
}>()
defineEmits<{ click: [event: MouseEvent]; select: [item: MenuItem] }>()
</script>

<template>
  <div class="lui-split-button" :class="{ rounded, fluid }" role="group">
    <LuiButton
      class="primary"
      :label="label"
      :aria-label="ariaLabel"
      :severity="severity"
      :variant="variant"
      :size="size"
      :loading="loading"
      :disabled="disabled"
      @click="$emit('click', $event)"
    >
      <template #icon><slot name="icon" /></template>
      <template v-if="$slots.default" #default><slot /></template>
    </LuiButton>
    <LuiMenu
      :model="model"
      align="end"
      :disabled="disabled || loading"
      @select="$emit('select', $event)"
    >
      <template #trigger>
        <LuiButton
          class="toggle"
          :aria-label="menuLabel ?? 'More actions'"
          :severity="severity"
          :variant="variant"
          :size="size"
          :disabled="disabled || loading"
        >
          <template #icon><ChevronDown size="1em" aria-hidden="true" /></template>
        </LuiButton>
      </template>
      <template v-if="$slots.item" #item="props"><slot name="item" v-bind="props" /></template>
    </LuiMenu>
  </div>
</template>

<style scoped>
.lui-split-button {
  --radius: var(--p-splitbutton-border-radius);
  display: inline-flex;
}
.rounded {
  --radius: var(--p-splitbutton-rounded-border-radius);
}
.fluid {
  width: 100%;
}
.lui-split-button .primary {
  flex: 1 1 auto;
  border-radius: var(--radius) 0 0 var(--radius);
}
.lui-split-button .toggle {
  flex: none;
  aspect-ratio: auto;
  border-radius: 0 var(--radius) var(--radius) 0;
  border-left: none;
}
</style>
