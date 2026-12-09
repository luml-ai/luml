<template>
  <Dialog
    :visible="true"
    :header="header"
    modal
    :draggable="false"
    :closable="!loading"
    :pt="dialogPt"
    @update:visible="emit('close')"
  >
    <form @submit.prevent="submit">
      <FileInput
        id="skill-file"
        :file="fileInfo"
        :error="fileError"
        :loading="reading"
        loading-message="Reading the file"
        accept-text="Accepts .luml skill artifacts"
        upload-text="browse"
        :accept="['.luml']"
        class="file-field"
        @select-file="onSelectFile"
        @remove-file="onRemoveFile"
      />
      <div v-if="loading" class="upload-section">
        <p class="upload-description">Uploading</p>
        <ProgressBar
          :value="progress ?? undefined"
          :mode="progress === null ? 'indeterminate' : 'determinate'"
          aria-label="Upload progress"
          show-value
        />
      </div>
      <Button
        label="Add"
        type="submit"
        fluid
        rounded
        :loading="loading"
        :disabled="!artifact || fileError || loading"
      />
    </form>
  </Dialog>
</template>

<script setup lang="ts">
import { computed, ref } from 'vue'
import { Button, Dialog, ProgressBar, useToast, type DialogPassThroughOptions } from 'primevue'
import FileInput from '@/components/ui/FileInput.vue'
import { readSkillArtifact, useSkillUpload, type SkillArtifactFile } from '@/hooks/useSkillUpload'
import type { Skill, SkillVersion } from '@/lib/api/organization-skills/interfaces'
import { simpleErrorToast } from '@/lib/primevue/data/toasts'
import { getErrorMessage } from '@/helpers/helpers'

const props = defineProps<{
  organizationId: string
  /** Add version of this skill; without it, Add skill. */
  skillId?: string
}>()
const emit = defineEmits<{ close: []; added: [result: Skill | SkillVersion] }>()

const dialogPt: DialogPassThroughOptions = {
  root: { style: 'max-width: 500px; width: 100%;' },
  header: { style: 'padding: 28px; text-transform: uppercase; font-size: 20px;' },
  content: { style: 'padding: 0 28px 28px;' },
}

const toast = useToast()
const { progress, addSkill, addVersion } = useSkillUpload()
const header = computed(() => (props.skillId ? 'Add version' : 'Add skill'))
const file = ref<File | null>(null)
const artifact = ref<SkillArtifactFile | null>(null)
const fileError = ref(false)
const reading = ref(false)
const loading = ref(false)
let selection = 0

const fileInfo = computed(() =>
  file.value ? { name: file.value.name, size: file.value.size } : {},
)

async function onSelectFile(selected: File): Promise<void> {
  const current = ++selection
  file.value = selected
  artifact.value = null
  fileError.value = false
  reading.value = true
  try {
    const read = await readSkillArtifact(selected)
    if (current === selection) artifact.value = read
  } catch {
    if (current === selection) fileError.value = true
  } finally {
    if (current === selection) reading.value = false
  }
}

function onRemoveFile(): void {
  selection++
  file.value = null
  artifact.value = null
  fileError.value = false
  reading.value = false
}

async function submit(): Promise<void> {
  if (!artifact.value || loading.value) return
  loading.value = true
  try {
    const result = props.skillId
      ? await addVersion(props.organizationId, props.skillId, artifact.value)
      : await addSkill(props.organizationId, artifact.value)
    emit('added', result)
  } catch (error) {
    toast.add(simpleErrorToast(getErrorMessage(error, `Could not ${header.value.toLowerCase()}`)))
  } finally {
    loading.value = false
  }
}
</script>

<style scoped>
.file-field,
.upload-section {
  margin-bottom: 28px;
}
.upload-description {
  margin-bottom: 8px;
}
</style>
