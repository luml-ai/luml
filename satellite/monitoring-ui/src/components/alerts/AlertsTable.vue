<template>
  <MTableCard label="Alerts" :columns="columns" :sort="sort" @sort="sort = $event">
    <template #header>
      <div class="header">
        <AlertsSummary :groups="groups" />
        <LuiButton
          v-if="freshKeys.size"
          :label="freshLabel"
          size="small"
          severity="warn"
          variant="outlined"
          @click="emit('seen')"
        >
          <template #icon>
            <BellRing :size="14" />
          </template>
        </LuiButton>
      </div>
    </template>
    <tbody v-for="{ group, alerts } in sortedGroups" :key="group" class="group">
      <tr>
        <th :colspan="columns.length" scope="rowgroup">
          {{ getAlertGroupLabel(group) }} {{ alerts.length }}
        </th>
      </tr>
      <tr
        v-for="row in alerts"
        :key="getAlertKey(row)"
        :class="{ 'row--fresh': freshKeys.has(getAlertKey(row)) }"
      >
        <td>
          <div class="name">
            <span class="dot" :class="`dot--${row.severity}`" />
            <button type="button" class="name-button" @click="emit('select', row)">
              <MEllipsis :text="getAlertName(row)" />
            </button>
          </div>
        </td>
        <td>
          <span
            v-if="isAlertAcknowledged(row)"
            class="seen"
            title="Someone has acknowledged this alert; it stays until the metric recovers"
          >
            <Check :size="12" />
            Seen
          </span>
        </td>
        <td>
          <MEllipsis :text="getAlertValue(row)" />
        </td>
        <td>
          <LuiTag
            :value="getSeverityLabel(row.severity)"
            :severity="getSeverityTagSeverity(row.severity)"
          />
        </td>
        <td class="numeric">
          <MEllipsis :text="formatDuration(row.duration_seconds)" />
        </td>
      </tr>
    </tbody>
  </MTableCard>
</template>

<script setup lang="ts">
import { computed, shallowRef } from 'vue'
import { LuiButton, LuiTag } from '@luml/lui'
import { BellRing, Check } from '@lucide/vue'
import type { AlertBanner, AlertGroup } from '@/api/monitoring/interfaces'
import { ALERTS_COLUMN_WIDTHS, AlertSortField } from '@/constants/alerts'
import {
  formatDuration,
  getAlertGroupLabel,
  getAlertKey,
  getAlertName,
  getAlertValue,
  getSeverityLabel,
  getSeverityTagSeverity,
  getSortedAlerts,
  isAlertAcknowledged,
} from '@/utils/alerts'
import type { TableSort } from '@/utils/table'
import MTableCard from '@/components/MTableCard.vue'
import MEllipsis from '@/components/MEllipsis.vue'
import AlertsSummary from '@/components/alerts/AlertsSummary.vue'

interface Props {
  groups: AlertGroup[]
  freshKeys?: Set<string>
}

interface Emits {
  select: [alert: AlertBanner]
  seen: []
}

const props = withDefaults(defineProps<Props>(), {
  freshKeys: () => new Set(),
})

const emit = defineEmits<Emits>()

const columns = [
  { label: 'Alert', field: AlertSortField.NAME, width: ALERTS_COLUMN_WIDTHS.name },
  { label: 'Seen', field: AlertSortField.SEEN, width: ALERTS_COLUMN_WIDTHS.seen },
  { label: 'Value', field: AlertSortField.VALUE, width: ALERTS_COLUMN_WIDTHS.value },
  { label: 'Type', field: AlertSortField.TYPE, width: ALERTS_COLUMN_WIDTHS.type },
  {
    label: 'Duration',
    field: AlertSortField.DURATION,
    width: ALERTS_COLUMN_WIDTHS.duration,
    numeric: true,
  },
]

const sort = shallowRef<TableSort<AlertSortField>>()
const sortedGroups = computed(() =>
  props.groups
    .filter(({ alerts }) => alerts.length)
    .map((group) => ({
      group: group.group,
      alerts: getSortedAlerts([group], sort.value?.field ?? null, sort.value?.order ?? 1),
    })),
)

const freshLabel = computed(() => {
  const count = props.freshKeys.size
  return `${count} new ${count === 1 ? 'alert' : 'alerts'} — mark seen`
})
</script>

<style scoped>
.header {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: 12px;
}

.seen {
  display: inline-flex;
  align-items: center;
  gap: 4px;
  font-size: 12px;
  color: var(--p-text-muted-color);
}

.row--fresh {
  background: var(--p-highlight-background);
}

.group th {
  padding: 18px 1rem 0.75rem;
  text-align: start;
  font-size: 14px;
  font-weight: 500;
  color: var(--p-text-muted-color);
}

.name {
  display: flex;
  align-items: center;
  gap: 8px;
  min-width: 0;
}

.dot {
  flex-shrink: 0;
  width: 8px;
  height: 8px;
  border-radius: 50%;
  background: var(--p-badge-success-background);
}

.dot--warning {
  background: var(--p-badge-warn-background);
}

.dot--critical {
  background: var(--p-badge-danger-background);
}

.name-button {
  flex: 1;
  min-width: 0;
  padding: 0;
  border: none;
  background: none;
  color: var(--p-primary-color);
  font: inherit;
  text-align: left;
  cursor: pointer;
}

.name-button:hover {
  text-decoration: underline;
}

.group td {
  border-bottom-width: 0;
}

.group + .group th {
  border-top: 1px solid var(--p-datatable-body-cell-border-color);
}
</style>
