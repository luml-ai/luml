import { Model } from '@fnnx-ai/web'
import { ref, shallowRef } from 'vue'
import { type FNNX_PRODUCER_TAGS_MANIFEST_ENUM, FnnxService } from '@/lib/fnnx/FnnxService'

export const useFnnxModel = () => {
  const model = shallowRef<Model | null>(null)
  const currentTag = ref<FNNX_PRODUCER_TAGS_MANIFEST_ENUM | null>(null)

  async function createModelFromFile(file: File): Promise<boolean> {
    if (!file.name.endsWith('.luml') && !file.name.endsWith('.dfs')) {
      throw new Error('Incorrect file format')
    }
    removeModel()
    const candidate = await Model.fromBuffer(await file.arrayBuffer())
    const manifest = candidate.getManifest()
    if (manifest.variant !== 'pipeline' || !Array.isArray(manifest.producer_tags)) return false
    const tag = FnnxService.getTypeTag(manifest)
    if (!tag || !FnnxService.isTabularTag(tag)) return false

    await candidate.warmup()
    model.value = candidate
    currentTag.value = tag
    return true
  }

  function removeModel(): void {
    model.value = null
    currentTag.value = null
  }

  return { currentTag, model, createModelFromFile, removeModel }
}
