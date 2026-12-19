<template>
  <LuiMessage severity="warn" class="notebook-open-failure block!">
    <div class="font-medium">{{ title }}</div>
    <div class="mt-1">{{ hint }}</div>
    <div class="mt-1 text-sm opacity-70 break-all">{{ failure.message }}</div>
    <div v-if="action" class="mt-3">
      <LuiButton
        size="small"
        :label="action"
        :loading="busy"
        :disabled="busy"
        data-testid="notebook-open-failure-action"
        @click="act"
      />
    </div>
  </LuiMessage>
</template>

<script setup lang="ts">
import { computed } from 'vue'
import { LuiButton, LuiMessage } from '@luml/lui'
import type { OpenFailure } from '@/store/flow'

const props = defineProps<{ failure: OpenFailure; busy?: boolean }>()
const emit = defineEmits<{ repair: []; retry: [] }>()

const title = computed(() => {
  if (props.failure.kind === 'elsewhere') return 'This notebook is already open in another Flow'
  if (props.failure.kind === 'missing') return 'There is no notebook here'
  return props.failure.repairable
    ? "This notebook's history is inconsistent"
    : "This notebook's history can't be read"
})

const hint = computed(() => {
  if (props.failure.kind === 'elsewhere') return 'Close it there, then try again.'
  if (props.failure.kind === 'missing')
    return 'This folder has no flow.yaml, so Flow cannot open it as a notebook.'
  return props.failure.repairable
    ? 'Flow can repair it. The original history is kept as a backup next to it.'
    : 'Its cells and flow.yaml are unchanged.'
})

function act() {
  if (props.failure.repairable) emit('repair')
  else emit('retry')
}

const action = computed(() => {
  if (props.failure.kind === 'elsewhere') return 'Try again'
  if (props.failure.kind === 'missing') return 'Try again'
  return props.failure.repairable ? 'Repair notebook' : null
})
</script>
