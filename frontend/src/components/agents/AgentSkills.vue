<template>
  <p v-if="!declared" class="muted">The client of {{ agent.name }} does not support skills.</p>
  <div v-else-if="loadError" role="alert">
    {{ loadError }}
    <Button label="Retry" text @click="load" />
  </div>
  <UiPageLoader v-else-if="skills === null" />
  <template v-else>
    <div class="toolbar">
      <h2>Organization skills ({{ skills.length }})</h2>
      <span v-if="!organizationAdmin && active" class="muted">Set by organization admins</span>
      <Button v-else-if="manageable" severity="secondary" @click="adding = true">
        Add skill <Plus :size="14" />
      </Button>
    </div>
    <div class="simple-table" role="table" aria-label="Organization skills">
      <div class="simple-table__header" role="rowgroup">
        <div class="simple-table__row" role="row">
          <div role="columnheader">Name</div>
          <div role="columnheader">Version</div>
          <div role="columnheader">Added</div>
          <div role="columnheader" aria-label="Actions"></div>
        </div>
      </div>
      <div class="simple-table__rows" role="rowgroup">
        <div v-if="!skills.length" class="simple-table__placeholder" role="row">
          <span role="cell">{{ active ? 'No skills yet.' : 'No skills.' }}</span>
        </div>
        <div v-for="skill in skills" :key="skill.skill_id" class="simple-table__row" role="row">
          <div role="cell" class="name">
            <RouterLink v-if="organizationAdmin && skill.version_id" :to="versionRoute(skill)">
              {{ skill.name }}
            </RouterLink>
            <span v-else>{{ skill.name }}</span>
          </div>
          <div role="cell">
            <SkillVersionLabel :follows="skill.stage_name" :version="skill.version" />
          </div>
          <div role="cell">{{ new Date(skill.created_at).toLocaleDateString() }}</div>
          <div role="cell" class="actions">
            <template v-if="manageable">
              <Button
                v-tooltip.top="'Skill version'"
                severity="secondary"
                text
                aria-label="Skill version"
                @click="editing = skill"
              >
                <template #icon><Bolt :size="14" /></template>
              </Button>
              <Button
                v-tooltip.top="`Remove from ${agent.name}`"
                severity="secondary"
                text
                :aria-label="`Remove from ${agent.name}`"
                @click="confirmRemove(skill)"
              >
                <template #icon><X :size="14" /></template>
              </Button>
            </template>
          </div>
        </div>
      </div>
    </div>
  </template>
  <AssignSkillsDialog
    v-if="adding"
    :agent="agent"
    :given="skills?.map((skill) => skill.skill_id) ?? []"
    @close="adding = false"
    @added="onChanged"
  />
  <AgentSkillVersionDialog
    v-if="editing"
    :agent="agent"
    :agent-skill="editing"
    @close="editing = null"
    @saved="onChanged"
  />
</template>

<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { Button, useConfirm, useToast } from 'primevue'
import { Bolt, Plus, X } from '@lucide/vue'
import { api } from '@/lib/api'
import type { OrganizationAgent } from '@/lib/api/agents/interfaces'
import type { AgentSkill } from '@/lib/api/organization-skills/interfaces'
import { simpleErrorToast } from '@/lib/primevue/data/toasts'
import { getErrorMessage } from '@/helpers/helpers'
import UiPageLoader from '@/components/ui/UiPageLoader.vue'
import SkillVersionLabel from '@/components/skills/SkillVersionLabel.vue'
import AssignSkillsDialog from './AssignSkillsDialog.vue'
import AgentSkillVersionDialog from './AgentSkillVersionDialog.vue'

const props = defineProps<{
  agent: OrganizationAgent
  /** May give, change and take away the organization's skills. */
  organizationAdmin: boolean
}>()

const confirm = useConfirm()
const toast = useToast()
const skills = ref<AgentSkill[] | null>(null)
const loadError = ref('')
const adding = ref(false)
const editing = ref<AgentSkill | null>(null)
const declared = computed(() => props.agent.capabilities.skills?.version === 1)
const active = computed(() => props.agent.status === 'online' || props.agent.status === 'offline')
const manageable = computed(() => props.organizationAdmin && active.value)

function versionRoute(skill: AgentSkill) {
  return {
    name: 'organization-skill-version',
    params: {
      organizationId: props.agent.organization_id,
      skillId: skill.skill_id,
      versionId: skill.version_id,
    },
  }
}

async function load(): Promise<void> {
  if (!declared.value) return
  try {
    skills.value = await api.organizationSkills.listAgentSkills(
      props.agent.organization_id,
      props.agent.id,
    )
    loadError.value = ''
  } catch (error) {
    loadError.value = getErrorMessage(error, 'Could not load skills')
  }
}

async function onChanged(): Promise<void> {
  adding.value = false
  editing.value = null
  await load()
}

function confirmRemove(skill: AgentSkill): void {
  confirm.require({
    header: `Remove ${skill.name} from ${props.agent.name}?`,
    message: `${props.agent.name} no longer gets ${skill.name}.`,
    rejectProps: { label: 'Cancel' },
    acceptProps: { label: 'Remove', severity: 'warn', outlined: true },
    accept: async () => {
      try {
        await api.organizationSkills.takeAgentSkill(
          props.agent.organization_id,
          props.agent.id,
          skill.skill_id,
        )
      } catch (error) {
        toast.add(simpleErrorToast(getErrorMessage(error, 'Could not remove the skill')))
      }
      await load()
    },
  })
}

onMounted(load)
</script>

<style scoped>
.toolbar {
  display: flex;
  flex-wrap: wrap;
  gap: 8px 24px;
  align-items: center;
  justify-content: space-between;
  margin-bottom: 12px;
  min-height: 38px;
}
.toolbar h2 {
  font-size: 20px;
  font-weight: 500;
}
.muted {
  font-size: 14px;
  color: var(--p-text-muted-color);
}
.simple-table__row {
  grid-template-columns: minmax(0, 1fr) 180px 120px 70px;
}
.name {
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.name a {
  color: var(--p-primary-color);
  text-decoration: none;
}
.actions {
  display: flex;
  justify-content: flex-end;
}
@media (max-width: 600px) {
  .simple-table__row {
    grid-template-columns: minmax(0, 1fr) auto auto 70px;
    gap: 8px;
  }
}
</style>
