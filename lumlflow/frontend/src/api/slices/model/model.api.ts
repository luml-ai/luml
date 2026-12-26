import { api } from '@/api/client'
import type { ModelCardZip, ModelDetails, ModelGraphResponse } from './model.interface'

export const modelApi = {
  getModel: async (modelId: string) => {
    const { data } = await api.get<ModelDetails>(`/models/${modelId}`)
    return data
  },

  getModelCard: async (modelId: string) => {
    const { data } = await api.get<ModelCardZip>(`/models/${modelId}/card`, {
      responseType: 'arraybuffer',
    })
    return data
  },

  getModelGraph: async (modelId: string) => {
    const { data } = await api.get<ModelGraphResponse>(`/models/${modelId}/graph`)
    return data
  },
}
