import { api } from '@/lib/api'
import { ref } from 'vue'

export const useArtifactsTags = () => {
  const tags = ref<string[]>([])

  async function loadTags(organizationId: string, orbitId: string, collectionId: string) {
    const collectionDetails = await api.orbitCollections.getCollection(
      organizationId,
      orbitId,
      collectionId,
    )
    tags.value = collectionDetails.artifacts_tags
  }

  return { loadTags, tags }
}
