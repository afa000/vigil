import { defineConfig } from '@playwright/test'

const python =
  process.env.VIGIL_PYTHON ||
  (process.platform === 'win32' ? '../.venv/Scripts/python.exe' : '../.venv/bin/python')
const baseURL = 'http://127.0.0.1:18765'

export default defineConfig({
  testDir: './tests',
  workers: 1,
  timeout: 20000,
  expect: { timeout: 4000 },
  use: { baseURL, channel: 'chrome', viewport: { width: 1440, height: 920 } },
  webServer: {
    command: `"${python}" ../dashboard_api.py --temporary --port 18765`,
    url: baseURL + '/api/state',
    reuseExistingServer: false,
  },
})
