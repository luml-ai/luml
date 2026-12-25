<template>
  <div class="field">
    <label :for="`${idPrefix}-name`" class="label" :class="{ required: !saved }">Name</label>
    <InputText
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
    <Password
      v-model="value"
      :input-id="`${idPrefix}-value`"
      :feedback="false"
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
    <!-- Enter adds the typed text even when no suggestion is focused, and never submits. -->
    <div @keydown.enter="addTypedTag">
      <AutoComplete
        v-model="tags"
        :input-id="`${idPrefix}-tags`"
        :suggestions="suggestions"
        placeholder="Type to add tags"
        auto-option-focus
        multiple
        fluid
        @complete="searchTags"
      />
    </div>
  </div>
  <div v-if="agents" class="field">
    <label :for="`${idPrefix}-agents`" class="label">Agents</label>
    <AgentsSelect v-model="agentIds" :input-id="`${idPrefix}-agents`" :agents="agents" />
  </div>
</template>

<script setup lang="ts">
import { computed, ref } from 'vue'
import { AutoComplete, InputText, Password, type AutoCompleteCompleteEvent } from 'primevue'
import type { OrganizationAgent } from '@/lib/api/agents/interfaces'
import { SECRET_NAME_MAX, SECRET_VALUE_MAX, secretNameError } from '@/lib/agent-secrets/secrets'
import { SECRET_MASK } from '@/components/orbit-secrets/secretMask'
import AgentsSelect from '@/components/skills/AgentsSelect.vue'

const props = defineProps<{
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

const suggestions = ref<string[]>([])
const nameError = computed(() => secretNameError(name.value))

// The typed text comes first, so it can be picked as a new tag.
function searchTags(event: AutoCompleteCompleteEvent): void {
  const query = event.query.trim()
  const known = (props.knownTags ?? []).filter(
    (tag) => tag !== query && tag.toLowerCase().includes(query.toLowerCase()),
  )
  suggestions.value = (query ? [query, ...known] : known).filter((tag) => !tags.value.includes(tag))
}

function addTypedTag(event: KeyboardEvent): void {
  const input = event.target as HTMLInputElement
  const tag = input.value?.trim()
  if (event.defaultPrevented || !tag) return
  event.preventDefault()
  if (!tags.value.includes(tag)) tags.value = [...tags.value, tag]
  input.value = ''
}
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
