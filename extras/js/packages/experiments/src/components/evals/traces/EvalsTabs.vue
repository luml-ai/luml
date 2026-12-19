<template>
  <LuiTabs
    :items="tabs"
    :model-value="currentId"
    aria-label="Evaluations"
    class="tabs"
    @update:model-value="$emit('update:currentId', String($event))"
  >
    <template #tab="{ item }">
      <div class="tab-content">{{ item.label }}</div>
    </template>
  </LuiTabs>
</template>

<script setup lang="ts">
import { LuiTabs } from '@luml/lui'
import { computed } from 'vue'

const props = defineProps<{ ids: string[]; currentId: string }>()
defineEmits<{ 'update:currentId': [value: string] }>()

const tabs = computed(() => props.ids.map((id) => ({ label: id, value: id })))
</script>

<style scoped>
.tabs {
  --p-tabs-tablist-background: transparent;
}

.tab-content {
  max-width: 70px;
  overflow: hidden;
  white-space: nowrap;
  text-overflow: ellipsis;
}
</style>
