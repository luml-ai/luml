<template>
  <UiPageLoader v-if="organizationStore.loading"></UiPageLoader>

  <div v-else-if="organizationStore.currentOrganization">
    <section v-if="canViewAgentsOnly" class="organization-page">
      <h1 class="main-title">{{ organizationStore.currentOrganization.name }}</h1>
      <RouterView :key="organizationStore.currentOrganization.id" />
    </section>
    <OrganizationLocked v-else-if="!hasPermission"></OrganizationLocked>
    <div v-else class="organization-page">
      <OrganizationInfo class="info"></OrganizationInfo>
      <OrganizationLimits
        v-if="organizationStore.organizationDetails"
        class="limits"
        :rows="organizationStore.usageLimits"
        :pending-invites="organizationStore.organizationDetails.invites.length"
      />
      <ExtensionOutlet
        name="organization-page-summary"
        :organization-id="organizationStore.currentOrganization.id"
      ></ExtensionOutlet>
      <OrganizationTabs></OrganizationTabs>
      <div class="views">
        <RouterView :key="organizationStore.currentOrganization.id" />
      </div>
      <section v-if="isOwner || canDeleteOrganization" class="danger-zone">
        <h2 class="danger-zone-heading">Danger zone</h2>
        <div class="danger-zone-box">
          <div v-if="isOwner" class="danger-zone-row">
            <div>
              <div class="danger-zone-title">Transfer ownership</div>
              <p class="danger-zone-text">
                Request ownership transfer to another member. After they accept, you stay as an
                admin.
              </p>
            </div>
            <OrganizationTransferOwnership></OrganizationTransferOwnership>
          </div>
          <div v-if="canDeleteOrganization" class="danger-zone-row">
            <div>
              <div class="danger-zone-title">Delete organization</div>
              <p class="danger-zone-text">
                Permanently remove this organization with all its orbits and data. Remove the other
                members first.
              </p>
            </div>
            <OrganizationDelete></OrganizationDelete>
          </div>
        </div>
      </section>
    </div>
  </div>
  <div v-else class="title">Organization {{ route.params.id }} not found...</div>
</template>

<script setup lang="ts">
import { computed, onBeforeMount, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { useOrganizationStore } from '@/stores/organization'
import { useToast } from 'primevue'
import { OrganizationRoleEnum } from '@/components/organizations/organization.interfaces'
import { simpleErrorToast } from '@/lib/primevue/data/toasts'
import OrganizationInfo from '@/components/organizations/OrganizationInfo.vue'
import OrganizationLimits from '@/components/organizations/OrganizationLimits.vue'
import OrganizationTabs from '@/components/organizations/OrganizationTabs.vue'
import OrganizationLocked from '@/components/organizations/OrganizationLocked.vue'
import OrganizationDelete from '@/components/organizations/OrganizationDelete.vue'
import OrganizationTransferOwnership from '@/components/organizations/OrganizationTransferOwnership.vue'
import { PermissionEnum } from '@/lib/api/api.interfaces'
import UiPageLoader from '@/components/ui/UiPageLoader.vue'
import ExtensionOutlet from '@/extensions/ExtensionOutlet.vue'
import { getRateLimitMessage, type ApiError } from '@/helpers/helpers'

const route = useRoute()
const router = useRouter()
const organizationStore = useOrganizationStore()
const toast = useToast()

const hasPermission = computed(() => {
  const userRole = organizationStore.availableOrganizations.find(
    (organization) => organization.id === organizationStore.currentOrganization?.id,
  )?.role
  if (!userRole || userRole === OrganizationRoleEnum.member) return false
  return true
})

const canViewAgentsOnly = computed(
  () =>
    !hasPermission.value &&
    route.name === 'organization-members' &&
    organizationStore.currentOrganization?.permissions?.agent?.includes(PermissionEnum.list),
)

const isOwner = computed(
  () => organizationStore.currentOrganization?.role === OrganizationRoleEnum.owner,
)

const canDeleteOrganization = computed(
  () =>
    !!organizationStore.currentOrganization?.permissions?.organization?.includes(
      PermissionEnum.delete,
    ),
)

function isOrganizationUnavailable(organizationId: string) {
  const organizations = organizationStore.availableOrganizations
  if (organizationStore.availableOrganizationsRequest || !organizations.length) return false
  return !organizations.some((organization) => organization.id === organizationId)
}

async function init() {
  const idParam = route.params.id
  const organizationId = Array.isArray(idParam) ? idParam[0] : idParam
  if (!organizationId) {
    toast.add(simpleErrorToast('Organization not found'))
    return
  }
  try {
    if (organizationStore.availableOrganizationsRequest && organizationStore.currentOrganization) {
      await organizationStore.availableOrganizationsRequest
    }
    if (isOrganizationUnavailable(organizationId)) {
      await router.replace({ name: 'home' })
      return
    }
    if (organizationStore.currentOrganization?.id === organizationId) {
      if (hasPermission.value) await organizationStore.getOrganizationDetails(organizationId)
    } else {
      await organizationStore.switchOrganization(organizationId)
    }
  } catch (e: unknown) {
    const errorDetails = (e as ApiError)?.details
    toast.add(
      simpleErrorToast(
        getRateLimitMessage(e) ?? (errorDetails || 'Unable to retrieve organization data'),
      ),
    )
  }
}

onBeforeMount(() => {
  init()
})

watch(
  () => organizationStore.currentOrganization?.id,
  async (id) => {
    if (!id || route.params.id === id) return

    await router.push({
      name: route.name,
      params: {
        ...route.params,
        id,
      },
    })

    init()
  },
)
</script>

<style scoped>
.organization-page {
  display: flex;
  flex-direction: column;
  min-height: calc(100svh - var(--layout-header-height, 0px) - 60px);
  padding-top: 30px;
}
.info {
  margin-bottom: 24px;
}
.limits {
  margin-bottom: 44px;
}
.title {
  padding-top: 30px;
}
.views {
  padding-top: 24px;
  padding-bottom: 44px;
}
.danger-zone {
  margin-top: auto;
  padding: 24px 0;
}
.danger-zone-heading {
  font-size: 16px;
  font-weight: 500;
  margin-bottom: 12px;
}
.danger-zone-box {
  background: var(--p-content-background);
  border: 1px solid var(--p-button-outlined-warn-border-color);
  border-radius: 8px;
}
.danger-zone-row {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 16px;
  padding: 16px 20px;
}
.danger-zone-row + .danger-zone-row {
  border-top: 1px solid var(--p-content-border-color);
}
.danger-zone-title {
  font-weight: 500;
  margin-bottom: 4px;
}
.danger-zone-text {
  color: var(--p-text-muted-color);
}
</style>
