<template>
  <div class="wrapper">
    <LuiMenu :model="menuItems">
      <template #trigger>
        <LuiButton class="selector" variant="text" fluid>
          {{ heading }}
          <ChevronDown :size="14" />
        </LuiButton>
      </template>
      <template #item="{ item }">
        {{ item.label }}
        <Check v-if="item.label === selectedLabel" :size="14" />
      </template>
    </LuiMenu>
    <div class="footer">
      <div class="name">{{ name }}</div>
      <div class="text">{{ text }}</div>
    </div>
  </div>
</template>

<script setup lang="ts">
import { LuiButton, LuiMenu } from '@luml/lui'
import type { DatasetDataSelectProps } from './interfaces'
import { Check, ChevronDown } from '@lucide/vue'
import { computed } from 'vue'

const props = defineProps<DatasetDataSelectProps>()

const modelValue = defineModel<string | null>('modelValue')
const selectedLabel = computed(
  () => props.options.find(({ value }) => value === modelValue.value)?.label,
)
const menuItems = computed(() =>
  props.options.map(({ label, value }) => ({
    label,
    command: () => {
      modelValue.value = value
    },
  })),
)
</script>

<style scoped>
.selector {
  color: var(--p-text-color);
  padding: 0;
  justify-content: space-between;
}

.wrapper {
  padding: 12px;
}

.footer {
  display: flex;
  align-items: center;
  gap: 8px;
  padding-top: 4px;
}

.name {
  color: var(--p-primary-color);
  font-weight: 600;
}

.text {
  line-height: 1.5;
}

.text::before {
  content: '•';
  margin-left: 10px;
  margin-right: 10px;
}
</style>
