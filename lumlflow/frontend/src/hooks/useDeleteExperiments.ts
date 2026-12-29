import { useConfirm, useToast } from '@luml/lui'
import { apiService } from '@/api/api.service'
import { deleteExperimentConfirmOptions } from '@/confirm/confirm'
import { useExperimentsStore } from '@/store/experiments'
import type { Experiment } from '@/store/experiments/experiments.interface'
import { errorToast } from '@/toasts'

export function useDeleteExperiments() {
  const confirm = useConfirm()
  const toast = useToast()
  const store = useExperimentsStore()

  return async (experiments: Experiment[]) => {
    const selected = [...experiments]
    const ids = selected.map((experiment) => experiment.id)
    if (!ids.length) return
    try {
      const reruns = await Promise.all(ids.map(apiService.getReruns))
      const accept = () =>
        store.deleteExperiments(ids).catch((error) => toast.add(errorToast(error)))
      confirm.require(deleteExperimentConfirmOptions(accept, selected, reruns.flat()))
    } catch (error) {
      toast.add(errorToast(error))
    }
  }
}
