<template>
  <div class="wrapper">
    <LuiSelect
      id="metrics"
      v-model="state"
      :options="props.metrics.map((value) => ({ value, label: value }))"
      placeholder="Select metrics"
      fluid
      class="select"
      size="small"
      searchable
      multiple
      compact
      :selectionLimit="100"
      :item-size="35"
      @hide="onBeforeHide"
    />
  </div>
</template>

<script setup lang="ts">
import { LuiSelect } from '@luml/lui'
import { ref, watch } from 'vue'

type Props = {
  metrics: string[]
}

const props = defineProps<Props>()

const modelValue = defineModel<string[] | null>('modelValue')

const state = ref<string[] | null>(modelValue.value ?? null)

function onBeforeHide() {
  modelValue.value = state.value ? [...state.value] : null
}

watch(modelValue, (value) => {
  state.value = value ? [...value] : null
})
</script>

<style scoped>
.wrapper {
  display: flex;
  flex-direction: column;
  gap: 4px;
}

.label {
  font-size: 14px;
  text-align: right;
  color: var(--p-text-muted-color);
}

.select {
  width: 200px;
}
</style>
