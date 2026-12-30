<template>
  <div class="cell-table" :class="{ 'cell-table--fill': fill }">
    <LumlflowDataTable :value="rows" scrollable :scroll-height="fill ? 'flex' : SCROLL_HEIGHT" size="small" class="table">
      <Column v-for="column in block.columns" :key="column" :field="column" :header="column">
        <template #body="{ data }">
          <div class="cell-value" :title="formatValue(data[column])">{{ formatValue(data[column]) }}</div>
        </template>
      </Column>
    </LumlflowDataTable>
    <div class="table-footer">
      <p class="rows-note">{{ block.rows.length }} of {{ block.total_rows }} rows</p>
      <Button v-if="block.rows.length < block.total_rows" label="Show more rows" size="small" variant="text" />
    </div>
  </div>
</template>

<script setup lang="ts">
import { computed } from 'vue'
import { Button, Column } from '@/ui'
import LumlflowDataTable from '@/ui/LumlflowDataTable.vue'
import type { TableBlock } from '@/components/CellOutputTabContent/preview'

type Props = {
  block: TableBlock
  /**
   * The table of a canvas card the user made taller: it takes all the height left, so more
   * rows show instead of empty space. In the app, when every loaded row fits and the table has
   * more, the next page (100 rows) loads on its own (`CellTableBlock.vue`, a ResizeObserver).
   */
  fill?: boolean
}

const props = withDefaults(defineProps<Props>(), { fill: false })

// Six rows show at once, the rest scroll. A row is always two lines high: a long value is
// clipped after two lines, a short one keeps the height (`CellTableBlock.vue`).
const VISIBLE_ROWS = 6
const ROW_HEIGHT = 47
const HEADER_HEIGHT = 33
const SCROLL_HEIGHT = `${HEADER_HEIGHT + VISIBLE_ROWS * ROW_HEIGHT}px`

// The app also shows an object value as JSON; the KB's preview rows hold plain values only.
function formatValue(value: unknown): string {
  if (value === null || value === undefined) return ''
  if (typeof value === 'object') return JSON.stringify(value)
  return String(value)
}

const rows = computed(() =>
  props.block.rows.map((row) => Object.fromEntries(props.block.columns.map((column, index) => [column, row[index]]))),
)
</script>

<style scoped>
.cell-table {
  display: flex;
  flex-direction: column;
  gap: 0.5rem;
}
.cell-table--fill {
  flex: 1 1 auto;
  min-height: 0;
}
.cell-table--fill .table {
  flex: 1 1 auto;
  min-height: 8rem;
}
.table :deep(td) {
  padding: 0.375rem 0.5rem;
  vertical-align: middle;
}
/* A column takes its text's width up to 20rem before the text wraps. */
.cell-value {
  display: -webkit-box;
  -webkit-box-orient: vertical;
  -webkit-line-clamp: 2;
  line-clamp: 2;
  overflow: hidden;
  width: max-content;
  max-width: 20rem;
  height: 2.5rem;
  line-height: 1.25rem;
  overflow-wrap: break-word;
}
.table-footer {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 0.5rem;
}
.rows-note {
  font-size: 0.875rem;
  color: var(--p-text-muted-color);
}
</style>
