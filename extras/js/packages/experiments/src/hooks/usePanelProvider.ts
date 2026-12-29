import { inject, type InjectionKey } from 'vue'
import type { ExperimentSnapshotProvider } from '@/interfaces/interfaces'
import { useEvalsStore } from '@/store/evals'

// A notebook can display multiple independent experiments on the same page.
export const PanelProviderKey: InjectionKey<ExperimentSnapshotProvider> = Symbol('panel-provider')

export function usePanelProvider() {
  const local = inject(PanelProviderKey, null)
  const store = useEvalsStore()
  return () => local ?? store.getProvider
}
