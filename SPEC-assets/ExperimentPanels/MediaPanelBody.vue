<template>
  <div class="media">
    <!-- One step: every logged item at the step the slider points to. -->
    <div v-if="view === 'step'" class="tiles" :class="{ 'tiles--audio': panel.kind === 'audio' }">
      <figure v-for="(item, index) in panel.items" :key="index" class="tile">
        <!-- product:PROP-005 B-44: an item not logged at this step leaves its tile empty. -->
        <div v-if="isMissing(item, panel.step)" class="tile-missing">Not logged at step {{ panel.steps[panel.step] }}</div>
        <button v-else-if="panel.kind === 'image'" type="button" class="tile-open" aria-label="Open preview">
          <img :src="item.frames[panel.step]" :alt="item.label" class="tile-image" />
        </button>
        <audio v-else-if="panel.kind === 'audio'" controls class="tile-audio"></audio>
        <video v-else controls class="tile-video"></video>
        <figcaption class="caption">
          <span v-if="multipleRuns" class="run-dot" :style="{ backgroundColor: modelsInfo[item.modelId]?.color }"></span>
          {{ itemLabels[index] }}
        </figcaption>
      </figure>
    </div>

    <!-- Grid: steps across, one row per item (per item of each experiment when several are compared). -->
    <div v-else-if="view === 'grid'" class="grid" :style="{ gridTemplateColumns: `max-content repeat(${panel.steps.length}, 1fr)` }">
      <span class="grid-head grid-head--corner">Step</span>
      <span v-for="step in panel.steps" :key="step" class="grid-head">{{ step }}</span>
      <template v-for="(item, index) in panel.items" :key="index">
        <span class="caption">
          <span v-if="multipleRuns" class="run-dot" :style="{ backgroundColor: modelsInfo[item.modelId]?.color }"></span>
          {{ itemLabels[index] }}
        </span>
        <template v-for="(step, stepIndex) in panel.steps" :key="step">
          <span v-if="isMissing(item, stepIndex)" class="grid-missing">–</span>
          <button v-else-if="panel.kind === 'image'" type="button" class="tile-open" :aria-label="`Open step ${step}`">
            <img :src="item.frames[stepIndex]" :alt="`${item.label}, step ${step}`" class="grid-image" />
          </button>
          <Button v-else severity="secondary" variant="outlined" size="small" :aria-label="`Play step ${step}`" class="grid-play">
            <template #icon>
              <Play :size="14" />
            </template>
          </Button>
        </template>
      </template>
    </div>

    <!-- Compare: two to four picked items, each with its own item and step. -->
    <template v-else>
      <p v-if="!panel.picked?.length" class="compare-hint">Pick two to four items to see them side by side.</p>
      <div class="tiles tiles--compare">
        <figure v-for="(pick, index) in panel.picked ?? []" :key="index" class="tile">
          <button v-if="panel.kind === 'image'" type="button" class="tile-open" aria-label="Open preview">
            <img :src="panel.items[pick.item]?.frames[pick.step]" :alt="panel.items[pick.item]?.label" class="tile-image" />
          </button>
          <audio v-else-if="panel.kind === 'audio'" controls class="tile-audio"></audio>
          <video v-else controls class="tile-video"></video>
          <figcaption class="pick">
            <Select :model-value="itemLabels[pick.item]" :options="itemLabels" size="small" class="pick-item" />
            <span class="pick-label">Step</span>
            <Select :model-value="panel.steps[pick.step]" :options="panel.steps" size="small" />
            <Button severity="secondary" variant="text" size="small" aria-label="Remove from compare">
              <template #icon>
                <X :size="14" />
              </template>
            </Button>
          </figcaption>
        </figure>
        <button v-if="(panel.picked?.length ?? 0) < MAX_PICKED" type="button" class="add">
          <Plus :size="16" />
          Add item
        </button>
      </div>
    </template>

    <div v-if="view === 'step'" class="slider">
      <span class="slider-label">Step</span>
      <Slider :model-value="panel.step" :min="0" :max="panel.steps.length - 1" class="slider-track" />
      <span class="slider-value">{{ panel.steps[panel.step] }}</span>
    </div>

    <MediaPreviewDialog
      v-if="previewItem"
      :title="`${panel.name} · ${previewItem.label} · step ${panel.steps[panel.step]}`"
      :file-name="`${previewItem.label}_step_${panel.steps[panel.step]}.${panel.kind === 'image' ? 'png' : 'mp4'}`"
      :image="panel.kind === 'image' ? previewItem.frames[panel.step] : undefined"
    />
  </div>
</template>

<script setup lang="ts">
import { computed } from 'vue'
import { Play, Plus, X } from 'lucide-vue-next'
import { Button, Select, Slider } from '@/ui'
import type { ModelsInfo } from '@/blocks/DynamicMetrics/DynamicMetrics.vue'
import MediaPreviewDialog from './MediaPreviewDialog.vue'
import type { MediaItem, MediaPanel } from './panels'

const props = defineProps<{ panel: MediaPanel; modelsInfo: ModelsInfo }>()

const MAX_PICKED = 4

const view = computed(() => props.panel.view ?? 'step')
const multipleRuns = computed(() => Object.keys(props.modelsInfo).length > 1)
// With several experiments an item is named by its experiment and its own label: each
// experiment logs the same labels, so one of the two alone does not tell the tiles apart.
const itemLabels = computed(() =>
  props.panel.items.map((item) =>
    multipleRuns.value ? `${props.modelsInfo[item.modelId]?.name ?? ''} · ${item.label}` : item.label,
  ),
)
const previewItem = computed(() =>
  props.panel.previewItem === undefined ? undefined : props.panel.items[props.panel.previewItem],
)

function isMissing(item: MediaItem, stepIndex: number): boolean {
  return item.lastStep !== undefined && stepIndex > item.lastStep
}
</script>

<style scoped>
.media {
  display: flex;
  flex-direction: column;
  gap: 16px;
}
.tiles {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(180px, 1fr));
  gap: 12px;
  align-items: start;
}
.tiles--audio {
  grid-template-columns: repeat(auto-fit, minmax(260px, 1fr));
}
.tiles--compare {
  grid-template-columns: repeat(auto-fit, minmax(240px, 1fr));
}
.tile {
  display: flex;
  flex-direction: column;
  gap: 7px;
  min-width: 0;
}
.tile-open {
  display: block;
  width: 100%;
  padding: 0;
  border: none;
  border-radius: 4px;
  background-color: var(--p-content-background);
  overflow: hidden;
  cursor: zoom-in;
}
.tile-image {
  display: block;
  width: 100%;
  height: 110px;
  object-fit: contain;
}
.tile-missing {
  height: 110px;
  display: flex;
  align-items: center;
  justify-content: center;
  border: 1px dashed var(--p-content-border-color);
  border-radius: 4px;
  font-size: 12px;
  color: var(--p-text-muted-color);
}
.tiles--audio .tile-missing {
  height: 36px;
}
.tile-audio {
  width: 100%;
  height: 36px;
}
.tile-video {
  width: 100%;
  height: 110px;
  border-radius: 4px;
  background-color: var(--p-surface-950);
}
.caption {
  display: flex;
  align-items: center;
  gap: 6px;
  font-size: 12px;
  color: var(--p-text-muted-color);
  white-space: nowrap;
}
.run-dot {
  width: 8px;
  height: 8px;
  border-radius: 50%;
  flex-shrink: 0;
}
.grid {
  display: grid;
  gap: 8px 6px;
  align-items: center;
}
.grid-head {
  font-size: 12px;
  color: var(--p-text-muted-color);
  text-align: center;
}
.grid-head--corner {
  text-align: left;
}
.grid-image {
  display: block;
  width: 100%;
  height: 56px;
  object-fit: contain;
}
.grid-missing {
  text-align: center;
  color: var(--p-text-muted-color);
}
.grid-play {
  justify-self: center;
}
.pick {
  display: flex;
  align-items: center;
  gap: 6px;
}
.pick-label {
  font-size: 12px;
  color: var(--p-text-muted-color);
}
.compare-hint {
  font-size: 14px;
  color: var(--p-text-muted-color);
}
.pick-item {
  flex: 1 1 0;
  min-width: 0;
}
.add {
  height: 110px;
  display: flex;
  align-items: center;
  justify-content: center;
  gap: 6px;
  border: 1px dashed var(--p-content-border-color);
  border-radius: 4px;
  background: none;
  color: var(--p-text-muted-color);
  font: inherit;
  font-size: 14px;
  cursor: pointer;
}
.slider {
  display: flex;
  align-items: center;
  gap: 12px;
  font-size: 12px;
  color: var(--p-text-muted-color);
}
.slider-track {
  flex: 1 1 auto;
}
.slider-value {
  min-width: 32px;
  text-align: right;
  color: var(--p-text-color);
}
</style>
