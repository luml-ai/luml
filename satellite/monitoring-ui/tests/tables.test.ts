import { enableAutoUnmount, mount } from '@vue/test-utils'
import { vTooltip } from '@luml/lui'
import { afterEach, expect, it } from 'vitest'
import { Severity } from '@/api/monitoring/interfaces'
import AlertsTable from '@/components/alerts/AlertsTable.vue'
import DataQualityTable from '@/components/data-quality/DataQualityTable.vue'

enableAutoUnmount(afterEach)

const global = { directives: { tooltip: vTooltip } }

it('sorts quality checks by severity and numeric rate, keeping missing readings last', async () => {
  const features = [
    { feature: 'age', status: Severity.OK, missing_rate: null },
    { feature: 'weight', status: Severity.WARNING, missing_rate: 0.02 },
    { feature: 'region', status: Severity.CRITICAL, missing_rate: 0.1 },
  ]
  const table = mount(DataQualityTable, { props: { features }, global })
  const names = (): string[] => table.findAll('tbody button').map((button) => button.text())
  const headers = table.findAll('th button')
  await headers[4].trigger('click')
  expect(names()).toEqual(['region', 'weight', 'age'])
  await headers[1].trigger('click')
  expect(names()).toEqual(['weight', 'region', 'age'])
  await headers[1].trigger('click')
  expect(names()).toEqual(['region', 'weight', 'age'])
  await table.get('[aria-label="Inspect region"]').trigger('click')
  expect(table.emitted('inspect')).toEqual([[features[2]]])
})

it('sorts alerts within each group and omits groups with no alerts', async () => {
  const alert = { group: 'runtime', severity: Severity.WARNING, message: 'High latency' }
  const groups = [
    {
      group: 'runtime',
      alerts: [
        { ...alert, metric: 'p95', duration_seconds: 900 },
        { ...alert, metric: 'p50', duration_seconds: 120 },
      ],
    },
    { group: 'feature_drift', alerts: [] },
    { group: 'data_quality', alerts: [{ ...alert, metric: 'missing', duration_seconds: 60 }] },
  ]
  const table = mount(AlertsTable, { props: { groups }, global })
  await table.get('thead th:last-child button').trigger('click')
  expect(table.findAll('[scope="rowgroup"]').map((heading) => heading.text())).toEqual([
    'Runtime 2',
    'Data Quality 1',
  ])
  expect(table.findAll('tbody button').map((button) => button.text())).toEqual([
    'p50',
    'p95',
    'missing',
  ])
})
