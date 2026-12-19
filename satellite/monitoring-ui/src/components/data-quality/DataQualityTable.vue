<template>
  <MTableCard label="Data quality" :columns="columns" :sort="sort" @sort="sort = $event">
    <tbody>
      <tr v-for="row in rows" :key="row.feature">
        <td>
          <button
            type="button"
            class="feature-button"
            :aria-label="`Inspect ${row.feature}`"
            @click="emit('inspect', row)"
          >
            <MEllipsis :text="row.feature" />
          </button>
        </td>
        <td>
          <MEllipsis
            :text="formatRate(row.missing_rate)"
            :style="{ color: getCheckColor(row.missing_rate, QualityCheck.MISSING) }"
          />
          <span v-if="formatRateDelta(row.missing_delta)" class="delta">
            {{ formatRateDelta(row.missing_delta) }}
          </span>
        </td>
        <td>
          <MEllipsis
            :text="formatRate(row.type_error_rate)"
            :style="{ color: getCheckColor(row.type_error_rate, QualityCheck.TYPE_MISMATCH) }"
          />
          <span v-if="formatRateDelta(row.type_error_delta)" class="delta">
            {{ formatRateDelta(row.type_error_delta) }}
          </span>
        </td>
        <td>
          <MEllipsis
            :text="getRangeLabel(row)"
            :style="{ color: getCheckColor(row.range_unseen_rate, getRangeCheck(row)) }"
          />
          <span v-if="formatRateDelta(row.range_unseen_delta)" class="delta">
            {{ formatRateDelta(row.range_unseen_delta) }}
          </span>
        </td>
        <td>
          <LuiTag
            :value="getSeverityLabel(row.status)"
            :severity="getSeverityTagSeverity(row.status)"
          />
        </td>
      </tr>
    </tbody>
  </MTableCard>
</template>

<script setup lang="ts">
import { computed, shallowRef } from 'vue'
import { LuiTag } from '@luml/lui'
import type { DataQualityFeatureRow } from '@/api/monitoring/interfaces'
import { DATA_QUALITY_COLUMN_WIDTHS, QualityCheck } from '@/constants/data-quality'
import { getSeverityLabel, getSeverityTagSeverity } from '@/utils/alerts'
import {
  formatRate,
  formatRateDelta,
  getCheckColor,
  getRangeCheck,
  getRangeLabel,
  getStatusSortValue,
} from '@/utils/data-quality'
import type { TableSort } from '@/utils/table'
import MTableCard from '@/components/MTableCard.vue'
import MEllipsis from '@/components/MEllipsis.vue'

interface Props {
  features: DataQualityFeatureRow[]
}

const props = defineProps<Props>()

const emit = defineEmits<{
  inspect: [row: DataQualityFeatureRow]
}>()

const columns = [
  { label: 'Feature', field: 'feature', width: DATA_QUALITY_COLUMN_WIDTHS.feature },
  { label: 'Missing', field: 'missing_rate', width: DATA_QUALITY_COLUMN_WIDTHS.missing },
  { label: 'Type errors', field: 'type_error_rate', width: DATA_QUALITY_COLUMN_WIDTHS.typeErrors },
  { label: 'Range / unseen', field: 'range_unseen_rate', width: DATA_QUALITY_COLUMN_WIDTHS.range },
  { label: 'Status', field: 'status', width: DATA_QUALITY_COLUMN_WIDTHS.status },
] as const

type SortField = (typeof columns)[number]['field']
const sort = shallowRef<TableSort<SortField>>()
const collator = new Intl.Collator(undefined, { numeric: true })

const rows = computed(() => {
  if (!sort.value) return props.features
  const { field, order } = sort.value
  return [...props.features].sort((a, b) => {
    if (field === 'status')
      return order * collator.compare(getStatusSortValue(a), getStatusSortValue(b))
    if (field === 'feature') return order * collator.compare(a.feature, b.feature)
    const left = a[field]
    const right = b[field]
    if (left == null) return right == null ? 0 : 1
    if (right == null) return -1
    return order * (left - right)
  })
})
</script>

<style scoped>
.feature-button {
  max-width: 100%;
  padding: 0;
  border: none;
  background: none;
  color: inherit;
  font: inherit;
  text-align: left;
  cursor: pointer;
}

.feature-button:hover {
  text-decoration: underline;
}

.feature-button:focus-visible {
  outline: 1px solid var(--p-primary-color);
  outline-offset: 2px;
}

.delta {
  display: block;
  font-size: 12px;
  color: var(--p-text-muted-color);
}
</style>
