<template>
  <div class="graph-tools">
    <IconField>
      <InputIcon><Search :size="12" /></InputIcon>
      <InputText
        v-model="query"
        v-tooltip.top="'Finds layers by name, by type such as Linear, and by parameter name.'"
        placeholder="Search by name or type"
        aria-label="Search layers by name or type"
        size="small"
        @keydown.enter="move(1)"
      />
    </IconField>
    <template v-if="matches.length > 1">
      <span class="matches">{{ current + 1 }} of {{ matches.length }}</span>
      <Button
        severity="secondary"
        variant="text"
        size="small"
        aria-label="Previous match"
        @click="move(-1)"
      >
        <template #icon><ChevronUp :size="14" /></template>
      </Button>
      <Button
        severity="secondary"
        variant="text"
        size="small"
        aria-label="Next match"
        @click="move(1)"
      >
        <template #icon><ChevronDown :size="14" /></template>
      </Button>
    </template>
    <span v-else-if="query.trim() && !matches.length" class="matches">No layers match</span>
    <span
      v-if="!allExpanded"
      v-tooltip.top="tooLarge ? 'Too many layers to show at once' : undefined"
    >
      <Button
        label="Expand all"
        severity="secondary"
        variant="text"
        size="small"
        :disabled="tooLarge"
        @click="expandAll"
      />
    </span>
    <Button
      v-if="expanded.size"
      label="Collapse all"
      severity="secondary"
      variant="text"
      size="small"
      @click="collapseAll"
    />
  </div>
  <div class="graph">
    <VueFlow
      :nodes="nodes"
      :edges="edges"
      :nodes-draggable="false"
      :nodes-connectable="false"
      :elements-selectable="false"
      :nodes-focusable="false"
      :edges-focusable="false"
      :delete-key-code="null"
      :min-zoom="0.2"
      :max-zoom="2"
      only-render-visible-elements
      @pane-ready="place"
      @edge-mouse-enter="({ edge }) => (hovered = edge.id)"
      @edge-mouse-leave="hovered = undefined"
    >
      <template #node-model="{ data, id }">
        <div v-if="data.kind === 'op' || data.kind === 'io'" class="pill" :class="data.kind">
          {{ data.type }}
        </div>
        <div
          v-else
          class="card"
          :class="[
            data.kind,
            { picked: selected?.id === id, matched: marks.get(id) === 'match' },
            { holds: marks.get(id) === 'holds' },
          ]"
          :title="marks.get(id) === 'holds' ? 'Matching layers are inside' : undefined"
        >
          <button
            v-if="data.foldable"
            type="button"
            class="toggle"
            :aria-label="(data.kind === 'frame' ? 'Collapse ' : 'Open ') + data.name"
            :aria-expanded="data.kind === 'frame'"
            @click="toggle(id)"
          >
            <component :is="data.kind === 'frame' ? ChevronDown : ChevronRight" :size="14" />
          </button>
          <button
            type="button"
            class="pick"
            :title="data.name"
            @click="select(layout.boxes.get(id)!.item)"
          >
            <span v-if="data.kind !== 'frame'" class="type">{{ data.type }}</span>
            <span v-if="data.name" class="name">{{ data.name }}</span>
          </button>
        </div>
      </template>
      <template #edge-skip="edge">
        <BaseEdge
          :path="edge.data.path"
          :marker-end="edge.markerEnd"
          :label="edge.label"
          :label-x="edge.data.via"
          :label-y="(edge.sourceY + edge.targetY) / 2"
          :label-style="edge.labelStyle"
          :label-bg-style="edge.labelBgStyle"
          :label-bg-padding="edge.labelBgPadding"
          :label-bg-border-radius="edge.labelBgBorderRadius"
        />
      </template>
      <Background pattern-color="var(--p-content-border-color)" />
    </VueFlow>
  </div>
</template>

<script setup lang="ts">
import '@vue-flow/core/dist/style.css'
import { computed, nextTick, ref, shallowRef, watch } from 'vue'
import { Background } from '@vue-flow/background'
import { BaseEdge, MarkerType, VueFlow, type VueFlowStore, type Edge } from '@vue-flow/core'
import { ChevronDown, ChevronRight, ChevronUp, Search } from '@lucide/vue'
import { Button, IconField, InputIcon, InputText } from 'primevue'
import { graphTree, layoutGraph, type GraphItem, type ModelGraphData } from '../lib/modelGraph'

const props = defineProps<{ graph: ModelGraphData; layers: { name: string }[] }>()
const emit = defineEmits<{ select: [paths: string[]] }>()
const tree = computed(() => graphTree(props.graph))
const expanded = ref(new Set<string>())
const selected = shallowRef<GraphItem>()
const hovered = ref<string>()
const tooLarge = computed(() => props.graph.nodes.length > 300)
const layout = computed(() => layoutGraph(tree.value, props.graph.edges, expanded.value))
let flow: VueFlowStore

const nodes = computed(() =>
  Array.from(layout.value.boxes.values(), ({ item, x, y, width, height, children }) => {
    const frame = children.length > 0
    const name = item.members ? `${item.module} × ${item.members.length}` : item.module
    return {
      id: item.id,
      type: 'model',
      position: { x, y },
      width,
      height,
      // Supply bounds up front so off-screen nodes need no DOM measurement.
      dimensions: { width, height },
      computedPosition: { x, y, z: frame ? -1 : 0 },
      zIndex: frame ? -1 : 0,
      data: {
        name,
        type: item.type,
        kind: frame ? 'frame' : item.kind,
        foldable: !!item.children.length,
      },
    }
  }),
)

const edges = computed<Edge[]>(() =>
  layout.value.links.map(({ id, source, target, shapes, via }) => {
    const from = layout.value.boxes.get(source)!
    const to = layout.value.boxes.get(target)!
    const start = from.y + from.height
    const path =
      via === undefined
        ? undefined
        : `M${from.x + from.width / 2} ${start} v14 H${via} V${to.y - 14} H${to.x + to.width / 2} v14`
    return {
      type: path ? 'skip' : 'default',
      data: { path, via },
      id,
      source,
      target,
      markerEnd: MarkerType.ArrowClosed,
      label: id === hovered.value ? [...shapes].join(', ') : '',
      labelBgPadding: [8, 5],
      labelBgBorderRadius: 6,
      labelBgStyle: { fill: 'var(--p-tooltip-background)' },
      labelStyle: { fill: 'var(--p-tooltip-color)', fontSize: '12px' },
    }
  }),
)

function place(instance: VueFlowStore) {
  flow = instance
  flow.fitView({ maxZoom: 1 })
  // The search may have been typed on the Layers tab.
  if (matches.value.length) nextTick(() => move(0))
}
function select(item: GraphItem) {
  selected.value = item
  // A numbered container can have parameters of its own. Only a synthetic
  // stack of siblings (block0, block1, ...) needs multiple prefixes.
  const path = item.module!
  emit('select', item.members && tree.value.byPath.get(path) !== item ? item.members : [path])
}
function toggle(id: string) {
  const before = layout.value.boxes.get(id)!
  if (expanded.value.has(id)) expanded.value.delete(id)
  else expanded.value.add(id)
  const after = layout.value.boxes.get(id)!
  const { x, y, zoom } = flow.getViewport()
  flow.setViewport({
    x: x + (before.x + before.width / 2 - after.x - after.width / 2) * zoom,
    y: y + (before.y - after.y) * zoom,
    zoom,
  })
}
const allExpanded = computed(
  () => tree.value.groups.length > 0 && tree.value.groups.every(({ id }) => expanded.value.has(id)),
)
async function collapseAll() {
  expanded.value = new Set()
  // The picked layer may be folded away now, so nothing stays picked.
  selected.value = undefined
  emit('select', [])
  await nextTick()
  flow.fitView({ maxZoom: 1 })
}
async function expandAll() {
  expanded.value = new Set(tree.value.groups.map((group) => group.id))
  await nextTick()
  flow.fitView({ maxZoom: 1 })
}

const query = defineModel<string>('query', { default: '' })
const current = ref(0)
const matches = computed(() => {
  const term = query.value.trim().toLowerCase()
  if (!term) return []
  // Count a module once, even when its prefix also occurs in every child name.
  const paths = new Set(tree.value.layers.map((item) => item.module!))
  const matching = new Set<string>()
  for (const layer of props.layers) {
    if (!layer.name.toLowerCase().includes(term)) continue
    // A module may use a child's parameters directly without calling it.
    let path = layer.name
    do {
      path = path.slice(0, Math.max(0, path.lastIndexOf('.')))
    } while (path && !paths.has(path))
    matching.add(path)
  }
  return tree.value.layers.filter((item) => {
    const name = item.module!
    const parent = name.slice(0, Math.max(0, name.lastIndexOf('.')))
    if (item.type.toLowerCase().includes(term)) return true
    if (parent.toLowerCase().includes(term)) return false
    return name.toLowerCase().includes(term) || matching.has(name)
  })
})
// Every match is marked. A match inside a folded module marks that module instead.
const marks = computed(() => {
  const marks = new Map<string, 'match' | 'holds'>()
  const { boxes } = layout.value
  for (const item of matches.value) {
    if (boxes.has(item.id)) {
      marks.set(item.id, 'match')
      continue
    }
    for (let parent = item.parent; parent; parent = parent.parent) {
      if (!boxes.has(parent.id)) continue
      if (!marks.has(parent.id)) marks.set(parent.id, 'holds')
      break
    }
  }
  return marks
})
watch(matches, () => {
  current.value = 0
  if (flow) move(0)
})
function move(delta: number) {
  const count = matches.value.length
  if (!count) return
  current.value = (current.value + delta + count) % count
  const item = matches.value[current.value]!
  for (let parent = item.parent; parent?.parent; parent = parent.parent)
    expanded.value.add(parent.id)
  select(item)
  const box = layout.value.boxes.get(item.id)!
  flow.setCenter(box.x + box.width / 2, box.y + box.height / 2, { zoom: 1 })
}
</script>

<style scoped>
.graph-tools {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 4px;
  margin-left: auto;
}
.matches {
  padding-inline: 8px;
  font-size: 12px;
  white-space: nowrap;
  color: var(--p-text-muted-color);
}
.graph {
  height: 520px;
  width: 100%;
  border-radius: 8px;
  border: 1px solid var(--p-content-border-color);
  overflow: hidden;
}
.graph :deep(.vue-flow__edge) {
  pointer-events: visibleStroke;
  cursor: default;
}
.graph :deep(.vue-flow__edge-textwrapper) {
  pointer-events: none;
}
.card,
.pill {
  box-sizing: border-box;
  height: 100%;
  border: 1px solid var(--p-content-border-color);
  background: var(--p-card-background, var(--p-content-background));
  font-size: 13px;
  line-height: 1.3;
}
.card {
  display: flex;
  border-radius: 8px;
  box-shadow: var(--card-shadow);
}
.matched {
  background: var(--p-highlight-background);
}
.holds {
  border-style: dashed;
  border-color: var(--p-primary-color);
}
.card:hover,
.picked {
  border-color: var(--p-primary-color);
}
.picked.matched {
  box-shadow: 0 0 0 2px var(--p-primary-color);
}
button {
  pointer-events: auto;
  background: none;
  border: none;
  font: inherit;
  color: inherit;
  cursor: pointer;
}
.pick {
  display: flex;
  flex: 1;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  min-width: 0;
  gap: 2px;
  padding: 8px 12px;
}
.type,
.name,
.pill {
  max-width: 100%;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.type {
  font-weight: 500;
}
.name,
.io {
  font: 12px monospace;
  color: var(--p-text-muted-color);
}
.toggle {
  display: flex;
  order: 1;
  padding: 0 10px 0 0;
  align-items: center;
  color: var(--p-text-muted-color);
}
.stack {
  box-shadow:
    4px 4px 0 -1px var(--p-card-background, var(--p-content-background)),
    4px 4px 0 0 var(--p-content-border-color),
    8px 8px 0 -1px var(--p-card-background, var(--p-content-background)),
    8px 8px 0 0 var(--p-content-border-color);
}
.pill {
  width: fit-content;
  margin: auto;
  border-radius: 999px;
  padding: 2px 10px;
  background: var(--p-content-background);
  color: var(--p-text-muted-color);
}
.frame {
  background: color-mix(
    in srgb,
    var(--p-text-color) 3%,
    var(--p-card-background, var(--p-content-background))
  );
  box-shadow: none;
}
.frame .toggle {
  order: 0;
  align-items: flex-start;
  padding: 8px 0 0 12px;
}
.frame .pick {
  justify-content: flex-start;
  align-items: flex-start;
  padding-left: 6px;
}
</style>
