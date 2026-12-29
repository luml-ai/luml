<template>
  <LuiDialog
    :visible="modelValue"
    modal
    style="width: 100%; max-width: 597px"
    dismissable-mask
    @update:visible="(value: boolean) => $emit('update:modelValue', value)"
  >
    <template #header>
      <h2 class="dialog-title">
        <img :src="providerIcon" width="24" height="24" alt="" />
        Set up {{ providerName }}
      </h2>
    </template>
    <div class="items">
      <div v-for="setting in settingsState" :key="setting.id" class="item">
        <label :for="setting.id" class="label" :class="{ required: setting.required }">{{
          setting.label
        }}</label>
        <LuiSelect
          v-if="setting.id === 'apiFormat'"
          :id="setting.id"
          :aria-label="setting.label"
          v-model="setting.value"
          :options="apiFormats"
          :placeholder="setting.placeholder"
          fluid
        />
        <LuiInput
          v-else
          :id="setting.id"
          v-model.trim="setting.value"
          :type="setting.id === 'apiKey' ? 'password' : 'text'"
          :placeholder="setting.placeholder"
          :invalid="setting.id === 'apiBase' && invalidUrl"
          fluid
        />
        <small v-if="setting.id === 'apiBase' && invalidUrl" role="alert">
          Enter an HTTP or HTTPS base URL without credentials, a query, or a fragment.
        </small>
      </div>
    </div>
    <div class="save-key">
      <LuiCheckbox v-model="saveApiKey" id="saveKey" class="checkbox" />
      <label for="saveKey" class="label">Allow storing API key in browser's local storage</label>
    </div>
    <template #footer>
      <LuiButton label="Save" :disabled="invalidUrl" @click="onSave" />
    </template>
  </LuiDialog>
</template>

<script setup lang="ts">
import { LuiButton, LuiCheckbox, LuiDialog, LuiInput, LuiSelect } from '@luml/lui'
import type { ProviderSetting } from '@/lib/promt-fusion/prompt-fusion.interfaces'
import { apiFormats, isValidBaseUrl } from '@/lib/promt-fusion/prompt-fusion.data'
import { computed, ref, watch } from 'vue'
import {
  isApiKeysStorageEnabled,
  setApiKeysStorageEnabled,
} from '@/lib/promt-fusion/provider-settings.storage'

type Props = {
  providerName: string
  providerIcon: string
  modelValue: boolean
  settings: ProviderSetting[]
}
type Emits = {
  'update:modelValue': [boolean]
  save: [ProviderSetting[]]
}

const props = defineProps<Props>()
const emit = defineEmits<Emits>()

const saveApiKey = ref(isApiKeysStorageEnabled())
const settingsState = ref<ProviderSetting[]>(JSON.parse(JSON.stringify(props.settings)))
const invalidUrl = computed(() =>
  settingsState.value.some(
    ({ id, value }) => id === 'apiBase' && !!value && !isValidBaseUrl(value),
  ),
)

function onSave() {
  emit('save', JSON.parse(JSON.stringify(settingsState.value)))
}

watch(saveApiKey, (val) => setApiKeysStorageEnabled(val), { immediate: true })
</script>

<style scoped>
.dialog-title {
  font-size: 20px;
  font-weight: 600;
  display: flex;
  align-items: center;
  gap: 10px;
}
.items {
  display: flex;
  flex-direction: column;
  gap: 16px;
  margin-bottom: 24px;
}
.item {
  display: flex;
  flex-direction: column;
  gap: 7px;
}
.label {
  font-size: 14px;
  line-height: 1.5;
}
.label.required::after {
  content: ' *';
  color: var(--p-badge-danger-background);
}
.save-key {
  display: flex;
  align-items: center;
  gap: 7px;
  margin-bottom: 24px;
}
.checkbox {
  flex: 0 0 auto;
}
.label {
  cursor: pointer;
}
</style>
