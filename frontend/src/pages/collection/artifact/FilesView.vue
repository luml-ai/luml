<template>
  <p v-if="!provider || provider.isEmpty()">This artifact has no files.</p>
  <ModelAttachments
    v-else
    :key="artifactsStore.currentArtifact?.id"
    :provider="provider"
    :initial-path="SKILL_ENTRY_FILE"
    class="files"
  />
</template>

<script setup lang="ts">
import { computed } from 'vue'
import { ModelAttachments } from '@luml/attachments'
import { useArtifactsStore } from '@/stores/artifacts'
import { ModelDownloader } from '@/lib/bucket-service'
import { SKILL_ENTRY_FILE, SkillFilesProvider } from '@/lib/skill-files/SkillFilesProvider'

const artifactsStore = useArtifactsStore()

const provider = computed(() => {
  const artifact = artifactsStore.currentArtifact
  if (!artifact) return null
  const downloader = new ModelDownloader(artifactsStore.downloadUrlSource(artifact.id))
  return new SkillFilesProvider(artifact.file_index, downloader)
})
</script>

<style scoped>
.files {
  height: calc(100vh - 320px);
}
</style>
