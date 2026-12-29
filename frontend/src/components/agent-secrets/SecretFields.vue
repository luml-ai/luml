<template>
  <div class="field">
    <label :for="`${idPrefix}-name`" class="label" :class="{ required: !saved }">Name</label>
    <LuiInput
      :id="`${idPrefix}-name`"
      v-model="name"
      :placeholder="saved ? undefined : 'Name your secret key'"
      :invalid="!!nameError"
      :maxlength="SECRET_NAME_MAX"
      autocomplete="off"
      fluid
    />
    <small v-if="nameError" class="error">{{ nameError }}</small>
  </div>
  <div class="field">
    <label :for="`${idPrefix}-value`" class="label" :class="{ required: !saved }">Secret key</label>
    <!-- The value of a saved secret never comes back: the eye shows only what is typed now. -->
    <LuiInput
      type="password"
      v-model="value"
      :id="`${idPrefix}-value`"
      :placeholder="saved ? SECRET_MASK : 'Enter secret key'"
      :maxlength="SECRET_VALUE_MAX"
      autocomplete="new-password"
      toggle-mask
      fluid
    />
    <small v-if="saved" class="hint">
      The saved key is not shown again. Type a new one to replace it.
    </small>
  </div>
  <div class="field">
    <label :for="`${idPrefix}-tags`" class="label">Tags</label>
    <LuiTagsInput
      v-model="tags"
      :id="`${idPrefix}-tags`"
      :items="knownTags ?? []"
      placeholder="Type to add tags"
      searchable
      suggest-on-input
    />
  </div>
  <div v-if="agents" class="field">
    <label :for="`${idPrefix}-agents`" class="label">Agents</label>
    <AgentsSelect v-model="agentIds" :input-id="`${idPrefix}-agents`" :agents="agents" />
  </div>
</template>

<script setup lang="ts">
import { computed } from 'vue'
import { LuiTagsInput, LuiInput } from '@luml/lui'
import type { OrganizationAgent } from '@/lib/api/agents/interfaces'
import { SECRET_NAME_MAX, SECRET_VALUE_MAX, secretNameError } from '@/lib/agent-secrets/secrets'
import { SECRET_MASK } from '@/components/orbit-secrets/secretMask'
import AgentsSelect from '@/components/skills/AgentsSelect.vue'

defineProps<{
  idPrefix: string
  /** Settings of a saved secret: its value is only replaced. */
  saved?: boolean
  /** The agents to choose from; none for an own secret. */
  agents?: OrganizationAgent[]
  /** Tags already used, offered while typing. */
  knownTags?: string[]
}>()

const name = defineModel<string>('name', { required: true })
const value = defineModel<string>('value', { required: true })
const tags = defineModel<string[]>('tags', { required: true })
const agentIds = defineModel<string[]>('agentIds', { default: () => [] })

const nameError = computed(() => secretNameError(name.value))
</script>

<style scoped>
.field {
  display: flex;
  flex-direction: column;
  gap: 7px;
}
.label {
  font-weight: 400;
  align-self: flex-start;
}
.hint {
  font-size: 12px;
  color: var(--p-text-muted-color);
}
.error {
  font-size: 12px;
  color: var(--p-red-500);
}
</style>
