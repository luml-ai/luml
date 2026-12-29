<template>
  <MPanel :class="severityClass">
    <template #title>
      <h3 class="label">{{ label }}</h3>
    </template>
    <template #content>
      <slot name="default">
        <span class="content">{{ content }}</span>
      </slot>
    </template>
    <template #footer>
      <div v-if="$slots.footer" class="footer">
        <slot name="footer" />
      </div>
    </template>
  </MPanel>
</template>

<script setup lang="ts">
import MPanel from '@/components/MPanel.vue'
import { computed, type VNode } from 'vue'
import { CardSeverity } from '@/types/card'

interface Props {
  label: string
  severity?: CardSeverity
  content?: string
}

interface Slots {
  default: () => VNode
  footer: () => VNode
}

const props = withDefaults(defineProps<Props>(), {
  severity: CardSeverity.DEFAULT,
})

defineSlots<Slots>()

const severityClass = computed(() => `card--${props.severity}`)
</script>

<style scoped>
.label {
  font-size: 12px;
  color: var(--p-text-muted-color);
}

.content {
  font-weight: 500;
  font-size: 24px;
}

.footer {
  font-size: 12px;
}

.card--danger {
  border-color: var(--p-message-error-border-color);
  color: var(--p-message-error-color);
}

.card--danger .label {
  color: var(--p-message-error-color);
}

.card--warning {
  border-color: var(--p-message-warn-border-color);
  color: var(--p-message-warn-color);
}

.card--warning .label {
  color: var(--p-message-warn-color);
}

.card--warning .footer {
  color: var(--p-message-warn-color);
}
</style>
