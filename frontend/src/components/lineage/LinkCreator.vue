<template>
  <LuiDialog
    :visible="lineageStore.creatorVisible"
    header="LINK ARTIFACT"
    modal
    :draggable="false"
    style="
      width: 500px;
      height: 737px;
      --p-dialog-header-padding: 28px;
      --p-dialog-title-font-size: 20px;
    "
    @update:visible="lineageStore.setCreatorVisible"
  >
    <ArtifactSelector
      v-if="lineageStore.creatorVisible"
      v-model:artifact="selectedArtifact"
      :organization-id="organizationId"
      :orbit-id="orbitId"
      :locked-artifacts="lineageStore.usedArtifactsIds"
    />
    <template #footer>
      <LuiButton
        label="Link"
        fluid
        rounded
        :loading="loading"
        :disabled="!selectedArtifact"
        @click="onSubmit"
      />
    </template>
  </LuiDialog>
</template>

<script setup lang="ts">
import type { ArtifactListed } from '@/lib/api/artifacts/interfaces'
import { useLineageStore } from '@/stores/lineage'
import { LuiButton, LuiDialog } from '@luml/lui'
import { computed, ref, watch } from 'vue'
import { useRoute } from 'vue-router'
import ArtifactSelector from './ArtifactSelector.vue'

const lineageStore = useLineageStore()
const route = useRoute()

const loading = ref(false)
const selectedArtifact = ref<ArtifactListed | null>(null)

const organizationId = computed(() => String(route.params.organizationId))
const orbitId = computed(() => String(route.params.id))

function onSubmit() {
  if (!selectedArtifact.value) return
  loading.value = true
  lineageStore.addArtifact(selectedArtifact.value)
  lineageStore.setCreatorVisible(false)
  loading.value = false
}

async function onVisibleChanged(visible: boolean) {
  if (!visible) {
    selectedArtifact.value = null
  }
}

watch(() => lineageStore.creatorVisible, onVisibleChanged)
</script>

<style scoped></style>
