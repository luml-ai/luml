<template>
  <div class="max-h-[200px] overflow-auto">
    <table>
      <thead>
        <tr>
          <th v-for="header in headers" :key="header">{{ header }}</th>
        </tr>
      </thead>
      <tbody v-if="rows.length <= 10">
        <tr v-for="(row, index) in rows" :key="index">
          <slot :row="row" />
        </tr>
        <tr v-if="!rows.length">
          <td class="text-center" :colspan="headers.length">{{ empty }}</td>
        </tr>
      </tbody>
    </table>
    <LuiVirtualList
      v-if="rows.length > 10"
      :items="rows"
      :item-size="43"
      class="virtual h-[157px]!"
    >
      <template #item="{ item, index }">
        <table>
          <tbody>
            <tr :class="{ striped: index % 2 }">
              <slot :row="item" />
            </tr>
          </tbody>
        </table>
      </template>
    </LuiVirtualList>
  </div>
</template>

<script setup lang="ts" generic="T">
import { LuiVirtualList } from '@luml/lui'

defineProps<{ headers: string[]; rows: T[]; empty: string }>()
</script>

<style scoped>
table {
  width: 100%;
  border-spacing: 0;
  border-collapse: separate;
  table-layout: fixed;
}
thead {
  position: sticky;
  top: 0;
  background: var(--p-datatable-header-cell-background);
}
th {
  font-weight: var(--p-datatable-column-title-font-weight);
  text-align: left;
}
th,
td,
:slotted(td) {
  padding: 0.75rem 1rem;
  border-bottom: 1px solid var(--p-datatable-body-cell-border-color);
  overflow-wrap: anywhere;
}
.virtual :slotted(td) {
  white-space: nowrap;
  text-overflow: ellipsis;
  overflow: hidden;
}
tbody tr {
  background: var(--p-card-background);
}
tbody tr:nth-child(even),
.striped {
  background: var(--p-datatable-row-striped-background);
}
</style>
