<template>
  <LuiDialog
    :visible="true"
    :header="header"
    :closable="!loading"
    style="max-width: 500px; width: 100%; --p-dialog-header-padding: 28px"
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
        <LuiProgressBar
          :value="progress ?? undefined"
          :mode="progress === null ? 'indeterminate' : 'determinate'"
          aria-label="Upload progress"
          show-value
        />
      </div>
      <LuiButton
        label="Add"
        type="submit"
        fluid
        rounded
        :loading="loading"
        :disabled="!artifact || fileError || loading"
      />
    </form>
  </LuiDialog>
</template>

<script setup lang="ts">
import { computed, ref } from 'vue'
import { LuiButton, LuiDialog, LuiProgressBar, useToast } from '@luml/lui'
import FileInput from '@/components/ui/FileInput.vue'
import { readSkillArtifact, useSkillUpload, type SkillArtifactFile } from '@/hooks/useSkillUpload'
import type { Skill, SkillScope, SkillVersion } from '@/lib/api/organization-skills/interfaces'
import { simpleErrorToast } from '@/constants/toasts'
import { getErrorMessage } from '@/helpers/helpers'

const props = defineProps<{
  scope: SkillScope
  /** Add version of this skill; without it, Add skill. */
  skillId?: string
}>()
const emit = defineEmits<{ close: []; added: [result: Skill | SkillVersion] }>()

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
      ? await addVersion(props.scope, props.skillId, artifact.value)
      : await addSkill(props.scope, artifact.value)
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
