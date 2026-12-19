<script setup lang="ts">
import { computed, ref, shallowRef } from 'vue'
import { ChevronDown, CircleX } from '@lucide/vue'
import {
  ComboboxAnchor,
  ComboboxContent,
  ComboboxInput,
  ComboboxItem,
  ComboboxPortal,
  ComboboxRoot,
  ComboboxTrigger,
  useFilter,
} from 'reka-ui'
import { inputAttrs } from './controlAttrs'
import { vTooltip } from './tooltip'

defineOptions({ inheritAttrs: false })
const props = defineProps<{
  items: string[]
  name?: string
  placeholder?: string
  itemsTooltips?: Record<string, string>
  disabledValues?: string[]
  searchable?: boolean
  suggestOnInput?: boolean
  disabled?: boolean
  invalid?: boolean
}>()
const model = defineModel<string[]>({ default: () => [] })
const emit = defineEmits<{ blur: [event: FocusEvent] }>()
const query = ref('')
// Reusing a closing portal makes Reka hide its listbox from assistive technology.
const opening = ref(0)
const { contains } = useFilter({ sensitivity: 'base' })
const closingSuggestions = shallowRef<string[]>()
const suggestions = computed(() => {
  if (closingSuggestions.value) return closingSuggestions.value
  if (props.suggestOnInput && !query.value.trim()) return []
  const values = new Set([query.value.trim(), ...props.items])
  values.delete('')
  for (const tag of model.value) values.delete(tag)
  return [...values]
})

function onOpenChange(open: boolean): void {
  if (open) {
    closingSuggestions.value = undefined
    opening.value++
  } else if (props.suggestOnInput) {
    // Reka clears its filter on close, before the listbox finishes animating.
    closingSuggestions.value = props.searchable
      ? suggestions.value.filter((tag) => contains(tag, query.value))
      : suggestions.value
    query.value = ''
  }
}

function onFocusOut(event: FocusEvent): void {
  if (!(event.currentTarget as HTMLElement).contains(event.relatedTarget as Node | null)) {
    emit('blur', event)
  }
}

function remove(tag: string | undefined, event?: Event): void {
  if (!tag || props.disabled || props.disabledValues?.includes(tag)) return
  // Keep focus inside the control when the focused chip disappears.
  const chip = (event?.currentTarget as HTMLElement | undefined)?.closest('.chip')
  chip?.parentElement?.querySelector('input')?.focus()
  model.value = model.value.filter((value) => value !== tag)
}

function moveFocus(event: KeyboardEvent): void {
  const current = event.currentTarget as HTMLElement
  if (props.disabled || event.isComposing) return
  if (current instanceof HTMLInputElement && current.selectionEnd !== 0) return
  const next =
    event.key === 'ArrowLeft' ? current.previousElementSibling : current.nextElementSibling
  if (next instanceof HTMLElement) {
    event.preventDefault()
    next.focus()
  }
}

function onEnter(event: KeyboardEvent): void {
  if (event.isComposing || !query.value) return
  const tag = query.value.trim()
  if (tag && !model.value.includes(tag)) return
  // Reka would select the first remaining suggestion instead of the typed tag.
  event.preventDefault()
  event.stopImmediatePropagation()
  query.value = ''
}
</script>
<template>
  <ComboboxRoot
    v-model="model"
    @update:open="onOpenChange"
    :reset-search-term-on-blur="!suggestOnInput"
    @update:model-value="query = ''"
    :name="name"
    :disabled="disabled"
    multiple
    open-on-focus
    open-on-click
    :ignore-filter="!searchable"
    :class="['lui-tags-input', $attrs.class]"
    :style="$attrs.style"
  >
    <ComboboxAnchor class="lui-control fluid" :class="{ disabled, invalid }" @focusout="onFocusOut">
      <span
        v-for="tag in model"
        :key="tag"
        v-tooltip="itemsTooltips?.[tag]"
        class="chip"
        tabindex="-1"
        @keydown.left.right="moveFocus"
        @keydown.delete.prevent="remove(tag, $event)"
      >
        {{ tag }}
        <button
          v-if="!disabled"
          type="button"
          class="lui-action"
          :aria-label="'Remove ' + tag"
          :disabled="disabledValues?.includes(tag)"
          @click.stop="remove(tag, $event)"
        >
          <CircleX :size="14" />
        </button>
      </span>
      <ComboboxInput
        v-bind="inputAttrs($attrs, invalid)"
        v-model="query"
        :disabled="disabled"
        :placeholder="model.length ? '' : placeholder"
        @keydown.enter.capture="onEnter"
        @keydown.left="moveFocus"
        @keydown.backspace="!query && !$event.isComposing && remove(model.at(-1))"
      />
      <ComboboxTrigger
        v-if="!suggestOnInput"
        class="lui-action"
        :disabled="disabled"
        aria-label="Show tags"
      >
        <ChevronDown :size="16" />
      </ComboboxTrigger>
    </ComboboxAnchor>
    <ComboboxPortal>
      <ComboboxContent
        v-if="suggestions.length"
        :key="opening"
        class="lui-options"
        position="popper"
        :side-offset="4"
        @after-leave="closingSuggestions = undefined"
      >
        <ComboboxItem v-for="tag in suggestions" :key="tag" :value="tag" class="option">
          {{ tag }}
        </ComboboxItem>
      </ComboboxContent>
    </ComboboxPortal>
  </ComboboxRoot>
</template>
<style scoped>
:global(.lui-tags-input) {
  width: 100%;
}
.lui-control {
  flex-wrap: wrap;
}
.lui-control > input {
  flex-basis: 3em;
}
.chip {
  display: inline-flex;
  align-items: center;
  gap: var(--p-chip-gap);
  background: var(--p-chip-background);
  color: var(--p-chip-color);
  padding: calc(var(--p-autocomplete-padding-y) / 2) var(--p-chip-padding-y)
    calc(var(--p-autocomplete-padding-y) / 2) var(--p-chip-padding-x);
  border-radius: var(--p-autocomplete-chip-border-radius);
  overflow-wrap: anywhere;
}
.chip button:disabled {
  cursor: not-allowed;
  opacity: 0.3;
}
.option {
  padding: 0.5rem 0.75rem;
  border-radius: var(--p-autocomplete-option-border-radius);
  cursor: pointer;
}
.option[data-highlighted] {
  background: var(--p-autocomplete-option-focus-background);
  color: var(--p-autocomplete-option-focus-color);
}
</style>
