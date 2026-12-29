<script setup lang="ts">
import { inputAttrs } from './controlAttrs'
import { ref } from 'vue'
import { Eye, EyeOff } from '@lucide/vue'
import type { ControlProps } from './types'

defineOptions({ inheritAttrs: false })
defineProps<ControlProps & { type?: string; toggleMask?: boolean }>()
const model = defineModel<string | null>({
  // Vue casts native number inputs to numbers, including a falsy zero.
  set: (value: string | number | null): string | null =>
    typeof value === 'number' ? String(value) : value,
})
const visible = ref(false)
</script>

<template>
  <span
    class="lui-control"
    :class="[$attrs.class, size, { disabled, fluid, invalid }]"
    :style="$attrs.style"
  >
    <slot name="prefix" />
    <input
      v-bind="inputAttrs($attrs, invalid)"
      v-model="model"
      :type="visible && type === 'password' ? 'text' : (type ?? 'text')"
      :disabled="disabled"
    />
    <button
      v-if="toggleMask && type === 'password'"
      type="button"
      class="lui-action"
      :disabled="disabled"
      :aria-label="visible ? 'Hide password' : 'Show password'"
      @click="visible = !visible"
    >
      <EyeOff v-if="visible" size="1em" /><Eye v-else size="1em" />
    </button>
    <slot name="suffix" />
  </span>
</template>
