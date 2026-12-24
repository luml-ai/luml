<template>
  <div class="content">
    <header class="header">
      <h3 class="title">
        <CircleArrowDown :size="16" color="var(--p-primary-color)"></CircleArrowDown>
        <span>Inputs</span>
      </h3>
      <div class="header-right">
        <Select
          v-if="modelNames.length > 1"
          v-model="selectedModel"
          :options="modelNames"
          size="small"
          placeholder="Artifact name"
          class="select"
        ></Select>
      </div>
    </header>
    <div class="list">
      <TracesItem v-for="input in inputs" :key="input.title" :item="input"></TracesItem>
    </div>
  </div>
</template>

<script setup lang="ts">
// Fork of blocks/TracesDialog/TracesInputs.vue: a field can hold media (TracesItem.vue).
import { ref } from 'vue'
import { CircleArrowDown } from 'lucide-vue-next'
import { Select } from '@/ui'
import TracesItem, { type SampleItem } from './TracesItem.vue'

type Props = {
  inputs: SampleItem[]
  modelNames: string[]
}

const props = defineProps<Props>()

const selectedModel = ref(props.modelNames[0])
</script>

<style scoped>
.content {
  width: 380px;
  border-right: 1px solid var(--p-divider-border-color);
  flex: 0 0 auto;
  overflow: hidden;
}
.header {
  display: flex;
  justify-content: space-between;
  align-items: center;
  margin-bottom: 20px;
  padding: 0 20px;
  min-height: 43px;
}
.title {
  font-size: 14px;
  font-weight: 500;
  display: flex;
  align-items: center;
  gap: 4px;
}
.header-right {
  display: flex;
  gap: 8px;
  align-items: center;
}
.select {
  width: 120px;
}
.list {
  padding: 0 20px 20px;
  display: flex;
  flex-direction: column;
  gap: 8px;
  height: calc(100% - 63px);
  overflow-y: auto;
}

@media (max-width: 992px) {
  .content {
    width: 300px;
  }
}
</style>
