import { expect, test, type Locator } from '@playwright/test'

test.beforeEach(async ({ page }) => {
  await page.goto('/tests/transitions.html')
  // Sample real animations at fixed times, independent of the browser's frame rate.
  await page.evaluate(async () => {
    await document.fonts.ready
    document.addEventListener('transitionrun', (event) => {
      for (const animation of (event.target as Element).getAnimations()) {
        if (animation instanceof CSSTransition) {
          animation.pause()
          animation.currentTime = Number(animation.effect!.getTiming().duration) / 2
        }
      }
    })
  })
})

async function sample(target: Locator, duration: number, fraction = 0.5): Promise<void> {
  await expect.poll(() => target.evaluate((el) => el.getAnimations().length)).toBeGreaterThan(0)
  const durations = await target.evaluate((el, fraction) => {
    return el.getAnimations().map((animation) => {
      const ms = Number(animation.effect!.getTiming().duration)
      animation.currentTime = ms * fraction
      return ms
    })
  }, fraction)
  expect([...new Set(durations)]).toEqual([duration])
}

async function finish(target: Locator): Promise<void> {
  await target.evaluate((el) => el.getAnimations().forEach((animation) => animation.finish()))
}

for (const [trigger, selector] of [
  ['Open dialog', '.lui-dialog'],
  ['Request confirmation', '.lui-confirm'],
  ['Report details', '.lui-popover'],
  ['Report actions', '.lui-menu'],
  ['Status', '.lui-options'],
  ['Choose date', '.lui-calendar'],
  ['Right-click this report', '.lui-context-menu'],
] as const) {
  test(trigger + ' fades and scales in and out', async ({ page }) => {
    if (selector === '.lui-context-menu') await page.getByText(trigger).click({ button: 'right' })
    else
      await page
        .getByRole(selector === '.lui-options' ? 'combobox' : 'button', {
          name: trigger,
          exact: true,
        })
        .click()
    const overlay = page.locator(selector)
    for (const state of ['open', 'closed']) {
      if (state === 'closed') await page.keyboard.press('Escape')
      await expect(overlay).toHaveAttribute('data-state', state)
      await sample(overlay, 300, 0.2)
      const [opacity, scale] = await overlay.evaluate((el) => {
        const style = getComputedStyle(el)
        return [Number(style.opacity), Number(style.scale)]
      })
      expect(opacity).toBeGreaterThan(0)
      expect(opacity).toBeLessThan(1)
      expect(scale).toBeGreaterThan(0.93)
      expect(scale).toBeLessThan(1)
      if (selector === '.lui-dialog') {
        const mask = page.locator('.lui-mask')
        await sample(mask, 300, 0.2)
        if (state === 'open') {
          await page.addStyleTag({ content: '#app { visibility: hidden }' })
          await expect(overlay).toHaveScreenshot('dialog-enter.png', { animations: 'allow' })
        }
        await finish(mask)
      }
      await finish(overlay)
    }
    await expect(overlay).toHaveCount(0)
  })
}

test('tooltips fade in and dismiss immediately', async ({ page }) => {
  const trigger = page.getByRole('button', { name: 'Show toast' })
  const tooltip = page.getByRole('tooltip')
  await trigger.hover()
  await sample(tooltip, 250)
  const opacity = await tooltip.evaluate((el) => Number(getComputedStyle(el).opacity))
  expect(opacity).toBeGreaterThan(0)
  expect(opacity).toBeLessThan(1)
  await expect(tooltip).toHaveScreenshot('tooltip-enter.png', { animations: 'allow' })
  await finish(tooltip)
  await expect(tooltip).toHaveCSS('opacity', '1')
  await page.mouse.down()
  await expect(tooltip).toHaveCount(0)
  await page.mouse.up()
})

test('typed tag suggestions fade and scale out with their last matches', async ({ page }) => {
  await page.addStyleTag({ content: '#app { visibility: hidden }' })
  const tags = page.getByRole('combobox', { name: 'Model tags' })
  const list = page.locator('[role="listbox"]')
  const options = list.locator('[role="option"]')
  await tags.fill('bas')
  await expect(options).toHaveText(['bas', 'baseline'])
  await finish(list)
  await tags.press('Escape')
  await expect(tags).toHaveValue('')
  await expect(options).toHaveText(['bas', 'baseline'])
  await sample(list, 300, 0.1)
  const [opacity, scale] = await list.evaluate((el) => {
    const style = getComputedStyle(el)
    return [Number(style.opacity), Number(style.scale)]
  })
  expect(opacity).toBeGreaterThan(0)
  expect(opacity).toBeLessThan(1)
  expect(scale).toBeGreaterThan(0.93)
  expect(scale).toBeLessThan(1)
  await expect(list).toHaveScreenshot('tag-suggestions-exit.png', { animations: 'allow' })
  await finish(list)
  await expect(list).toHaveCount(0)
})

test('reopening typed suggestions during exit discards the old matches', async ({ page }) => {
  const tags = page.getByRole('combobox', { name: 'Model tags' })
  await tags.fill('bas')
  await finish(page.getByRole('listbox'))
  await tags.press('Escape')
  await expect(tags).toHaveValue('')
  await tags.click()
  await expect(page.getByRole('listbox')).toHaveCount(0)
  await tags.fill('tri')
  await expect(page.getByRole('option')).toHaveText(['tri', 'trial'])
})

test('drawer slides from and back to the right edge', async ({ page }) => {
  await page.getByRole('button', { name: 'Open drawer' }).click()
  const drawer = page.getByRole('dialog', { name: 'Trace details' })
  await sample(drawer, 500)
  const entering = (await drawer.boundingBox())!.x
  await finish(drawer)
  const open = (await drawer.boundingBox())!.x
  expect(entering).toBeGreaterThan(open)
  await page.keyboard.press('Escape')
  await sample(drawer, 500)
  expect((await drawer.boundingBox())!.x).toBeGreaterThan(open)
  await finish(drawer)
  await expect(drawer).toBeHidden()
})

for (const name of ['Status', 'Run tags']) {
  test('reopening ' + name + ' during exit keeps options accessible', async ({ page }) => {
    const select = page.getByRole('combobox', { name, exact: true })
    await select.click()
    await finish(page.getByRole('listbox'))
    await page.keyboard.press('Escape')
    await sample(page.locator('.lui-options'), 300)
    await select.click()
    await expect(page.getByRole('option').first()).toBeVisible()
  })
}

test('toast scales in and leaves upwards on expiry', async ({ page }) => {
  await page.clock.install()
  await page.clock.pauseAt(Date.now() + 60_000)
  await page.getByRole('button', { name: 'Show toast' }).click()
  const toast = page.locator('.lui-toast')
  await sample(toast, 300)
  await expect(toast).toHaveScreenshot('toast-enter.png', { animations: 'allow' })
  await finish(toast)
  await page.clock.fastForward(3000)
  await expect(toast).toHaveAttribute('data-state', 'closed')
  await expect(toast).toHaveAttribute('inert')
  await sample(toast, 250)
  expect((await toast.boundingBox())!.y).toBeLessThan(20)
  await finish(toast)
  await expect(toast).toHaveCount(0)
})

test('accordion expands and collapses through intermediate heights', async ({ page }) => {
  const button = page.getByRole('button', { name: 'Artifacts' })
  const panel = page.getByRole('region', { name: 'Artifacts' })
  await button.click()
  await sample(panel, 200)
  await expect(page.locator('.lui-accordion')).toHaveScreenshot('accordion-expanding.png', {
    animations: 'allow',
  })
  const expanding = (await panel.boundingBox())!.height
  await finish(panel)
  const full = (await panel.boundingBox())!.height
  expect(expanding).toBeGreaterThan(0)
  expect(expanding).toBeLessThan(full)
  await button.click()
  await sample(panel, 200)
  const collapsing = (await panel.boundingBox())!.height
  expect(collapsing).toBeGreaterThan(0)
  expect(collapsing).toBeLessThan(full)
  await finish(panel)
  await expect(panel).toBeHidden()
})

test('tab indicator slides and resizes to the new tab', async ({ page }) => {
  const list = page.getByRole('tablist', { name: 'Experiment' })
  const indicator = list.locator('.indicator')
  const start = (await indicator.boundingBox())!
  const metrics = list.getByRole('tab', { name: 'Metrics' })
  await metrics.click()
  await sample(indicator, 250)
  expect((await indicator.boundingBox())!.x).toBeGreaterThan(start.x)
  expect((await indicator.boundingBox())!.x).toBeLessThan((await metrics.boundingBox())!.x)
  await expect(list).toHaveScreenshot('tabs-sliding.png', { animations: 'allow' })
  await finish(indicator)
  const end = (await indicator.boundingBox())!
  expect(end.x).toBeCloseTo((await metrics.boundingBox())!.x, 0)
  expect(end.width).toBeCloseTo((await metrics.boundingBox())!.width, 0)
})

test('controls ease hover, focus and checked states', async ({ page }) => {
  const button = page.getByRole('button', { name: 'Create', exact: true })
  await button.hover()
  await sample(button, 200)
  const input = page.getByRole('textbox', { name: 'Search' })
  await input.focus()
  await sample(page.locator('.lui-control').filter({ has: input }), 200)
  const checkbox = page.getByRole('checkbox', { name: 'Notify me' })
  await checkbox.click()
  await sample(checkbox, 200)
  const radio = page.getByRole('radio', { name: 'Ready' })
  await radio.click()
  await sample(radio.locator('.dot'), 200)
  const favorite = page.getByRole('button', { name: 'Favorite' })
  await favorite.click()
  await sample(favorite.locator('span'), 200)
  const toggle = page.getByRole('switch', { name: 'Auto save' })
  const thumb = toggle.locator('.thumb')
  const start = (await thumb.boundingBox())!.x
  await toggle.click()
  await sample(toggle, 200)
  await sample(thumb, 200)
  await expect(toggle).toHaveScreenshot('switch-sliding.png', { animations: 'allow' })
  const middle = (await thumb.boundingBox())!.x
  await finish(thumb)
  expect(middle).toBeGreaterThan(start)
  expect(middle).toBeLessThan((await thumb.boundingBox())!.x)
})

test('reduced motion still changes state and removes closed surfaces immediately', async ({
  page,
}) => {
  await page.emulateMedia({ reducedMotion: 'reduce' })
  await page.getByRole('button', { name: 'Show toast' }).hover()
  await expect(page.getByRole('tooltip')).toHaveCSS('opacity', '1')
  const tags = page.getByRole('combobox', { name: 'Model tags' })
  await tags.fill('bas')
  await expect(page.getByRole('option')).toHaveText(['bas', 'baseline'])
  await tags.press('Escape')
  await expect(page.locator('[role="listbox"]')).toHaveCount(0)
  await page.getByRole('button', { name: 'Open dialog' }).click()
  await expect(page.getByRole('dialog')).toBeVisible()
  await page.keyboard.press('Escape')
  await expect(page.locator('.lui-dialog, .lui-mask')).toHaveCount(0)
  await page.getByRole('button', { name: 'Show toast' }).click()
  await page.getByRole('button', { name: 'Dismiss notification' }).click()
  await expect(page.locator('.lui-toast')).toHaveCount(0)
  await page.getByRole('button', { name: 'Artifacts' }).click()
  await expect(page.getByRole('region', { name: 'Artifacts' })).toBeVisible()
  await page.getByRole('tab', { name: 'Metrics' }).click()
  await expect(page.getByRole('tabpanel', { name: 'Metrics' })).toBeVisible()
  const toggle = page.getByRole('switch', { name: 'Auto save' })
  await toggle.click()
  await expect(toggle).toBeChecked()
  expect(await page.evaluate(() => document.getAnimations().length)).toBe(0)
})
