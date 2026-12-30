<template>
  <div class="ui-code-editor" :class="{ 'ui-code-editor--editing': !readonly }" :style="{ '--ui-code-max-height': maxHeight }">
    <div class="cm-editor" role="textbox" :aria-label="ariaLabel" :aria-readonly="readonly">
      <div class="cm-scroller">
        <div class="cm-gutters">
          <div v-for="(_, index) in lines" :key="index" class="cm-gutter-element" :class="{ 'cm-active-gutter': index + 1 === activeLine, 'cm-changed-gutter': changedLines.includes(index + 1) }">
            {{ index + 1 }}
          </div>
        </div>
        <div class="cm-content">
          <div v-for="(line, index) in lines" :key="index" class="cm-line" :class="{ 'cm-active-line': index + 1 === activeLine }">
            <span v-for="(token, position) in line" :key="position" :class="`tok-${token.kind}`">{{ token.text }}</span>
            <br v-if="!line.length" />
          </div>
        </div>
      </div>
    </div>
  </div>
</template>

<script setup lang="ts">
import { computed } from 'vue'
import { tokenizePython } from '@/components/UiCodeEditor/python-tokens'

// Fork of components/UiCodeEditor: `changedLines` marks the lines that differ from the saved code;
// `activeLine` is the line with the cursor (0: the editor has no focus).
// The app mounts CodeMirror 6 with Python highlighting (code-editor.const.ts); the design draws
// the same surface as a static, highlighted listing. In edit mode the first line is the active one.
const props = withDefaults(defineProps<{ modelValue: string; readonly?: boolean; maxHeight?: string; ariaLabel?: string; changedLines?: number[]; activeLine?: number }>(), {
  activeLine: 0,
  changedLines: () => [],
  readonly: false,
  maxHeight: '18rem',
  ariaLabel: 'code editor',
})

const lines = computed(() => tokenizePython(props.modelValue))
</script>

<style scoped>
.ui-code-editor {
  --ui-code-max-height: 18rem;
  --ui-code-font: ui-monospace, SFMono-Regular, Menlo, monospace;
  --ui-code-bg: var(--p-surface-50);
  --ui-code-border: var(--p-surface-200);
  --ui-code-fg: var(--p-text-color);
  --ui-code-gutter: var(--p-text-muted-color);
  --ui-code-comment: var(--p-text-muted-color);
  --ui-code-accent: var(--p-primary-color);
  --ui-code-active: #0f172a0a;
  --ui-code-keyword: #7c3aed;
  --ui-code-string: #047857;
  --ui-code-number: #b45309;
  --ui-code-function: #2563eb;
  --ui-code-type: #0e7490;
  --ui-code-builtin: #c2410c;
  --ui-code-meta: #a16207;
  --ui-code-punct: #64748b;
  min-width: 0;
}
[data-theme='dark'] .ui-code-editor {
  --ui-code-bg: var(--p-surface-800);
  --ui-code-border: var(--p-surface-700);
  --ui-code-active: #ffffff0d;
  --ui-code-keyword: #c4b5fd;
  --ui-code-string: #6ee7b7;
  --ui-code-number: #fcd34d;
  --ui-code-function: #93c5fd;
  --ui-code-type: #67e8f9;
  --ui-code-builtin: #fdba74;
  --ui-code-meta: #fcd34d;
  --ui-code-punct: #a1a1aa;
}
.cm-editor {
  color: var(--ui-code-fg);
  background-color: var(--ui-code-bg);
  border: 1px solid var(--ui-code-border);
  border-radius: 0.375rem;
  font-size: 0.875rem;
}
.cm-scroller {
  display: flex;
  align-items: flex-start;
  font-family: var(--ui-code-font);
  line-height: 1.625;
  max-height: var(--ui-code-max-height);
  overflow: auto;
}
.cm-gutters {
  flex-shrink: 0;
  padding: 0.5rem 0;
  min-height: 100%;
  position: sticky;
  left: 0;
  background-color: var(--ui-code-bg);
  color: var(--ui-code-gutter);
  text-align: right;
}
.cm-gutter-element {
  padding: 0 0.5rem 0 0.75rem;
  min-width: 2.5rem;
}
.cm-changed-gutter {
  box-shadow: inset 3px 0 0 var(--p-badge-warn-background);
}
.cm-active-gutter {
  color: var(--ui-code-fg);
}
.cm-content {
  flex: 1 1 auto;
  padding: 0.5rem 0;
  white-space: pre;
  cursor: default;
}
.ui-code-editor--editing .cm-content {
  cursor: text;
}
.cm-line {
  padding: 0 2px 0 6px;
}
.cm-active-line {
  background-color: var(--ui-code-active);
}
.tok-keyword {
  color: var(--ui-code-keyword);
}
.tok-string {
  color: var(--ui-code-string);
}
.tok-number,
.tok-atom {
  color: var(--ui-code-number);
}
.tok-comment {
  color: var(--ui-code-comment);
  font-style: italic;
}
.tok-function {
  color: var(--ui-code-function);
}
.tok-type {
  color: var(--ui-code-type);
}
.tok-builtin {
  color: var(--ui-code-builtin);
}
.tok-meta {
  color: var(--ui-code-meta);
}
.tok-punct {
  color: var(--ui-code-punct);
}
</style>
