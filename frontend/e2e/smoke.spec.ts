import { expect, test } from '@playwright/test'

// Demo-readiness smoke test. Precondition: environment freshly reset (no H1 submitted yet) and
// the extraction model configured. Submits the happy-path sample through the UI and checks the
// live run view reaches a decision with all ten stages.

test('happy path: submit sample, watch the run, see the decision', async ({ page }) => {
  await page.goto('/')
  await page.evaluate(() => localStorage.setItem('paycare.role', 'ap_executive'))
  await page.goto('/invoices')
  await page.getByRole('button', { name: /Happy path/ }).click()
  await page.getByRole('button', { name: 'Submit' }).first().click()

  await expect(page).toHaveURL(/\/invoices\/\d+/)
  await expect(page.getByText('Ready for authorisation')).toBeVisible({ timeout: 150_000 })
  for (const stage of ['Intake', 'Document analysis', 'Extraction', 'Evidence verification', 'Vendor identification',
    'PO discovery', 'Line matching', 'Receipt check (GRN)', 'Tax, arithmetic & duplicates', 'Decision']) {
    await expect(page.getByText(new RegExp(`\\d+\\. ${stage.replace(/[()]/g, '\\$&')}`))).toBeVisible()
  }
  // AP Executive cannot authorise INR 6.9 lakh; the server-side limit is surfaced
  await expect(page.getByText(/exceeds your limit/)).toBeVisible({ timeout: 20_000 })
  await expect(page.getByText('Awaiting authorisation').first()).toBeVisible()
})

test('dashboard and review queue render', async ({ page }) => {
  await page.goto('/')
  await expect(page.getByRole('heading', { name: 'Finance command center' })).toBeVisible()
  await page.getByRole('link', { name: /Review Queue/ }).click()
  await expect(page.getByRole('heading', { name: 'Review queue' })).toBeVisible()
})
