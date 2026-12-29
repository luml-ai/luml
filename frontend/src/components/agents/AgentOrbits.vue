<template>
  <div v-if="loadError" role="alert">
    {{ loadError }}
    <LuiButton label="Retry" variant="text" @click="loadMemberships" />
  </div>
  <UiPageLoader v-else-if="memberships === null" />
  <template v-else>
    <div class="toolbar">
      <h2>Orbits ({{ visibleMemberships.length }})</h2>
      <span v-if="agent.level === 'orbit' && agent.status !== 'retired'" class="muted">
        {{ agent.name }} belongs to this orbit and cannot be added to others.
      </span>
      <LuiButton
        v-else-if="manageable"
        severity="secondary"
        :disabled="saving"
        @click="adding = true"
      >
        Add to orbit <Plus :size="14" />
      </LuiButton>
    </div>
    <div class="simple-table" role="table" aria-label="Agent orbits">
      <div class="simple-table__header" role="rowgroup">
        <div class="simple-table__row" role="row">
          <div role="columnheader">Orbit</div>
          <div role="columnheader">Added</div>
          <div role="columnheader" aria-label="Actions"></div>
        </div>
      </div>
      <div class="simple-table__rows" role="rowgroup">
        <div v-if="!visibleMemberships.length" class="simple-table__placeholder" role="row">
          <span role="cell">
            {{ agent.status === 'retired' ? 'Not in any orbit.' : 'Not in any orbit yet.' }}
          </span>
        </div>
        <div
          v-for="orbit in visibleMemberships"
          :key="orbit.id"
          class="simple-table__row"
          role="row"
        >
          <div role="cell" class="name" :title="orbit.name">{{ orbit.name }}</div>
          <div role="cell">{{ new Date(orbit.added_at).toLocaleDateString() }}</div>
          <div role="cell">
            <LuiButton
              v-if="manageable"
              severity="secondary"
              variant="text"
              aria-label="Remove from orbit"
              title="Remove from orbit"
              :disabled="saving"
              @click="removing = orbit"
            >
              <template #icon><X :size="14" /></template>
            </LuiButton>
          </div>
        </div>
      </div>
    </div>
  </template>
  <LuiDialog
    v-if="adding"
    :visible="true"
    header="Add to orbit"
    :closable="!saving"
    style="width: min(500px, calc(100vw - 32px)); --p-dialog-header-padding: 28px"
    @update:visible="closeDialog"
  >
    <form class="add-form" @submit.prevent="save">
      <label id="orbit-label" for="agent-orbit-select">Orbits</label>
      <LuiSelect
        multiple
        v-if="options.length"
        id="agent-orbit-select"
        aria-labelledby="orbit-label"
        v-model="selected"
        :options="options.map((item) => ({ label: item.name, value: item.id }))"
        placeholder="Select orbits"
        searchable
        fluid
        :disabled="saving"
      />
      <p v-else>
        No orbits to add.
        <RouterLink
          v-if="organizationAdmin"
          :to="{ name: 'organization-orbits', params: { id: agent.organization_id } }"
          >Open Orbits</RouterLink
        >
      </p>
      <p v-if="saveError" role="alert">{{ saveError }}</p>
      <LuiButton
        label="Add"
        type="submit"
        fluid
        rounded
        :loading="saving"
        :disabled="!canSubmit || saving"
      />
    </form>
  </LuiDialog>
  <LuiDialog
    v-if="removing"
    :visible="true"
    :header="`Remove ${agent.name} from ${removing.name}?`"
    :closable="!saving"
    :style="{ width: 'min(348px, calc(100vw - 32px))' }"
    @update:visible="closeDialog"
  >
    <p>{{ agent.name }} can no longer be assigned tasks in {{ removing.name }}.</p>
    <p v-if="saveError" role="alert">{{ saveError }}</p>
    <template #footer>
      <LuiButton label="Cancel" :disabled="saving" @click="closeDialog" />
      <LuiButton
        label="Remove"
        severity="warn"
        variant="outlined"
        :loading="saving"
        :disabled="!canSubmit || saving"
        @click="save"
      />
    </template>
  </LuiDialog>
</template>

<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref } from 'vue'
import { LuiButton, LuiDialog, LuiSelect } from '@luml/lui'
import { Plus, X } from '@lucide/vue'
import { api } from '@/lib/api'
import type { Orbit } from '@/lib/api/api.interfaces'
import type { AgentOrbit, OrganizationAgent } from '@/lib/api/agents/interfaces'
import { getErrorMessage } from '@/helpers/helpers'
import UiPageLoader from '@/components/ui/UiPageLoader.vue'

const props = defineProps<{
  agent: OrganizationAgent
  manageableOrbits: Pick<Orbit, 'id' | 'name'>[]
  organizationAdmin: boolean
}>()
const memberships = ref<AgentOrbit[] | null>(null)
const adding = ref(false)
const removing = ref<AgentOrbit | null>(null)
const selected = ref<string[]>([])
const saving = ref(false)
const loadError = ref('')
const saveError = ref('')
let mounted = true
const active = computed(() => props.agent.status === 'online' || props.agent.status === 'offline')
const manageable = computed(
  () => active.value && props.agent.level !== 'orbit' && props.agent.permissions.includes('orbits'),
)
const manageableIds = computed(() => new Set(props.manageableOrbits.map((orbit) => orbit.id)))
const visibleMemberships = computed(() =>
  (memberships.value ?? []).filter(
    (orbit) => props.organizationAdmin || manageableIds.value.has(orbit.id),
  ),
)
const options = computed(() => {
  const joined = new Set(visibleMemberships.value.map((orbit) => orbit.id))
  return props.manageableOrbits.filter((orbit) => !joined.has(orbit.id))
})
const canSubmit = computed(() => {
  if (!manageable.value || !memberships.value || loadError.value) return false
  if (removing.value)
    return visibleMemberships.value.some((orbit) => orbit.id === removing.value?.id)
  return (
    selected.value.length > 0 &&
    selected.value.every((id) => options.value.some((orbit) => orbit.id === id))
  )
})

async function loadMemberships(): Promise<void> {
  try {
    memberships.value = await api.agents.listOrbits(props.agent.organization_id, props.agent.id)
    selected.value = selected.value.filter((id) => options.value.some((orbit) => orbit.id === id))
    loadError.value = ''
  } catch (error) {
    loadError.value = getErrorMessage(error, 'Could not load agent orbits')
  }
}

function closeDialog(): void {
  adding.value = false
  removing.value = null
  selected.value = []
  saveError.value = ''
}

async function save(): Promise<void> {
  if (saving.value || !canSubmit.value) return
  const { organization_id, id } = props.agent
  saving.value = true
  saveError.value = ''
  try {
    if (removing.value) {
      await api.agents.removeFromOrbit(organization_id, id, removing.value.id)
    } else {
      for (const orbitId of [...selected.value]) {
        if (!mounted || !canSubmit.value) break
        await api.agents.addToOrbit(organization_id, id, orbitId)
        selected.value = selected.value.filter((selectedId) => selectedId !== orbitId)
      }
    }
    closeDialog()
  } catch (error) {
    saveError.value = getErrorMessage(error, 'Could not change agent orbit membership')
  } finally {
    if (mounted) await loadMemberships()
    saving.value = false
  }
}

onMounted(loadMemberships)
onBeforeUnmount(() => {
  mounted = false
})
</script>

<style scoped>
.toolbar {
  display: flex;
  flex-wrap: wrap;
  gap: 8px 24px;
  align-items: center;
  justify-content: space-between;
  margin-bottom: 12px;
}
.muted {
  font-size: 14px;
  color: var(--p-text-muted-color);
}
.toolbar h2 {
  font-size: 20px;
  font-weight: 500;
}
.simple-table__row {
  grid-template-columns: minmax(0, 1fr) 120px 35px;
}
.name {
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.add-form {
  display: flex;
  flex-direction: column;
  gap: 7px;
}
.add-form label {
  font-weight: 500;
}
.add-form .lui-button {
  margin-top: 21px;
}
@media (max-width: 600px) {
  .simple-table__row {
    grid-template-columns: minmax(0, 1fr) auto 35px;
    gap: 8px;
  }
}
</style>
