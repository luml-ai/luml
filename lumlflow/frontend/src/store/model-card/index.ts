import { defineStore } from 'pinia'
import { ref, shallowRef } from 'vue'
import { useToast } from '@luml/lui'
import { errorToast } from '@/toasts'
import { apiService } from '@/api/api.service'
import type { ModelDetails, ModelGraphResponse } from '@/api/slices/model/model.interface'
import {
  createHtmlBlobUrl,
  extractHtmlFromModelCardZip,
} from '@/components/model-card/model-card.utils'
import { getErrorMessage } from '@/helpers/errors'

export type ModelTab = 'card' | 'graph'

export const useModelCardStore = defineStore('model-card', () => {
  const toast = useToast()

  const dialogVisible = ref(false)
  const modelData = ref<ModelDetails | null>(null)
  const modelCardHtmlUrl = ref<string | null>(null)
  const modelCardLoading = ref(false)
  const activeTab = ref<ModelTab>('card')
  const modelGraph = shallowRef<ModelGraphResponse | null>(null)
  const modelGraphLoading = ref(false)
  const modelGraphError = ref('')
  // Answers for a dialog that was closed or reopened since are dropped.
  let session = 0

  function reset() {
    session++
    modelData.value = null
    modelCardLoading.value = false
    activeTab.value = 'card'
    modelGraph.value = null
    modelGraphLoading.value = false
    modelGraphError.value = ''
    if (modelCardHtmlUrl.value) {
      URL.revokeObjectURL(modelCardHtmlUrl.value)
      modelCardHtmlUrl.value = null
    }
  }

  async function showModelCard(modelId: string) {
    reset()
    const current = session
    dialogVisible.value = true
    modelCardLoading.value = true

    try {
      const model = await apiService.getModel(modelId)
      if (current !== session) return
      modelData.value = model
    } catch {
      if (current !== session) return
      toast.add(errorToast('Failed to load model card'))
      hideModelCard()
      return
    }
    const html = await loadModelCard(modelId)
    if (current !== session) return
    if (html !== null) modelCardHtmlUrl.value = createHtmlBlobUrl(html)
    modelCardLoading.value = false
    if (html === null && modelData.value.has_graph) selectTab('graph')
  }

  function hideModelCard() {
    dialogVisible.value = false
    reset()
  }

  async function loadModelCard(modelId: string) {
    try {
      return await extractHtmlFromModelCardZip(await apiService.getModelCard(modelId))
    } catch {
      return null
    }
  }

  function selectTab(tab: ModelTab) {
    activeTab.value = tab
    if (tab === 'graph' && !modelGraph.value) loadModelGraph()
  }

  async function loadModelGraph() {
    if (!modelData.value || modelGraphLoading.value) return
    const current = session
    modelGraphLoading.value = true
    modelGraphError.value = ''
    try {
      const graph = await apiService.getModelGraph(modelData.value.id)
      if (current === session) modelGraph.value = graph
    } catch (error) {
      if (current === session) modelGraphError.value = getErrorMessage(error)
    } finally {
      if (current === session) modelGraphLoading.value = false
    }
  }

  return {
    dialogVisible,
    modelData,
    modelCardHtmlUrl,
    modelCardLoading,
    activeTab,
    modelGraph,
    modelGraphLoading,
    modelGraphError,
    showModelCard,
    hideModelCard,
    selectTab,
    loadModelGraph,
  }
})
