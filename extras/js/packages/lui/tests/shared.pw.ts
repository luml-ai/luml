import { expect, test } from '@playwright/test'

test.beforeEach(async ({ page }) => {
  await page.goto('/')
})

test('applies columns in source order, preserving locked columns even under a filter', async ({
  page,
}) => {
  const trigger = page.getByRole('button', { name: 'Edit columns' })
  await trigger.click()
  const all = page.getByRole('checkbox', { name: 'show all' })
  await expect(all).toBeChecked()
  await all.click()
  for (const name of ['Run ID', 'Score']) {
    const locked = page.getByRole('switch', { name })
    await expect(locked).toBeDisabled()
    await expect(locked).toBeChecked()
  }
  await page.getByPlaceholder('Column').fill('Time')
  await expect(page.getByRole('switch', { name: 'Score' })).toBeHidden()
  await page.getByRole('switch', { name: 'Time' }).click()
  await page.getByRole('button', { name: 'Apply' }).click()
  await expect(all).toBeHidden()
  await expect(page.getByText('Run ID, Time, Score')).toBeVisible()
  await expect(trigger).toContainText('1')
  await trigger.click()
  await all.click()
  await page.keyboard.press('Escape')
  await trigger.click()
  await expect(all).not.toBeChecked()
  await all.click()
  await page.getByRole('button', { name: 'Apply' }).click()
  await expect(trigger).not.toContainText('1')
})

test('adds suggested and custom tags once and protects locked tags', async ({ page }) => {
  const tags = page.getByRole('combobox', { name: 'Run tags' })
  await tags.focus()
  await expect(page.getByRole('option')).toHaveText(['baseline', 'trial'])
  await tags.fill('RIA')
  await expect(page.getByRole('option')).toHaveText(['RIA', 'trial'])
  await page.getByRole('option', { name: 'trial' }).click()
  await tags.fill('custom')
  await tags.press('Enter')
  await expect(tags).toHaveValue('')
  await expect(page.getByRole('button', { name: 'Remove custom' })).toBeVisible()
  await tags.fill('trial')
  await expect(page.getByRole('option', { name: 'trial' })).toHaveCount(0)
  await tags.press('Enter')
  await expect(page.getByRole('button', { name: 'Remove baseline' })).toHaveCount(0)
  await tags.fill('')
  await tags.press('Backspace')
  await expect(page.getByRole('button', { name: 'Remove custom' })).toHaveCount(0)
  await page.getByRole('button', { name: 'Remove trial' }).click()
  await tags.focus()
  await tags.press('Backspace')
  await expect(page.getByRole('button', { name: 'Remove production' })).toBeDisabled()
  await page.getByText('production', { exact: true }).hover()
  await expect(page.getByRole('tooltip')).toHaveText('Required tag')
})

test('copies the complete ID and reports a denied clipboard write', async ({ page, context }) => {
  await context.grantPermissions(['clipboard-write', 'clipboard-read'])
  const copy = page.getByRole('button', { name: 'Copy run ID' })
  await expect(page.getByText('6f8a...de21')).toBeVisible()
  await copy.click()
  await expect.poll(() => page.evaluate(() => navigator.clipboard.readText())).toBe('6f8a2c01de21')
  await page.evaluate(() => {
    navigator.clipboard.writeText = () => Promise.reject(new Error('Denied'))
  })
  await page.getByRole('button', { name: 'Copy command' }).click()
  await expect(page.getByText('Failed to copy to clipboard').first()).toBeVisible()
})

test('formats a value, renders Markdown and downloads the original', async ({ page }) => {
  const format = page.getByRole('combobox', { name: 'Value format' })
  await format.click()
  await page.getByRole('option', { name: 'JSON' }).click()
  await expect(page.getByText(/"epochs": 4/)).toBeVisible()
  await format.click()
  await page.getByRole('option', { name: 'YAML' }).click()
  await expect(page.getByText(/epochs: 4/)).toBeVisible()
  await format.click()
  await page.getByRole('option', { name: 'Markdown' }).click()
  await expect(page.locator('.markdown-body strong')).toHaveText('Baseline')
  const download = page.waitForEvent('download')
  await page.getByRole('button', { name: 'Download', exact: true }).first().click()
  const file = await download
  expect(file.suggestedFilename()).toBe('Run_parameters.txt')
  const stream = await file.createReadStream()
  expect((await stream.toArray()).join('')).toBe('{"epochs":4,"note":"**Baseline**"}')
})

for (const outcome of ['success', 'failure', 'timeout']) {
  test('shows Markdown loading followed by ' + outcome, async ({ page }) => {
    if (outcome === 'timeout') await page.clock.install()
    let release!: () => void
    const pending = new Promise<void>((resolve) => {
      release = resolve
    })
    await page.route('**/MarkdownValue.vue', async (route) => {
      await pending
      if (outcome === 'failure') await route.abort()
      else await route.continue()
    })
    const view = page.locator('.lui-value-view').filter({ hasText: 'Run parameters' })
    await view.getByRole('combobox').click()
    await page.getByRole('option', { name: 'Markdown' }).click()
    const loading = view.getByRole('status')
    try {
      await expect(loading).toHaveText('Loading Markdown…')
      if (outcome === 'success') await expect(view).toHaveScreenshot('markdown-loading.png')
      if (outcome === 'timeout') {
        await page.clock.fastForward(15000)
        await expect(view.getByRole('alert')).toHaveText('Could not display Markdown.')
      }
    } finally {
      release()
    }
    if (outcome !== 'failure') {
      await expect(view.locator('strong')).toHaveText('Baseline')
      await expect(view.getByRole('alert')).toHaveCount(0)
    } else {
      await expect(view.getByRole('alert')).toHaveText('Could not display Markdown.')
      await expect(view).toHaveScreenshot('markdown-error.png')
      await view.getByRole('combobox').click()
      await page.getByRole('option', { name: 'Raw' }).click()
      await expect(view).toContainText('**Baseline**')
      await expect(view.getByRole('alert')).toHaveCount(0)
    }
    await expect(loading).toHaveCount(0)
  })
}

test('opens a virtualized full value and keeps the preview bounded', async ({ page }) => {
  await expect(page.getByText(/First 2,000 characters of/)).toBeVisible()
  await page.getByRole('button', { name: 'Show all' }).click()
  const dialog = page.getByRole('dialog', { name: 'Run log' })
  const list = dialog.getByRole('list')
  await expect(list.getByRole('listitem').first()).toHaveText('Epoch 1')
  expect(await list.getByRole('listitem').count()).toBeLessThan(100)
  await list.evaluate((element) => {
    element.scrollTop = element.scrollHeight
  })
  await expect(list.getByRole('listitem').last()).toHaveText('Epoch 1000')
  await dialog.getByRole('combobox').click()
  await expect(page.getByRole('option', { name: 'JSON' })).toBeDisabled()
  await page.getByRole('option', { name: 'YAML' }).click()
  await expect(dialog.locator('pre')).toContainText('Epoch 1000')
  await page.addStyleTag({
    content: '[role="dialog"][data-state="closed"] { animation-play-state: paused !important }',
  })
  await page.keyboard.press('Escape')
  await expect(dialog).toHaveAttribute('data-state', 'closed')
  await expect(dialog.locator('pre')).toContainText('Epoch 1000')
  await dialog.evaluate((el) => el.getAnimations().forEach((animation) => animation.finish()))
  await expect(dialog).toBeHidden()
})

test('loads the editor on demand, highlights code and preserves edits when locked', async ({
  page,
}) => {
  const resources = () =>
    page.evaluate(() =>
      performance
        .getEntriesByType('resource')
        .map((entry) => entry.name)
        .join(' '),
    )
  expect(await resources()).not.toMatch(/codemirror|marked\.js|dompurify/i)
  await page.getByRole('button', { name: 'Show code' }).click()
  const editor = page.getByRole('textbox', { name: 'Python source' })
  const keyword = editor.locator('span').filter({ hasText: /^def$/ })
  await expect(keyword).toBeVisible()
  expect(await resources()).toMatch(/codemirror/i)
  expect(await resources()).not.toMatch(/marked\.js|dompurify/i)
  const code = page.locator('.cm-editor')
  await expect(code).toHaveScreenshot('code-light.png')
  const light = await keyword.evaluate((element) => getComputedStyle(element).color)
  await page.getByRole('switch', { name: 'Dark theme' }).click()
  await expect(keyword).not.toHaveCSS('color', light)
  await expect(code).toHaveScreenshot('code-dark.png')
  await page.addStyleTag({ content: 'body { --p-code-keyword: rebeccapurple !important }' })
  await expect(keyword).toHaveCSS('color', 'rgb(102, 51, 153)')
  await editor.press('Control+End')
  await page.keyboard.type(' + 1')
  await page.getByRole('switch', { name: 'Read only' }).click()
  await expect(editor).toHaveAttribute('contenteditable', 'false')
  await expect(editor).toHaveAttribute('aria-readonly', 'true')
  await expect(editor).toHaveAttribute('tabindex', '0')
  await expect(editor).toContainText(' + 1')
  await page.getByRole('button', { name: 'Hide code' }).click()
  await page.getByRole('button', { name: 'Show code' }).click()
  await expect(editor).toContainText(' + 1')
})

for (const theme of ['light', 'dark']) {
  test(`Markdown follows the ${theme} app theme with the opposite system theme`, async ({
    page,
  }) => {
    await page.emulateMedia({ colorScheme: theme === 'dark' ? 'light' : 'dark' })
    await page.goto('/tests/markdown.html')
    await page.evaluate((value) => (document.documentElement.dataset.theme = value), theme)
    const markdown = page.locator('.markdown-body')
    await expect(markdown.locator('pre')).toHaveText('score = 0.9')
    await expect(markdown.locator('tbody tr')).toHaveCount(2)
    await expect(markdown).toHaveCSS('color-scheme', theme)
    const contrasts = await markdown.locator('tr, pre').evaluateAll((elements) =>
      elements.map((element) => {
        const { color, backgroundColor } = getComputedStyle(element)
        return Number(color.match(/\d+/)?.[0]) - Number(backgroundColor.match(/\d+/)?.[0])
      }),
    )
    for (const contrast of contrasts) {
      expect(theme === 'dark' ? contrast : -contrast).toBeGreaterThan(128)
    }
    await expect(markdown).toHaveScreenshot(`markdown-${theme}.png`)
  })
}

test('rejects empty Markdown wrappers but accepts content without text', async ({ page }) => {
  for (const source of ['[](x)', '<div><script>bad()</script></div>']) {
    await page.goto('/tests/markdown.html?source=' + encodeURIComponent(source))
    await expect(page.getByRole('alert')).toHaveText('Could not display Markdown.')
  }
  await page.goto('/tests/markdown.html?source=---')
  await expect(page.getByRole('separator')).toBeVisible()
})
