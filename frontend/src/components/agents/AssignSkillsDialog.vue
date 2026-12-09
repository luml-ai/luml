<template>
  <Dialog
    :visible="true"
    header="Add skills"
    modal
    :draggable="false"
    :closable="!saving"
    :pt="dialogPt"
    @update:visible="emit('close')"
  >
    <UiPageLoader v-if="skills === null && !loadError" />
    <p v-else-if="loadError" role="alert">{{ loadError }}</p>
    <form v-else class="form" @submit.prevent="save">
      <div class="field">
        <label id="assign-skills-label" for="assign-skills">Skills of the organization</label>
        <MultiSelect
          v-if="options.length"
          v-model="selectedIds"
          input-id="assign-skills"
          aria-labelledby="assign-skills-label"
          :options="options"
          option-label="name"
          option-value="id"
          placeholder="Select skills"
          filter
          fluid
          :disabled="saving"
        />
        <p v-else class="empty">
          <span>{{
            skills?.length ? 'No skills to add.' : 'No skills in the organization yet.'
          }}</span>
          <RouterLink
            :to="{ name: 'organization-skills', params: { id: agent.organization_id } }"
            class="empty-link"
            >Open Skills</RouterLink
          >
        </p>
      </div>
      <div v-if="selectedSkills.length" class="field">
        <span>Versions</span>
        <div v-for="skill in selectedSkills" :key="skill.id" class="version-row">
          <span class="version-name">{{ skill.name }}</span>
          <SkillVersionSelect
            :model-value="choices[skill.id] ?? null"
            :versions="versions[skill.id] ?? []"
            :stages="skill.stages"
            :aria-label="`Version of ${skill.name}`"
            :disabled="!versions[skill.id]"
            class="version-select"
            @update:model-value="choices[skill.id] = $event"
          />
        </div>
      </div>
      <p v-if="saveError" role="alert">{{ saveError }}</p>
      <Button
        label="Add"
        type="submit"
        fluid
        rounded
        :loading="saving"
        :disabled="!canSubmit || saving"
      />
    </form>
  </Dialog>
</template>

<script setup lang="ts">
import { computed, onMounted, reactive, ref, watch } from 'vue'
import { Button, Dialog, MultiSelect, type DialogPassThroughOptions } from 'primevue'
import { api } from '@/lib/api'
import type { OrganizationAgent } from '@/lib/api/agents/interfaces'
import type { Skill, SkillVersion } from '@/lib/api/organization-skills/interfaces'
import { choicePayload, defaultChoice, type ChoiceKey } from '@/lib/skills/skill-versions'
import { getErrorMessage } from '@/helpers/helpers'
import UiPageLoader from '@/components/ui/UiPageLoader.vue'
import SkillVersionSelect from '@/components/skills/SkillVersionSelect.vue'

const props = defineProps<{ agent: OrganizationAgent; given: string[] }>()
const emit = defineEmits<{ close: []; added: [] }>()

const dialogPt: DialogPassThroughOptions = {
  root: { style: 'width: min(500px, calc(100vw - 32px))' },
  header: { style: 'padding: 28px; text-transform: uppercase' },
  content: { style: 'padding: 0 28px 28px' },
}

const skills = ref<Skill[] | null>(null)
const loadError = ref('')
const saveError = ref('')
const saving = ref(false)
const selectedIds = ref<string[]>([])
const versions = reactive<Record<string, SkillVersion[]>>({})
const choices = reactive<Record<string, ChoiceKey | null>>({})

// A skill without an uploaded version has nothing to give yet.
const options = computed(() =>
  (skills.value ?? []).filter(
    (skill) => !props.given.includes(skill.id) && skill.latest_version != null,
  ),
)
const selectedSkills = computed(() =>
  options.value.filter((skill) => selectedIds.value.includes(skill.id)),
)
const canSubmit = computed(
  () => selectedSkills.value.length > 0 && selectedSkills.value.every((skill) => choices[skill.id]),
)

watch(selectedIds, async (ids) => {
  for (const id of ids) {
    if (versions[id]) continue
    const skill = options.value.find((item) => item.id === id)
    if (!skill) continue
    try {
      const loaded = await api.organizationSkills.listVersions(
        { organizationId: props.agent.organization_id },
        id,
      )
      versions[id] = loaded
      choices[id] ??= defaultChoice(loaded, skill.stages)
    } catch (error) {
      saveError.value = getErrorMessage(error, 'Could not load the versions')
    }
  }
})

async function save(): Promise<void> {
  if (!canSubmit.value || saving.value) return
  saving.value = true
  saveError.value = ''
  try {
    await api.organizationSkills.giveAgentSkills(
      props.agent.organization_id,
      props.agent.id,
      selectedSkills.value.flatMap((skill) => {
        const choice = choices[skill.id]
        return choice ? [{ skill_id: skill.id, ...choicePayload(choice) }] : []
      }),
    )
    emit('added')
  } catch (error) {
    saveError.value = getErrorMessage(error, 'Could not add the skills')
  } finally {
    saving.value = false
  }
}

onMounted(async () => {
  try {
    skills.value = await api.organizationSkills.list(props.agent.organization_id)
  } catch (error) {
    loadError.value = getErrorMessage(error, 'Could not load skills')
  }
})
</script>

<style scoped>
.form {
  display: flex;
  flex-direction: column;
}
.field {
  display: flex;
  flex-direction: column;
  gap: 7px;
  margin-bottom: 28px;
}
.field label,
.field > span {
  font-weight: 500;
}
.empty {
  display: flex;
  gap: 8px;
  flex-wrap: wrap;
  font-size: 14px;
  color: var(--p-text-muted-color);
}
.empty-link {
  color: var(--p-primary-color);
  text-decoration: none;
}
.version-row {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
}
.version-name {
  min-width: 0;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.version-select {
  flex: 0 0 216px;
  width: 216px;
}
</style>
