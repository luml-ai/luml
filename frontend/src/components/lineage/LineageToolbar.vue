<template>
  <div class="toolbar">
    <div class="toolbar-body">
      <UiZoom
        v-model="zoom"
        @zoom-out="zoomOutFunction"
        @zoom-in="zoomInFunction"
        @zoom-change="zoomTo"
      />
      <UiPointerSelect v-model="cursorMode" />
      <span aria-hidden="true" class="divider" />
      <LuiButton
        v-tooltip.top="organizationStore.readOnlyReason ?? 'Link an artifact'"
        class="small-button"
        variant="text"
        severity="secondary"
        size="small"
        :disabled="!!organizationStore.readOnlyReason"
        @click="lineageStore.setCreatorVisible(true)"
      >
        <template #icon>
          <CirclePlus :size="14" />
        </template>
      </LuiButton>
    </div>
  </div>
</template>

<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { LuiButton } from '@luml/lui'
import { CirclePlus } from '@lucide/vue'
import { useVueFlow } from '@vue-flow/core'
import UiZoom from '../ui/UiZoom.vue'
import UiPointerSelect from '../ui/UiPointerSelect.vue'
import { useLineageStore } from '@/stores/lineage'
import { useOrganizationStore } from '@/stores/organization'
import { LINEAGE_FLOW_ID } from './lineage.data'

const lineageStore = useLineageStore()
const organizationStore = useOrganizationStore()
const {
  zoomIn: zoomInFunction,
  zoomOut: zoomOutFunction,
  zoomTo,
  viewport,
  panOnDrag,
} = useVueFlow(LINEAGE_FLOW_ID)

const zoom = ref((viewport.value.zoom * 100).toFixed())
const cursorMode = ref<'pointer' | 'hand'>('pointer')

const isViewportLocked = computed(() => cursorMode.value === 'pointer')

watch(
  () => viewport.value.zoom,
  (value) => {
    zoom.value = (value * 100).toFixed()
  },
)

watch(
  isViewportLocked,
  (val) => {
    panOnDrag.value = !val
  },
  { immediate: true },
)
</script>

<style scoped>
.toolbar-body {
  box-shadow: var(--card-shadow);
  border-radius: 8px;
  background-color: var(--p-card-background);
  padding: 4px 8px;
  display: flex;
  align-items: center;
  gap: 8px;
}
.divider {
  align-self: stretch;
  border-left: 1px solid var(--p-divider-border-color);
  margin: 0 4px;
}
.small-button {
  padding: 4px;
  width: auto;
  height: auto;
}
</style>
