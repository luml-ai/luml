<template>
  <LuiPopover
    v-model:open="open"
    align="end"
    :arrow="false"
    aria-label="Filter by tags"
    @show="reset"
  >
    <template #trigger>
      <button type="button" class="trigger" aria-label="Tags">
        <span :class="{ placeholder: !model.length }">{{ model.join(', ') || 'Tags' }}</span>
        <svg aria-hidden="true" viewBox="0 0 14 14" fill="currentColor">
          <path
            d="M7 10.4a.8.8 0 0 1-.56-.24L1.14 4.85a.8.8 0 0 1 1.12-1.1L7 8.47l4.77-4.72a.8.8 0 0 1 1.12 1.07l-5.31 5.31a.8.8 0 0 1-.58.27Z"
          />
        </svg>
      </button>
    </template>
    <div class="picker">
      <LuiInput v-model="search" placeholder="Find tag" aria-label="Find tag" size="small" fluid />
      <div class="list">
        <label v-for="tag in visibleTags" :key="tag.name" :title="tag.name">
          <LuiSwitch v-model="tag.selected" :aria-label="tag.name" />
          {{ cutStringOnMiddle(tag.name, 24) }}
        </label>
      </div>
      <LuiButton label="Apply" severity="secondary" @click="apply" />
    </div>
  </LuiPopover>
</template>

<script setup lang="ts">
import { LuiButton, LuiInput, LuiPopover, LuiSwitch } from '@luml/lui'
import { computed, ref } from 'vue'
import { cutStringOnMiddle } from '@/helpers/helpers'

const props = defineProps<{ options: string[] }>()
const model = defineModel<string[]>({ default: () => [] })
const open = ref(false)
const search = ref('')
const draft = ref<{ name: string; selected: boolean }[]>([])
const visibleTags = computed(() =>
  draft.value.filter((tag) => tag.name.includes(search.value.trim())),
)

function reset(): void {
  search.value = ''
  draft.value = props.options.map((name) => ({ name, selected: model.value.includes(name) }))
}

function apply(): void {
  model.value = draft.value.filter((tag) => tag.selected).map((tag) => tag.name)
  open.value = false
}
</script>

<style scoped>
.trigger {
  display: flex;
  align-items: center;
  width: 160px;
  font-size: var(--p-multiselect-sm-font-size);
  color: var(--p-multiselect-color);
  background: var(--p-multiselect-background);
  border: 1px solid var(--p-multiselect-border-color);
  border-radius: 8px 0 0 8px;
  box-shadow: var(--p-multiselect-shadow);
  cursor: pointer;
}
.trigger:hover {
  border-color: var(--p-multiselect-hover-border-color);
}
.trigger span {
  flex: 1;
  padding: var(--p-multiselect-sm-padding-y) var(--p-multiselect-sm-padding-x);
  text-align: left;
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}
.placeholder {
  color: var(--p-multiselect-placeholder-color);
}
.trigger svg {
  color: var(--p-multiselect-dropdown-color);
  width: 1em;
  margin-inline: calc((var(--p-multiselect-dropdown-width) - 1em) / 2);
  height: 1em;
}
.picker {
  width: min(320px, calc(100vw - 48px));
  padding: 1.5rem;
  display: grid;
  gap: 1.25rem;
  justify-items: end;
}
.list {
  width: 100%;
  max-height: 10.875rem;
  overflow-y: auto;
  padding: 1rem 0.5rem;
  border-bottom: 1px solid var(--p-divider-border-color);
}
label {
  display: flex;
  gap: 1rem;
  align-items: center;
  font-weight: 600;
}
label + label {
  margin-top: 1rem;
}
</style>
