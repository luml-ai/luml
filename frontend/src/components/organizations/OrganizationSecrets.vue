<template>
  <div v-if="loadError" role="alert">
    {{ loadError }}
    <LuiButton label="Retry" variant="text" @click="load" />
  </div>
  <UiPageLoader v-else-if="secrets === null" />
  <div v-else-if="!secrets.length" class="welcome">
    <Lock :size="35" color="var(--p-primary-color)" />
    <h3 class="welcome-label">No secrets yet</h3>
    <div class="welcome-action">
      <LuiButton @click="creating = true">Create secret <Plus :size="14" /></LuiButton>
    </div>
  </div>
  <div v-else>
    <div class="header">
      <h3 class="label">Secrets ({{ secrets.length }})</h3>
      <LuiButton severity="secondary" @click="creating = true">
        <span>Create secret</span>
        <Plus :size="14" />
      </LuiButton>
    </div>
    <!-- No column shows a value: it is never sent back once saved. -->
    <div class="simple-table" role="table" aria-label="Secrets">
      <div class="simple-table__header" role="rowgroup">
        <div class="simple-table__row" role="row">
          <div role="columnheader">Name</div>
          <div role="columnheader">Tags</div>
          <div role="columnheader">Agents</div>
          <div role="columnheader">Updated</div>
          <div role="columnheader" aria-label="Actions"></div>
        </div>
      </div>
      <div class="simple-table__rows" role="rowgroup">
        <div v-for="secret in secrets" :key="secret.id" class="simple-table__row" role="row">
          <div role="cell" class="text">{{ secret.name }}</div>
          <div role="cell" class="tags">
            <LuiTag v-for="tag in secret.tags" :key="tag" class="tag">{{ tag }}</LuiTag>
          </div>
          <div role="cell" class="agents">
            <AgentList
              :agents="secret.agents.map((agent) => listedSecretAgent(agent, agents))"
              :link-to="profileLink"
              :width="240"
            />
          </div>
          <div role="cell" class="text">{{ new Date(secret.updated_at).toLocaleDateString() }}</div>
          <div role="cell" class="actions">
            <LuiButton
              v-tooltip.top="'Secret settings'"
              severity="secondary"
              variant="text"
              :aria-label="`Settings of ${secret.name}`"
              @click="settings = secret"
            >
              <template #icon><Bolt :size="14" /></template>
            </LuiButton>
          </div>
        </div>
      </div>
    </div>
  </div>
  <CreateSecretDialog
    v-if="creating"
    :organization-id="organizationId"
    :agents="agents"
    :known-tags="knownTags"
    @close="creating = false"
    @created="onCreated"
  />
  <SecretSettingsDialog
    v-if="settings"
    :organization-id="organizationId"
    :secret="settings"
    :agents="agents"
    :known-tags="knownTags"
    @close="settings = null"
    @saved="onSaved"
    @deleted="onDeleted"
  />
</template>

<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { LuiButton, LuiTag } from '@luml/lui'
import { Bolt, Lock, Plus } from '@lucide/vue'
import { api } from '@/lib/api'
import type { ListedAgent, OrganizationAgent } from '@/lib/api/agents/interfaces'
import type { OrganizationSecret, OwnSecret } from '@/lib/api/agent-secrets/interfaces'
import { listedSecretAgent } from '@/lib/agent-secrets/secrets'
import { useOrganizationStore } from '@/stores/organization'
import { getErrorMessage } from '@/helpers/helpers'
import UiPageLoader from '@/components/ui/UiPageLoader.vue'
import AgentList from '@/components/agents/AgentList.vue'
import CreateSecretDialog from '@/components/agent-secrets/CreateSecretDialog.vue'
import SecretSettingsDialog from '@/components/agent-secrets/SecretSettingsDialog.vue'

const organizationStore = useOrganizationStore()
const organizationId = computed(() => organizationStore.currentOrganization?.id ?? '')
const secrets = ref<OrganizationSecret[] | null>(null)
const agents = ref<OrganizationAgent[]>([])
const loadError = ref('')
const creating = ref(false)
const settings = ref<OrganizationSecret | null>(null)

const knownTags = computed(() => [...new Set((secrets.value ?? []).flatMap((s) => s.tags))])

function profileLink(agent: ListedAgent): string {
  return `/organization/${organizationId.value}/agent/${agent.id}`
}

async function load(): Promise<void> {
  loadError.value = ''
  try {
    const [secretList, agentList] = await Promise.all([
      api.agentSecrets.list(organizationId.value),
      api.agents.list(organizationId.value),
    ])
    secrets.value = secretList
    agents.value = agentList
  } catch (error) {
    loadError.value = getErrorMessage(error, 'Could not load secrets')
  }
}

async function onCreated(): Promise<void> {
  creating.value = false
  await load()
}

function onSaved(secret: OrganizationSecret | OwnSecret): void {
  settings.value = null
  if (!('agents' in secret)) return
  secrets.value = (secrets.value ?? []).map((item) => (item.id === secret.id ? secret : item))
}

function onDeleted(): void {
  const id = settings.value?.id
  settings.value = null
  secrets.value = (secrets.value ?? []).filter((item) => item.id !== id)
}

onMounted(load)
</script>

<style scoped>
.header {
  display: flex;
  justify-content: space-between;
  align-items: center;
  margin-bottom: 12px;
}
.label {
  font-size: 20px;
  font-weight: 500;
}
.simple-table__row {
  grid-template-columns: minmax(0, 1fr) minmax(0, 1fr) minmax(0, 1fr) 120px 40px;
}
.text {
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}
.tags {
  display: flex;
  gap: 8px;
  overflow: hidden;
}
.tag {
  font-size: 12px;
  font-weight: 400;
}
.agents {
  min-width: 0;
}
.actions {
  display: flex;
  justify-content: flex-end;
}
.welcome {
  display: flex;
  flex-direction: column;
  justify-content: center;
  align-items: center;
  text-align: center;
  gap: 8px;
  padding: 36px 20px;
  border-radius: 8px;
  box-shadow: var(--card-shadow);
  border: 1px solid var(--p-content-border-color);
  background-color: var(--p-card-background);
}
.welcome-label {
  font-weight: 500;
}
.welcome-action {
  margin-top: 16px;
}
@media (max-width: 768px) {
  .simple-table__row {
    grid-template-columns: minmax(0, 1fr) minmax(0, 1fr) 90px 40px;
    gap: 12px;
  }
  .simple-table__row > :nth-child(2) {
    display: none;
  }
}
</style>
