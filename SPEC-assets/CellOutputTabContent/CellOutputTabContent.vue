<template>
  <div class="output">
    <CellPreviewBlocks
      v-if="content.status === 'ready' && content.blocks.length"
      :blocks="content.blocks"
      :truncated="content.truncated"
    />
    <!-- product:PROP-005 B-05: the same panels as in the experiment view, as preview sections. -->
    <section v-for="panel in panels" :key="panel.name" class="section">
      <header class="section-header">
        <span class="section-title">{{ panel.name }}</span>
        <SelectButton
          v-if="panel.kind === 'image' || panel.kind === 'audio' || panel.kind === 'video'"
          :model-value="VIEW_LABELS[panel.view ?? 'step']"
          :options="Object.values(VIEW_LABELS)"
          :allow-empty="false"
          size="small"
        />
        <!-- product:PROP-005 B-36, B-39: the export of a distribution; no layout items here (B-29). -->
        <div v-else-if="panel.kind === 'distribution' || panel.kind === 'chart'" class="menu-anchor">
          <Button severity="secondary" variant="text" size="small" aria-label="Panel menu" @click="toggle(panel.name)">
            <template #icon>
              <EllipsisVertical :size="14" />
            </template>
          </Button>
          <Menu v-if="openMenus.includes(panel.name)" :model="EXPORT_ITEMS" class="menu" />
        </div>
      </header>
      <!-- product:PROP-005 B-46: the cell keeps a reference; the data is read from the tracker. -->
      <p v-if="unavailable" class="unavailable">Not available: the experiment this was logged to was deleted.</p>
      <PanelBody v-else :panel="panel" :models-info="modelsInfo" />
    </section>
  </div>
</template>

<script setup lang="ts">
// Fork of components/CellOutputTabContent: media and distribution blocks next to the
// existing preview blocks. Loading and error states are unchanged and not redrawn.
import { ref } from 'vue'
import { EllipsisVertical } from 'lucide-vue-next'
import { Button, Menu, SelectButton } from '@/ui'
import CellPreviewBlocks from '@/components/CellOutputTabContent/CellPreviewBlocks.vue'
import type { CellTabContent } from '@/components/CellOutputTabContent/preview'
import type { ModelsInfo } from '@/blocks/DynamicMetrics/DynamicMetrics.vue'
import PanelBody from '../ExperimentPanels/PanelBody.vue'
import type { MediaView, Panel } from '../ExperimentPanels/panels'

const props = defineProps<{
  content: CellTabContent
  panels: Panel[]
  modelsInfo: ModelsInfo
  /** The experiment the panels were logged to no longer exists. */
  unavailable?: boolean
}>()

const EXPORT_ITEMS = [{ label: 'Export PNG' }, { label: 'Export SVG' }, { label: 'Export CSV' }]

// The ⋮ button toggles its menu, as in the app; a story can show it open from the start.
const openMenus = ref(props.panels.filter((panel) => panel.menuOpen).map((panel) => panel.name))

function toggle(name: string): void {
  openMenus.value = openMenus.value.includes(name)
    ? openMenus.value.filter((item) => item !== name)
    : [...openMenus.value, name]
}

const VIEW_LABELS: Record<MediaView, string> = { step: 'Step', grid: 'Grid', compare: 'Compare' }
</script>

<style scoped>
.output {
  display: flex;
  flex-direction: column;
  gap: 0.75rem;
}
.section {
  display: flex;
  flex-direction: column;
  gap: 0.5rem;
}
.section-header {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 0.5rem;
  min-height: 2rem;
}
.unavailable {
  padding: 1rem 0;
  font-size: 0.875rem;
  color: var(--p-text-muted-color);
}
.menu-anchor {
  position: relative;
}
.menu {
  position: absolute;
  top: calc(100% + 4px);
  right: 0;
  z-index: 2;
  white-space: nowrap;
}
.section-title {
  font-size: 0.875rem;
  font-weight: 500;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
</style>
