<template>
  <div class="agent-page">
    <p v-if="error" role="alert">{{ error }}</p>
    <UiPageLoader v-if="!agent && !error" />
    <template v-if="agent">
      <LuiBreadcrumb :items="breadcrumbs" style="padding-left: 0">
        <template #item="{ item }">
          <RouterLink v-if="item.route" :to="item.route">
            {{ item.label }}
          </RouterLink>
          <span v-else aria-current="page">{{ item.label }}</span>
        </template>
      </LuiBreadcrumb>
      <header class="identity">
        <AgentAvatar
          :agent="agent.character"
          :color="agent.color"
          :state="agent.status === 'online' ? 'idle' : 'offline'"
          :size="48"
        />
        <h1>{{ agent.name }}</h1>
        <UiId :id="agent.id" variant="button" />
        <LuiButton
          v-if="active && can('edit')"
          severity="secondary"
          variant="text"
          aria-label="Edit agent"
          @click="action = 'edit'"
        >
          <template #icon><PenLine :size="14" /></template>
        </LuiButton>
      </header>
      <LuiTabs v-model="tab" :items="tabs" aria-label="Agent profile" class="views">
        <template #tab="{ item }">
          <component :is="item.icon" :size="14" />
          <span>{{ item.label }}</span>
        </template>
        <template #default="{ item }">
          <template v-if="item.value === 'overview'">
            <div class="setup-heading">
              <h2>Setup</h2>
              <ExtensionOutlet
                name="agent-profile-setup-actions"
                :agent="agent"
                :read-only="!active || !permissions.length"
                :re-pair="rePair"
              />
            </div>
            <dl class="details">
              <dt>Status</dt>
              <dd class="inline">
                <AgentStatus :status="agent.status" />
                <span v-if="agent.status === 'offline' && agent.last_seen_at" class="muted">
                  Last seen
                  {{
                    new Date(agent.last_seen_at).toLocaleString(undefined, {
                      year: 'numeric',
                      month: 'numeric',
                      day: 'numeric',
                      hour: 'numeric',
                      minute: '2-digit',
                    })
                  }}
                </span>
              </dd>
              <dt>Level</dt>
              <dd><AgentLevel :agent="agent" /></dd>
              <template v-if="active || (agent.status === 'not_paired' && can('pair'))">
                <dt>Pairing</dt>
                <dd class="inline">
                  <span v-if="agent.paired_at"
                    >Paired {{ new Date(agent.paired_at).toLocaleDateString() }}</span
                  >
                  <LuiButton
                    v-if="can('pair') && active && !setupActions"
                    label="Re-pair"
                    size="small"
                    variant="text"
                    @click="action = 're-pair-confirm'"
                  />
                  <LuiButton
                    v-else-if="can('pair') && !active"
                    class="first"
                    label="Continue pairing"
                    size="small"
                    variant="text"
                    @click="action = 'continue-pairing'"
                  />
                </dd>
              </template>
              <template v-if="agent.status !== 'not_paired'">
                <dt>Harness</dt>
                <dd>
                  <ExtensionOutlet
                    name="agent-profile-harness"
                    :agent="agent"
                    :read-only="!active || !permissions.length"
                  >
                    {{ agent.harness ?? '—' }}
                  </ExtensionOutlet>
                </dd>
                <ExtensionOutlet
                  name="agent-profile-llm"
                  :agent="agent"
                  :read-only="!active || !permissions.length"
                >
                  <dt>LLM</dt>
                  <dd>{{ agent.llm ?? '—' }}</dd>
                </ExtensionOutlet>
              </template>
              <ExtensionOutlet
                name="agent-profile-setup-rows"
                :agent="agent"
                :read-only="!active || !permissions.length"
              />
              <ExtensionOutlet
                v-if="agent.status !== 'not_paired'"
                name="agent-profile-client"
                :agent="agent"
                :read-only="!active || !permissions.length"
              >
                <dt>Prisma client</dt>
                <dd>
                  <div class="inline">
                    <span>{{ agent.client_version ? `v${agent.client_version}` : '—' }}</span>
                    <LuiButton
                      v-if="clientUpdate?.status === 'updating'"
                      :label="`Update to v${clientUpdate.version}`"
                      :aria-label="`Updating to v${clientUpdate.version}`"
                      loading
                      disabled
                      size="small"
                      variant="text"
                    />
                    <span
                      v-else-if="clientUpdate && can('update_client')"
                      v-tooltip.top="
                        agent.status === 'offline' ? `Available when ${agent.name} is online` : null
                      "
                    >
                      <LuiButton
                        :label="
                          clientUpdate.status === 'failed'
                            ? 'Retry update'
                            : `Update to v${clientUpdate.version}`
                        "
                        :disabled="!requestableVersion"
                        size="small"
                        variant="text"
                        @click="action = 'update-client'"
                      />
                    </span>
                  </div>
                  <LuiMessage
                    v-if="clientUpdate?.status === 'failed'"
                    class="update-error"
                    severity="error"
                    variant="simple"
                    size="small"
                  >
                    {{
                      clientUpdate.reason
                        ? `Update failed: ${clientUpdate.reason}`
                        : 'Update failed'
                    }}
                  </LuiMessage>
                </dd>
              </ExtensionOutlet>
            </dl>
            <ExtensionOutlet
              name="agent-profile-overview"
              :agent="agent"
              :read-only="!active || !permissions.length"
            />
            <section v-if="(active && can('retire')) || can('delete')" class="danger-zone">
              <h2>Danger zone</h2>
              <div class="danger-box">
                <div v-if="active && can('retire')" class="danger-row">
                  <div>
                    <h3>Retire agent</h3>
                    <p>{{ agent.name }} leaves all orbits and can no longer be assigned tasks.</p>
                  </div>
                  <LuiButton
                    label="Retire agent"
                    severity="warn"
                    variant="outlined"
                    @click="action = 'retire'"
                  />
                </div>
                <div v-if="can('delete')" class="danger-row">
                  <div>
                    <h3>Delete agent</h3>
                    <p>Permanently remove {{ agent.name }} from the organization.</p>
                  </div>
                  <LuiButton
                    label="Delete agent"
                    severity="warn"
                    variant="outlined"
                    @click="action = 'delete'"
                  />
                </div>
              </div>
            </section>
          </template>
          <template v-else-if="item.value === 'role'">
            <KeepAlive :key="`${agent.id}-${active}`">
              <AgentRole v-if="tab === 'role'" :agent="agent" :read-only="!active" />
            </KeepAlive>
          </template>
          <template v-else-if="item.value === 'skills'">
            <AgentSkills
              v-if="tab === 'skills'"
              :key="`${agent.id}-${agent.status}`"
              :agent="agent"
              :organization-admin="skillsAdmin"
            />
          </template>
          <template v-else-if="item.value === 'memory'">
            <AgentMemory v-if="tab === 'memory'" :key="agent.id" :agent="agent" />
          </template>
          <template v-else-if="item.value === 'orbits'">
            <AgentOrbits
              v-if="tab === 'orbits'"
              :key="active ? agent.id : `${agent.id}-${agent.status}`"
              :agent="agent"
              :manageable-orbits="manageableOrbits"
              :organization-admin="organizationAdmin || can('edit')"
            />
          </template>
          <template v-else-if="item.value === 'secrets'">
            <AgentSecrets
              v-if="tab === 'secrets'"
              :key="`${agent.id}-${agent.status}`"
              :agent="agent"
              :organization-admin="secretsAdmin"
            />
          </template>
        </template>
      </LuiTabs>
      <AgentProfileDialog
        v-if="action"
        :key="agent.id"
        :action="action"
        :agent="agent"
        :pairing-key="pairingKey"
        @close="closeDialog"
        @updated="updated"
        @re-paired="rePaired"
        @deleted="router.replace({ name: 'organization-members', params: { id: organizationId } })"
      />
    </template>
  </div>
</template>

<script setup lang="ts">
import { computed, inject, ref, watch } from 'vue'
import { isAxiosError } from 'axios'
import { useRouter } from 'vue-router'
import { LuiBreadcrumb, LuiButton, LuiMessage, LuiTabs } from '@luml/lui'
import {
  DatabaseBackup,
  FileUser,
  LayoutDashboard,
  Lock,
  Orbit,
  PenLine,
  Puzzle,
} from '@lucide/vue'
import { api } from '@/lib/api'
import { PermissionEnum } from '@/lib/api/api.interfaces'
import type { AgentPermission, OrganizationAgent } from '@/lib/api/agents/interfaces'
import type { AgentPairingResponse } from '@/lib/api/agents'
import { useOrganizationStore } from '@/stores/organization'
import { useOrbitsStore } from '@/stores/orbits'
import { OrbitRoleEnum } from '@/components/orbits/orbits.interfaces'
import { getErrorMessage } from '@/helpers/helpers'
import AgentAvatar from '@/components/agents/AgentAvatar.vue'
import AgentStatus from '@/components/agents/AgentStatus.vue'
import AgentLevel from '@/components/agents/AgentLevel.vue'
import AgentMemory from '@/components/agents/AgentMemory.vue'
import AgentRole from '@/components/agents/AgentRole.vue'
import AgentOrbits from '@/components/agents/AgentOrbits.vue'
import AgentSkills from '@/components/agents/AgentSkills.vue'
import AgentSecrets from '@/components/agents/AgentSecrets.vue'
import AgentProfileDialog, {
  type AgentProfileAction,
} from '@/components/agents/AgentProfileDialog.vue'
import UiPageLoader from '@/components/ui/UiPageLoader.vue'
import UiId from '@/components/ui/UiId.vue'
import ExtensionOutlet from '@/extensions/ExtensionOutlet.vue'
import { outletRegistryKey } from '@/extensions'

const props = defineProps<{ organizationId: string; agentId: string }>()
const router = useRouter()
const store = useOrganizationStore()
const orbitsStore = useOrbitsStore()
const agent = ref<OrganizationAgent | null>(null)
const tab = ref('overview')
const action = ref<AgentProfileAction | null>(null)
const pairingKey = ref<string | null>(null)
const error = ref('')
const active = computed(() => agent.value?.status === 'online' || agent.value?.status === 'offline')
const inOrganization = computed(
  () => store.currentOrganization?.id === props.organizationId && !store.readOnlyReason,
)
const organizationAdmin = computed(
  () =>
    inOrganization.value &&
    !!store.currentOrganization?.permissions.agent?.includes(PermissionEnum.update),
)
const skillsAdmin = computed(
  () =>
    inOrganization.value &&
    !!store.currentOrganization?.permissions.skill?.includes(PermissionEnum.update),
)
const secretsAdmin = computed(
  () =>
    inOrganization.value &&
    !!store.currentOrganization?.permissions.agent_secret?.includes(PermissionEnum.update),
)
const permissions = computed<AgentPermission[]>(() =>
  inOrganization.value ? (agent.value?.permissions ?? []) : [],
)
function can(permission: AgentPermission): boolean {
  return permissions.value.includes(permission)
}
const tabs = computed(() =>
  [
    { label: 'Overview', value: 'overview', icon: LayoutDashboard, visible: true },
    { label: 'Role', value: 'role', icon: FileUser, visible: can('role') },
    { label: 'Skills', value: 'skills', icon: Puzzle, visible: can('role') },
    { label: 'Memory', value: 'memory', icon: DatabaseBackup, visible: can('memory') },
    { label: 'Orbits', value: 'orbits', icon: Orbit, visible: !!permissions.value.length },
    { label: 'Secrets', value: 'secrets', icon: Lock, visible: can('role') },
  ].filter((item) => item.visible),
)
const clientUpdate = computed(() =>
  active.value && agent.value?.capabilities.update ? agent.value.client_update : null,
)
const requestableVersion = computed(() =>
  can('update_client') &&
  agent.value?.status === 'online' &&
  clientUpdate.value?.status !== 'updating'
    ? clientUpdate.value?.version
    : undefined,
)
const manageableOrbits = computed(() =>
  orbitsStore.orbitsList.filter(
    (orbit) =>
      orbit.organization_id === props.organizationId &&
      (organizationAdmin.value || orbit.role === OrbitRoleEnum.admin),
  ),
)
const breadcrumbs = computed(() => [
  { label: store.currentOrganization?.name ?? '', route: `/organization/${props.organizationId}` },
  { label: agent.value?.name ?? '', route: undefined },
])
// An extension that adds setup actions takes over re-pairing from the Pairing row.
const setupActions = !!inject(outletRegistryKey, new Map()).get('agent-profile-setup-actions')
  ?.length
const rePair = computed(() =>
  can('pair') && active.value ? () => (action.value = 're-pair-confirm') : undefined,
)

function closeDialog(): void {
  action.value = null
  pairingKey.value = null
}

function updated(result: OrganizationAgent): void {
  agent.value = result
  closeDialog()
}

function rePaired(response: AgentPairingResponse): void {
  agent.value = response.agent
  pairingKey.value = response.pairing_key
  action.value = 're-pair'
}

watch(requestableVersion, () => {
  if (action.value === 'update-client') closeDialog()
})

const actionPermissions: Record<AgentProfileAction, AgentPermission> = {
  edit: 'edit',
  're-pair-confirm': 'pair',
  're-pair': 'pair',
  'continue-pairing': 'pair',
  'update-client': 'update_client',
  retire: 'retire',
  delete: 'delete',
}

watch([permissions, () => agent.value?.status], () => {
  if (
    (['role', 'skills', 'secrets'].includes(tab.value) && !can('role')) ||
    (tab.value === 'memory' && !can('memory')) ||
    (tab.value === 'orbits' && !permissions.value.length)
  )
    tab.value = 'overview'
  if (!action.value) return
  const pairing = action.value === 're-pair' || action.value === 'continue-pairing'
  const canAct =
    can(actionPermissions[action.value]) &&
    (action.value === 'delete' || (pairing ? agent.value?.status === 'not_paired' : active.value))
  if (!canAct) closeDialog()
})

watch(
  [() => props.organizationId, () => props.agentId],
  async ([organizationId, agentId], _, onCleanup) => {
    let current = true
    let timer: ReturnType<typeof setTimeout>
    onCleanup(() => {
      current = false
      clearTimeout(timer)
    })
    agent.value = null
    tab.value = 'overview'
    closeDialog()
    error.value = ''
    try {
      await store.getAvailableOrganizations()
      if (!current) return
      if (!store.availableOrganizations.some((org) => org.id === organizationId)) {
        error.value = 'Organization not found'
        return
      }
      if (store.currentOrganization?.id !== organizationId)
        await store.switchOrganization(organizationId)
    } catch (cause) {
      if (current) error.value = getErrorMessage(cause, 'Could not load organization')
      return
    }
    async function refresh(refreshPermissions = true): Promise<void> {
      const previous = agent.value
      try {
        const [result] = await Promise.all([
          api.agents.get(organizationId, agentId),
          refreshPermissions && store.getAvailableOrganizations(),
        ])
        if (!current || agent.value !== previous) return
        agent.value = result
        error.value = ''
      } catch (cause) {
        if (current && agent.value === previous) {
          error.value = getErrorMessage(cause, 'Could not load agent')
          if (isAxiosError(cause) && [401, 403, 404].includes(cause.response?.status ?? 0)) {
            agent.value = null
            closeDialog()
          }
        }
      } finally {
        if (current) timer = setTimeout(refresh, 10_000)
      }
    }
    if (current) await refresh(false)
  },
  { immediate: true },
)
</script>

<style scoped>
.agent-page {
  padding-top: 18px;
}
.identity,
.inline {
  display: flex;
  align-items: center;
  gap: 8px;
}
.identity {
  gap: 12px;
  margin: 12px 0 20px;
  flex-wrap: wrap;
}
.identity h1 {
  font-size: 18px;
  font-weight: 500;
  overflow-wrap: anywhere;
}
.views :deep(.panel) {
  padding: 24px 0 44px;
  background: transparent;
}
.setup-heading {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  margin-bottom: 12px;
}
.setup-heading h2 {
  font-size: 20px;
  font-weight: 500;
}
.details {
  margin: 0;
  padding: 20px;
  display: grid;
  grid-template-columns: 100px minmax(0, 1fr);
  align-items: start;
  gap: 12px 24px;
  background: var(--p-card-background);
  border: 1px solid var(--p-content-border-color);
  border-radius: 8px;
  box-shadow: var(--card-shadow);
  font-size: 14px;
}
.details dt,
.muted,
.danger-row p {
  color: var(--p-text-muted-color);
}
.details dd {
  margin: 0;
  overflow-wrap: anywhere;
}
.inline {
  flex-wrap: wrap;
}
.inline .lui-button {
  margin-block: -6px;
}
.inline .first {
  margin-left: -12px;
}
.update-error {
  margin-top: 8px;
}
.danger-zone {
  padding-top: 68px;
}
.danger-zone h2 {
  font-size: 16px;
  font-weight: 500;
  margin-bottom: 12px;
}
.danger-box {
  background: var(--p-content-background);
  border: 1px solid var(--p-button-outlined-warn-border-color);
  border-radius: 8px;
}
.danger-row {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 16px;
  padding: 16px 20px;
}
.danger-row + .danger-row {
  border-top: 1px solid var(--p-content-border-color);
}
.danger-row > div {
  min-width: 0;
  overflow-wrap: anywhere;
}
.danger-row .lui-button {
  flex-shrink: 0;
}
.danger-row h3 {
  font-weight: 500;
  font-size: inherit;
}
</style>
