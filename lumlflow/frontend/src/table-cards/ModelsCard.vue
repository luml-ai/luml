<template>
  <div class="mb-5">
    <h3 class="text-lg mb-4">Logged models ({{ formattedModels.length }})</h3>
    <div class="flow-card">
      <OverviewTable
        :rows="formattedModels"
        :headers="['Model name', 'Size', 'Creation time']"
        empty="No models found"
      >
        <template #default="{ row }">
          <td>
            <button
              type="button"
              class="flex items-center max-w-full gap-2 hover:underline cursor-pointer"
              @click="onModelClick(row.id)"
            >
              <CircuitBoardIcon :size="14" color="var(--p-primary-color)" />
              <span class="truncate" :title="row.name">{{ row.name }}</span>
            </button>
          </td>
          <td>{{ row.size }}</td>
          <td :title="row.created_at">{{ row.created_at }}</td>
        </template>
      </OverviewTable>
    </div>
  </div>
</template>

<script setup lang="ts">
import type { Model } from '@/store/experiments/experiments.interface'
import OverviewTable from './OverviewTable.vue'
import { CircuitBoardIcon } from '@lucide/vue'
import { computed } from 'vue'
import { getSizeText } from '@/helpers/string'
import { dateToText } from '@/helpers/date'
import { useModelCardStore } from '@/store/model-card'

interface Props {
  groupId: string
  experimentId: string
  models: Model[]
}

const props = defineProps<Props>()

const modelCardStore = useModelCardStore()

const formattedModels = computed(() =>
  props.models.map((model) => ({
    ...model,
    size: getSizeText(model.size || 0),
    created_at: dateToText(model.created_at),
  })),
)

function onModelClick(modelId: string) {
  modelCardStore.showModelCard(modelId)
}
</script>

<style scoped></style>
