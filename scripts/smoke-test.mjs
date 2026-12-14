// End-to-end smoke test of a deployed (or local) stack through the real UI.
//
//   FRONTEND_URL=https://<project>.pages.dev \
//   API_URL=https://vacation-api.onrender.com \
//   DEMO_PASSWORD=<the DEMO_PASSWORD set on Render> \
//   node scripts/smoke-test.mjs
//
// Needs Playwright (npm i -D playwright && npx playwright install chromium).
// It creates ONE real vacation request (notes "smoke test <timestamp>") for
// noa@company.test, approves it as manager@company.test, and checks the
// calendar and the employee's notification. Exits non-zero on any failure.

import { createRequire } from 'node:module'

// require() (unlike import) also finds a globally installed Playwright via NODE_PATH.
const { chromium } = createRequire(import.meta.url)('playwright')

const FRONTEND_URL = (process.env.FRONTEND_URL ?? '').replace(/\/+$/, '')
const API_URL = (process.env.API_URL ?? '').replace(/\/+$/, '')
const PASSWORD = process.env.DEMO_PASSWORD
const EMPLOYEE = process.env.EMPLOYEE_EMAIL ?? 'noa@company.test'
const MANAGER = process.env.MANAGER_EMAIL ?? 'manager@company.test'
if (!FRONTEND_URL || !API_URL || !PASSWORD) {
  console.error('Set FRONTEND_URL, API_URL and DEMO_PASSWORD')
  process.exit(2)
}

const step = (msg) => console.log(`✓ ${msg}`)
const fail = (msg) => { throw new Error(msg) }

async function apiJson(path, init = {}) {
  const res = await fetch(`${API_URL}${path}`, init)
  const body = await res.json().catch(() => null)
  return { res, body }
}

async function login(page, email) {
  await page.goto(`${FRONTEND_URL}/login`)
  await page.getByLabel('Email').fill(email)
  await page.getByLabel('Password').fill(PASSWORD)
  await page.getByRole('button', { name: 'Sign in' }).click()
  await page.waitForURL((u) => !u.pathname.startsWith('/login'), { timeout: 30_000 })
}

async function logout(page) {
  await page.evaluate(() => localStorage.clear())
}

const browser = await chromium.launch()
const page = await browser.newPage()
const consoleErrors = []
page.on('console', (m) => m.type() === 'error' && consoleErrors.push(m.text()))

try {
  // 1. API health (Render free/starter cold starts can take a while).
  const { res: h } = await apiJson('/health')
  if (!h.ok) fail(`API /health returned ${h.status}`)
  step('API /health is OK (database reachable)')

  // 2. Frontend loads, and a deep link works (SPA fallback).
  const r = await page.goto(`${FRONTEND_URL}/calendar`)
  if (!r.ok()) fail(`Frontend returned ${r.status()}`)
  step('Frontend serves the SPA (deep link /calendar)')

  // 3. Employee logs in via the UI (exercises CORS from the Pages origin).
  await login(page, EMPLOYEE)
  await page.getByRole('heading', { name: 'My requests' }).waitFor()
  step(`Employee login (${EMPLOYEE})`)

  // 4. Employee creates a request. Done from the page with its own token, so
  //    the call is a real cross-origin browser request; pick free dates.
  const notes = `smoke test ${new Date().toISOString()}`
  const created = await page.evaluate(async ({ api, notes }) => {
    const token = localStorage.getItem('timeoff.token')
    const headers = { 'Content-Type': 'application/json', Authorization: `Bearer ${token}` }
    for (let offset = 400; offset < 1400; offset += 7) {
      const d = new Date(Date.now() + offset * 86400000).toISOString().slice(0, 10)
      const res = await fetch(`${api}/requests`, {
        method: 'POST', headers, body: JSON.stringify({ start_date: d, end_date: d, notes }),
      })
      if (res.status === 201) return res.json()
      if (res.status !== 409) return { error: res.status, body: await res.text() }
    }
    return { error: 'no free date' }
  }, { api: API_URL, notes })
  if (created.error) fail(`Create request failed: ${JSON.stringify(created)}`)
  await page.reload()
  await page.getByText(notes).first().waitFor()
  step(`Employee request #${created.id} created and listed as pending`)
  await logout(page)

  // 5. Manager approves it in the UI.
  await login(page, MANAGER)
  await page.getByRole('heading', { name: 'Requests' }).waitFor()
  const row = page.getByRole('row').filter({ hasText: notes })
  await row.getByRole('button', { name: 'Approve' }).click()
  await page.getByRole('tab', { name: /Approved/ }).click()
  await page.getByRole('row').filter({ hasText: notes }).waitFor()
  step('Manager approved the request in the UI')

  // 6. Calendar API shows it (the UI calendar is checked for rendering only).
  const token = await page.evaluate(() => localStorage.getItem('timeoff.token'))
  const { body: cal } = await apiJson(
    `/calendar?from=${created.start_date}&to=${created.end_date}`,
    { headers: { Authorization: `Bearer ${token}` } },
  )
  if (!Array.isArray(cal) || !cal.some((x) => x.id === created.id)) fail('Approved request missing from calendar')
  await page.goto(`${FRONTEND_URL}/calendar`)
  await page.getByRole('heading', { name: 'Vacation calendar' }).waitFor()
  step('Calendar contains the approved request; calendar page renders')
  await logout(page)

  // 7. Worker: RabbitMQ -> worker -> notification row -> employee sees it.
  await login(page, EMPLOYEE)
  const deadline = Date.now() + 90_000
  let found = false
  while (Date.now() < deadline && !found) {
    found = await page.evaluate(async ({ api, id }) => {
      const token = localStorage.getItem('timeoff.token')
      const res = await fetch(`${api}/notifications`, { headers: { Authorization: `Bearer ${token}` } })
      return (await res.json()).some((n) => n.vacation_request_id === id)
    }, { api: API_URL, id: created.id })
    if (!found) await page.waitForTimeout(3000)
  }
  if (!found) fail('No notification within 90s: check the worker logs and RABBITMQ_URL')
  await page.reload()
  await page.getByRole('button', { name: /Notifications, \d+ unread/ }).click()
  await page.getByText(/was approved/).first().waitFor()
  step('Worker delivered the notification; it shows in the bell menu')

  if (consoleErrors.length) console.warn('Browser console errors:\n  ' + consoleErrors.join('\n  '))
  console.log('\nSMOKE TEST PASSED')
} catch (err) {
  await page.screenshot({ path: 'smoke-test-failure.png', fullPage: true }).catch(() => {})
  console.error(`✗ ${err.message}\n(screenshot: smoke-test-failure.png)`)
  if (consoleErrors.length) console.error('Browser console errors:\n  ' + consoleErrors.join('\n  '))
  process.exitCode = 1
} finally {
  await browser.close()
}
