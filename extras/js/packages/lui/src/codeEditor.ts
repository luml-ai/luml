import { css } from '@codemirror/lang-css'
import { html } from '@codemirror/lang-html'
import { javascript } from '@codemirror/lang-javascript'
import { json } from '@codemirror/lang-json'
import { markdown } from '@codemirror/lang-markdown'
import { python } from '@codemirror/lang-python'
import { sql } from '@codemirror/lang-sql'
import { xml } from '@codemirror/lang-xml'
import { yaml } from '@codemirror/lang-yaml'
import {
  defaultKeymap,
  history,
  historyKeymap,
  indentWithTab,
  temporarilySetTabFocusMode,
} from '@codemirror/commands'
import {
  bracketMatching,
  HighlightStyle,
  indentUnit,
  syntaxHighlighting,
} from '@codemirror/language'
import { Annotation, Compartment, EditorState, type Extension } from '@codemirror/state'
import {
  EditorView,
  highlightActiveLine,
  highlightActiveLineGutter,
  keymap,
  lineNumbers,
} from '@codemirror/view'
import { tags } from '@lezer/highlight'

const languages = {
  css,
  html,
  javascript,
  jsx: () => javascript({ jsx: true }),
  typescript: () => javascript({ typescript: true }),
  tsx: () => javascript({ jsx: true, typescript: true }),
  json,
  markdown,
  python,
  sql,
  xml,
  yaml,
}

export type CodeLanguage = keyof typeof languages

interface CodeEditorHandle {
  setSource(source: string): void
  setReadonly(readonly: boolean): void
  setLanguage(language: CodeLanguage | null): void
  destroy(): void
}

interface CodeEditorOptions {
  parent: HTMLElement
  doc: string
  readonly: boolean
  language: CodeLanguage | null
  ariaLabel: string
  onChange: (source: string) => void
}

const externalSource = Annotation.define<boolean>()

const theme = EditorView.theme({
  '&': {
    color: 'var(--p-text-color)',
    backgroundColor: 'var(--p-code-background)',
    border: '1px solid var(--p-code-border-color)',
    borderRadius: '0.375rem',
    fontSize: '0.875rem',
  },
  '&.cm-focused': { outline: 'none', borderColor: 'var(--p-primary-color)' },
  '.cm-scroller': {
    fontFamily: 'var(--p-font-family-mono)',
    lineHeight: '1.625',
    maxHeight: 'var(--p-code-max-height)',
    overflow: 'auto',
  },
  '.cm-content': {
    padding: '0.5rem 0',
    caretColor: 'var(--p-primary-color)',
    cursor: 'text',
  },
  '.cm-gutters': {
    backgroundColor: 'var(--p-code-background)',
    color: 'var(--p-text-muted-color)',
    border: 'none',
  },
  '.cm-lineNumbers .cm-gutterElement': { padding: '0 0.5rem 0 0.75rem' },
  '.cm-activeLine': { backgroundColor: 'var(--p-code-active)' },
  '.cm-activeLineGutter': { backgroundColor: 'var(--p-transparent)', color: 'var(--p-text-color)' },
  '.cm-cursor, .cm-dropCursor': { borderLeftColor: 'var(--p-primary-color)' },
  '.cm-selectionBackground, &.cm-focused .cm-selectionBackground, ::selection': {
    backgroundColor: 'var(--p-code-selection)',
  },
  '.cm-matchingBracket, &.cm-focused .cm-matchingBracket': {
    backgroundColor: 'var(--p-code-bracket)',
    outline: 'none',
  },
  '.cm-nonmatchingBracket': { color: 'var(--p-code-invalid)' },
})

const highlightStyle = HighlightStyle.define([
  {
    tag: [tags.keyword, tags.controlKeyword, tags.moduleKeyword],
    color: 'var(--p-code-keyword)',
  },
  { tag: [tags.definitionKeyword, tags.operatorKeyword], color: 'var(--p-code-keyword)' },
  {
    tag: [tags.string, tags.special(tags.string), tags.docString],
    color: 'var(--p-code-string)',
  },
  { tag: [tags.number, tags.bool, tags.null], color: 'var(--p-code-number)' },
  {
    tag: [tags.comment, tags.lineComment],
    color: 'var(--p-text-muted-color)',
    fontStyle: 'italic',
  },
  {
    tag: [tags.function(tags.variableName), tags.function(tags.propertyName)],
    color: 'var(--p-code-function)',
  },
  {
    tag: [tags.definition(tags.variableName), tags.definition(tags.propertyName)],
    color: 'var(--p-code-function)',
  },
  {
    tag: [tags.className, tags.typeName, tags.namespace, tags.tagName],
    color: 'var(--p-code-type)',
  },
  {
    tag: [tags.self, tags.atom, tags.standard(tags.variableName)],
    color: 'var(--p-code-builtin)',
  },
  { tag: [tags.propertyName, tags.attributeName], color: 'var(--p-code-property)' },
  { tag: [tags.operator, tags.punctuation, tags.bracket], color: 'var(--p-text-muted-color)' },
  { tag: tags.meta, color: 'var(--p-code-meta)' },
  { tag: tags.heading, color: 'var(--p-code-keyword)', fontWeight: 'bold' },
  { tag: tags.link, color: 'var(--p-code-function)', textDecoration: 'underline' },
  { tag: tags.emphasis, fontStyle: 'italic' },
  { tag: tags.strong, fontWeight: 'bold' },
  { tag: tags.invalid, color: 'var(--p-code-invalid)' },
])

function modeExtension(readonly: boolean): Extension {
  return readonly
    ? [
        EditorState.readOnly.of(true),
        EditorView.editable.of(false),
        EditorView.contentAttributes.of({ 'aria-readonly': 'true', tabindex: '0' }),
      ]
    : [highlightActiveLine(), highlightActiveLineGutter()]
}

export function mountCodeEditor(options: CodeEditorOptions): CodeEditorHandle {
  // CodeMirror uses one document position per line break. Keep the original
  // separators for unchanged spans, including files with mixed line endings.
  let source = options.doc
  let endings: string[] = source.match(/\r\n|\r|\n/g) ?? []
  let lineBreak = endings[0] ?? '\n'
  const mode = new Compartment()
  const syntax = new Compartment()

  const view = new EditorView({
    parent: options.parent,
    state: EditorState.create({
      doc: options.doc,
      extensions: [
        lineNumbers(),
        history(),
        bracketMatching(),
        indentUnit.of('    '),
        syntax.of(options.language ? languages[options.language]() : []),
        syntaxHighlighting(highlightStyle),
        keymap.of([
          ...defaultKeymap,
          ...historyKeymap,
          indentWithTab,
          { key: 'Escape', run: temporarilySetTabFocusMode },
        ]),
        EditorView.contentAttributes.of({ 'aria-label': options.ariaLabel }),
        theme,
        mode.of(modeExtension(options.readonly)),
        EditorView.updateListener.of((update) => {
          if (!update.docChanged || update.transactions.some((tr) => tr.annotation(externalSource)))
            return
          const doc = update.state.doc
          const nextEndings: string[] = Array(doc.lines - 1).fill(lineBreak)
          update.changes.iterGaps((oldStart, newStart, length) => {
            const oldDoc = update.startState.doc
            const first = oldDoc.lineAt(oldStart).number
            const end = oldDoc.lineAt(oldStart + length).number
            const dest = doc.lineAt(newStart).number
            for (let line = first; line < end; line++) {
              nextEndings[dest + line - first - 1] = endings[line - 1]!
            }
          })
          endings = nextEndings
          const lines = doc.toJSON()
          source = lines.map((line, i) => line + (endings[i] ?? '')).join('')
          options.onChange(source)
        }),
      ],
    }),
  })

  return {
    setSource(next: string): void {
      if (source === next) return
      // This replacement comes from the model, including its own separators.
      source = next
      endings = next.match(/\r\n|\r|\n/g) ?? []
      lineBreak = endings[0] ?? '\n'
      view.dispatch({
        changes: { from: 0, to: view.state.doc.length, insert: next },
        annotations: externalSource.of(true),
      })
    },
    setReadonly(readonly: boolean): void {
      view.dispatch({ effects: mode.reconfigure(modeExtension(readonly)) })
    },
    setLanguage(language: CodeLanguage | null): void {
      view.dispatch({ effects: syntax.reconfigure(language ? languages[language]() : []) })
    },
    destroy(): void {
      view.destroy()
    },
  }
}
