import { TabKey, type TabItem } from '@/types/tabs'

export const ML_TABS: TabItem[] = [
  { value: TabKey.OVERVIEW, label: 'Overview' },
  { value: TabKey.RUNTIME, label: 'Runtime' },
  { value: TabKey.TRACES, label: 'Traces' },
  { value: TabKey.DATA_QUALITY, label: 'Data quality' },
  { value: TabKey.FEATURE_DRIFT, label: 'Feature drift' },
  { value: TabKey.OUTPUT_DRIFT, label: 'Output drift' },
  { value: TabKey.REFERENCE_PROFILE, label: 'Reference profile' },
  { value: TabKey.ALERTS, label: 'Alerts' },
]

export const LLM_TAB_KEYS: TabKey[] = [
  TabKey.OVERVIEW,
  TabKey.RUNTIME,
  TabKey.TRACES,
  TabKey.ALERTS,
]

export const LLM_TABS: TabItem[] = ML_TABS.filter((tab) => LLM_TAB_KEYS.includes(tab.value))
