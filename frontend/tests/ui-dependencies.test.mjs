import assert from 'node:assert/strict'
import { readdirSync, readFileSync } from 'node:fs'
import { resolve } from 'node:path'
import test from 'node:test'
import { ESLint } from 'eslint'

const root = resolve(import.meta.dirname, '../..')
const entries = {
  'extras/js/packages/lui': 'src/index.ts',
  'extras/js/packages/attachments': 'src/index.ts',
  'extras/js/packages/experiments': 'src/index.ts',
  frontend: 'src/main.ts',
  'lumlflow/frontend': 'src/main.ts',
  'satellite/monitoring-ui': 'src/main.ts',
}

test('the workspace dependency tree excludes PrimeVue', () => {
  const manifests = Object.keys(entries).map((dir) => `${dir}/package.json`)
  for (const file of ['package.json', 'package-lock.json', ...manifests]) {
    const contents = readFileSync(resolve(root, file), 'utf8')
    assert.equal(/primevue/i.test(contents), false, file)
  }
})

test('the shared theme defines the tokens referenced by the UI without a runtime preset', () => {
  const tokens = resolve(root, 'extras/js/packages/design-tokens')
  const css = ['index.css', 'light-theme.css']
    .map((file) => readFileSync(resolve(tokens, file), 'utf8'))
    .join('\n')
  const defined = new Set([...css.matchAll(/(--p-[\w-]+):/g)].map((match) => match[1]))
  const missing = new Set()
  for (const dir of Object.keys(entries)) {
    const src = resolve(root, dir, 'src')
    for (const file of readdirSync(src, { recursive: true })) {
      if (!/\.(css|ts|vue)$/.test(file)) continue
      const source = readFileSync(resolve(src, file), 'utf8')
      for (const [, token] of source.matchAll(/var\((--p-[\w-]+)[,)]/g)) {
        if (!defined.has(token)) missing.add(token)
      }
    }
  }
  assert.deepEqual([...missing], [])
})

for (const [dir, filePath] of Object.entries(entries)) {
  test(`${dir} rejects PrimeVue imports and allows lui`, async () => {
    const eslint = new ESLint({ cwd: resolve(root, dir) })
    const [result] = await eslint.lintText(
      `import 'primevue'
       import 'primevue/button'
       import '@primevue/forms/resolvers/zod'
       import '@luml/lui'`,
      { filePath },
    )
    const errors = result.messages.filter((message) => message.severity === 2)
    assert.deepEqual(
      errors.map((error) => error.line),
      [1, 2, 3],
    )
    assert.ok(errors.every((error) => error.ruleId === 'no-restricted-imports'))
  })

  if (dir !== 'extras/js/packages/lui' && dir !== 'frontend') continue

  test(`${dir} rejects dynamic PrimeVue imports in TypeScript and Vue`, async () => {
    const eslint = new ESLint({ cwd: resolve(root, dir) })
    const imports = `import('primevue')
      import('primevue/button')
      import('@primevue/forms/resolvers/zod')
      import('@luml/lui')
      import('primevue-utils')
      import('@primevue-utils/forms')`
    for (const [path, source] of [
      [filePath, imports],
      ['src/LazyImports.vue', `<script setup lang="ts">${imports}</script>`],
    ]) {
      const [result] = await eslint.lintText(source, { filePath: path })
      const errors = result.messages.filter((message) => message.severity === 2)
      assert.deepEqual(
        errors.map((error) => error.line),
        [1, 2, 3],
        path,
      )
    }
  })
}
