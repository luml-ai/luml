import { expect, test } from '@playwright/test'

test.beforeEach(async ({ page }) => {
  await page.goto('/')
  await page.getByRole('link', { name: 'Component gallery' }).click()
})

test('waits for blur, then expands and clears the error while editing', async ({ page }) => {
  const form = page.locator('form')
  const section = form.locator('..')
  const email = form.getByLabel('Email')
  const password = form.getByLabel('Password', { exact: true })
  const alert = form.getByRole('alert')
  await form.evaluate((element) => {
    element.addEventListener('transitionrun', (event) => {
      if ((event as TransitionEvent).propertyName === 'grid-template-rows') {
        element.dataset.transitions = String(Number(element.dataset.transitions ?? 0) + 1)
      }
    })
  })
  await email.fill('incorrect')
  await expect(section).toHaveScreenshot('typing-email.png')
  await expect(email).toHaveAttribute('aria-invalid', 'false')
  await expect(alert).toHaveCount(0)
  await email.blur()
  await expect(email).toHaveAccessibleDescription('Email is incorrect')
  await expect(password).toHaveAttribute('aria-invalid', 'false')
  await expect(form).toHaveAttribute('data-transitions', '1')
  await expect(section).toHaveScreenshot('email-error.png')
  await email.fill('test@example.com')
  await expect(alert).toHaveCount(0)
  await expect(form).toHaveAttribute('data-transitions', '2')
  await email.fill('incorrect')
  await expect(email).toBeFocused()
  await expect(alert).toHaveText('Email is incorrect')
})

test('shows and clears field errors without motion when requested', async ({ page }) => {
  await page.emulateMedia({ reducedMotion: 'reduce' })
  const form = page.locator('form')
  const email = form.getByLabel('Email')
  await email.focus()
  await email.blur()
  await expect(email).toHaveAccessibleDescription('Email is incorrect')
  await expect(form.getByRole('alert')).toBeVisible()
  expect(await form.evaluate((element) => element.getAnimations({ subtree: true }).length)).toBe(0)
  await email.fill('valid@example.com')
  await expect(form.getByRole('alert')).toHaveCount(0)
})

for (const theme of ['light', 'dark']) {
  test('shows the sign-in schema errors below their fields in ' + theme, async ({ page }) => {
    if (theme === 'dark') await page.getByRole('switch', { name: 'Dark theme' }).click()
    const form = page.locator('form')
    const email = form.getByLabel('Email')
    const password = form.getByLabel('Password', { exact: true })
    await expect(form.getByRole('alert')).toHaveCount(0)
    const label = form.locator('label').filter({ hasText: 'Email' })
    const resting = (await label.boundingBox())!.y
    await email.focus()
    expect((await label.boundingBox())!.y).toBeLessThan(resting)
    await email.fill('incorrect')
    await form.getByRole('button', { name: 'Validate' }).click()
    for (const [field, message] of [
      [email, 'Email is incorrect'],
      [password, 'Password must be between 8 and 128 characters'],
    ] as const) {
      await expect(field).toHaveAttribute('aria-invalid', 'true')
      await expect(field).toHaveAccessibleDescription(message)
      const alert = form.getByRole('alert').filter({ hasText: message })
      await expect(alert).toBeVisible()
      const bounds = (await field.boundingBox())!
      expect((await alert.boundingBox())!.y).toBeGreaterThan(bounds.y + bounds.height)
    }
    await email.fill('test@example.com')
    await password.fill('long enough')
    await expect(form.getByRole('alert')).toHaveCount(0)
    await expect(email).not.toHaveAttribute('aria-describedby')
    expect((await label.boundingBox())!.y).toBeLessThan(resting)
  })
}

test('buttons and fields keep their type sizes inside a compact container', async ({ page }) => {
  await page.addStyleTag({ content: '#controls { font-size: 11px; line-height: 8px }' })
  const button = page.getByRole('button', { name: 'Create', exact: true })
  await expect(button).toHaveCSS('font-size', '14px')
  await expect(button).toHaveCSS('font-weight', '500')
  await expect(button).toHaveCSS('line-height', '20px')
  await expect(button).toHaveScreenshot('button-with-icon.png')
  for (const label of ['Email', 'Description', 'Retention', 'Status']) {
    await expect(page.getByLabel(label, { exact: true })).toHaveCSS('font-size', '16px')
  }
  const picker = page.getByRole('button', { name: 'Edit columns' })
  await expect(picker).toHaveCSS('font-size', '14px')
  await picker.click()
  await expect(page.getByPlaceholder('Column')).toHaveCSS('font-size', '16px')
})

test('updates the controls and open options with the gallery theme', async ({ page }) => {
  const theme = page.getByRole('switch', { name: 'Dark theme' })
  const button = page.getByRole('button', { name: 'Create', exact: true })
  const light = await button.evaluate((el) => getComputedStyle(el).backgroundColor)
  await theme.click()
  await expect(button).not.toHaveCSS('background-color', light)
  await page.getByRole('combobox', { name: 'Status' }).click()
  const list = page.getByRole('listbox')
  await expect(list).toBeVisible()
  const color = await list.evaluate((el) => getComputedStyle(el).backgroundColor)
  expect(color).not.toBe('rgba(0, 0, 0, 0)')
  await page.keyboard.press('Escape')
  await theme.click()
  await page.getByRole('combobox', { name: 'Status' }).click()
  await expect(list).not.toHaveCSS('background-color', color)
})

test('options inherit font size and keep their selection colors on hover', async ({ page }) => {
  await page.goto('/tests/select.html?all')
  await page.addStyleTag({ content: 'body { font-size: 18px }' })
  const select = page.getByRole('combobox')
  const option = page.getByRole('option', { name: 'Option 0', exact: true })
  await select.click()
  await option.click()
  await select.click()
  await page.getByRole('option', { name: 'Option 1', exact: true }).hover()
  const colors = await option.evaluate((el) => {
    const { color, backgroundColor } = getComputedStyle(el)
    return { color, backgroundColor }
  })
  await option.hover()
  await expect.soft(option).toHaveCSS('font-size', '18px')
  await expect.soft(option).toHaveCSS('background-color', colors.backgroundColor)
  await expect(option).toHaveCSS('color', colors.color)
})

test('filters grouped choices, selects by keyboard and clears the value', async ({ page }) => {
  const select = page.getByRole('combobox', { name: 'Status' })
  await select.click()
  await expect(page.getByRole('option', { name: 'Archived' })).toBeDisabled()
  await select.fill('unknown')
  await expect(page.getByText('No results')).toBeVisible()
  await select.fill('rea')
  await expect(page.getByRole('option')).toHaveText(['Ready'])
  await select.press('ArrowDown')
  await select.press('Enter')
  await expect(select).toHaveValue('Ready')
  await page.getByRole('button', { name: 'Clear selection' }).click()
  await expect(select).toHaveValue('')
  const editable = page.getByRole('combobox', { name: 'Suggestion' })
  await editable.fill('Custom')
  await editable.press('Tab')
  await expect(editable).toHaveValue('Custom')
})

test('limits multiple selections, then lets the user remove a choice and select again', async ({
  page,
}) => {
  const filters = page.getByRole('combobox', { name: 'Filters' })
  await filters.click()
  for (const name of ['Ready', 'Draft', 'Published'])
    await page.getByRole('option', { name }).click()
  await expect(page.getByRole('button', { name: 'Remove Published' })).toHaveCount(0)
  await filters.press('Escape')
  await page.getByRole('button', { name: 'Remove Ready' }).click()
  await filters.click()
  await page.getByRole('option', { name: 'Published' }).click()
  await expect(page.getByRole('button', { name: 'Remove Published' })).toBeVisible()
})

test('keeps an out-of-range date, showing the error on exit and updating it while editing', async ({
  page,
}) => {
  const date = page.getByRole('group', { name: 'Run date' })
  const day = date.getByRole('spinbutton', { name: /day/ })
  await day.press('0')
  await day.press('1')
  await expect(date).toContainText('10/1/2026')
  await expect(date).not.toHaveAttribute('aria-invalid', 'true')
  await expect(date.locator('[aria-invalid="true"]')).toHaveCount(0)
  await page.getByRole('textbox', { name: 'Description' }).focus()
  await expect(date).toContainText('10/1/2026')
  await expect(date).toHaveAttribute('aria-invalid', 'true')
  await expect(date).toHaveScreenshot('date-out-of-range.png')
  await day.press('ArrowUp')
  await expect(date).toContainText('10/2/2026')
  await expect(date).not.toHaveAttribute('aria-invalid', 'true')
  await day.press('ArrowDown')
  await expect(date).toHaveAttribute('aria-invalid', 'true')
})

test('submitting a bounded date reveals its error without leaving the field', async ({ page }) => {
  const date = page.getByRole('group', { name: 'Run date' })
  await date.evaluate((field) => {
    const form = document.createElement('form')
    form.onsubmit = (event) => event.preventDefault()
    field.before(form)
    form.append(field)
  })
  const year = date.getByRole('spinbutton', { name: /year/ })
  await year.press('ArrowUp')
  await expect(date).not.toHaveAttribute('aria-invalid', 'true')
  await date.evaluate((field) => field.closest('form')!.requestSubmit())
  await expect(date).toHaveAttribute('aria-invalid', 'true')
  await expect(date).toContainText('10/27/2027')
})

test('enforces calendar bounds, selects a local day and clears it', async ({ page }) => {
  const trigger = page.getByRole('button', { name: 'Choose date' })
  const date = page.getByRole('group', { name: 'Run date' })
  await trigger.click()
  const calendar = page.getByRole('dialog', { name: 'Choose date' })
  await expect(calendar.getByRole('button', { name: /October 1, 2026/ })).toBeDisabled()
  await calendar.getByRole('button', { name: 'Next month' }).click()
  await expect(calendar.getByRole('button', { name: /November 30, 2026/ })).toBeDisabled()
  await calendar.getByRole('button', { name: /November 12, 2026/ }).click()
  await expect(calendar).toBeHidden()
  await expect(date).toContainText('11/12/2026')
  await trigger.click()
  await calendar.getByRole('button', { name: 'Clear' }).click()
  await expect(date).not.toContainText('2026')
  const hour = page.getByRole('spinbutton', { name: /hour/ })
  await hour.press('ArrowUp')
  await expect(hour).toHaveText('7')
})

test('supports arrow key radio selection and clamps a numeric input on blur', async ({ page }) => {
  const radios = page.getByRole('radiogroup')
  await radios.getByRole('radio', { name: 'Draft' }).click()
  await page.keyboard.press('ArrowRight')
  await expect(radios.getByRole('radio', { name: 'Ready' })).toBeChecked()
  const number = page.getByRole('spinbutton', { name: 'Retention' })
  await number.fill('100')
  await number.press('Tab')
  await expect(number).toHaveValue('30')
})

test('keeps the full progress label visible at 1%', async ({ page }) => {
  await page.goto('/tests/progress.html')
  await expect(page.getByRole('progressbar').getByText('1%')).toBeInViewport({ ratio: 1 })
})

test('rejects invalid picker input and allows reselecting a removed file', async ({ page }) => {
  const picker = page.locator('input[type=file]')
  await picker.setInputFiles({
    name: 'invalid.txt',
    mimeType: 'text/plain',
    buffer: Buffer.from('bad'),
  })
  await expect(page.getByText('Unsupported file type')).toBeVisible()
  const file = { name: 'example.csv', mimeType: 'text/csv', buffer: Buffer.from('a,b') }
  for (let attempt = 0; attempt < 2; attempt++) {
    await picker.setInputFiles(file)
    await expect(page.getByText('example.csv', { exact: false })).toBeVisible()
    await page.getByRole('button', { name: 'Remove file' }).click()
  }
})

for (const mode of ['all', 'virtual']) {
  test(
    'searches additional text without changing the displayed label for ' + mode + ' options',
    async ({ page }) => {
      await page.goto('/tests/select.html?' + mode)
      const select = page.getByRole('combobox')
      await select.fill('USER3@')
      await expect(page.getByRole('option')).toHaveText(['Option 3'])
      await page.getByRole('option').click()
      await expect(select).toHaveValue('Option 3')
    },
  )
}

test('virtualizes grouped options, pages at the end and filters the loaded choices', async ({
  page,
}) => {
  await page.goto('/tests/select.html')
  const select = page.getByRole('combobox')
  await select.focus()
  await expect(page.getByText('Group 0')).toBeVisible()
  await expect(page.getByRole('option', { name: 'Option 0', exact: true })).toBeVisible()
  await expect(page.getByText('Option 39')).toHaveCount(0)
  await page.getByRole('listbox').evaluate((el) => (el.scrollTop = el.scrollHeight))
  await expect(page.getByText('Group 40')).toBeAttached()
  await select.fill('Option 51')
  await expect(page.getByRole('option')).toHaveText(['Option 51'])
  await select.press('ArrowDown')
  await select.press('Enter')
  await expect(select).toHaveValue('Option 51')
  await expect(page.getByRole('listbox')).toBeHidden()
})

test('short presses activate controls without selecting their text', async ({ page }) => {
  const button = page.getByRole('button', { name: 'Show toast' })
  const tab = page.getByRole('tab', { name: 'Metrics' })
  const toggle = page
    .getByRole('group', { name: 'Status view' })
    .getByRole('button', { name: 'Ready' })
  const header = page.getByRole('columnheader', { name: 'Accuracy' })
  await expect(header).toHaveCSS('user-select', 'none')
  await page.getByRole('button', { name: 'Report actions' }).click()
  const menuItem = page.getByRole('menuitem', { name: 'Duplicate report' })
  for (const control of [menuItem, tab, toggle, header.getByRole('button'), button]) {
    await expect(control).toHaveCSS('user-select', 'none')
    await control.hover()
    const { x, y, width, height } = (await control.boundingBox())!
    await page.mouse.down()
    await page.mouse.move(x + width / 2 + 8, y + height / 2, { steps: 4 })
    await page.mouse.up()
    expect(await page.evaluate(() => window.getSelection()?.toString())).toBe('')
  }
  await expect(page.getByText('Report duplicated')).toBeVisible()
  await expect(tab).toHaveAttribute('aria-selected', 'true')
  await expect(toggle).toHaveAttribute('aria-pressed', 'true')
  await expect(header).toHaveAttribute('aria-sort', 'ascending')
  await expect(
    page.getByRole('region', { name: /Notifications/ }).getByText('Export ready'),
  ).toBeVisible()
})
