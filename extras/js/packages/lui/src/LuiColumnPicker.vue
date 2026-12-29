<script setup lang="ts">
import { computed, ref, watch, type Component } from 'vue'
import { PenLine, Target } from '@lucide/vue'
import LuiBadge from './LuiBadge.vue'
import LuiButton from './LuiButton.vue'
import LuiCheckbox from './LuiCheckbox.vue'
import LuiInput from './LuiInput.vue'
import LuiPopover from './LuiPopover.vue'
import LuiSwitch from './LuiSwitch.vue'
import { shorten } from './shorten'

const props = defineProps<{
  columns: string[]
  selectedColumns: string[]
  disabledColumns?: string[]
  target?: string
  buttonIcon?: Component
  roundedButton?: boolean
  size?: 'small' | 'large'
}>()
const emit = defineEmits<{ edit: [columns: string[]] }>()
const open = ref(false)
const search = ref('')
const locked = computed(() => new Set([props.target, ...(props.disabledColumns ?? [])]))
const selection = computed(() => {
  const selected = new Set(props.selectedColumns)
  return props.columns.map((name) => ({
    name,
    disabled: locked.value.has(name),
    selected: !selected.size || selected.has(name) || locked.value.has(name),
  }))
})
const hidden = computed(() => selection.value.filter((column) => !column.selected).length)
const draft = ref<typeof selection.value>([])
const visible = computed(() => draft.value.filter(({ name }) => name.includes(search.value.trim())))
const all = computed({
  get: () => draft.value.every((column) => column.selected),
  set: (checked: boolean) => {
    for (const column of draft.value) column.selected = column.disabled || checked
  },
})

watch([open, selection], () => {
  if (!open.value) return
  search.value = ''
  draft.value = selection.value.map((column) => ({ ...column }))
})

function apply(): void {
  emit(
    'edit',
    draft.value.filter((column) => column.selected).map((column) => column.name),
  )
  open.value = false
}
</script>

<template>
  <span class="lui-column-picker">
    <LuiPopover v-model:open="open" aria-label="Edit columns">
      <template #trigger>
        <LuiButton
          severity="secondary"
          variant="outlined"
          :rounded="roundedButton"
          :size="size"
          aria-label="Edit columns"
        >
          <span class="label">Edit columns</span>
          <component :is="buttonIcon ?? PenLine" :size="14" aria-hidden="true" />
          <LuiBadge v-if="hidden" class="count" :value="hidden" />
        </LuiButton>
      </template>
      <div class="picker">
        <LuiInput v-model="search" placeholder="Column" aria-label="Column" :size="size" fluid />
        <div class="columns">
          <label v-for="column in visible" :key="column.name" :title="column.name">
            <LuiSwitch
              v-model="column.selected"
              :disabled="column.disabled"
              :aria-label="column.name"
            />
            {{ shorten(column.name, 24) }}
            <Target
              v-if="column.name === target"
              :size="16"
              color="var(--p-message-error-color)"
              aria-label="Target"
            />
          </label>
        </div>
        <div class="actions">
          <label>
            <LuiCheckbox v-model="all" />
            show all
          </label>
          <LuiButton
            label="Apply"
            severity="secondary"
            :disabled="!draft.some((column) => column.selected)"
            @click="apply"
          />
        </div>
      </div>
    </LuiPopover>
  </span>
</template>

<style scoped>
.lui-column-picker {
  position: relative;
  display: inline-flex;
}
.lui-column-picker .count {
  position: absolute;
  top: 0;
  right: 0;
  transform: translate(50%, -50%);
}
.picker {
  width: min(19rem, 75vw);
}
.columns {
  display: flex;
  flex-direction: column;
  gap: 1rem;
  max-height: 10.875rem;
  overflow-y: auto;
  padding: 1rem 0.5rem;
}
label,
.actions {
  display: flex;
  align-items: center;
  gap: 0.5rem;
}
.columns label {
  font-weight: 600;
  font-size: 14px;
}
.actions {
  justify-content: space-between;
  border-top: 1px solid var(--p-divider-border-color);
  padding-top: 1rem;
}
@media (max-width: 768px) {
  .label {
    display: none;
  }
}
</style>
