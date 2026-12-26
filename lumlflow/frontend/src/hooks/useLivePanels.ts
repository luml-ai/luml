import { shallowRef, watch } from 'vue'
import { isAxiosError } from 'axios'
import { useDynamicMetricsStore } from '@luml/experiments'
import { apiService } from '@/api/api.service'
import type { Experiment, RunStatus } from '@/store/experiments/experiments.interface'

export function useLivePanels(
  experiments: () => Pick<Experiment, 'id' | 'status'>[],
  refreshOutput?: (signal: AbortSignal) => Promise<void>,
  onMissing?: (id: string) => void,
) {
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
        const completed: typeof runs = []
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
              if (finished) completed.push(run)
              run.status = next.status
            } catch (error) {
              if (!signal.aborted && isAxiosError(error) && error.response?.status === 404) {
                onMissing?.(run.id)
              }
              // A temporary disconnect should not stop the next liveness check.
            }
          }),
        )
        if (signal.aborted) return
        if (refresh.length && refreshOutput) {
          await refreshOutput(signal)
        } else if (refresh.length && (metrics.catalogs || completed.length)) {
          // The panels keep their catalogs while another tab is open. A run that completes then
          // gets no later refresh, so its final catalog is read here whichever tab is open.
          const ids = metrics.catalogs ? refresh : completed.map((run) => run.id)
          await metrics.refresh(ids).catch(() => undefined)
        }
        if (!refreshOutput) {
          // The final values, duration and checkpoints of a completed run.
          await Promise.all(
            completed.map(async (run) => {
              const details = await apiService.getExperiment(run.id).catch(() => undefined)
              if (details && !signal.aborted) Object.assign(run, details)
            }),
          )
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
