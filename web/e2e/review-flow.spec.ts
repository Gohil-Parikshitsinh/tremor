import { execSync } from 'node:child_process'
import { expect, test } from './fixtures'

// Exercises the full human-review safeguard end to end: open an alert, read
// its evidence and reasoning, approve it with a note, and confirm it leaves
// the pending filter. Resets the alert back to `pending` afterwards (direct
// SQL against the local seeded Postgres) so the test is repeatable.
//
// Requires the hand-planted demo alert: run `make seed-demo` (not plain
// `make seed`, which no longer plants it — see docs/DETECTION.md).
const RAJKOT_ALERT_ID = 'df95e8d7-2bbd-5931-8780-f6b2de467b57'

test.afterEach(() => {
  try {
    execSync(
      `docker exec tremor-postgres-1 psql -U postgres -d tremor -c ` +
        `"update alerts set status='pending', reviewed_by=null, reviewed_at=null where id='${RAJKOT_ALERT_ID}'; ` +
        `delete from audit_log where entity_id='${RAJKOT_ALERT_ID}';"`,
    )
  } catch {
    // Best-effort cleanup; if it fails the next run's assertions will say why.
  }
})

test('open an alert, read the evidence, approve it with a note, and it leaves the pending filter', async ({
  page,
}) => {
  await page.goto(`/alerts/${RAJKOT_ALERT_ID}`)

  await expect(page.getByRole('heading', { name: 'Evidence' })).toBeVisible()
  await expect(page.getByRole('heading', { name: 'Agent reasoning' })).toBeVisible()

  await page.getByLabel('Reviewer name').fill('playwright-analyst')
  await page.getByLabel(/Note/).fill('Reviewed the evidence; approving for the demo.')
  await page.getByRole('button', { name: 'Approve' }).click()

  await expect(page.getByText('Alert approved.')).toBeVisible()
  await expect(page.getByRole('button', { name: 'Approve' })).toBeDisabled()

  await page.goto('/alerts')
  await page.getByLabel('Status').selectOption('pending')
  await expect(page.getByRole('table')).not.toContainText('Market vendor dispute')
})
