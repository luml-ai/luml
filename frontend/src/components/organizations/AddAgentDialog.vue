<template>
  <Dialog
    :visible="true"
    header="Add agent"
    modal
    :draggable="false"
    :pt="dialogPt"
    :closable="!saving"
    :close-on-escape="!saving"
    @update:visible="emit('close')"
  >
    <form class="form" @submit.prevent="create">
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
        <div class="colors">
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
      <label id="agent-bucket-label" for="agent-bucket"
        >Bucket for memory checkpoints <span>*</span></label
      >
      <Select
        input-id="agent-bucket"
        aria-labelledby="agent-bucket-label"
        v-model="bucketId"
        :options="buckets"
        option-label="bucket_name"
        option-value="id"
        placeholder="Select a bucket"
        aria-required="true"
      />
      <p class="hint">Can't be changed later.</p>
      <Button type="submit" label="Create" rounded :disabled="!valid || saving" :loading="saving" />
    </form>
  </Dialog>
</template>

<script setup lang="ts">
import { computed, ref } from 'vue'
import { Button, Dialog, InputText, Select } from 'primevue'
import AgentAvatar from '@/components/agents/AgentAvatar.vue'
import type { BucketSecret } from '@/lib/api/bucket-secrets/interfaces'
import type { CreateAgentPayload } from '@/lib/api/agents'
import {
  AGENT_CHARACTERS,
  AGENT_COLORS,
  type AgentCharacter,
  type AgentColor,
} from '@/lib/api/agents/interfaces'

const props = defineProps<{ buckets: BucketSecret[]; saving: boolean; disabled: boolean }>()
const emit = defineEmits<{ close: []; create: [payload: CreateAgentPayload] }>()
const name = ref('')
const bucketId = ref<string | null>(null)
const character = ref<AgentCharacter>('lumen')
const color = ref<AgentColor>('gold')
const valid = computed(
  () => !props.disabled && name.value.trim() && props.buckets.some((b) => b.id === bucketId.value),
)
const dialogPt = {
  root: { style: 'width: min(500px, calc(100vw - 32px))' },
  header: { style: 'padding: 28px; text-transform: uppercase' },
  content: { style: 'padding: 0 28px 28px' },
}

function create() {
  if (!valid.value || props.saving || !bucketId.value) return
  emit('create', {
    name: name.value.trim(),
    character: character.value,
    color: color.value,
    bucket_secret_id: bucketId.value,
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
label span {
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
.colors {
  display: flex;
  gap: 4px;
  padding: 4px;
  border-radius: 8px;
  background: var(--p-selectbutton-background, var(--p-content-hover-background));
}
.colors button {
  flex: 1;
  padding: 4px;
  border-radius: 6px;
  text-transform: capitalize;
  color: var(--p-text-muted-color);
}
.colors button[aria-pressed='true'] {
  background: var(--p-card-background);
  color: var(--p-text-color);
  box-shadow: var(--card-shadow);
}
.hint {
  font-size: 12px;
  color: var(--p-text-muted-color);
  margin: 7px 0 28px;
}
</style>
