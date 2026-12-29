<template>
  <div class="page-header">
    <div class="page-header__left">
      <Rocket :size="20" class="page-header__icon" />
      <h1 class="page-header__title">Deployments</h1>
    </div>
    <template v-if="authStore.isAuth">
      <LuiButton
        v-if="activeTab === 'deployments' && canCreateDeployment"
        label="Create deployment"
        :disabled="!!organizationStore.readOnlyReason"
        v-tooltip.top="organizationStore.readOnlyReason"
        @click="deploymentsStore.showCreator()"
      >
        <template #icon>
          <Plus :size="14" />
        </template>
      </LuiButton>
      <LuiButton
        v-if="activeTab === 'secrets' && canCreateSecret"
        label="Create secret"
        :disabled="!!organizationStore.readOnlyReason"
        v-tooltip.top="organizationStore.readOnlyReason"
        @click="secretsStore.showCreator()"
      >
        <template #icon>
          <Plus :size="14" />
        </template>
      </LuiButton>
    </template>
  </div>

  <LuiTabs
    class="tabs"
    aria-label="Deployment screens"
    :items="tabs"
    :model-value="activeTab"
    @update:model-value="switchTab"
  >
    <template #tab="{ item }">
      <component :is="item.icon" :size="14" />
      {{ item.label }}
    </template>
  </LuiTabs>

  <template v-if="activeTab === 'deployments'">
    <div v-if="deploymentsLoading" class="loading-container">
      <LuiSkeleton style="height: 100px" />
    </div>
    <div v-else>
      <DeploymentsTable
        v-if="deploymentsStore.deployments.length"
        :data="deploymentsStore.deployments"
      />
      <div v-else class="list">
        <UiCardAdd
          v-if="canCreateDeployment"
          title="Add new Deployment"
          text="Instantly deploy models in a single click."
          :disabled="!!organizationStore.readOnlyReason"
          v-tooltip.top="organizationStore.readOnlyReason"
          @add="deploymentsStore.showCreator()"
        />
      </div>
    </div>
  </template>

  <template v-else-if="activeTab === 'secrets'">
    <div v-if="secretsLoading" class="loading-container">
      <LuiSkeleton v-for="i in 3" :key="i" style="height: 60px" />
    </div>
    <div v-else>
      <SecretsList
        :organization-id="route.params.organizationId as string"
        :edit-available="canEditSecret"
        :copy-available="canReadSecret"
      />
    </div>
  </template>

  <DeploymentsCreateModal
    v-if="canCreateDeployment && deploymentsStore.creatorVisible"
    :visible="deploymentsStore.creatorVisible"
    @update:visible="
      (val) => (val ? deploymentsStore.showCreator() : deploymentsStore.hideCreator())
    "
  />
  <SecretCreator
    v-if="canCreateSecret"
    :organization-id="route.params.organizationId as string"
    :orbit-id="route.params.id as string"
    v-model:visible="secretsStore.creatorVisible"
    @update:visible="(val) => (val ? secretsStore.showCreator() : secretsStore.hideCreator())"
  />
</template>

<script setup lang="ts">
import { computed, onUnmounted, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { useDeploymentsStore } from '@/stores/deployments'
import { useSecretsStore } from '@/stores/orbit-secrets'
import { useOrbitsStore } from '@/stores/orbits'
import { useOrganizationStore } from '@/stores/organization'
import { PermissionEnum } from '@/lib/api/api.interfaces'
import { useAuthStore } from '@/stores/auth'
import { LuiButton, LuiSkeleton, LuiTabs, useToast } from '@luml/lui'
import { simpleErrorToast } from '@/constants/toasts'
import { getErrorMessage } from '@/helpers/helpers'
import { Rocket, Lock, Plus } from '@lucide/vue'
import UiCardAdd from '@/components/ui/UiCardAdd.vue'
import DeploymentsCreateModal from '@/components/deployments/create/DeploymentsCreateModal.vue'
import DeploymentsTable from '@/components/deployments/table/DeploymentsTable.vue'
import SecretsList from '@/components/orbit-secrets/SecretsList.vue'
import SecretCreator from '@/components/orbit-secrets/SecretCreator.vue'

const route = useRoute()
const router = useRouter()
const authStore = useAuthStore()
const orbitsStore = useOrbitsStore()
const organizationStore = useOrganizationStore()
const canCreateDeployment = computed(
  () =>
    authStore.isAuth &&
    !!orbitsStore.getCurrentOrbitPermissions?.deployment?.includes(PermissionEnum.create),
)
const canCreateSecret = computed(
  () =>
    authStore.isAuth &&
    !!orbitsStore.getCurrentOrbitPermissions?.orbit_secret?.includes(PermissionEnum.create),
)
const canEditSecret = computed(
  () => !!orbitsStore.getCurrentOrbitPermissions?.orbit_secret?.includes(PermissionEnum.update),
)
const canReadSecret = computed(
  () => !!orbitsStore.getCurrentOrbitPermissions?.orbit_secret?.includes(PermissionEnum.read),
)
const deploymentsStore = useDeploymentsStore()
const secretsStore = useSecretsStore()
const toast = useToast()

const deploymentsLoading = ref(false)
const secretsLoading = ref(false)

const tabs = [
  { label: 'Deployments', value: 'deployments', icon: Rocket },
  { label: 'Secrets', value: 'secrets', icon: Lock },
]

const activeTab = computed(() => {
  return route.name === 'orbit-secrets' ? 'secrets' : 'deployments'
})

function switchTab(tab: string | number | undefined): void {
  if (tab !== 'secrets' && tab !== 'deployments') return
  const targetRoute = tab === 'secrets' ? 'orbit-secrets' : 'orbit-deployments'
  router.push({
    name: targetRoute,
    params: route.params,
  })
}

async function loadDeployments() {
  const organizationId = route.params.organizationId as string
  const orbitId = route.params.id as string
  if (!organizationId || !orbitId) return

  try {
    deploymentsLoading.value = true
    const deployments = await deploymentsStore.getDeployments(organizationId, orbitId)
    deploymentsStore.setDeployments(deployments)
  } catch (e) {
    toast.add(simpleErrorToast(getErrorMessage(e, 'Failed to load deployments list')))
  } finally {
    deploymentsLoading.value = false
  }
}

async function loadSecrets() {
  const organizationId = route.params.organizationId as string
  const orbitId = route.params.id as string
  if (!organizationId || !orbitId) return

  try {
    secretsLoading.value = true
    await secretsStore.loadSecrets(organizationId, orbitId)
  } catch {
    toast.add(simpleErrorToast('Failed to load secrets'))
  } finally {
    secretsLoading.value = false
  }
}

async function loadAll() {
  await Promise.all([loadDeployments(), loadSecrets()])
}

watch(
  () => route.params.id,
  async (newId) => {
    if (!newId) return
    await loadAll()
  },
  { immediate: true },
)

onUnmounted(() => {
  deploymentsStore.reset()
})
</script>

<style scoped>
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

.tabs {
  --p-tabs-tab-gap: 6px;
  --p-tabs-tab-padding: 10px 16px;
  margin-bottom: 25px;
}

.list {
  display: grid;
  grid-template-columns: repeat(3, 1fr);
}

.loading-container {
  display: flex;
  flex-direction: column;
}
</style>
