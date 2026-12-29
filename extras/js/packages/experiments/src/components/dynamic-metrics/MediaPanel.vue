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
      <LuiSegmentedControl
        :model-value="view"
        :options="views"
        :disabled="!!unavailable"
        size="small"
        @update:model-value="save($event as MediaSettings['view'], picked)"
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
              <LuiSelect
                :model-value="row.id"
                :options="rowOptions"
                aria-label="Item"
                size="small"
                @update:model-value="pick(index, byId.get(String($event))!, n)"
              />
              <span>Step</span>
              <LuiSelect
                :model-value="n"
                :options="stepOptions"
                size="small"
                aria-label="Step"
                @update:model-value="pick(index, row, Number($event))"
              />
              <LuiButton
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
              </LuiButton>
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
        <div v-if="view === 'step' && shown.length" class="slider">
          <div v-tooltip.top="stepsHint" class="label" tabindex="0" :aria-label="stepsHint">
            Step <Info :size="12" />
          </div>
          <LuiSlider
            :model-value="shown.indexOf(current)"
            :min="0"
            :max="Math.max(1, shown.length - 1)"
            :disabled="shown.length === 1"
            :aria-label="`${name} step`"
            @update:model-value="choose(shown[Number($event)]!)"
          />
          <button
            v-tooltip.top="'Previous logged step'"
            type="button"
            class="jump"
            :aria-label="`${name}: previous logged step`"
            :disabled="position <= 0"
            @click="choose(shown[position - 1]!)"
          >
            <ChevronLeft :size="14" />
          </button>
          <span>{{ current }}</span>
          <button
            v-tooltip.top="'Next logged step'"
            type="button"
            class="jump"
            :aria-label="`${name}: next logged step`"
            :disabled="position >= shown.length - 1"
            @click="choose(shown[position + 1]!)"
          >
            <ChevronRight :size="14" />
          </button>
          <button
            v-if="linkable || own"
            v-tooltip.top="linkHint"
            type="button"
            class="link"
            :class="{ own }"
            :aria-pressed="!own"
            :aria-label="`${name}: ${linkHint}`"
            @click="toggleLink"
          >
            <component :is="own ? Unlink2 : Link2" :size="14" />
          </button>
        </div>
      </template>
    </div>
  </DynamicMetricsItemContent>
</template>

<script setup lang="ts">
import { computed, onBeforeUnmount, ref, shallowRef, watch } from 'vue'
import { LuiButton, LuiSelect, LuiSegmentedControl, LuiSlider } from '@luml/lui'
import { ChevronLeft, ChevronRight, Info, Link2, Plus, Unlink2, X } from '@lucide/vue'
import type { ModelsInfo } from '@/interfaces/interfaces'
import type { MediaKind } from '@/metric-buckets/types'
import type { MediaSettings } from '@/panels/storage'
import { usePanelProvider } from '@/hooks/usePanelProvider'
import DynamicMetricsItemContent from './DynamicMetricsItemContent.vue'
import MediaTile from './MediaTile.vue'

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
  /** Other media panels are shown, so the step can be shared with them. */
  linkable?: boolean
}>()
const step = defineModel<number>('step')
const emit = defineEmits<{ steps: [steps: number[], linked: boolean]; settings: [MediaSettings] }>()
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
const rowOptions = computed(() => rows.value.map(({ id, label }) => ({ label, value: id })))
const localSteps = shallowRef<number[]>([])
const stepOptions = computed(() =>
  localSteps.value.map((value) => ({ value, label: String(value) })),
)
// A panel that moves on its own keeps its step here and shows only the steps it logged.
const own = computed(() => !!props.settings?.ownStep)
const ownStep = ref<number>()
const shown = computed(() => (own.value || !props.steps.length ? localSteps.value : props.steps))
const gridSteps = shown
const current = computed(() => {
  const selected = own.value ? ownStep.value : step.value
  return selected !== undefined && shown.value.includes(selected)
    ? selected
    : shown.value[shown.value.length - 1]!
})
const position = computed(() => shown.value.indexOf(current.value))
const stepsHint = computed(() => {
  const steps = shown.value
  const where = own.value || !props.linkable ? 'this panel' : 'the linked media panels'
  return steps.length === 1
    ? `Media was logged at one step only: ${steps[0]}.`
    : `The slider stops only at steps where media was logged in ${where}: ` +
        `${steps.length} steps, from ${steps[0]} to ${steps[steps.length - 1]}.`
})
const linkHint = computed(() =>
  own.value
    ? 'This step slider moves on its own. Click to move it with the other media panels.'
    : 'Step sliders of media panels move together. Click to move this one on its own.',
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
      emit('steps', localSteps.value, !own.value)
    } catch {
      if (!controller.signal.aborted) error.value = 'Could not load media'
    } finally {
      if (!controller.signal.aborted) loading.value = false
    }
  },
  { immediate: true },
)
watch(own, (own) => emit('steps', localSteps.value, !own))
onBeforeUnmount(() => emit('steps', [], true))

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
  if (view.value === 'step') choose(current.value)
}
function choose(n: number) {
  if (own.value) ownStep.value = n
  else step.value = n
}
function toggleLink() {
  // Unlinked, the panel stays on the step it shows. Linked back, it joins the shared step.
  if (!own.value) ownStep.value = current.value
  save(view.value, picked.value, !own.value)
}
function save(view: MediaSettings['view'], picked: MediaSettings['picked'], ownStep = own.value) {
  emit('settings', ownStep ? { view, picked, ownStep } : { view, picked })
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
.slider .lui-slider {
  flex: 1 1 auto;
}
.label {
  display: flex;
  align-items: center;
  gap: 4px;
  cursor: help;
}
.slider > span {
  margin: 0 -8px;
}
.jump:disabled {
  opacity: 0.35;
  cursor: default;
}
.jump,
.link {
  display: flex;
  padding: 4px;
  border: 0;
  border-radius: 6px;
  background: none;
  color: var(--p-primary-color);
  cursor: pointer;
}
.link.own {
  color: var(--p-text-muted-color);
}
.jump {
  color: var(--p-text-muted-color);
}
.jump:hover:not(:disabled),
.link:hover {
  background: var(--p-content-hover-background);
}
.slider > span {
  min-width: 32px;
  text-align: center;
  color: var(--p-text-color);
}
</style>
