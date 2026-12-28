import { expect, test } from './fixtures'

// Requires the hand-planted demo stories/alerts: run `make seed-demo` (not
// plain `make seed`, which no longer plants them — see docs/DETECTION.md).
const SCREENS: { name: string; path: string }[] = [
  { name: 'Overview', path: '/' },
  { name: 'Map', path: '/map' },
  { name: 'Alert queue', path: '/alerts' },
]

for (const screen of SCREENS) {
  test(`axe: ${screen.name} has no serious/critical violations`, async ({
    page,
    makeAxeBuilder,
  }) => {
    await page.goto(screen.path)
    await page.getByRole('heading', { level: 1 }).waitFor()
    const results = await makeAxeBuilder().analyze()
    const seriousOrCritical = results.violations.filter(
      (violation) => violation.impact === 'serious' || violation.impact === 'critical',
    )
    expect(seriousOrCritical, JSON.stringify(seriousOrCritical, null, 2)).toEqual([])
  })
}

test('axe: Alert detail has no serious/critical violations', async ({ page, makeAxeBuilder }) => {
  await page.goto('/alerts')
  await page.getByRole('table').getByRole('row').nth(1).getByRole('link').click()
  await page.getByRole('heading', { name: 'Alert detail' }).waitFor()
  const results = await makeAxeBuilder().analyze()
  const seriousOrCritical = results.violations.filter(
    (violation) => violation.impact === 'serious' || violation.impact === 'critical',
  )
  expect(seriousOrCritical, JSON.stringify(seriousOrCritical, null, 2)).toEqual([])
})

test('axe: Story detail has no serious/critical violations', async ({ page, makeAxeBuilder }) => {
  await page.goto('/map')
  await page.locator('.leaflet-interactive').first().click()
  await page.getByRole('link', { name: 'Open story' }).click()
  await page.getByRole('heading', { name: 'Items timeline' }).waitFor()
  const results = await makeAxeBuilder().analyze()
  const seriousOrCritical = results.violations.filter(
    (violation) => violation.impact === 'serious' || violation.impact === 'critical',
  )
  expect(seriousOrCritical, JSON.stringify(seriousOrCritical, null, 2)).toEqual([])
})
