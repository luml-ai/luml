<template>
  <div class="page-header">
    <div class="page-header__left">
      <Satellite :size="20" class="page-header__icon" />
      <h1 class="page-header__title">Satellites</h1>
    </div>

    <LuiButton
      v-if="canCreateSatellite"
      label="Add satellite"
      :disabled="!!organizationStore.readOnlyReason"
      v-tooltip.top="organizationStore.readOnlyReason"
      @click="satellitesStore.showCreator()"
    >
      <template #icon>
        <Plus :size="14" />
      </template>
    </LuiButton>
  </div>

  <div v-if="loading" class="loading-container">
    <LuiSkeleton v-for="i in 3" :key="i" style="height: 146.5px" />
  </div>

  <template v-else>
    <div class="list">
      <UiCardAdd
        v-if="canCreateSatellite && !satellitesStore.satellitesList.length"
        title="Add new Satellite"
        text="Connect external compute resources as satellites."
        :disabled="!!organizationStore.readOnlyReason"
        v-tooltip.top="organizationStore.readOnlyReason"
        @add="satellitesStore.showCreator()"
      />
      <template v-else>
        <SatellitesCard
          v-for="card in satellitesStore.satellitesList"
          :key="card.id"
          :data="card"
        />
      </template>
    </div>
  </template>

  <SatellitesCreateModal
    v-if="canCreateSatellite"
    :visible="satellitesStore.creatorVisible"
    @update:visible="(val) => (val ? satellitesStore.showCreator() : satellitesStore.hideCreator())"
    @create="onCreate"
  />
  <SatellitesApiKeyModal
    v-if="createdSatellite"
    :api-key="createdSatellite.api_key"
    :satellite-id="createdSatellite.satellite.id"
    :visible="!!createdSatellite"
    @update:visible="onApiKeyClose"
  />
</template>

<script setup lang="ts">
import type { CreateSatelliteResponse } from '@/lib/api/satellites/interfaces'
import { computed, ref, watch } from 'vue'
import { useRoute } from 'vue-router'
import { useSatellitesStore } from '@/stores/satellites'
import { useOrbitsStore } from '@/stores/orbits'
import { useOrganizationStore } from '@/stores/organization'
import { PermissionEnum } from '@/lib/api/api.interfaces'
import { useAuthStore } from '@/stores/auth'
import { LuiButton, LuiSkeleton, useToast } from '@luml/lui'
import { simpleErrorToast } from '@/constants/toasts'
import SatellitesCreateModal from '@/components/satellites/SatellitesCreateModal.vue'
import UiCardAdd from '@/components/ui/UiCardAdd.vue'
import SatellitesApiKeyModal from '@/components/satellites/SatellitesApiKeyModal.vue'
import SatellitesCard from '@/components/satellites/SatellitesCard.vue'
import { Satellite, Plus } from '@lucide/vue'
import { getErrorMessage } from '@/helpers/helpers'

const route = useRoute()
const authStore = useAuthStore()
const orbitsStore = useOrbitsStore()
const organizationStore = useOrganizationStore()
const canCreateSatellite = computed(
  () =>
    authStore.isAuth &&
    !!orbitsStore.getCurrentOrbitPermissions?.satellite?.includes(PermissionEnum.create),
)
const toast = useToast()
const satellitesStore = useSatellitesStore()

const createdSatellite = ref<CreateSatelliteResponse | null>(null)
const loading = ref(false)

async function loadSatellitesList() {
  const organizationId = route.params.organizationId as string
  const orbitId = route.params.id as string
  if (!organizationId || !orbitId) return

  try {
    loading.value = true
    const list = await satellitesStore.loadSatellites(organizationId, orbitId)
    satellitesStore.setList(list)
  } catch (e: unknown) {
    toast.add(simpleErrorToast(getErrorMessage(e, 'Failed to load satellites list')))
  } finally {
    loading.value = false
  }
}

function onCreate(event: CreateSatelliteResponse) {
  createdSatellite.value = event
  satellitesStore.hideCreator()
}

function onApiKeyClose() {
  createdSatellite.value = null
}

watch(
  () => route.params.id,
  async (newId) => {
    if (!newId) return
    await loadSatellitesList()
  },
  { immediate: true },
)
</script>

<style scoped>
.list {
  display: grid;
  grid-template-columns: repeat(3, 1fr);
  gap: 24px;
}

.page-header {
  display: flex;
  align-items: center;
  justify-content: space-between;
  margin-bottom: 25px;
  padding-top: 37px;
}

.page-header__left {
  display: flex;
  align-items: center;
  gap: 10px;
}

.page-header__icon {
  width: 20px;
  height: 20px;
  flex-shrink: 0;
  aspect-ratio: 1/1;
  color: var(--p-primary-color);
}

.page-header__title {
  font-weight: 500;
  line-height: 30px;
  letter-spacing: -0.48px;
}
</style>
