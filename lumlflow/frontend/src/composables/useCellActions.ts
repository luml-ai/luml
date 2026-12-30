import { useConfirm, useToast } from 'primevue'
import { deleteCellConfirmOptions } from '@/confirm/confirm'
import { errorToast, successToast } from '@/toasts'
import { useFlowStore } from '@/store/flow'

export function useCellActions() {
  const store = useFlowStore()
  const toast = useToast()
  const confirm = useConfirm()

  async function duplicateCell(slug: string) {
    if (!store.ensureOnLaneHead()) return
    try {
      store.selectCell(await store.duplicateCell(slug))
      toast.add(successToast('Cell duplicated successfully'))
    } catch (error) {
      toast.add(errorToast(error))
    }
  }

  function confirmDelete(slug: string) {
    if (!store.ensureOnLaneHead()) return
    confirm.require(
      deleteCellConfirmOptions(async () => {
        try {
          await store.deleteCell(slug)
          toast.add(successToast('Cell deleted successfully'))
        } catch (error) {
          toast.add(errorToast(error))
        }
      }, slug),
    )
  }

  return { duplicateCell, confirmDelete }
}
