<template>
  <div v-if="artifactsStore.currentArtifact">
    <div class="header">
      <div class="title">Artifact details</div>
      <div class="toolbar">
        <LuiButton
          v-if="orbitsStore.getCurrentOrbitPermissions?.artifact.includes(PermissionEnum.update)"
          variant="text"
          severity="secondary"
          v-tooltip="'Settings'"
          @click="openModelEditor"
        >
          <template #icon>
            <Bolt :size="16" />
          </template>
        </LuiButton>
        <LuiButton
          v-if="isDeployButtonVisible"
          variant="text"
          severity="secondary"
          v-tooltip="organizationStore.readOnlyReason ?? 'Deploy'"
          :disabled="!!organizationStore.readOnlyReason"
          @click="initDeploy"
        >
          <template #icon>
            <Rocket :size="16" />
          </template>
        </LuiButton>
        <LuiButton
          variant="text"
          severity="secondary"
          v-tooltip="'Download'"
          @click="downloadClick"
        >
          <template #icon>
            <Download :size="16" />
          </template>
        </LuiButton>
        <LinkArtifactToTrack
          v-if="artifactsStore.currentArtifact"
          :artifact-id="artifactsStore.currentArtifact.id"
          :artifact-type="artifactsStore.currentArtifact.type"
          :existing-tracks="artifactsStore.currentArtifact.tracks ?? []"
          @tracks-changed="onTracksChanged"
        />
      </div>
    </div>
    <ArtifactTabs
      :card-disabled="!isCardAvailable"
      :experiment-snapshot-disabled="!isExperimentSnapshotCardAvailable"
      :show-data-tab="isDataTabVisible"
      :show-card="!isSkill"
      :show-experiment-snapshot="isExperimentSnapshotVisible"
      :model-attachments-disabled="!isModelAttachmentsAvailable"
      :show-model-attachments="isModelAttachmentsVisible"
      :show-files="isSkill"
    ></ArtifactTabs>
    <div class="view-wrapper">
      <RouterView></RouterView>
    </div>
  </div>
  <DeploymentsCreateModal
    v-if="modelForDeployment"
    :visible="!!modelForDeployment"
    :initial-collection-id="collectionsStore.currentCollection?.id"
    :initial-model-id="modelForDeployment"
    @update:visible="onUpdateModelDeploymentVisible"
  ></DeploymentsCreateModal>

  <ArtifactEditor
    v-if="modelForEdit"
    :visible="!!modelForEdit"
    :data="modelForEdit"
    @update:visible="onUpdateModelEditorVisible"
    @updateArtifact="onUpdateModel"
    @artifactDeleted="onModelDeleted"
  ></ArtifactEditor>

  <ArtifactsDeletionResultDialog @artifacts-deleted="onResultArtifactsDeleted" />
</template>

<script setup lang="ts">
import { ArtifactTypeEnum, type Artifact } from '@/lib/api/artifacts/interfaces'
import { useArtifactsStore } from '@/stores/artifacts'
import { computed, onUnmounted, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { FnnxService } from '@/lib/fnnx/FnnxService'
import { LuiButton, useToast } from '@luml/lui'
import { Bolt, Rocket, Download } from '@lucide/vue'
import { useOrbitsStore } from '@/stores/orbits'
import { useOrganizationStore } from '@/stores/organization'
import { PermissionEnum } from '@/lib/api/api.interfaces'
import { useCollectionsStore } from '@/stores/collections'
import { simpleErrorToast } from '@/constants/toasts'
import { getErrorMessage } from '@/helpers/helpers'
import { useDatasetsStore } from '@/stores/datasets'
import ArtifactTabs from '@/components/orbits/tabs/registry/collection/artifact/ArtifactTabs.vue'
import DeploymentsCreateModal from '@/components/deployments/create/DeploymentsCreateModal.vue'
import ArtifactEditor from '@/components/orbits/tabs/registry/collection/artifact/ArtifactEditor.vue'
import LinkArtifactToTrack from '@/components/tracks/LinkArtifactToTrack.vue'
import ArtifactsDeletionResultDialog from '@/components/orbits/tabs/registry/collection/artifacts-table/ArtifactsDeletionResultDialog.vue'

const artifactsStore = useArtifactsStore()
const route = useRoute()
const router = useRouter()
const orbitsStore = useOrbitsStore()
const organizationStore = useOrganizationStore()
const collectionsStore = useCollectionsStore()
const toast = useToast()
const datasetsStore = useDatasetsStore()

const modelForDeployment = ref<string | null>(null)
const modelForEdit = ref<Artifact | null>(null)

const isDeployButtonVisible = computed(() => {
  return artifactsStore.currentArtifact?.type === ArtifactTypeEnum.model
})

const isSkill = computed(() => artifactsStore.currentArtifact?.type === ArtifactTypeEnum.skill)

const isDataTabVisible = computed(() => {
  if (!artifactsStore.currentArtifact) return false
  return artifactsStore.currentArtifact.type === ArtifactTypeEnum.dataset
})

const isExperimentSnapshotVisible = computed(() => {
  if (!artifactsStore.currentArtifact) return false
  return (
    artifactsStore.currentArtifact.type === ArtifactTypeEnum.experiment ||
    artifactsStore.currentArtifact.type === ArtifactTypeEnum.model
  )
})

const isCardAvailable = computed(() => {
  if (!artifactsStore.currentArtifact) return false
  const fileIndex = artifactsStore.currentArtifact.file_index
  const includeSupportedTag = FnnxService.getTypeTag(artifactsStore.currentArtifact.manifest)
  return !!(includeSupportedTag || FnnxService.findHtmlCard(fileIndex))
})

const isExperimentSnapshotCardAvailable = computed(() => {
  if (!artifactsStore.currentArtifact) return false
  const artifact = artifactsStore.currentArtifact
  return (
    (artifact.type === ArtifactTypeEnum.model && !!artifact.has_weights_summary) ||
    !!FnnxService.findExperimentSnapshotArchiveName(artifact.file_index)
  )
})

const isModelAttachmentsVisible = computed(() => {
  if (!artifactsStore.currentArtifact) return false
  return (
    artifactsStore.currentArtifact.type === ArtifactTypeEnum.model ||
    artifactsStore.currentArtifact.type === ArtifactTypeEnum.experiment
  )
})

const isModelAttachmentsAvailable = computed(() => {
  return (
    artifactsStore.attachmentsStatus === 'available' || artifactsStore.attachmentsStatus === 'error'
  )
})

function initDeploy() {
  if (artifactsStore.currentArtifact) {
    modelForDeployment.value = artifactsStore.currentArtifact.id
  }
}

function openModelEditor() {
  const m = artifactsStore.currentArtifact
  if (!m) return
  modelForEdit.value = {
    ...m,
  }
}

function onUpdateModelDeploymentVisible(val?: boolean) {
  if (!val) modelForDeployment.value = null
}

function onUpdateModelEditorVisible(val?: boolean) {
  if (!val) modelForEdit.value = null
}

function onModelDeleted() {
  modelForEdit.value = null
  artifactsStore.resetCurrentArtifact()
  navigateToArtifactsList()
}

function onResultArtifactsDeleted(ids: string[]): void {
  const artifactId = artifactsStore.currentArtifact?.id
  if (artifactId && ids.includes(artifactId)) onModelDeleted()
}

function onUpdateModel(model: Artifact) {
  artifactsStore.setCurrentArtifact(model)
}

function navigateToArtifactsList() {
  router.replace({
    name: 'collection',
    params: {
      organizationId: route.params.organizationId,
      id: route.params.id,
      collectionId: route.params.collectionId,
    },
  })
}

async function downloadClick() {
  if (!artifactsStore.currentArtifact) return
  try {
    await artifactsStore.downloadArtifact(
      artifactsStore.currentArtifact.id,
      artifactsStore.currentArtifact.file_name,
    )
  } catch (e) {
    toast.add(simpleErrorToast(getErrorMessage(e, 'Failed to download artifact')))
  }
}

async function onArtifactIdChange(artifactId: string | string[] | null) {
  try {
    resetArtifactState()
    if (typeof artifactId !== 'string') return
    const requestInfo = {
      organizationId: route.params.organizationId as string,
      orbitId: route.params.id as string,
      collectionId: route.params.collectionId as string,
    }
    const artifact = await artifactsStore.getArtifact(artifactId, requestInfo)
    artifactsStore.setCurrentArtifact(artifact)
    await artifactsStore.loadCurrentArtifactAttachments(artifact)
  } catch (e) {
    const message = getErrorMessage(e, 'Failed to set current artifact')
    toast.add(simpleErrorToast(message))
  }
}

async function onTracksChanged() {
  try {
    await artifactsStore.refreshCurrentArtifact()
  } catch (error) {
    toast.add(simpleErrorToast(getErrorMessage(error, 'Failed to refresh artifact')))
  }
}

watch(() => route.params.artifactId, onArtifactIdChange, { immediate: true })

function resetArtifactState() {
  artifactsStore.resetCurrentArtifact()
  artifactsStore.resetCurrentModelTag()
  artifactsStore.resetCurrentModelMetadata()
  artifactsStore.resetCurrentModelHtmlBlobUrl()
  artifactsStore.resetExperimentSnapshotProvider()
  datasetsStore.reset()
}

onUnmounted(resetArtifactState)
</script>

<style scoped>
.header {
  display: flex;
}

.title {
  margin-bottom: 20px;
}

.toolbar {
  margin-left: auto;
}

.view-wrapper {
  padding-top: 20px;
}
</style>
