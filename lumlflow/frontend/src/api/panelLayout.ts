import type { LayoutCopy, PanelSource } from '@luml/experiments'
import { api } from './client'

export function panelSource(target: 'experiments' | 'groups', id: string): PanelSource {
  const path = `/${target}/${encodeURIComponent(id)}/layout`
  return {
    kind: 'tracker',
    experimentId: target === 'experiments' ? id : undefined,
    async load() {
      return (await api.get<LayoutCopy>(path)).data
    },
    async save(groupId, own, layout) {
      await api.put(own ? path : `/groups/${encodeURIComponent(groupId)}/layout`, { layout })
    },
  }
}
