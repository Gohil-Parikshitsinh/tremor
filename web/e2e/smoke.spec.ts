import { expect, test } from './fixtures'

/**
 * One smoke check per screen against the real, seeded API (no mocking).
 *
 * Requires the hand-planted demo stories/alerts: run `make seed-demo` (not
 * plain `make seed`, which no longer plants them — see docs/DETECTION.md).
 */

test('Overview screen loads with stats, map and the newest high-severity alerts', async ({
  page,
}) => {
  await page.goto('/')
  await expect(page.getByRole('heading', { name: 'Overview', level: 1 })).toBeVisible()
  await expect(page.getByText('Pending alerts', { exact: true })).toBeVisible()
  await expect(page.locator('.leaflet-container')).toBeVisible()
})

test('Map screen loads with the hotspot map and an accessible list', async ({ page }) => {
  await page.goto('/map')
  await expect(page.getByRole('heading', { name: 'Map', level: 1 })).toBeVisible()
  await expect(page.locator('.leaflet-container')).toBeVisible()
  await expect(page.getByRole('heading', { name: 'Hotspots (list view)' })).toBeVisible()
})

test('Alert queue screen loads with filters and a table of alerts', async ({ page }) => {
  await page.goto('/alerts')
  await expect(page.getByRole('heading', { name: 'Alert queue', level: 1 })).toBeVisible()
  await expect(page.getByLabel('Status')).toBeVisible()
  await expect(page.getByRole('table')).toBeVisible()
})

test('Alert detail screen loads with evidence, reasoning and the review panel', async ({
  page,
}) => {
  await page.goto('/alerts')
  await page.getByRole('table').getByRole('row').nth(1).getByRole('link').click()
  await expect(page.getByRole('heading', { name: 'Alert detail', level: 1 })).toBeVisible()
  await expect(page.getByRole('heading', { name: 'Evidence' })).toBeVisible()
  await expect(page.getByRole('heading', { name: 'Agent reasoning' })).toBeVisible()
  await expect(page.getByRole('heading', { name: 'Review' })).toBeVisible()
  // Approve/Dismiss only ever appear here, below evidence and reasoning.
  await expect(page.getByRole('button', { name: 'Approve' })).toBeVisible()
  await expect(page.getByRole('button', { name: 'Dismiss' })).toBeVisible()
})

test('Story detail screen loads with items, signals and linked alerts', async ({ page }) => {
  await page.goto('/map')
  await page.locator('.leaflet-interactive').first().click()
  await page.getByRole('link', { name: 'Open story' }).click()
  await expect(page.getByRole('heading', { name: 'Signals over time' })).toBeVisible()
  await expect(page.getByRole('heading', { name: 'Linked alerts' })).toBeVisible()
  await expect(page.getByRole('heading', { name: 'Items timeline' })).toBeVisible()
})

test('review actions never appear in the queue table', async ({ page }) => {
  await page.goto('/alerts')
  await expect(page.getByRole('table')).toBeVisible()
  await expect(page.getByRole('button', { name: 'Approve' })).toHaveCount(0)
  await expect(page.getByRole('button', { name: 'Dismiss' })).toHaveCount(0)
})
