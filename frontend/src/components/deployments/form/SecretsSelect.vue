<template>
  <div>
    <LuiSelect
      v-bind="$attrs"
      v-model="modelValue"
      :options="secretsList.map(({ id, name }) => ({ label: name, value: id }))"
      searchable
      placeholder="Select secret"
      size="small"
      fluid
      :disabled="disabled"
    >
      <template #footer>
        <div class="select-footer">
          <LuiButton variant="text" @click="initCreateSecret">
            <Plus :size="14"></Plus>
            Add new secret
          </LuiButton>
        </div>
      </template>
    </LuiSelect>
    <SecretCreator
      v-if="isCreating"
      v-model:visible="isCreating"
      :organization-id="String($route.params.organizationId)"
      :orbit-id="String($route.params.id)"
    ></SecretCreator>
  </div>
</template>

<script setup lang="ts">
import type { OrbitSecret } from '@/lib/api/orbit-secrets/interfaces'
import { LuiSelect, LuiButton } from '@luml/lui'
import { Plus } from '@lucide/vue'
import { ref } from 'vue'
import SecretCreator from '@/components/orbit-secrets/SecretCreator.vue'

defineOptions({ inheritAttrs: false })

type Props = {
  secretsList: OrbitSecret[]
  disabled?: boolean
}

defineProps<Props>()

const modelValue = defineModel<string | null>('modelValue')

const isCreating = ref(false)

function initCreateSecret() {
  isCreating.value = true
}
</script>

<style scoped>
.select-footer {
  margin: 0 8px;
  padding: 4px 0;
  border-top: 1px solid var(--p-divider-border-color);
}
</style>
