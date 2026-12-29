import type { Component } from 'vue'

type Condition = boolean | (() => boolean)

export type MenuItem =
  | { separator: true }
  | {
      separator?: false
      label: string
      icon?: Component
      disabled?: Condition
      visible?: Condition
      command?: () => void
    }
