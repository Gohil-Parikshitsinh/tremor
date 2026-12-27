import fs from 'node:fs'
import path from 'node:path'
import { fileURLToPath } from 'node:url'
import { expect, test } from '@playwright/test'

const __dirname = path.dirname(fileURLToPath(import.meta.url))

/**
 * Drives web/label.html end to end against a real running API + database
 * (not a mock): label 5 real fixture items by keyboard only, undo one, and
 * check the progress panel. Requires `make up` + `make seed` (or the
 * equivalent `uvicorn`/postgres processes) to already be running — this spec
 * does not start them.
 */

const API_BASE = process.env.PW_API_BASE_URL ?? 'http://localhost:8000'
const LABELLER = `pw-e2e-${Date.now()}`
const SAMPLE_NAME = `pw-e2e-${Date.now()}`
const SAMPLES_DIR = path.resolve(__dirname, '../../eval/labelling/samples')
const SAMPLE_PATH = path.join(SAMPLES_DIR, `${SAMPLE_NAME}.txt`)

let itemIds: string[] = []
const createdLabelIds: string[] = []

test.beforeAll(async () => {
  const res = await fetch(
    `${API_BASE}/v1/items?unlabelled_only=true&limit=5&offset=0`,
  )
  expect(res.ok, 'GET /v1/items must succeed — is the API running (make up / make seed)?').toBe(
    true,
  )
  const body = (await res.json()) as { items: { id: string }[] }
  expect(body.items.length, 'need at least 5 unlabelled fixture items to run this spec').toBe(5)
  itemIds = body.items.map((item) => item.id)

  fs.mkdirSync(SAMPLES_DIR, { recursive: true })
  fs.writeFileSync(
    SAMPLE_PATH,
    `# e2e test sample, written by web/e2e/labelling.spec.ts\n` +
      itemIds.map((id) => `${id} random`).join('\n') +
      '\n',
  )
})

test.afterAll(async () => {
  fs.rmSync(SAMPLE_PATH, { force: true })
  for (const labelId of createdLabelIds) {
    await fetch(`${API_BASE}/v1/labels/${labelId}?labeller=${encodeURIComponent(LABELLER)}`, {
      method: 'DELETE',
    }).catch(() => undefined)
  }
})

test('labels 5 items by keyboard only, undoes one, and tracks progress', async ({ page }) => {
  await page.goto('/label.html')

  await page.getByPlaceholder('e.g. priya').fill(LABELLER)
  await page.getByPlaceholder(/leave blank to label everything/).fill(SAMPLE_NAME)
  await page.getByRole('button', { name: 'Start labelling' }).click()

  await expect(page.getByRole('article', { name: 'Item to label' })).toBeVisible()

  async function submitAndWaitForLabel(keys: string[]): Promise<string> {
    const [response] = await Promise.all([
      page.waitForResponse(
        (res) => res.url().includes('/v1/labels') && res.request().method() === 'POST',
      ),
      (async () => {
        for (const key of keys) {
          await page.keyboard.press(key)
        }
      })(),
    ])
    const body = (await response.json()) as { id: string }
    return body.id
  }

  // item 1: rumour / high
  createdLabelIds.push(await submitAndWaitForLabel(['1', 'h']))
  await expect(page.getByText(/1 \/ 5 labelled/)).toBeVisible()

  // item 2: tension / medium
  createdLabelIds.push(await submitAndWaitForLabel(['2', 'm']))
  await expect(page.getByText(/2 \/ 5 labelled/)).toBeVisible()

  // item 3: normal
  createdLabelIds.push(await submitAndWaitForLabel(['3']))
  await expect(page.getByText(/3 \/ 5 labelled/)).toBeVisible()

  // item 4: rumour / low
  createdLabelIds.push(await submitAndWaitForLabel(['1', 'l']))
  await expect(page.getByText(/4 \/ 5 labelled/)).toBeVisible()

  // item 5: normal — this is the one we undo below
  const item5LabelId = await submitAndWaitForLabel(['3'])
  await expect(page.getByText(/5 \/ 5 labelled/)).toBeVisible()
  await expect(page.getByText(/rumour 2/)).toBeVisible()
  await expect(page.getByText(/normal 2/)).toBeVisible()

  // undo the last label (item 5's "normal") by keyboard
  const [deleteResponse] = await Promise.all([
    page.waitForResponse(
      (res) => res.url().includes('/v1/labels/') && res.request().method() === 'DELETE',
    ),
    page.keyboard.press('u'),
  ])
  expect(deleteResponse.ok()).toBe(true)
  // the undo already deleted this one; don't delete it again in afterAll.
  void item5LabelId

  await expect(page.getByText(/4 \/ 5 labelled/)).toBeVisible()
  await expect(page.getByText(/normal 1/)).toBeVisible()
})
