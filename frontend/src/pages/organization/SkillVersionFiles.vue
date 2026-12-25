<template>
  <p v-if="provider.isEmpty()">This artifact has no files.</p>
  <ModelAttachments
    v-else
    :key="version.id"
    :provider="provider"
    :initial-path="SKILL_ENTRY_FILE"
    class="files"
  />
</template>

<script setup lang="ts">
import { computed } from 'vue'
import { ModelAttachments } from '@luml/attachments'
import { ModelDownloader } from '@/lib/bucket-service'
import type { DownloadUrlSource } from '@/lib/bucket-service/presigned-url-cache'
import type { SkillVersion } from '@/lib/api/organization-skills/interfaces'
import { SKILL_ENTRY_FILE, SkillFilesProvider } from '@/lib/skill-files/SkillFilesProvider'

const props = defineProps<{ version: SkillVersion; downloadSource: DownloadUrlSource }>()

const provider = computed(
  () =>
    new SkillFilesProvider(
      props.version.artifact.file_index,
      new ModelDownloader(props.downloadSource),
    ),
)
</script>

<style scoped>
.files {
  height: calc(100vh - 320px);
}
</style>
