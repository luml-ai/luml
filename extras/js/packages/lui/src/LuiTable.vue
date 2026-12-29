<script setup lang="ts">
import '@luml/design-tokens/index.css'
import { computed, onMounted, onUnmounted, ref, useId, watch } from 'vue'
import { functionalUpdate, getCoreRowModel, useVueTable, type Row } from '@tanstack/vue-table'
import { useVirtualizer } from '@tanstack/vue-virtual'
import {
  DialogRoot,
  DialogPortal,
  DialogOverlay,
  DialogContent,
  DialogTitle,
  DialogClose,
} from 'reka-ui'
import type { TableColumn, TableRow, TableSort } from './types'
import LuiSwitch from './LuiSwitch.vue'
import { cellText, columnSize, distributeWidths, readWidths, resizeWidth } from './widths'

const props = defineProps<{
  name: string
  columns: TableColumn[]
  rows: TableRow[]
  groupBy?: string
  pinnedColumns?: number
  sort?: TableSort
  hasMore?: boolean
  loading?: boolean
  expandedRow?: number
}>()
const emit = defineEmits<{
  sort: [sort: TableSort]
  loadMore: []
  rowClick: [index: number]
}>()
defineSlots<{
  cell?(props: { row: TableRow; column: TableColumn; text: string }): unknown
  group?(props: { label: string }): unknown
  subheader?(props: { column: TableColumn }): unknown
  expansion?(): unknown
  empty?(): unknown
}>()

const viewport = ref<HTMLDivElement>()
const grid = ref<HTMLTableElement>()
const wrapped = ref(false)
const rowHeight = computed(() => (wrapped.value ? 80 : 44))
const definitions = computed(() =>
  props.columns.map((column) => ({
    id: column.key,
    accessorFn: (row: TableRow) => row[column.key],
    enableSorting: !!column.sortable,
  })),
)
// TanStack invalidates its row model by identity, including for pages appended in place.
const data = computed(() => props.rows.slice())
const table = useVueTable({
  get data() {
    return data.value
  },
  get columns() {
    return definitions.value
  },
  getCoreRowModel: getCoreRowModel(),
  manualSorting: true,
  sortDescFirst: false,
  enableSortingRemoval: false,
  state: {
    get sorting() {
      return props.sort ? [{ id: props.sort.key, desc: props.sort.direction === 'desc' }] : []
    },
  },
  onSortingChange(update) {
    const [sort] = functionalUpdate(update, table.getState().sorting)
    if (sort) emit('sort', { key: sort.id, direction: sort.desc ? 'desc' : 'asc' })
  },
})

const groups = computed(() => {
  const result: Row<TableRow>[][] = []
  let previous: unknown
  for (const row of table.getRowModel().rows) {
    const key = props.groupBy ? row.original[props.groupBy] : undefined
    if (key == null || key !== previous) result.push([])
    result[result.length - 1].push(row)
    previous = key
  }
  return result
})
const expandedGroup = computed(() => {
  const index = props.expandedRow
  if (index == null || index < 0) return -1
  if (!props.groupBy) return index
  return groups.value.findIndex((group) => group.some((row) => row.index === index))
})
const expansionHeight = ref(0)
const vertical = useVirtualizer(
  computed(() => {
    const items = groups.value
    const height = rowHeight.value
    const expanded = expandedGroup.value
    const extra = expansionHeight.value
    return {
      count: items.length,
      getScrollElement: () => viewport.value ?? null,
      getItemKey: (index: number) => items[index][0].id,
      estimateSize: (index: number) =>
        items[index].length * height + (expanded === index ? extra : 0),
      overscan: 1,
    }
  }),
)
let expansionObserver: ResizeObserver | undefined
function measureExpansion(element: unknown): void {
  expansionObserver?.disconnect()
  if (!(element instanceof HTMLElement)) return
  expansionObserver = new ResizeObserver(() => {
    expansionHeight.value = element.offsetHeight
  })
  expansionObserver.observe(element)
}
const visibleGroups = computed(() => vertical.value.getVirtualItems())
const top = computed(() => visibleGroups.value[0]?.start ?? 0)
const bottom = computed(
  () => vertical.value.getTotalSize() - (visibleGroups.value.at(-1)?.end ?? 0),
)
const atEnd = computed(() => visibleGroups.value.at(-1)?.index === groups.value.length - 1)
let requestedLength = 0
watch([atEnd, () => props.rows.length, () => props.hasMore, () => props.loading], () => {
  if (!atEnd.value || !props.hasMore) requestedLength = 0
  else if (!props.loading && requestedLength !== props.rows.length) {
    requestedLength = props.rows.length
    emit('loadMore')
  }
})

const available = ref(0)
let observer: ResizeObserver
onMounted(() => {
  const element = viewport.value!
  observer = new ResizeObserver(() => {
    available.value = element.clientWidth
  })
  observer.observe(element)
  available.value = element.clientWidth
})
onUnmounted(() => observer.disconnect())

const measure = computed(() => {
  const context = viewport.value && document.createElement('canvas').getContext('2d')
  const style = viewport.value && getComputedStyle(viewport.value)
  const font = style && `${style.fontSize} ${style.fontFamily}`
  return (value: string, header = false): number => {
    if (!context || !font) return value.length * 8
    context.font = header ? '600 ' + font : font
    return context.measureText(value).width
  }
})
const sizes = computed(() => {
  const sample = props.rows.slice(0, 32)
  return props.columns.map((column) => columnSize(column, sample, measure.value))
})
function storageKey(key: string): string {
  return 'lui:width:' + JSON.stringify([props.name, key])
}

const saved = ref(new Map<string, number>())
watch(
  [() => props.name, () => props.columns.map((column) => column.key)],
  ([name, keys], [previousName]) => {
    if (name !== previousName) saved.value = new Map()
    try {
      // Older tables stored all widths in one entry.
      if (name !== previousName)
        saved.value = readWidths(localStorage.getItem('lui:widths:' + name))
      for (const key of keys) {
        const width = Number(localStorage.getItem(storageKey(key)))
        if (resizeWidth(width) === width) saved.value.set(key, width)
      }
    } catch {
      // Keep session widths when storage is disabled.
    }
  },
  { immediate: true },
)
const pinnedCount = computed(() => {
  const count = Math.floor(props.pinnedColumns ?? 1)
  return count > 0 ? Math.min(count, props.columns.length) : 0
})
const widths = computed(() =>
  distributeWidths(sizes.value, saved.value, available.value, pinnedCount.value),
)
const totalWidth = computed(() => widths.value.reduce((sum, width) => sum + width, 0))
const pinned = computed(() => {
  let width = 0
  const cells = widths.value.slice(0, pinnedCount.value).map((size, index) => {
    const left = width
    width += size
    return {
      class: { pinned: true, divider: index === pinnedCount.value - 1 },
      style: { left: left + 'px' },
    }
  })
  return { cells, width }
})

function saveWidth(key: string, width: number): void {
  saved.value.set(key, width)
  try {
    localStorage.setItem(storageKey(key), String(width))
  } catch {
    // Keep the session width when storage is disabled or full.
  }
}

function startResize(event: PointerEvent, index: number): void {
  const handle = event.currentTarget as HTMLElement
  const element = viewport.value!
  const key = props.columns[index].key
  const initial = widths.value[index]
  // Keep double-clicks on the handle, then transfer capture before a drag can unmount it.
  handle.setPointerCapture(event.pointerId)
  let width: number | undefined
  element.onpointermove = (move) => {
    if (move.pointerId !== event.pointerId) return
    if (width === undefined) element.setPointerCapture(event.pointerId)
    width = resizeWidth(initial + move.clientX - event.clientX)
    saved.value.set(key, width)
  }
  element.onlostpointercapture = (lost) => {
    if (lost.pointerId !== event.pointerId || element.hasPointerCapture(event.pointerId)) return
    element.onpointermove = null
    element.onlostpointercapture = null
    if (width !== undefined) saveWidth(key, width)
  }
}

const horizontal = useVirtualizer(
  computed(() => {
    const sizes = widths.value
    const offset = pinnedCount.value
    return {
      horizontal: true,
      count: sizes.length - offset,
      getScrollElement: () => viewport.value ?? null,
      getItemKey: (index: number) => props.columns[index + offset].key,
      estimateSize: (index: number) => sizes[index + offset],
      overscan: 0,
      observeElementRect: (
        _instance: unknown,
        update: (rect: { width: number; height: number }) => void,
      ) =>
        watch(
          () => available.value - pinned.value.width,
          (width) => {
            update({ width: Math.max(1, width), height: 0 })
          },
          { immediate: true },
        ),
    }
  }),
)
const moving = computed(() => horizontal.value.getVirtualItems())
const left = computed(() => moving.value[0]?.start ?? 0)
const right = computed(() => horizontal.value.getTotalSize() - (moving.value.at(-1)?.end ?? 0))
const visible = computed(() => {
  const scrolling = moving.value.map((item) => item.index + pinnedCount.value)
  return [...pinned.value.cells.keys(), ...scrolling].map((index) => ({
    index,
    column: props.columns[index],
    width: widths.value[index],
    sort: table.getColumn(props.columns[index].key)?.getIsSorted(),
  }))
})
const hasGroups = computed(() => props.columns.some((column) => column.group))
const bands = computed(() => {
  const result: { label?: string; count: number; index: number; offset: number }[] = []
  for (const { column, index } of visible.value) {
    const group = column.group
    const last = result.at(-1)
    if (last && last.index >= pinnedCount.value && group === props.columns[index - 1].group) {
      last.count++
      continue
    }
    let start = index
    let offset = 0
    while (start > pinnedCount.value && group && props.columns[start - 1].group === group) {
      start--
      offset += widths.value[start]
    }
    const label = group === props.columns[start - 1]?.group ? undefined : group
    result.push({ label, count: 1, index, offset })
  }
  return result
})

const gridId = useId()
const active = ref({ row: 0, col: 0 })
const detail = ref<{ label: string; text: string }>()
const detailOpen = ref(false)
const activeId = computed(() => `${gridId}-${active.value.row}-${active.value.col}`)
function select(row: number, col: number): void {
  active.value = { row, col }
  grid.value?.focus({ preventScroll: true })
}

function openCell(row: number, column: TableColumn): void {
  detail.value = { label: column.label, text: cellText(column, props.rows[row][column.key]) }
  detailOpen.value = true
}

function onKey(event: KeyboardEvent): void {
  let { row, col } = active.value
  const column = props.columns[col]
  if (!props.rows[row] || !column) return
  if (event.key === 'Enter') {
    event.preventDefault()
    openCell(row, column)
    return
  }
  if ((event.ctrlKey || event.metaKey) && event.key.toLowerCase() === 'c') {
    event.preventDefault()
    const value = cellText(column, props.rows[row][column.key])
    if (!navigator.clipboard) openCell(row, column)
    else navigator.clipboard.writeText(value).catch(() => openCell(row, column))
    return
  }
  const spans = (index: number): boolean =>
    !!props.groupBy &&
    !!props.columns[col].span &&
    props.rows[index]?.[props.groupBy] != null &&
    props.rows[index][props.groupBy] === props.rows[index - 1]?.[props.groupBy]
  switch (event.key) {
    case 'ArrowLeft':
      col = Math.max(0, col - 1)
      break
    case 'ArrowRight':
      col = Math.min(props.columns.length - 1, col + 1)
      break
    case 'ArrowUp':
      row = Math.max(0, row - 1)
      break
    case 'ArrowDown':
      do {
        row++
      } while (spans(row))
      row = Math.min(row, props.rows.length - 1)
      break
    default:
      return
  }
  event.preventDefault()
  while (spans(row)) row--
  active.value = { row, col }
  if (col >= pinnedCount.value)
    horizontal.value.scrollToIndex(col - pinnedCount.value, { align: 'auto' })
  const element = viewport.value!
  const groupEnd = groups.value[expandedGroup.value]?.at(-1)?.index
  const start =
    row * rowHeight.value + (groupEnd != null && row > groupEnd ? expansionHeight.value : 0)
  const height = element.clientHeight - grid.value!.tHead!.offsetHeight
  if (start < element.scrollTop) element.scrollTop = start
  else if (start + rowHeight.value > element.scrollTop + height)
    element.scrollTop = start + rowHeight.value - height
}

watch([() => props.columns, () => props.rows.length, () => props.groupBy], () => {
  if (!props.columns[active.value.col] || !props.rows[active.value.row])
    active.value = { row: 0, col: 0 }
})
</script>

<template>
  <div class="lui-table">
    <label class="wrap"><LuiSwitch v-model="wrapped" /> Wrap text</label>
    <div ref="viewport" class="viewport" :class="{ wrapped }">
      <table
        ref="grid"
        role="grid"
        tabindex="0"
        :aria-label="name"
        :aria-colcount="columns.length"
        :aria-activedescendant="activeId"
        :style="{ width: totalWidth + 'px', '--row-height': rowHeight + 'px' }"
        @keydown.self="onKey"
      >
        <colgroup>
          <template v-for="({ column, width }, i) in visible" :key="column.key">
            <col v-if="i === pinnedCount && left" :style="{ width: left + 'px' }" />
            <col :style="{ width: width + 'px' }" />
          </template>
          <col v-if="right" :style="{ width: right + 'px' }" />
        </colgroup>
        <thead>
          <tr v-if="hasGroups">
            <template v-for="(band, i) in bands" :key="band.index">
              <th v-if="i === pinnedCount && left" aria-hidden="true" />
              <th scope="colgroup" v-bind="pinned.cells[band.index]" :colspan="band.count">
                <span v-if="band.label" :style="{ marginLeft: -band.offset + 'px' }">
                  <slot name="group" :label="band.label">{{ band.label }}</slot>
                </span>
              </th>
            </template>
          </tr>
          <tr>
            <template v-for="({ column, index, sort }, i) in visible" :key="column.key">
              <th v-if="i === pinnedCount && left" aria-hidden="true" />
              <th
                scope="col"
                :aria-label="column.label"
                :aria-colindex="index + 1"
                v-bind="pinned.cells[index]"
                :aria-sort="sort ? (sort === 'asc' ? 'ascending' : 'descending') : undefined"
              >
                <button
                  v-if="column.sortable"
                  @click="table.getColumn(column.key)?.toggleSorting()"
                >
                  {{ column.label }} {{ sort === 'asc' ? '↑' : sort === 'desc' ? '↓' : '↕' }}
                </button>
                <span v-else>{{ column.label }}</span>
                <div
                  class="resize"
                  role="separator"
                  aria-orientation="vertical"
                  :aria-label="'Resize ' + column.label"
                  @pointerdown.prevent="startResize($event, index)"
                  @dblclick="saveWidth(column.key, columnSize(column, rows, measure, true).width)"
                />
              </th>
            </template>
          </tr>
          <tr v-if="$slots.subheader">
            <template v-for="({ column, index }, i) in visible" :key="column.key">
              <th v-if="i === pinnedCount && left" aria-hidden="true" />
              <th v-bind="pinned.cells[index]"><slot name="subheader" :column="column" /></th>
            </template>
          </tr>
        </thead>
        <tbody v-if="top">
          <tr aria-hidden="true" :style="{ height: top + 'px' }" />
        </tbody>
        <tbody v-for="item in visibleGroups" :key="item.index" :class="{ striped: item.index % 2 }">
          <tr
            v-for="(row, offset) in groups[item.index]"
            :key="row.id"
            class="data"
            :data-index="row.index"
            @click="emit('rowClick', row.index)"
          >
            <template v-for="({ column, index }, i) in visible" :key="column.key">
              <td v-if="i === pinnedCount && left" aria-hidden="true" />
              <td
                v-if="!column.span || offset === 0"
                :id="`${gridId}-${row.index}-${index}`"
                :rowspan="column.span ? groups[item.index].length : 1"
                :aria-colindex="index + 1"
                v-bind="pinned.cells[index]"
                :class="{
                  active: active.col === index && active.row === row.index,
                }"
                @click="select(row.index, index)"
                @dblclick="openCell(row.index, column)"
              >
                <div class="value">
                  <slot
                    name="cell"
                    :row="row.original"
                    :column="column"
                    :text="cellText(column, row.original[column.key])"
                  >
                    {{ cellText(column, row.original[column.key]) }}
                  </slot>
                </div>
              </td>
            </template>
          </tr>
          <tr
            v-if="item.index === expandedGroup && $slots.expansion"
            :ref="measureExpansion"
            class="expansion"
          >
            <td :colspan="visible.length + Number(!!left) + Number(!!right)">
              <slot name="expansion" />
            </td>
          </tr>
        </tbody>
        <tbody v-if="bottom">
          <tr aria-hidden="true" :style="{ height: bottom + 'px' }" />
        </tbody>
      </table>
      <slot v-if="!rows.length" name="empty" />
    </div>
    <DialogRoot v-model:open="detailOpen">
      <DialogPortal>
        <DialogOverlay class="lui-mask" />
        <DialogContent
          class="lui-cell-dialog"
          :aria-describedby="undefined"
          @close-auto-focus.prevent="grid?.focus({ preventScroll: true })"
        >
          <DialogTitle @vue:unmounted="detail = undefined">{{ detail?.label }}</DialogTitle>
          <DialogClose aria-label="Close">×</DialogClose>
          <pre>{{ detail?.text }}</pre>
        </DialogContent>
      </DialogPortal>
    </DialogRoot>
  </div>
</template>

<style scoped>
.lui-table,
.lui-cell-dialog {
  font-size: var(--p-app-font-size);
  color: var(--p-datatable-row-color);
}
.wrap {
  display: flex;
  align-items: center;
  gap: var(--p-datatable-header-cell-gap);
  width: fit-content;
  margin-bottom: var(--p-form-field-padding-y);
  cursor: pointer;
}
.viewport {
  max-height: 100%;
  overflow: auto;
  border: 1px solid var(--p-datatable-border-color);
  border-radius: var(--p-content-border-radius);
  overflow-anchor: none;
}
.lui-table {
  display: flex;
  flex-direction: column;
  max-height: 65vh;
  min-width: 0;
}
table {
  border-collapse: separate;
  border-spacing: 0;
  table-layout: fixed;
  outline: none;
}
thead {
  position: sticky;
  top: 0;
  z-index: 2;
}
th,
td {
  box-sizing: border-box;
  background: var(--p-datatable-row-background);
  border-right: 1px solid var(--p-datatable-border-color);
  border-bottom: 1px solid var(--p-datatable-border-color);
  padding: 0 var(--p-overlay-popover-padding);
  text-align: left;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
th {
  position: relative;
  height: 36px;
  background: var(--p-datatable-header-cell-background);
  color: var(--p-datatable-header-cell-color);
  font-weight: var(--p-datatable-column-title-font-weight);
}
th[scope='colgroup'] {
  font-size: var(--p-app-sm-font-size);
  color: var(--p-text-muted-color);
}
th[aria-hidden],
td[aria-hidden] {
  border: none;
  padding: 0;
}
.pinned {
  position: sticky;
  z-index: 1;
}
.divider {
  border-right-color: var(--p-form-field-border-color);
}
th button,
.lui-cell-dialog button {
  background: none;
  border: none;
  padding: 0;
  cursor: pointer;
  font: inherit;
  color: inherit;
}
th button:hover,
.lui-cell-dialog button:hover,
th[aria-sort] {
  color: var(--p-primary-color);
}
.resize {
  position: absolute;
  right: 0;
  top: 0;
  bottom: 0;
  width: var(--p-datatable-column-resizer-width);
  cursor: col-resize;
  touch-action: none;
}
.resize:hover,
.resize:active {
  border-right: 2px solid var(--p-datatable-resize-indicator-color);
}
.expansion td {
  white-space: normal;
  padding: var(--p-overlay-popover-padding);
}
.data {
  height: var(--row-height);
}
.striped td {
  background: color-mix(in srgb, var(--p-datatable-row-background), var(--p-text-color) 7%);
}
tbody:hover td {
  background: color-mix(in srgb, var(--p-datatable-row-hover-background), var(--p-text-color) 11%);
}
table:focus .active {
  outline: 2px solid var(--p-datatable-row-focus-ring-color);
  outline-offset: -2px;
}
.value {
  overflow: hidden;
  text-overflow: ellipsis;
  line-height: var(--p-app-lg-line-height);
  max-height: calc(var(--row-height) - 2px);
}
.wrapped .value {
  white-space: pre-wrap;
  overflow-wrap: anywhere;
  display: -webkit-box;
  -webkit-box-orient: vertical;
  -webkit-line-clamp: 3;
}
.lui-cell-dialog {
  position: fixed;
  z-index: 1001;
  top: 50%;
  left: 50%;
  translate: -50% -50%;
  width: min(640px, 80vw);
  background: var(--p-overlay-modal-background);
  padding: var(--p-overlay-modal-padding);
  border-radius: var(--p-overlay-modal-border-radius);
  box-shadow: var(--p-overlay-modal-shadow);
}
.lui-cell-dialog h2 {
  margin: 0 var(--p-form-field-padding-x) 0 0;
  font-size: var(--p-app-lg-font-size);
  overflow-wrap: anywhere;
}
.lui-cell-dialog button {
  position: absolute;
  top: var(--p-overlay-modal-padding);
  right: var(--p-overlay-modal-padding);
  font-size: var(--p-overlay-title-font-size);
}
pre {
  max-height: 65vh;
  overflow: auto;
  white-space: pre-wrap;
  overflow-wrap: anywhere;
  font: inherit;
  line-height: var(--p-app-lg-line-height);
  margin-bottom: 0;
}
</style>
