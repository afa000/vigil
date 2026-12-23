import { test, expect, type Page } from '@playwright/test'

const button = (page: Page, name: string | RegExp) =>
  page.getByRole('button', { name, exact: typeof name === 'string' })
const dialog = (page: Page) => page.getByRole('dialog')

test.beforeEach(async ({ page, request }) => {
  const state = await (await request.get('/api/state')).json()
  const reset = await request.post('/api/command', {
    headers: { 'X-Vigil': state.token },
    data: { action: 'reset', version: state.version },
  })
  expect(reset.ok()).toBeTruthy()
  await page.goto('/')
  await expect(page.getByText('Good evening, Angel')).toBeVisible()
})

test('monitoring survives a reload and stops explicitly', async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 })
  await page.goto('/#inbox')
  await page.reload()
  await button(page, 'Monitor saved tasks').click()
  await button(page, 'Focus 30 min').click()
  await expect(button(page, 'End focus')).toBeVisible()
  await page.goto('/#inbox')
  await page.reload()
  await expect(button(page, 'End focus')).toBeVisible()
  await expect(page.getByText(/^Checked .* ready/)).toBeVisible({ timeout: 10000 })
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(390)
  await button(page, 'Stop monitoring').click()
  await expect(button(page, 'Monitor saved tasks')).toBeVisible()
})

test('remembered access and restart preferences are independent', async ({ page }) => {
  let enabled = false,
    pinned = false
  await page.route('**/api/inbox', async (route) => {
    const { action } = route.request().postDataJSON()
    if (action === 'monitor_start') enabled = true
    if (action === 'pin') pinned = true
    if (action === 'unpin') pinned = false
    await route.fulfill({
      json: {
        configured: true,
        connected: true,
        remembered: true,
        pinned,
        version: 1,
        expires: Date.now() / 1000 + 3000,
        labels: {},
        preview: null,
        monitor: { enabled, desktop: false, watch: false, windows: true, ready: 0, held: 0, sent: 0 },
      },
    })
  })
  await button(page, 'Live inbox').click()
  await button(page, 'Renew access').click()
  await expect(page.getByText('Gmail access renewed.')).toBeVisible()
  await expect(button(page, 'Resume after restart')).toHaveCount(0)
  await button(page, 'Monitor saved tasks').click()
  await button(page, 'Resume after restart').click()
  await button(page, 'Disable resume').click()
  await expect(button(page, 'Resume after restart')).toBeVisible()
  await expect(button(page, 'Enable desktop alerts')).toBeVisible()
})

test('temporary dashboard cannot start Google sign-in', async ({ page }) => {
  await button(page, 'Live inbox').click()
  await expect(button(page, 'Check setup')).toBeVisible()
  await expect(button(page, 'Continue to Google')).toHaveCount(0)
})

test('Gmail preview waits for a label and allows pausing', async ({ page }) => {
  const calls: string[] = []
  await page.route('**/api/inbox', async (route) => {
    const { action, label } = route.request().postDataJSON()
    calls.push(action)
    await route.fulfill({
      json: {
        configured: true,
        connected: true,
        expires: Date.now() / 1000 + 600,
        version: calls.length,
        labels: action === 'status' ? {} : { L: 'Recruiting' },
        paused: action === 'pause',
        preview:
          action === 'check'
            ? { label, days: 7, checked: new Date().toISOString(), count: 0, threads: 0, items: [] }
            : null,
      },
    })
  })
  await button(page, 'Live inbox').click()
  await button(page, 'Load labels').click()
  await expect(button(page, 'Check messages')).toBeDisabled()
  await page.getByLabel('Gmail label').selectOption('L')
  await button(page, 'Check messages').click()
  await expect(page.getByText(/No matching messages/)).toBeVisible()
  await button(page, 'Pause Gmail').click()
  await expect(button(page, 'Resume Gmail')).toBeVisible()
  await expect(button(page, 'Check messages')).toBeDisabled()
  expect(calls.filter((x) => x !== 'status')).toEqual(['labels', 'check', 'pause'])
})

test('local comparison pairs results and opens the model evidence', async ({ page }) => {
  const calls: string[] = []
  await page.route('**/api/inbox', async (route) => {
    const { action, label, index } = route.request().postDataJSON()
    calls.push(action)
    const checked = new Date().toISOString()
    const review = { thread: 1, outcome: 'REVIEW', reason: 'Verify', due: null }
    const preview = {
      label,
      days: 7,
      checked,
      count: 1,
      threads: 1,
      comparison: { model: 'gemma4:12b', seconds: 2, failed: 0 },
      groups: [
        {
          action: 'Schedule interview',
          method: 'model',
          state: 'Likely booked',
          indices: [1],
          evidence: { line: 0 },
        },
      ],
      items: [
        { ...review, method: 'rules', action: 'Check original message', task: false },
        { ...review, method: 'model', action: 'Schedule interview', task: true, estimate: checked },
      ],
    }
    await route.fulfill({
      json:
        action === 'receipt'
          ? { received: checked, quote: 'Interview details at 2:30 PM' }
          : action === 'source'
            ? {
                received: checked,
                quote: 'Evidence row ' + index,
                timing: 'Invitation expires in two days',
              }
            : {
                configured: true,
                connected: true,
                expires: Date.now() / 1000 + 600,
                version: calls.length,
                labels: { L: 'Recruiting' },
                paused: false,
                preview: action === 'compare' ? preview : null,
              },
    })
  })
  await button(page, 'Live inbox').click()
  await expect(button(page, 'Compare locally')).toBeDisabled()
  await page.getByLabel('Gmail label').selectOption('L')
  await button(page, 'Compare locally').click()
  await expect(page.getByText('Rules · 0 proposals')).toBeVisible()
  await expect(page.getByText('Gemma · 1 proposal')).toBeVisible()
  await expect(page.getByText('Gemma · 1 group · 0 completions inferred from mail')).toBeVisible()
  await expect(page.getByText('Likely booked')).toBeVisible()
  await button(page, 'Later evidence').click()
  await expect(dialog(page)).toContainText('Interview details at 2:30 PM')
  await button(page, 'Close').click()
  await expect(page.getByText(/Estimated expiry ·/)).toBeVisible()
  await button(page, /Schedule interview/).click()
  await expect(dialog(page)).toContainText('Evidence row 1')
  await expect(dialog(page)).toContainText('Invitation expires in two days')
  expect(calls.filter((x) => x !== 'status')).toEqual(['compare', 'receipt', 'source'])
})

test('local chat handles follow-ups, cancel and explicit feedback confirmation on mobile', async ({
  page,
}) => {
  const task = {
    id: 'x',
    revision: 1,
    title: 'Prepare portfolio',
    action: 'Portfolio',
    due: null,
    state: 'active',
    wake: null,
  }
  const changes: string[] = []
  await page.route('**/api/inbox', async (route) => {
    const data = route.request().postDataJSON()
    if (data.action !== 'status') {
      changes.push(data.action)
      expect(data.task_id).toBe('x')
      expect(data.revision).toBe(1)
      expect(data.feedback).toBe('later')
      task.revision++
    }
    await route.fulfill({ json: { version: 1, labels: {}, preview: null, tasks: [task] } })
  })
  await page.route('**/api/ask', async (route) => {
    const data = route.request().postDataJSON()
    expect(Object.keys(data).every((k) => ['question', 'previous'].includes(k))).toBeTruthy()
    await route.fulfill({ json: { topic: data.previous ? 'why' : 'review', method: 'Rules' } })
  })
  await button(page, 'Live inbox').click()
  await page.setViewportSize({ width: 390, height: 844 })
  const chat = page.getByRole('region', { name: 'Ask Vigil' })
  await chat.getByLabel('Ask a question').fill('What needs review?')
  await button(page, 'Send question').click()
  await expect(chat).toContainText('1 to verify')
  await button(page, 'Why that one?').click()
  await expect(chat).toContainText('deadline check')
  await button(page, 'Rate this task').click()
  await dialog(page).getByText('Cancel').click()
  expect(changes).toEqual([])
  await button(page, 'Rate this task').click()
  await dialog(page).getByLabel('Feedback choice').selectOption('later')
  await button(page, 'Save feedback').click()
  await expect(chat.getByRole('log')).toBeEmpty()
  expect(changes).toEqual(['rate'])
  await chat.getByLabel('Ask a question').fill('Private question')
  await button(page, 'Clear chat').click()
  await expect(chat.getByLabel('Ask a question')).toHaveValue('')
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(390)
})

test('briefing example is read-only and mobile friendly', async ({ page }) => {
  await button(page, 'Live inbox').click()
  await page.setViewportSize({ width: 390, height: 844 })
  const brief = page.getByRole('region', { name: 'Daily briefing' })
  await button(page, 'See an example').click()
  await expect(brief.getByRole('listitem').first()).toContainText('Confirm interview slot')
  await expect(brief).toContainText('earliest deadline first')
  await expect(brief).toContainText('No deadline')
  await brief.getByText('How Vigil ranks tasks').click()
  await brief.getByLabel('Feedback for Update portfolio').selectOption('now')
  await button(page, 'Preview my order').click()
  await expect(brief).toContainText('From #2 to #1')
  await expect(brief.getByRole('listitem').first()).toContainText('Confirm interview slot')
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(390)
  await button(page, 'Close example').click()
  await expect(brief).toContainText('No active tasks')
  await button(page, 'See an example').click()
  await expect(brief).toContainText('0 ratings')
})

test('rate, compare and remove feedback on a saved task', async ({ page }) => {
  const tasks = ['Record A', 'Record B'].map((title, i) => ({
    title,
    id: String(i),
    action: title,
    revision: 1,
    state: 'active',
    due: null,
    wake: null,
    feedback: null as string | null,
  }))
  await page.route('**/api/inbox', async (route) => {
    const data = route.request().postDataJSON()
    if (data.action !== 'status') {
      expect(data.action).toBe('rate')
      expect(data.task_id).toBe('1')
      expect(data.revision).toBe(tasks[1].revision)
      tasks[1].revision++
      tasks[1].feedback = data.feedback === 'clear' ? null : data.feedback
    }
    await route.fulfill({
      json: { configured: false, connected: false, labels: {}, version: 1, preview: null, tasks },
    })
  })
  await button(page, 'Live inbox').click()
  const brief = page.getByRole('region', { name: 'Daily briefing' })
  const select = brief.getByLabel('Feedback for Record B')
  await select.selectOption('now')
  await expect(brief).toContainText('1 rating')
  await expect(brief.getByRole('button', { name: /Record/ }).first()).toHaveText('Record A')
  await button(page, 'Preview my order').click()
  await expect(brief.getByRole('button', { name: /Record/ }).first()).toHaveText('Record B')
  await select.selectOption('incorrect')
  await expect(brief).toContainText('Excluded from learning')
  await button(page, 'Clear feedback').click()
  await expect(select).toHaveValue('')
})

test('manage a saved task offline across reloads and forget it', async ({ page }) => {
  const task = {
    id: 't',
    revision: 1,
    title: 'Send records',
    action: 'Submit transcript',
    state: 'active',
    due: null as string | null,
    wake: null as string | null,
  }
  let forgotten = false
  await page.route('**/api/inbox', async (route) => {
    const data = route.request().postDataJSON()
    if (data.action !== 'status') {
      expect(data.task_id).toBe(task.id)
      expect(data.revision).toBe(task.revision)
      task.revision++
      if (data.action === 'edit') {
        expect(data.minutes).toBe(35)
        expect(data.important).toBe(true)
        task.title = data.title
        task.due = data.due
      }
      if (data.action === 'snooze') task.wake = data.wake
      if (data.action === 'restore') {
        task.state = 'active'
        task.wake = null
      }
      if (data.action === 'complete') task.state = 'done'
      if (data.action === 'forget') forgotten = true
    }
    await route.fulfill({
      json: {
        configured: false,
        connected: false,
        labels: {},
        version: 1,
        preview: null,
        tasks: forgotten ? [] : [task],
      },
    })
  })
  await page.setViewportSize({ width: 390, height: 844 })
  await page.goto('/#inbox')
  await page.reload()
  await button(page, 'Edit').click()
  await page.getByLabel('Task title').fill('Send revised records')
  await page.getByLabel('Estimated minutes (optional)').fill('35')
  await page.getByLabel('Mark as important').check()
  await button(page, 'Save changes').click()
  const brief = page.getByRole('region', { name: 'Daily briefing' })
  await brief.getByRole('button', { name: 'Send revised records' }).click()
  await expect(page.locator('#saved-t')).toBeFocused()
  await expect(
    page.getByRole('region', { name: 'Saved tasks' }).getByText('Send revised records'),
  ).toBeVisible()
  await button(page, 'Snooze').click()
  await button(page, 'Snooze task').click()
  await expect(brief).toContainText('1 snoozed')
  await button(page, 'Wake now').click()
  await button(page, 'Done').click()
  await expect(page.getByText('Completed and dismissed (1)')).toBeVisible()
  await page.reload()
  await page.getByText('Completed and dismissed (1)').click()
  await button(page, 'Reopen').click()
  await expect(button(page, 'Done')).toBeVisible()
  await button(page, 'Forget').click()
  await button(page, 'Forget task').click()
  await expect(page.getByText('Send revised records')).toHaveCount(0)
  expect(forgotten).toBeTruthy()
})

test('correct a vague time, verify replacement check, reload and complete', async ({ page }) => {
  await button(page, /^Submit transcript/).click()
  await expect(dialog(page)).toContainText('transcript soon')
  await button(page, 'Correct').click()
  await page.getByLabel('Deadline (EST)').fill('2027-01-14T21:10')
  await button(page, 'Save deadline').click()
  await expect(dialog(page)).toContainText('8:10 PM EST')
  await page.reload()
  await button(page, /^Submit transcript/).click()
  await expect(dialog(page)).toContainText('Revision 2')
  await button(page, 'Done').click()
  await expect(button(page, /^Submit transcript/)).toHaveCount(0)
  await button(page, 'Reminders').click()
  await button(page, 'Done').click()
  await expect(button(page, /^Submit transcript/)).toBeVisible()
})

test('preview both settings, hold an alert, inspect extension and end focus', async ({ page }) => {
  await button(page, 'Start focus').click()
  await expect(dialog(page)).toContainText('1 deadline will pass')
  const urgent = dialog(page).getByRole('switch')
  await urgent.check()
  await expect(dialog(page)).toContainText('Alert at 7:00 PM')
  await urgent.uncheck()
  await button(page, 'Confirm focus').click()
  await button(page, /Held in focus/).click()
  await expect(button(page, /^Confirm interview slot Meridian Labs/)).toBeVisible()
  await button(page, /Demo clock/).click()
  await dialog(page).getByRole('button', { name: '30 min' }).click()
  await button(page, 'Overview').click()
  await button(page, /^Complete coding assessment/).click()
  await expect(dialog(page)).toContainText('10:30 PM EST')
  await expect(dialog(page)).toContainText('8:45 PM EST')
  await expect(dialog(page)).toContainText('9:30 PM EST')
  await page.keyboard.press('Escape')
  await button(page, 'End focus').click()
  await expect(button(page, /^Confirm interview slot Meridian Labs/)).toContainText('Alert logged')
})

test('mobile navigation, manual reminder, search, pause and reset', async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 })
  await button(page, 'Add reminder').click()
  await page.getByLabel('Reminder title').fill('Prepare recruiter questions')
  await dialog(page).getByRole('button', { name: 'Add reminder' }).click()
  await expect(button(page, /^Prepare recruiter/)).toBeVisible()
  await button(page, 'Open navigation').click()
  await button(page, 'Reminders').click()
  await page.getByRole('searchbox').fill('questions')
  await expect(page.locator('.task')).toHaveCount(1)
  await button(page, 'Open navigation').click()
  await button(page, 'Pause Vigil').click()
  await dialog(page).getByRole('button', { name: 'Pause Vigil' }).click()
  await button(page, 'Resume').click()
  await expect(page.getByRole('status')).toContainText('Vigil resumed')
  await button(page, /7:00 PM EST/).click()
  await button(page, 'Reset demo').click()
  await dialog(page).getByRole('button', { name: 'Reset demo' }).click()
  await expect(button(page, /^Prepare recruiter/)).toHaveCount(0)
})

test('stale completion from a second tab cannot erase a snooze', async ({ page, context }) => {
  const other = await context.newPage()
  await other.goto('/')
  await button(other, /^Confirm interview slot Meridian Labs/).click()
  await button(page, /^Confirm interview slot Meridian Labs/).click()
  await button(page, 'Snooze').click()
  await button(page, 'Save snooze').click()
  await expect(dialog(page)).toContainText('7:15 PM EST')
  await button(other, 'Done').click()
  await expect(other.getByRole('alert')).toContainText('another tab')
  await expect(button(other, /^Confirm interview slot Meridian Labs/)).toContainText('Snoozed')
})

test('overview fits desktop, tablet and phone widths', async ({ page }) => {
  for (const width of [1536, 1280, 1120, 1024, 834, 768, 390, 320]) {
    await page.setViewportSize({ width, height: 840 })
    expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBe(width)
  }
})

function silence(samples: number) {
  const wav = Buffer.alloc(samples * 2 + 44)
  wav.write('RIFF')
  wav.writeUInt32LE(wav.length - 8, 4)
  wav.write('WAVEfmt ', 8)
  wav.writeUInt32LE(16, 16)
  wav.writeUInt16LE(1, 20)
  wav.writeUInt16LE(1, 22)
  wav.writeUInt32LE(16000, 24)
  wav.writeUInt32LE(32000, 28)
  wav.writeUInt16LE(2, 32)
  wav.writeUInt16LE(16, 34)
  wav.write('data', 36)
  wav.writeUInt32LE(wav.length - 44, 40)

  return wav
}

async function fakeMic(page: Page) {
  await page.evaluate(() => {
    navigator.mediaDevices.getUserMedia = async () => {
      const ctx = new AudioContext()
      const dest = ctx.createMediaStreamDestination()
      const pulse = () => {
        const osc = ctx.createOscillator()
        osc.connect(dest)
        osc.start()
        osc.stop(ctx.currentTime + 0.45)
      }
      Object.assign(window, { pulse, track: dest.stream.getAudioTracks()[0] })
      return dest.stream
    }
  })
  return () => page.evaluate(() => Reflect.get(window, 'pulse')())
}

test('hands-free gates questions, pauses during speech, resumes and stops', async ({ page }) => {
  await button(page, 'Live inbox').click()
  await page.setViewportSize({ width: 390, height: 844 })
  const pulse = await fakeMic(page)
  const enabled = () => page.evaluate(() => Reflect.get(window, 'track').enabled)
  const ready = page.getByText(/^Listening for/)
  let clips = 0,
    plays = 0
  const questions: string[] = []
  await page.route('**/api/voice/wake', async (route) => {
    expect(route.request().headers()['x-vigil-followup']).toBeUndefined()
    clips++
    const question = clips === 2 ? 'What needs review?' : 'What about the second one?'
    await route.fulfill({ json: clips === 1 ? { action: 'ignore' } : { action: 'ask', question } })
  })
  await page.route('**/api/ask', async (route) => {
    const { question, previous } = route.request().postDataJSON()
    if (questions.length) expect(previous).toBe('review')
    questions.push(question)
    await route.fulfill({ json: { topic: questions.length === 1 ? 'review' : 'why', method: 'rules' } })
  })
  await page.route('**/api/voice/speak', async (route) => {
    expect(await enabled()).toBe(false)
    plays++
    await route.fulfill({ contentType: 'audio/wav', body: silence(1600) })
  })
  expect(await page.evaluate(() => Reflect.has(window, 'track'))).toBeFalsy()
  await button(page, 'Enable hands-free').click()
  await expect(ready).toBeVisible()
  await pulse()
  await expect.poll(() => clips).toBe(1)
  await expect(ready).toBeVisible()
  expect(questions).toEqual([])
  for (const count of [1, 2]) {
    await pulse()
    await expect.poll(() => plays).toBe(count)
    await expect(ready).toBeVisible()
    expect(await enabled()).toBe(true)
  }
  expect(questions).toEqual(['What needs review?', 'What about the second one?'])
  await page.keyboard.press('Escape')
  expect(await page.evaluate(() => Reflect.get(window, 'track').readyState)).toBe('ended')
  await button(page, 'Enable hands-free').click()
  await expect(ready).toBeVisible()
  await page.evaluate(() => window.dispatchEvent(new Event('blur')))
  await expect(button(page, 'Enable hands-free')).toBeVisible()
  expect(await page.evaluate(() => Reflect.get(window, 'track').readyState)).toBe('ended')
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(390)
})

test('quick follow-ups open only after answers, expire and reset on stop', async ({ page }) => {
  const tasks = ['Review form', 'Check invite'].map((title, i) => ({
    id: String(i),
    title,
    action: 'Review',
    revision: 1,
    state: 'active',
    due: null,
    wake: null,
  }))
  await page.route('**/api/inbox', (route) =>
    route.fulfill({ json: { version: 1, labels: {}, tasks, preview: null } }),
  )
  await button(page, 'Live inbox').click()
  const pulse = await fakeMic(page)
  const flags: boolean[] = []
  const questions = ['What needs review?', 'What about the second one?', 'When is it due?']
  await page.route('**/api/voice/wake', (route) => {
    const question = questions[flags.length]
    flags.push(route.request().headers()['x-vigil-followup'] === '1')
    return route.fulfill({ json: question ? { action: 'ask', question } : { action: 'ignore' } })
  })
  await page.route('**/api/voice/speak', (route) =>
    route.fulfill({ contentType: 'audio/wav', body: silence(1600) }),
  )
  await page.clock.install()
  await button(page, 'Quick follow-ups off').click()
  await button(page, 'Enable hands-free').click()
  await expect(page.getByText(/^Listening for/)).toBeVisible()
  const open = page.getByText(/^Follow-up open/)
  for (let i = 0; i < 3; i++) {
    await pulse()
    await expect.poll(() => flags.length).toBe(i + 1)
    await expect(open).toBeVisible()
  }
  const log = page.getByRole('log', { name: 'Conversation' })
  await expect(log).toContainText('Item 2. No confirmed deadline')
  await expect(log.locator('ol').last()).toHaveAttribute('start', '2')
  await page.clock.fastForward(8100)
  await expect(page.getByText(/^Listening for/)).toBeVisible()
  await pulse()
  await expect.poll(() => flags).toEqual([false, true, true, false])
  await page.keyboard.press('Escape')
  await expect(button(page, 'Quick follow-ups off')).toBeVisible()
})

test('push to talk stops the track, waits for review and only reads on demand', async ({ page }) => {
  await button(page, 'Live inbox').click()
  await page.setViewportSize({ width: 390, height: 844 })
  await page.evaluate(() => {
    navigator.mediaDevices.getUserMedia = async () => {
      const context = new AudioContext()
      const output = context.createMediaStreamDestination()
      const tone = context.createOscillator()
      tone.connect(output)
      tone.start()
      Object.assign(window, { toneContext: context, track: output.stream.getAudioTracks()[0] })
      return output.stream
    }
  })
  let asks = 0,
    plays = 0
  await page.route('**/api/voice/listen', async (route) => {
    const pcm = route.request().postDataBuffer()!
    expect(pcm.length).toBeGreaterThanOrEqual(6400)
    expect(pcm.some((v) => v !== 0)).toBeTruthy()
    await route.fulfill({ json: { transcript: 'what needs review', recognizer: 'whisper' } })
  })
  await page.route('**/api/ask', async (route) => {
    asks++
    expect(route.request().postDataJSON().question).toBe('What needs review?')
    await route.fulfill({ json: { topic: 'review', method: 'rules' } })
  })
  await page.route('**/api/voice/speak', async (route) => {
    plays++
    await route.fulfill({ contentType: 'audio/wav', body: silence(160000) })
  })
  const mic = button(page, 'Hold to talk')
  await mic.hover()
  await page.mouse.down()
  await expect(page.getByText(/^Listening…/)).toBeVisible()
  await page.waitForFunction(() => Reflect.get(window, 'toneContext').currentTime > 0.6)
  await page.mouse.up()
  const draft = page.getByLabel('Ask a question')
  await expect(draft).toHaveValue('what needs review')
  await expect(page.getByText('Whisper · Check your words before sending.')).toBeVisible()
  expect(await page.evaluate(() => Reflect.get(window, 'track').readyState)).toBe('ended')
  expect(asks).toBe(0)
  await draft.fill('What needs review?')
  await button(page, 'Send question').click()
  await expect(button(page, 'Read reply')).toBeVisible()
  expect(plays).toBe(0)
  await button(page, 'Read reply').click()
  await expect.poll(() => plays).toBe(1)
  await button(page, 'Stop speaking').click()
  await expect(button(page, 'Read reply')).toBeVisible()
  await mic.focus()
  await page.keyboard.down('Space')
  await expect(page.getByText(/^Listening…/)).toBeVisible()
  await page.keyboard.press('Escape')
  await page.keyboard.up('Space')
  expect(await page.evaluate(() => Reflect.get(window, 'track').readyState)).toBe('ended')
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(390)
})

test('microphone denial leaves typing available', async ({ page }) => {
  await page.evaluate(() => {
    navigator.mediaDevices.getUserMedia = async () => {
      throw new Error('permission denied')
    }
  })
  await button(page, 'Live inbox').click()
  await button(page, 'Hold to talk').focus()
  await page.keyboard.down('Enter')
  await expect(page.getByText(/Check microphone permission/)).toBeVisible()
  await page.keyboard.up('Enter')
  await page.getByLabel('Ask a question').fill('What is due today?')
  await expect(button(page, 'Send question')).toBeEnabled()
})
test('chat requires a click before saving, including after a clarification', async ({ page }) => {
  await button(page, 'Live inbox').click()
  await page.setViewportSize({ width: 390, height: 844 })
  const chat = page.getByRole('region', { name: 'Ask Vigil' })
  const send = async (text: string) => {
    await chat.getByLabel('Ask a question').fill(text)
    await button(page, 'Send question').click()
  }
  const writes: string[] = []
  page.on('request', (request) => {
    if (request.url().endsWith('/api/inbox') && request.postDataJSON().action !== 'status')
      writes.push(request.postDataJSON().action)
  })
  await send('Remind me to rehearse my demo tomorrow at 3')
  await expect(chat).toContainText('When should I remind you')
  await send('Tomorrow at 3 PM')
  const panel = chat.getByRole('group', { name: 'Review task change' })
  await expect(panel).toContainText('rehearse my demo')
  await expect(chat.getByLabel('Ask a question')).toBeDisabled()
  await button(page, 'Cancel change').click()
  await expect(chat).toContainText('Nothing changed')
  expect(writes).toEqual([])
  await send('Remind me to rehearse my demo in 30 minutes')
  await expect(panel).toContainText('Desktop alerts are off')
  await button(page, 'Confirm change').click()
  const saved = page.getByRole('region', { name: 'Saved tasks' })
  await expect(saved).toContainText('rehearse my demo')
  await page.reload()
  await expect(saved).toContainText('rehearse my demo')
  await send('Snooze rehearse my demo for 10 minutes')
  await button(page, 'Confirm change').click()
  await expect(saved).toContainText('Snoozed until')
  await send('Mark rehearse my demo as completed')
  await button(page, 'Confirm change').click()
  await expect(saved).toContainText('Completed')
  await expect(panel).toHaveCount(0)
  expect(writes).toEqual(['remind', 'snooze', 'complete'])
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(390)
})

test('a hands-free change reads back, closes the mic and expires without a write', async ({ page }) => {
  const writes: string[] = []
  await page.route('**/api/inbox', async (route) => {
    const cmd = route.request().postDataJSON()
    if (cmd.action !== 'status') writes.push(cmd.action)
    await route.fulfill({
      json: {
        version: 1,
        labels: {},
        tasks: [
          {
            id: 't1',
            title: 'Review portfolio',
            revision: 1,
            state: 'active',
            action: 'Review',
            due: null,
            wake: null,
          },
        ],
      },
    })
  })
  await button(page, 'Live inbox').click()
  await page.evaluate(() => {
    navigator.mediaDevices.getUserMedia = async () => {
      const ctx = new AudioContext()
      const dest = ctx.createMediaStreamDestination()
      const tone = ctx.createOscillator()
      tone.connect(dest)
      Object.assign(window, {
        track: dest.stream.getAudioTracks()[0],
        speak: () => {
          tone.start()
          tone.stop(ctx.currentTime + 0.45)
        },
      })
      return dest.stream
    }
  })
  await page.route('**/api/voice/wake', (route) =>
    route.fulfill({ json: { action: 'ask', question: 'Prioritize my portfolio' } }),
  )
  let readback = ''
  await page.route('**/api/voice/speak', async (route) => {
    readback = route.request().postData()!
    await route.fulfill({ contentType: 'audio/wav', body: silence(1600) })
  })
  await page.clock.install()
  await button(page, 'Enable hands-free').click()
  await expect(page.getByText(/^Listening for/)).toBeVisible()
  await page.evaluate(() => Reflect.get(window, 'speak')())
  await expect(button(page, 'Confirm change')).toBeVisible()
  await expect.poll(() => page.evaluate(() => Reflect.get(window, 'track').readyState)).toBe('ended')
  expect(readback).toContain('Review portfolio')
  await expect(button(page, 'Enable hands-free')).toBeDisabled()
  await page.clock.fastForward(61000)
  await expect(button(page, 'Confirm change')).toHaveCount(0)
  await expect(page.getByText(/Change expired/)).toBeVisible()
  expect(writes).toEqual([])
})
