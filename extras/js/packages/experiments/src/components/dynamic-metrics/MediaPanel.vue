<template>
  <DynamicMetricsItemContent
    :title="name"
    :inline="inline"
    :unavailable="unavailable"
    :loading="loading"
    :error="error"
    :aggregation-steps="null"
    :class="{ 'media-card': !inline }"
  >
    <template #actions>
      <SelectButton
        :model-value="view"
        :options="views"
        option-label="label"
        option-value="value"
        :allow-empty="false"
        :disabled="!!unavailable"
        size="small"
        @update:model-value="save($event, picked)"
      />
      <slot />
    </template>
    <div v-if="rows.length" class="media">
      <div
        v-if="view === 'grid'"
        class="grid"
        :style="{
          gridTemplateColumns: `max-content repeat(${gridSteps.length},minmax(${cellWidth}px,1fr))`,
        }"
      >
        <span class="corner">Step</span>
        <span v-for="n in gridSteps" :key="n">{{ n }}</span>
        <template v-for="row in rows" :key="row.id">
          <span class="caption"
            ><i v-if="multiple" :style="{ background: modelsInfo[row.modelId]?.color }" />{{
              row.label
            }}</span
          >
          <template v-for="n in gridSteps" :key="n">
            <MediaTile
              v-if="row.files.has(n)"
              compact
              :name="name"
              :model-id="row.modelId"
              :label="row.label"
              :kind="row.kind"
              :step="n"
              :path="row.files.get(n)"
            />
            <span v-else class="grid-missing">–</span>
          </template>
        </template>
      </div>
      <template v-else>
        <p v-if="view === 'compare' && !picked.length">
          Pick two to four items to see them side by side.
        </p>
        <div
          class="tiles"
          :class="{ compare: view === 'compare', audio: rows.some((r) => r.kind === 'audio') }"
          @play.capture="holdStep"
        >
          <figure v-for="({ row, n }, index) in tiles" :key="view === 'step' ? row.id : index">
            <MediaTile
              v-if="row.files.has(n)"
              :name="name"
              :model-id="row.modelId"
              :label="row.label"
              :kind="row.kind"
              :step="n"
              :path="row.files.get(n)"
            />
            <div v-else class="missing" :class="{ sound: row.kind === 'audio' }">
              Not logged at step {{ n }}
            </div>
            <figcaption v-if="view === 'step'" class="caption">
              <i v-if="multiple" :style="{ background: modelsInfo[row.modelId]?.color }" />{{
                row.label
              }}
            </figcaption>
            <figcaption v-else class="pick">
              <Select
                :model-value="row.id"
                :options="rows"
                option-label="label"
                option-value="id"
                aria-label="Item"
                size="small"
                @update:model-value="pick(index, byId.get($event)!, n)"
              />
              <span>Step</span>
              <Select
                :model-value="n"
                :options="localSteps"
                size="small"
                aria-label="Step"
                @update:model-value="pick(index, row, $event)"
              />
              <Button
                severity="secondary"
                variant="text"
                size="small"
                aria-label="Remove from compare"
                @click="
                  save(
                    view,
                    picked.filter((_, i) => i !== index),
                  )
                "
              >
                <template #icon><X :size="14" /></template>
              </Button>
            </figcaption>
          </figure>
          <button
            v-if="view === 'compare' && picked.length < 4"
            type="button"
            class="add"
            @click="add"
          >
            <Plus :size="16" /> Add item
          </button>
        </div>
        <div v-if="view === 'step' && steps.length" class="slider">
          Step
          <StepSlider
            :model-value="steps.indexOf(current)"
            :min="0"
            :max="Math.max(1, steps.length - 1)"
            :disabled="steps.length === 1"
            :aria-label="`${name} step`"
            @update:model-value="step = steps[Number($event)]"
          />
          <span>{{ current }}</span>
        </div>
      </template>
    </div>
  </DynamicMetricsItemContent>
</template>

<script setup lang="ts">
import { computed, onBeforeUnmount, ref, shallowRef, watch } from 'vue'
import { Button, Select, SelectButton } from 'primevue'
import { Plus, X } from '@lucide/vue'
import type { ModelsInfo } from '@/interfaces/interfaces'
import type { MediaKind } from '@/metric-buckets/types'
import type { MediaSettings } from '@/panels/storage'
import { usePanelProvider } from '@/hooks/usePanelProvider'
import DynamicMetricsItemContent from './DynamicMetricsItemContent.vue'
import MediaTile from './MediaTile.vue'
import StepSlider from './stepSlider'

type Row = {
  id: string
  modelId: string
  item: string
  label: string
  kind: MediaKind
  files: Map<number, string>
}
const props = defineProps<{
  name: string
  inline?: boolean
  unavailable?: string
  modelsInfo: ModelsInfo
  runs: Map<string, MediaKind>
  settings?: MediaSettings
  steps: number[]
}>()
const step = defineModel<number>('step')
const emit = defineEmits<{ steps: [number[]]; settings: [MediaSettings] }>()
const provider = usePanelProvider()
const views = [
  { label: 'Step', value: 'step' },
  { label: 'Grid', value: 'grid' },
  { label: 'Compare', value: 'compare' },
]
const view = computed(() => props.settings?.view ?? 'step')
const multiple = computed(() => Object.keys(props.modelsInfo).length > 1)
const loading = ref(false)
const error = ref<string | null>(null)
const byId = shallowRef(new Map<string, Row>())
const rows = computed(() => [...byId.value.values()])
const localSteps = shallowRef<number[]>([])
const gridSteps = computed(() => (props.steps.length ? props.steps : localSteps.value))
const current = computed(() =>
  step.value !== undefined && props.steps.includes(step.value)
    ? step.value
    : (props.steps[props.steps.length - 1] ?? localSteps.value[localSteps.value.length - 1]!),
)
const cellWidth = computed(() => (rows.value.some((row) => row.kind === 'video') ? 120 : 64))
const rowId = (id: string, item: string) => JSON.stringify([id, item])

watch(
  () => props.runs,
  async (runs, _, onCleanup) => {
    if (!runs.size) return
    const controller = new AbortController()
    onCleanup(() => controller.abort())
    loading.value = true
    error.value = null
    try {
      const results = await provider().getMediaItems?.(
        props.name,
        [...runs.keys()],
        controller.signal,
      )
      if (controller.signal.aborted) return
      if (!results) throw new Error()
      const items = new Map<string, Row>()
      const steps = new Set<number>()
      for (const result of results) {
        if (!result.ok) {
          error.value = result.error.message
          for (const row of rows.value) {
            if (row.modelId !== result.modelId) continue
            items.set(row.id, row)
            for (const step of row.files.keys()) steps.add(step)
          }
          continue
        }
        const { modelId } = result
        const kind = runs.get(modelId)
        if (!kind) continue
        for (const { item, step, file_path } of result.value) {
          if (
            !Number.isSafeInteger(step) ||
            typeof item !== 'string' ||
            typeof file_path !== 'string' ||
            !file_path.startsWith('_media/panels/') ||
            file_path.split('/').includes('..') ||
            file_path.includes('\\')
          ) {
            error.value = 'Invalid media item'
            continue
          }
          const id = rowId(modelId, item)
          const label = item || props.name
          if (!items.has(id))
            items.set(id, {
              id,
              modelId,
              item,
              kind,
              label: multiple.value
                ? `${props.modelsInfo[modelId]?.name ?? modelId} · ${label}`
                : label,
              files: new Map(),
            })
          items.get(id)!.files.set(step, file_path)
          steps.add(step)
        }
      }
      byId.value = items
      localSteps.value = [...steps].sort((a, b) => a - b)
      emit('steps', localSteps.value)
    } catch {
      if (!controller.signal.aborted) error.value = 'Could not load media'
    } finally {
      if (!controller.signal.aborted) loading.value = false
    }
  },
  { immediate: true },
)
onBeforeUnmount(() => emit('steps', []))

const picked = computed(
  () => props.settings?.picked?.filter((p) => byId.value.has(rowId(p.modelId, p.item))) ?? [],
)
const tiles = computed(() =>
  view.value === 'step'
    ? rows.value.map((row) => ({ row, n: current.value }))
    : picked.value.map((p) => ({ row: byId.value.get(rowId(p.modelId, p.item))!, n: p.step })),
)

// The latest step is shown by default. A newly logged step must not replace a playing recording.
function holdStep() {
  if (view.value === 'step') step.value = current.value
}
function save(view: MediaSettings['view'], picked: MediaSettings['picked']) {
  emit('settings', { view, picked })
}
function pick(index: number, row: Row, step: number) {
  const next = picked.value.slice()
  next[index] = { modelId: row.modelId, item: row.item, step }
  save('compare', next)
}
function add() {
  const index = picked.value.length
  const row = rows.value[index % rows.value.length]!
  const available = [...row.files.keys()].reverse()
  pick(index, row, available[Math.floor(index / rows.value.length)] ?? available[0]!)
}
</script>

<style scoped>
.media-card {
  min-height: 300px;
  min-width: 0;
}
.media {
  display: flex;
  flex-direction: column;
  gap: 16px;
}
.tiles {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(min(180px, 100%), 1fr));
  gap: 12px;
  align-items: start;
}
.compare {
  grid-template-columns: repeat(auto-fit, minmax(min(240px, 100%), 1fr));
}
/* Narrower native players leave almost no room for the seek bar. */
.audio {
  grid-template-columns: repeat(auto-fit, minmax(min(340px, 100%), 1fr));
}
figure {
  display: flex;
  flex-direction: column;
  gap: 7px;
  min-width: 0;
  margin: 0;
}
.missing,
.add {
  height: 110px;
  display: flex;
  align-items: center;
  justify-content: center;
  border: 1px dashed var(--p-content-border-color);
  border-radius: 4px;
}
.sound {
  height: 36px;
}
.caption,
.pick,
.slider,
.add {
  display: flex;
  align-items: center;
  gap: 6px;
}
.caption,
.pick,
.slider,
.grid,
.missing,
p,
.add {
  font-size: 12px;
  color: var(--p-text-muted-color);
}
.caption {
  overflow-wrap: anywhere;
}
.caption i {
  width: 8px;
  height: 8px;
  border-radius: 50%;
  flex-shrink: 0;
}
.grid {
  display: grid;
  overflow: auto;
  gap: 8px 6px;
  align-items: center;
  text-align: center;
}
.corner,
.grid > .caption {
  position: sticky;
  left: 0;
  z-index: 1;
  align-self: stretch;
  max-width: 180px;
  text-align: left;
  background: var(--p-card-background);
}
.pick > :first-child {
  flex: 1 1 0;
  min-width: 0;
}
.add,
p {
  font-size: 14px;
}
.add {
  background: none;
  cursor: pointer;
}
.slider {
  gap: 12px;
  user-select: none;
}
.slider :deep(.p-slider) {
  flex: 1 1 auto;
}
.slider span {
  min-width: 32px;
  text-align: right;
  color: var(--p-text-color);
}
</style>
