import type { ExperimentReadError, ExperimentSnapshotStatus } from '@/metric-buckets/types'
import type { MetricBucketStore, MetricCatalogs } from '@/metric-buckets/MetricBucketStore'
import { useEvalsStore } from '../evals'
import { defineStore } from 'pinia'
import { computed, markRaw, ref, shallowRef } from 'vue'
import { useToast } from 'primevue'
import { simpleErrorToast } from '@/lib/primevue/data/toasts'
import { catalogMetricEntries } from '@/lib/metric-charts/bucketTraces'

export const useDynamicMetricsStore = defineStore('dynamicMetrics', () => {
  const evalsStore = useEvalsStore()
  const toast = useToast()

  const catalogs = shallowRef<MetricCatalogs | null>(null)
  const loading = ref(false)
  let loadedFrom: MetricBucketStore | null = null
  let stopWatchingStatuses: (() => void) | null = null

  const entries = computed(() => (catalogs.value ? catalogMetricEntries(catalogs.value) : []))

  /**
   * Loaded with the catalogs and refreshed with them. An experiment whose catalog failed is
   * left out of the charts, so its status carries that failure when it has none of its own.
   */
  const statuses = computed<ExperimentSnapshotStatus[]>(() => {
    const loaded = catalogs.value
    if (!loaded) return []
    return loaded.statuses.map((status) => {
      const catalogError = loaded.errors.get(status.modelId)
      return status.error || !catalogError ? status : { ...status, error: catalogError }
    })
  })

  const metricsNames = computed(() => {
    const names = new Set<string>()
    const valid = new Set(entries.value.map(({ key }) => key))
    for (const catalog of catalogs.value?.catalogs.values() ?? []) {
      const keys = catalog.panelOrder ?? catalog.metrics.map(({ key }) => key)
      let index = 0
      // Media and distribution positions count all panels, starting at one.
      const panels = [...(catalog.media ?? []), ...(catalog.distributions ?? [])]
      panels.sort((a, b) => a.position - b.position)
      for (const [i, panel] of panels.entries()) {
        while (index < keys.length && index + i + 1 < panel.position) {
          const key = keys[index++]!
          if (valid.has(key)) names.add(key)
        }
        names.add(panel.key)
      }
      for (const key of keys.slice(index)) if (valid.has(key)) names.add(key)
    }
    return [...names]
  })

  const modelIds = computed(() => (catalogs.value ? [...catalogs.value.catalogs.keys()] : []))

  /**
   * Bucket answers, and reads that leave out an experiment of a comparison or read it again,
   * can change the statuses loaded with the catalogs.
   */
  function watchStatuses(store: MetricBucketStore | null) {
    stopWatchingStatuses?.()
    stopWatchingStatuses =
      store?.onStatusesChanged(async () => {
        try {
          const loaded = await store.loadCatalogs()
          if (loadedFrom === store) catalogs.value = markRaw(loaded)
        } catch {
          // The notice waits for the next load; the charts report their own failures.
        }
      }) ?? null
  }

  async function load(store: MetricBucketStore | null) {
    loadedFrom = store
    catalogs.value = null
    loading.value = !!store
    watchStatuses(store)
    if (!store) return
    try {
      const loaded = await store.loadCatalogs()
      if (loadedFrom === store) catalogs.value = markRaw(loaded)
    } catch {
      if (loadedFrom === store) toast.add(simpleErrorToast('Failed to load dynamic metrics'))
    } finally {
      if (loadedFrom === store) loading.value = false
    }
  }

  /** Re-reads the catalogs of live experiments; open charts re-read only what changed. */
  async function refresh(
    ids: string[] = modelIds.value,
  ): Promise<Map<string, ExperimentReadError>> {
    const store = evalsStore.metricBucketStore
    if (!store || store.disposed) return new Map()
    const failures = await store.refreshCatalogs(ids)
    const refreshed = await store.loadCatalogs()
    if (loadedFrom === store) catalogs.value = markRaw(refreshed)
    return failures
  }

  function reset() {
    loadedFrom = null
    watchStatuses(null)
    catalogs.value = null
    loading.value = false
  }

  return {
    catalogs,
    statuses,
    loading,
    entries,
    metricsNames,
    modelIds,
    load,
    refresh,
    reset,
  }
})
