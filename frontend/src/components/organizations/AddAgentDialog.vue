<template>
  <Dialog
    :visible="true"
    :header="agent ? 'Edit agent' : 'Add agent'"
    modal
    :draggable="false"
    :pt="dialogPt"
    :closable="!saving"
    :close-on-escape="!saving"
    @update:visible="emit('close')"
  >
    <form class="form" @submit.prevent="submit">
      <label for="agent-name">Name <span>*</span></label>
      <InputText
        id="agent-name"
        v-model="name"
        placeholder="Name your agent"
        required
        maxlength="100"
      />
      <fieldset>
        <legend>Avatar</legend>
        <div class="avatars">
          <button
            v-for="option in AGENT_CHARACTERS"
            :key="option"
            type="button"
            class="avatar"
            :aria-label="option"
            :aria-pressed="character === option"
            @click="character = option"
          >
            <AgentAvatar :agent="option" :color="color" :size="72" />
          </button>
        </div>
      </fieldset>
      <fieldset>
        <legend>Color</legend>
        <div class="segments">
          <button
            v-for="option in AGENT_COLORS"
            :key="option"
            type="button"
            :aria-pressed="color === option"
            @click="color = option"
          >
            {{ option }}
          </button>
        </div>
      </fieldset>
      <template v-if="!agent">
        <fieldset>
          <legend>Level <span>*</span></legend>
          <div class="segments">
            <button
              v-for="option in AGENT_LEVELS"
              :key="option"
              type="button"
              :aria-pressed="level === option"
              @click="level = option"
            >
              {{ AGENT_LEVEL_LABELS[option] }}
            </button>
          </div>
          <p class="level-hint">{{ LEVEL_HINTS[level] }}</p>
        </fieldset>
        <template v-if="level === 'orbit'">
          <label id="agent-orbit-label" for="agent-orbit">Orbit <span>*</span></label>
          <Select
            input-id="agent-orbit"
            aria-labelledby="agent-orbit-label"
            v-model="orbitId"
            :options="orbits"
            option-label="name"
            option-value="id"
            placeholder="Select an orbit"
            aria-required="true"
          />
        </template>
        <template v-else-if="level === 'personal'">
          <label id="agent-user-label" for="agent-user">User <span>*</span></label>
          <Select
            input-id="agent-user"
            aria-labelledby="agent-user-label"
            v-model="userId"
            :options="users"
            option-label="name"
            option-value="id"
            placeholder="Select a user"
            aria-required="true"
          />
        </template>
      </template>
      <label id="agent-bucket-label" for="agent-bucket"
        >Bucket for memory checkpoints <span>*</span></label
      >
      <Select
        v-if="!agent"
        input-id="agent-bucket"
        aria-labelledby="agent-bucket-label"
        v-model="bucketId"
        :options="buckets"
        option-label="bucket_name"
        option-value="id"
        placeholder="Select a bucket"
        aria-required="true"
      />
      <InputText
        v-else
        id="agent-bucket"
        :model-value="
          agent.bucket_secret_id ? (bucketName ?? agent.bucket_secret_id) : 'Unavailable'
        "
        disabled
      />
      <p class="hint">Can't be changed later.</p>
      <Button
        type="submit"
        :label="agent ? 'Save changes' : 'Create'"
        rounded
        :disabled="!valid || saving"
        :loading="saving"
      />
    </form>
  </Dialog>
</template>

<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { Button, Dialog, InputText, Select } from 'primevue'
import AgentAvatar from '@/components/agents/AgentAvatar.vue'
import { api } from '@/lib/api'
import type { BucketSecret } from '@/lib/api/bucket-secrets/interfaces'
import type { CreateAgentPayload, UpdateAgentPayload } from '@/lib/api/agents'
import {
  AGENT_CHARACTERS,
  AGENT_COLORS,
  AGENT_LEVEL_LABELS,
  AGENT_LEVELS,
  type AgentCharacter,
  type AgentColor,
  type AgentLevelValue,
  type OrganizationAgent,
} from '@/lib/api/agents/interfaces'

interface OwnerOption {
  id: string
  name: string
}

const props = withDefaults(
  defineProps<{
    buckets?: BucketSecret[]
    orbits?: OwnerOption[]
    users?: OwnerOption[]
    agent?: OrganizationAgent
    saving: boolean
    disabled?: boolean
  }>(),
  { buckets: () => [], orbits: () => [], users: () => [] },
)
const emit = defineEmits<{
  close: []
  create: [payload: CreateAgentPayload]
  save: [payload: UpdateAgentPayload]
}>()
const original = props.agent
const name = ref(original?.name ?? '')
const bucketId = ref<string | null>(null)
const bucketName = ref<string | null>(null)
const character = ref<AgentCharacter>(original?.character ?? 'lumen')
const color = ref<AgentColor>(original?.color ?? 'gold')
const level = ref<AgentLevelValue>('organization')
const orbitId = ref<string | null>(null)
const userId = ref<string | null>(null)
const LEVEL_HINTS: Record<AgentLevelValue, string> = {
  organization: 'Configured by organization admins. Works in the orbits it is added to.',
  orbit: 'Belongs to one orbit. Its admins can configure it too.',
  personal: 'Belongs to one user, who configures it and supervises all its tasks.',
}
const ownerChosen = computed(() => {
  if (level.value === 'orbit') return props.orbits.some((orbit) => orbit.id === orbitId.value)
  if (level.value === 'personal') return props.users.some((user) => user.id === userId.value)
  return true
})
const changes = computed<UpdateAgentPayload>(() => {
  const patch: UpdateAgentPayload = {}
  if (name.value.trim() !== original?.name) patch.name = name.value.trim()
  if (character.value !== original?.character) patch.character = character.value
  if (color.value !== original?.color) patch.color = color.value
  return patch
})
const valid = computed(() => {
  if (props.disabled || !name.value.trim()) return false
  if (original) return Object.keys(changes.value).length > 0
  return ownerChosen.value && props.buckets.some((bucket) => bucket.id === bucketId.value)
})
const dialogPt = {
  root: { style: 'width: min(500px, calc(100vw - 32px))' },
  header: { style: 'padding: 28px; text-transform: uppercase' },
  content: { style: 'padding: 0 28px 28px' },
}

onMounted(async () => {
  const agent = props.agent
  // Bucket secrets are for organization admins only; everyone with `edit` also has `memory`.
  if (!agent?.bucket_secret_id || !agent.permissions.includes('memory')) return
  try {
    bucketName.value = (await api.agents.getMemory(agent.organization_id, agent.id)).bucket
  } catch {
    bucketName.value = null
  }
})

function submit(): void {
  if (!valid.value || props.saving) return
  if (original) emit('save', changes.value)
  else if (bucketId.value)
    emit('create', {
      name: name.value.trim(),
      character: character.value,
      color: color.value,
      bucket_secret_id: bucketId.value,
      level: level.value,
      ...(level.value === 'orbit' && orbitId.value && { orbit_id: orbitId.value }),
      ...(level.value === 'personal' && userId.value && { user_id: userId.value }),
    })
}
</script>

<style scoped>
.form {
  display: flex;
  flex-direction: column;
}
fieldset {
  margin: 12px 0 0;
  padding: 0;
  border: 0;
}
legend,
label {
  margin-bottom: 6px;
}
label:not(:first-child) {
  margin-top: 12px;
}
label span,
legend span {
  color: var(--p-red-500);
}
.avatars {
  display: grid;
  grid-template-columns: repeat(2, 1fr);
  gap: 8px;
}
.avatar {
  display: grid;
  place-items: center;
  padding: 10px;
  height: 96px;
  border: 1px solid transparent;
  border-radius: 8px;
}
.avatar[aria-pressed='true'] {
  border-color: var(--p-primary-color);
}
.segments {
  display: flex;
  gap: 4px;
  padding: 4px;
  border-radius: 8px;
  background: var(--p-selectbutton-background, var(--p-content-hover-background));
}
.segments button {
  flex: 1;
  padding: 4px;
  border-radius: 6px;
  text-transform: capitalize;
  color: var(--p-text-muted-color);
}
.segments button[aria-pressed='true'] {
  background: var(--p-card-background);
  color: var(--p-text-color);
  box-shadow: var(--card-shadow);
}
.level-hint {
  font-size: 12px;
  color: var(--p-text-muted-color);
  margin-top: 7px;
}
.hint {
  font-size: 12px;
  color: var(--p-text-muted-color);
  margin: 7px 0 28px;
}
</style>
