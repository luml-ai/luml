<template>
  <UiDialogRight
    v-model:visible="visible"
    :icon="Bolt"
    title="Artifact settings"
    :footer-actions="footerActions"
  >
    <form id="artifact-edit-form" class="form" novalidate @submit="saveChanges">
      <LuiField v-slot="{ field }" name="name" class="form-item">
        <label for="name" class="label">Name</label>
        <LuiInput v-bind="field" id="name" />
      </LuiField>
      <LuiField v-slot="{ field }" name="description" class="form-item">
        <label for="description" class="label">Description</label>
        <LuiTextarea
          v-bind="field"
          id="description"
          placeholder="Describe your artifact"
          style="height: 72px; resize: none"
        />
      </LuiField>
      <LuiField v-slot="{ field }" name="tags" class="form-item">
        <label for="tags" class="label">Tags</label>
        <LuiTagsInput
          v-bind="field"
          id="tags"
          placeholder="Type to add tags"
          suggest-on-input
          searchable
          :items="tags"
        />
      </LuiField>
    </form>
  </UiDialogRight>
  <ForceDeleteConfirmDialog
    v-model:visible="failedDeletionDialogVisible"
    :title="failedDeletionTitle"
    :text="FAILED_DELETION_TEXT"
    :loading="loading"
    secondary-action-label="Try again"
    @secondary-action="retryDelete"
    @confirm="forceDeleteArtifact"
  />
</template>

<script setup lang="ts">
import {
  ArtifactStatusEnum,
  type ArtifactListed,
  type Artifact,
  type UpdateArtifactPayload,
} from '@/lib/api/artifacts/interfaces'
import { computed, ref, watch } from 'vue'
import { LuiInput, LuiField, LuiTextarea, LuiTagsInput, useToast, useConfirm } from '@luml/lui'
import { Bolt } from '@lucide/vue'
import { useForm } from 'vee-validate'
import { simpleErrorToast, simpleSuccessToast } from '@/constants/toasts'
import { deleteArtifactConfirmOptions } from '@/constants/confirm'
import { artifactEditResolver } from '@/utils/forms/resolvers'
import { useOrbitsStore } from '@/stores/orbits'
import { PermissionEnum } from '@/lib/api/api.interfaces'
import { useArtifactsStore } from '@/stores/artifacts'
import { useArtifactsTags } from '@/hooks/useArtifactsTags'
import { getErrorMessage } from '@/helpers/helpers'
import type { FooterActions, FooterButton } from '@/components/ui/dialogs/UiDialogRight.vue'
import UiDialogRight from '@/components/ui/dialogs/UiDialogRight.vue'
import ForceDeleteConfirmDialog from '@/components/ui/dialogs/ForceDeleteConfirmDialog.vue'

const FAILED_DELETION_TEXT =
  'The file could not be deleted from the bucket last time. Try again, or force delete to remove the artifact from the registry and leave the file in the bucket. To force delete, type "delete" below.'

type Props = {
  data: ArtifactListed
}

type Emits = {
  (e: 'updateArtifact', artifact: Artifact): void
  (e: 'artifactDeleted'): void
}

const props = defineProps<Props>()

const emit = defineEmits<Emits>()

const visible = defineModel<boolean>('visible')

const toast = useToast()
const confirm = useConfirm()
const orbitsStore = useOrbitsStore()
const artifactsStore = useArtifactsStore()
const { tags, loadTags } = useArtifactsTags()

const initialValues = () => ({
  name: props.data.name,
  description: props.data.description,
  tags: [...(props.data.tags || [])],
})
const { handleSubmit, values, resetForm } = useForm({
  validationSchema: artifactEditResolver,
  initialValues: initialValues(),
})
const loading = ref(false)
const failedDeletionDialogVisible = ref(false)

const failedDeletionTitle = computed(() => 'Delete this artifact?')

const leftButton = computed<FooterButton | undefined>(() => {
  if (orbitsStore.getCurrentOrbitPermissions?.artifact.includes(PermissionEnum.delete)) {
    return {
      props: {
        label: 'Delete artifact',
        severity: 'warn',
        variant: 'outlined',
        loading: loading.value,
        onClick: onDeleteClick,
      },
    }
  }
  return undefined
})

const footerActions = computed<FooterActions>(() => {
  return {
    leftButton: leftButton.value,
    rightButton: {
      props: {
        label: 'Save changes',
        type: 'submit',
        form: 'artifact-edit-form',
        loading: loading.value,
        disabled: loading.value,
      },
    },
  }
})

const saveChanges = handleSubmit(async () => {
  try {
    loading.value = true
    const payload: UpdateArtifactPayload = {
      id: props.data.id,
      name: values.name,
      description: values.description,
      tags: values.tags,
    }
    const result = await artifactsStore.updateArtifact(payload)
    emit('updateArtifact', result)
    toast.add(simpleSuccessToast('Artifact successfully updated'))
    visible.value = false
  } catch {
    toast.add(simpleErrorToast('Failed to update artifact'))
  } finally {
    loading.value = false
  }
})

function onDeleteClick(): void {
  if (props.data.status === ArtifactStatusEnum.deletion_failed) {
    failedDeletionDialogVisible.value = true
  } else {
    confirm.require(deleteArtifactConfirmOptions(confirmDeleteArtifact, 1))
  }
}

async function confirmDeleteArtifact(): Promise<void> {
  await runDeletion(false)
}

async function retryDelete(): Promise<void> {
  failedDeletionDialogVisible.value = false
  await runDeletion(false)
}

async function forceDeleteArtifact(): Promise<void> {
  await runDeletion(true)
}

async function runDeletion(force: boolean): Promise<void> {
  if (loading.value) return

  loading.value = true
  artifactsStore.resetDeletionResult()
  try {
    const result = force
      ? await artifactsStore.forceDeleteArtifacts([props.data.id])
      : await artifactsStore.deleteArtifacts([props.data.id])
    artifactsStore.setDeletionResult(result.failed.length ? result : null)

    if (result.error) {
      toast.add(simpleErrorToast(getErrorMessage(result.error, 'Failed to delete artifact')))
      return
    }

    if (result.failed.length) return
    if (result.deleted.length) {
      toast.add(simpleSuccessToast(`Artifact "${props.data.name}" deleted`))
    }
    visible.value = false
    emit('artifactDeleted')
  } catch (error) {
    toast.add(simpleErrorToast(getErrorMessage(error, 'Failed to delete artifact')))
  } finally {
    loading.value = false
    failedDeletionDialogVisible.value = false
  }
}

watch(
  () => artifactsStore.requestInfo,
  async (info) => {
    try {
      if (!info) return
      await loadTags(info.organizationId, info.orbitId, info.collectionId)
    } catch (e) {
      const message = getErrorMessage(e, 'Failed to load tags')
      toast.add(simpleErrorToast(message))
    }
  },
  { immediate: true, deep: true },
)
watch(visible, (open) => {
  if (open) resetForm({ values: initialValues() })
})
</script>

<style scoped>
.form {
  display: flex;
  flex-direction: column;
  gap: 20px;
}
.form-item {
  display: flex;
  flex-direction: column;
  gap: 8px;
}
.label {
  font-weight: 500;
  align-self: flex-start;
}
</style>
