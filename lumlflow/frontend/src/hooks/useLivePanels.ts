import { shallowRef, watch } from 'vue'
import { useDynamicMetricsStore } from '@luml/experiments'
import { apiService } from '@/api/api.service'
import type { Experiment, RunStatus } from '@/store/experiments/experiments.interface'

export function useLivePanels(experiments: () => Experiment[]) {
  const metrics = useDynamicMetricsStore()
  const status = shallowRef<RunStatus>()
  watch(
    experiments,
    (runs, _, cleanup) => {
      status.value = undefined
      if (!runs.length) return
      const controller = new AbortController()
      const { signal } = controller
      let timer: ReturnType<typeof setTimeout>
      cleanup(() => {
        controller.abort()
        clearTimeout(timer)
      })

      async function poll(initial = false) {
        const refresh: string[] = []
        await Promise.all(
          runs.map(async (run) => {
            if (run.status !== 'active' && !(initial && runs.length === 1)) return
            try {
              const next = await apiService.getRunStatus(run.id, signal)
              if (signal.aborted) return
              if (runs.length === 1) status.value = next
              // Read once more on completion to pick up the final flush.
              const finished = run.status === 'active' && next.status !== 'active'
              if (finished || (!initial && next.running)) refresh.push(run.id)
              run.status = next.status
            } catch {
              // A temporary disconnect should not stop the next liveness check.
            }
          }),
        )
        if (signal.aborted) return
        if (refresh.length && metrics.catalogs) {
          await metrics.refresh(refresh).catch(() => undefined)
        }
        if (!signal.aborted && runs.some((run) => run.status === 'active')) {
          timer = setTimeout(poll, 5000)
        }
      }
      void poll(true)
    },
    { immediate: true },
  )
  return status
}
