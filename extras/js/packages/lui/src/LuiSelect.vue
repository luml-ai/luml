<script setup lang="ts">
import { inputAttrs } from './controlAttrs'
import { computed, ref } from 'vue'
import { Check, ChevronDown, LoaderCircle, X } from '@lucide/vue'
import {
  ComboboxRoot,
  ComboboxAnchor,
  ComboboxInput,
  ComboboxTrigger,
  ComboboxContent,
  ComboboxPortal,
  ComboboxEmpty,
  ComboboxGroup,
  ComboboxLabel,
  ComboboxItem,
  ComboboxItemIndicator,
} from 'reka-ui'
import type { Choice, ControlProps } from './types'
import LuiTag from './LuiTag.vue'

defineOptions({ inheritAttrs: false })
type Value = Choice['value']
const props = defineProps<
  ControlProps & {
    options: Choice[]
    placeholder?: string
    name?: string
    multiple?: boolean
    selectionLimit?: number
    searchable?: boolean
    editable?: boolean
    clearable?: boolean
    loading?: boolean
  }
>()
const model = defineModel<Value | Value[] | null>()
const emit = defineEmits<{ search: [query: string]; hide: [] }>()
const open = ref(false)
const query = ref('')
const groups = computed(() => {
  const result = new Map<string, Choice[]>()
  for (const option of props.options) {
    const key = option.group ?? ''
    const items = result.get(key)
    if (items) items.push(option)
    else result.set(key, [option])
  }
  return result
})
const selected = computed(() => (Array.isArray(model.value) ? model.value : []))
function label(value: Value): string {
  return props.options.find((option) => option.value === value)?.label ?? String(value)
}
const display = computed(() => {
  if (open.value && props.searchable && !props.editable) return query.value
  if (model.value == null || Array.isArray(model.value)) return query.value
  return label(model.value)
})
function search(event: Event): void {
  query.value = (event.target as HTMLInputElement).value
  if (props.editable && !props.multiple) model.value = query.value
  emit('search', query.value)
}
</script>
<template>
  <ComboboxRoot
    v-model:open="open"
    :model-value="model ?? (multiple ? [] : null)"
    :multiple="multiple"
    :disabled="disabled"
    :max="selectionLimit"
    :name="name"
    open-on-click
    :ignore-filter="editable && !searchable"
    :reset-search-term-on-select="false"
    :reset-search-term-on-blur="false"
    :class="[$attrs.class, 'lui-select', { fluid }]"
    :style="$attrs.style"
    @update:open="
      (value) => {
        if (!value) {
          query = ''
          emit('hide')
        }
      }
    "
    @update:model-value="
      (value) => {
        model = value
        query = ''
      }
    "
  >
    <ComboboxAnchor class="lui-control" :class="[size, { disabled, invalid }]">
      <slot name="prefix" />
      <LuiTag
        v-for="value in selected"
        :key="value"
        :value="label(value)"
        severity="secondary"
        :removable="!disabled"
        @remove="model = selected.filter((item) => item !== value)"
      />
      <ComboboxInput
        v-bind="inputAttrs($attrs, invalid)"
        :model-value="display"
        :disabled="disabled"
        :readonly="!searchable && !editable"
        :placeholder="selected.length ? '' : placeholder"
        @input="search"
      />
      <button
        v-if="clearable && (multiple ? selected.length : model != null)"
        class="lui-action"
        type="button"
        aria-label="Clear selection"
        :disabled="disabled"
        @click="
          () => {
            model = multiple ? [] : null
            query = ''
          }
        "
      >
        <X size="1em" />
      </button>
      <LoaderCircle v-if="loading" class="lui-spin" size="1em" aria-label="Loading" />
      <ComboboxTrigger class="lui-action" aria-label="Show options" :disabled="disabled"
        ><ChevronDown size="1em"
      /></ComboboxTrigger>
    </ComboboxAnchor>
    <ComboboxPortal>
      <ComboboxContent class="lui-options" position="popper" :side-offset="4">
        <slot name="header" />
        <ComboboxEmpty class="option"
          ><slot name="empty">{{ loading ? 'Loading' : 'No results' }}</slot></ComboboxEmpty
        >
        <ComboboxGroup v-for="[group, items] in groups" :key="group">
          <ComboboxLabel v-if="group" class="group">{{ group }}</ComboboxLabel>
          <ComboboxItem
            v-for="option in items"
            :key="option.value"
            class="option"
            :value="option.value"
            :text-value="option.label"
            :disabled="option.disabled"
          >
            <slot name="option" :option="option">{{ option.label }}</slot>
            <ComboboxItemIndicator><Check size="1em" /></ComboboxItemIndicator>
          </ComboboxItem>
        </ComboboxGroup>
        <slot name="footer" />
      </ComboboxContent>
    </ComboboxPortal>
  </ComboboxRoot>
</template>
<style scoped>
:global(.lui-select) {
  display: inline-block;
  min-width: 0;
}
:global(.lui-select.fluid) {
  width: 100%;
}
.lui-control {
  width: 100%;
  flex-wrap: wrap;
}
.lui-control > input {
  min-width: 3em;
  flex-basis: 3em;
}
input[readonly] {
  cursor: pointer;
}
:global(.lui-options) {
  z-index: 1000;
  box-sizing: border-box;
  min-width: var(--reka-combobox-trigger-width);
  max-height: min(18rem, var(--reka-combobox-content-available-height));
  overflow: auto;
  background: var(--p-select-overlay-background);
  color: var(--p-select-overlay-color);
  border: 1px solid var(--p-select-overlay-border-color);
  border-radius: var(--p-select-overlay-border-radius);
  box-shadow: var(--p-select-overlay-shadow);
  padding: 0.25rem;
}
.option,
.group {
  padding: 0.5rem 0.75rem;
}
.group {
  color: var(--p-select-option-group-color);
  font-weight: var(--p-select-option-group-font-weight);
}
.option {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: var(--p-button-gap);
  border-radius: var(--p-select-option-border-radius);
  cursor: pointer;
}
.option[data-highlighted] {
  background: var(--p-select-option-focus-background);
  color: var(--p-select-option-focus-color);
}
.option[aria-selected='true'] {
  background: var(--p-select-option-selected-background);
  color: var(--p-select-option-selected-color);
}
.option[data-disabled] {
  opacity: var(--p-disabled-opacity);
  cursor: default;
}
</style>
