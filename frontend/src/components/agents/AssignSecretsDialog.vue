<template>
  <LuiDialog
    :visible="true"
    header="Add secrets"
    :closable="!saving"
    style="width: min(500px, calc(100vw - 32px)); --p-dialog-header-padding: 28px"
    @update:visible="emit('close')"
  >
    <UiPageLoader v-if="secrets === null && !loadError" />
    <p v-else-if="loadError" role="alert">{{ loadError }}</p>
    <form v-else class="form" @submit.prevent="save">
      <div class="field">
        <label id="assign-secrets-label" for="assign-secrets">Secrets of the organization</label>
        <LuiSelect
          multiple
          v-if="options.length"
          v-model="selectedIds"
          id="assign-secrets"
          aria-labelledby="assign-secrets-label"
          :options="options.map((item) => ({ label: item.name, value: item.id }))"
          placeholder="Select secrets"
          searchable
          fluid
          :disabled="saving"
        />
        <p v-else class="empty">
          <span>{{
            secrets?.length ? 'No secrets to add.' : 'No secrets in the organization yet.'
          }}</span>
          <RouterLink
            :to="{ name: 'organization-secrets', params: { id: agent.organization_id } }"
            class="empty-link"
            >Open Secrets</RouterLink
          >
        </p>
      </div>
      <LuiButton
        label="Add"
        type="submit"
        fluid
        rounded
        :loading="saving"
        :disabled="!selectedIds.length || saving"
      />
    </form>
  </LuiDialog>
</template>

<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { LuiButton, LuiDialog, LuiSelect, useToast } from '@luml/lui'
import { api } from '@/lib/api'
import type { OrganizationAgent } from '@/lib/api/agents/interfaces'
import type { OrganizationSecret } from '@/lib/api/agent-secrets/interfaces'
import { simpleErrorToast } from '@/constants/toasts'
import { getErrorMessage } from '@/helpers/helpers'
import UiPageLoader from '@/components/ui/UiPageLoader.vue'

const props = defineProps<{ agent: OrganizationAgent; given: string[] }>()
const emit = defineEmits<{ close: []; added: [] }>()

const toast = useToast()
const secrets = ref<OrganizationSecret[] | null>(null)
const loadError = ref('')
const saving = ref(false)
const selectedIds = ref<string[]>([])

const options = computed(() =>
  (secrets.value ?? []).filter((secret) => !props.given.includes(secret.id)),
)

async function save(): Promise<void> {
  if (!selectedIds.value.length || saving.value) return
  saving.value = true
  try {
    await api.agentSecrets.give(props.agent.organization_id, props.agent.id, selectedIds.value)
    emit('added')
  } catch (error) {
    toast.add(simpleErrorToast(getErrorMessage(error, 'Could not add the secrets')))
  } finally {
    saving.value = false
  }
}

onMounted(async () => {
  try {
    secrets.value = await api.agentSecrets.list(props.agent.organization_id)
  } catch (error) {
    loadError.value = getErrorMessage(error, 'Could not load secrets')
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
</style>
