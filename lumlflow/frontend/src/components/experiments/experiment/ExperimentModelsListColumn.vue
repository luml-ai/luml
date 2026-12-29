<template>
  <div v-if="models.length" class="flex items-center gap-2">
    <CircuitBoardIcon :size="14" color="var(--p-primary-color)" />
    <button
      v-if="firstModel"
      class="max-w-[100px] text-nowrap overflow-hidden text-ellipsis hover:underline cursor-pointer"
      @click="onModelClick(firstModel.id)"
    >
      {{ firstModel.name }}
    </button>
    <LuiPopover v-if="otherModels.length" class="w-[200px]" aria-label="Other models">
      <template #trigger>
        <button type="button" class="cursor-pointer">
          <LuiTag>+{{ otherModels.length }}</LuiTag>
        </button>
      </template>
      <div class="flex flex-col gap-2">
        <div v-for="model in otherModels" :key="model.id" class="flex items-center gap-2">
          <CircuitBoardIcon :size="14" color="var(--p-primary-color)" />
          <button
            class="max-w-[150px] text-nowrap overflow-hidden text-ellipsis hover:underline cursor-pointer"
            @click="onModelClick(model.id)"
          >
            {{ model.name }}
          </button>
        </div>
      </div>
    </LuiPopover>
  </div>
  <span v-else>-</span>
</template>

<script setup lang="ts">
import { CircuitBoardIcon } from '@lucide/vue'
import { computed } from 'vue'
import { LuiTag, LuiPopover } from '@luml/lui'
import { useModelCardStore } from '@/store/model-card'

interface Props {
  models: { id: string; name: string }[]
}

const props = defineProps<Props>()

const modelCardStore = useModelCardStore()

const firstModel = computed(() => props.models[0])

const otherModels = computed(() => props.models.slice(1))

function onModelClick(modelId: string) {
  modelCardStore.showModelCard(modelId)
}
</script>

<style scoped></style>
