const test = require('node:test')
const assert = require('node:assert/strict')
const vm = require('node:vm')
const fs = require('node:fs')
const path = require('node:path')

const ROOT = path.resolve(__dirname, '..')
const readFile = rel => fs.readFileSync(path.join(ROOT, rel), 'utf8')

function createAppHarness({ platform = 'devtools', envVersion = 'develop', requestHandler, loginHandler } = {}) {
  let appDef
  const storage = new Map()
  const configSource = readFile('config.js')
  const appSource = readFile('app.js')

  const wx = {
    getDeviceInfo: () => ({ platform }),
    getAccountInfoSync: () => ({ miniProgram: { envVersion } }),
    getStorageSync: key => storage.get(key),
    setStorageSync: (key, value) => storage.set(key, value),
    removeStorageSync: key => storage.delete(key),
    login: opts => (loginHandler ? loginHandler(opts) : opts.success({ code: 'wx-code' })),
    request: opts => requestHandler(opts),
    uploadFile: () => {},
  }

  const configMod = { exports: {} }
  vm.runInNewContext(configSource, { module: configMod, exports: configMod.exports, wx })

  const appSandbox = {
    require: id => {
      if (id === './config') return configMod.exports
      throw new Error('Unexpected require: ' + id)
    },
    App: def => { appDef = def },
    wx,
    console,
  }
  vm.runInNewContext(appSource, appSandbox)
  return { app: appDef, config: configMod.exports, storage }
}

test('app.js login rejects cleanly on null/502 response and clears loginPromise for retry', async () => {
  let calls = 0
  const { app } = createAppHarness({
    requestHandler: ({ success }) => {
      calls++
      if (calls === 1) success({ statusCode: 502, data: null })
      else success({ statusCode: 200, data: { token: 'fresh-token' } })
    },
  })

  await assert.rejects(() => app.login(true), /微信登录失败/)
  assert.equal(app.globalData.loginPromise, null)
  const token = await app.login(true)
  assert.equal(token, 'fresh-token')
  assert.equal(app.globalData.loginPromise, null)
})

test('app.js concurrent 401 responses do not wipe a newer session_token or trigger duplicate logins', async () => {
  let loginCount = 0
  const pending = []
  const { app, storage } = createAppHarness({
    requestHandler: opts => {
      if (opts.url.endsWith('/api/auth/wechat')) {
        loginCount++
        opts.success({ statusCode: 200, data: { token: 'new-token-' + loginCount } })
        return
      }
      pending.push(opts)
    },
  })

  storage.set('session_token', 'old-token')
  const p1 = app.request('/api/schedules')
  const p2 = app.request('/api/academic/binding')
  await new Promise(resolve => setImmediate(resolve))
  assert.equal(pending.length, 2)

  // First 401 rotates token from old-token -> new-token-1 and retries
  pending[0].success({ statusCode: 401, data: {} })
  await new Promise(resolve => setImmediate(resolve))
  assert.equal(storage.get('session_token'), 'new-token-1')
  assert.equal(loginCount, 1)

  // Second 401 (from the old-token request) arrives after rotation and must NOT wipe new-token-1
  pending[1].success({ statusCode: 401, data: {} })
  await new Promise(resolve => setImmediate(resolve))
  assert.equal(storage.get('session_token'), 'new-token-1')
  assert.equal(loginCount, 1)

  // Both retries succeed
  assert.equal(pending.length, 4)
  pending[2].success({ statusCode: 200, data: [{ id: 1 }] })
  pending[3].success({ statusCode: 200, data: { student: null } })
  const [r1, r2] = await Promise.all([p1, p2])
  assert.deepEqual(JSON.parse(JSON.stringify(r1)), [{ id: 1 }])
  assert.deepEqual(JSON.parse(JSON.stringify(r2)), { student: null })
})

test('config.js uses PROD_API_BASE_URL on real devices even when envVersion is develop', () => {
  const realPhone = createAppHarness({ platform: 'ios', envVersion: 'develop', requestHandler: () => {} })
  assert.equal(realPhone.config.apiBaseUrl, 'https://xushi.tanzeng.xyz')
  assert.equal(realPhone.config.devLogin, false)

  const devtools = createAppHarness({ platform: 'devtools', envVersion: 'develop', requestHandler: () => {} })
  assert.equal(devtools.config.apiBaseUrl, 'http://127.0.0.1:8000')
  assert.equal(devtools.config.devLogin, true)
})

test('index.js updateSemesterStatus and prepareImport handle local calendar dates accurately across timezones', () => {
  const prevTz = process.env.TZ
  try {
    process.env.TZ = 'Asia/Shanghai'
    let page
    vm.runInNewContext(readFile('pages/index/index.js'), {
      getApp: () => ({ request: async () => [] }),
      Page: def => { page = def },
      wx: { getStorageSync: () => '', getWindowInfo: () => ({ windowHeight: 800 }) },
    })
    page.setData = v => Object.assign(page.data, v)

    // Last day of a 20-week semester (2026-09-07 .. 2027-01-24) at 10:00 Asia/Shanghai
    page._semesterOriginal = '{}'
    page.setData({
      semesterWeeks: 20,
      semesterForm: { name: '秋季', term: '2026-2027-1', start_date: '2026-09-07', end_date: '2027-01-24' },
    })
    page.updateSemesterStatus(new Date(2027, 0, 24, 10, 0, 0))
    assert.equal(page.data.semesterStatusClass, 'active')
    assert.equal(page.data.semesterStatusText, '进行中 · 当前为第 20 周')

    // Week 1 Monday in negative UTC offset (America/Los_Angeles) must be week 1 (not week 0)
    process.env.TZ = 'America/Los_Angeles'
    page.updateSemesterStatus(new Date(2026, 8, 7, 10, 0, 0))
    assert.equal(page.data.semesterStatusClass, 'active')
    assert.equal(page.data.semesterStatusText, '进行中 · 当前为第 1 周')

    // prepareImport fallback computes exact 20*7-1 local end date without NaN or UTC shift
    page.setData({ schedule: { start_date: '2026-09-07' } })
    page.prepareImport({ name: 'custom.xlsx', path: '/tmp/custom.xlsx' })
    assert.equal(page.data.startDate, '2026-09-07')
    assert.equal(page.data.endDate, '2027-01-24')
  } finally {
    if (prevTz === undefined) delete process.env.TZ
    else process.env.TZ = prevTz
  }
})

test('index.js handles wallpaper cleanup/error, visible upload reload failure, toast icon, modal cleanup, and safe peer labels', async () => {
  let page
  const storage = new Map([['schedule_background', 'saved://old.jpg']])
  const removedFiles = []
  const toasts = []
  let sheetCount = 0
  const sandbox = {
    getApp: () => ({
      request: async () => { throw new Error('offline') },
      upload: async () => ({ imported: true, schedule_id: 99 }),
    }),
    Page: def => { page = def },
    setInterval: () => 1,
    clearInterval: () => {},
    wx: {
      getStorageSync: k => storage.get(k),
      setStorageSync: (k, v) => storage.set(k, v),
      removeStorageSync: k => storage.delete(k),
      getWindowInfo: () => ({ windowHeight: 800 }),
      showToast: opts => toasts.push(opts),
      getFileSystemManager: () => ({
        saveFile: ({ tempFilePath, success }) => success({ savedFilePath: 'saved://' + tempFilePath }),
        removeSavedFile: ({ filePath }) => removedFiles.push(filePath),
      }),
    },
  }
  vm.runInNewContext(readFile('pages/index/index.js'), sandbox)
  page.setData = v => Object.assign(page.data, v)

  // Wallpaper replacement removes old saved file, and onWallpaperError clears broken wallpaper
  page.setData({ backgroundPath: 'saved://old.jpg' })
  page.saveBackgroundFile('new.jpg')
  assert.deepEqual(removedFiles, ['saved://old.jpg'])
  assert.equal(page.data.backgroundPath, 'saved://new.jpg')
  page.onWallpaperError()
  assert.equal(page.data.backgroundPath, '')
  assert.equal(storage.has('schedule_background'), false)

  // Upload reload failure sets visible cacheNotice and triggers toast
  page.setData({ importFile: { name: 't.xlsx', path: '/tmp/t.xlsx' }, semesterName: '2026-2027-1', startDate: '2026-09-07', endDate: '2027-01-24' })
  await page.upload()
  assert.match(page.data.cacheNotice, /导入已完成/)
  assert.ok(toasts.some(t => /导入已完成/.test(t.title)))

  // toast passes icon argument
  page.toast('课表已更新', 'success')
  assert.equal(toasts[toasts.length - 1].icon, 'success')

  // onTermPickerTap mine branch blocks concurrent taps; malformed peer does not throw
  const origActionSheet = page.actionSheet
  page.actionSheet = async () => {
    sheetCount++
    return new Promise(resolve => { page._testResolveSheet = resolve })
  }
  page.setData({
    scheduleScope: 'mine',
    schedules: [{ id: 1, name: 'A' }, { id: 2, name: 'B' }],
    otherPeople: [{ student_id: 's1', term: '2026-2027-1', snapshot: {} }],
  })
  const tap1 = page.onTermPickerTap()
  const tap2 = page.onTermPickerTap()
  assert.equal(sheetCount, 1)
  page._testResolveSheet({ tapIndex: -1 })
  await Promise.all([tap1, tap2])

  // Real modal/actionSheet resolve cleanly when superseded or onUnload
  page.actionSheet = origActionSheet
  const m1 = page.modal({ title: 'First' })
  const m2 = page.modal({ title: 'Second' })
  assert.deepEqual(JSON.parse(JSON.stringify(await m1)), { confirm: false, cancel: true })
  const s1 = page.actionSheet(['One'])
  page.onUnload()
  assert.deepEqual(JSON.parse(JSON.stringify(await m2)), { confirm: false, cancel: true })
  assert.deepEqual(JSON.parse(JSON.stringify(await s1)), { tapIndex: -1 })
})

test('agent.js cancels poll timer, ignores stale poll errors, clears all account caches, and resolves modal onUnload', async () => {
  let page, timerSeq = 0
  const timers = new Map()
  const storage = new Map()
  const requests = []
  let rejectFirstPoll
  const sandbox = {
    require: () => ({}),
    getApp: () => ({
      globalData: { apiBaseUrl: 'https://example.com' },
      request: async (url, opts) => {
        requests.push({ url, opts })
        if (url === '/api/integrations/weixin/login') return { session_id: 'sess-1', qrcode_path: '/qr.png' }
        if (url === '/api/integrations/weixin/login/sess-1/poll') {
          return new Promise((_, reject) => { rejectFirstPoll = reject })
        }
        return {}
      },
    }),
    Page: def => { page = def },
    setTimeout: (cb, ms) => { const id = ++timerSeq; timers.set(id, { cb, ms }); return id },
    clearTimeout: id => timers.delete(id),
    wx: {
      getStorageSync: k => storage.get(k),
      setStorageSync: (k, v) => storage.set(k, v),
      removeStorageSync: k => storage.delete(k),
      previewImage: () => {},
      showToast: () => {},
    },
  }
  vm.runInNewContext(readFile('pages/agent/agent.js'), sandbox)
  page.setData = v => Object.assign(page.data, v)

  await page.connectChannel()
  assert.equal(page.data.connecting, true)
  assert.equal(page.loginSession, 'sess-1')
  // Duplicate tap is ignored while connecting
  await page.connectChannel()
  assert.equal(requests.filter(r => r.url === '/api/integrations/weixin/login').length, 1)

  // Hiding cancels polling; late error from sess-1 must not wipe loginSession/qrDataUrl
  page.onHide()
  rejectFirstPoll(new Error('timeout'))
  await new Promise(resolve => setImmediate(resolve))
  assert.equal(page.loginSession, 'sess-1')
  assert.equal(page.data.qrDataUrl, 'https://example.com/qr.png')

  // Linking without conflict clears bound_student_sync, schedules_cache_at, other_sync_dismissed, academic_pending_task_id
  for (const k of ['schedules_cache', 'schedules_cache_at', 'other_schedules_cache', 'other_sync_dismissed', 'bound_student', 'bound_student_sync', 'latest_import_schedule_id', 'academic_pending_task_id']) {
    storage.set(k, 'stale')
  }
  page.setData({ linkCode: '123456' })
  await page.submitLinkCode()
  for (const k of ['schedules_cache', 'schedules_cache_at', 'other_schedules_cache', 'other_sync_dismissed', 'bound_student', 'bound_student_sync', 'latest_import_schedule_id', 'academic_pending_task_id']) {
    assert.equal(storage.has(k), false, k)
  }

  // onUnload resolves pending modal and clears timers
  const pendingModal = page.modal({ title: 'Test' })
  page.onUnload()
  assert.deepEqual(JSON.parse(JSON.stringify(await pendingModal)), { confirm: false, cancel: true })
  assert.equal(timers.size, 0)
})

test('academic.js preserves busy across /tasks/latest, separates busyText, guards unbind, and slices backups', async () => {
  let page, resolveLatest, modalCount = 0, modalOpts
  const storage = new Map([['academic_pending_task_id', 'old-task'], ['bound_student', { id: 's1' }], ['bound_student_sync', { last_synced_term: '2026-2027-1' }]])
  const sandbox = {
    getApp: () => ({
      request: async (url, opts) => {
        if (url === '/api/academic/binding' && !opts) return { student: { id: 's1', default_term: '2026-2027-1' } }
        if (url.endsWith('/terms')) return { terms: ['2026-2027-1'] }
        if (url.endsWith('/latest')) return new Promise((_, reject) => { resolveLatest = () => reject(new Error('late error')) })
        if (url === '/api/academic/backups') {
          return { backups: Array.from({ length: 8 }, (_, i) => ({ id: i + 1, created_at: '2026-10-01T00:00:00Z', schedule_count: 1 })) }
        }
        return {}
      },
    }),
    Page: def => { page = def },
    getCurrentPages: () => [page],
    setTimeout: () => 1,
    clearTimeout: () => {},
    wx: {
      getStorageSync: k => storage.get(k),
      setStorageSync: (k, v) => storage.set(k, v),
      removeStorageSync: k => storage.delete(k),
      showToast: () => {},
      showModal: opts => { modalCount++; modalOpts = opts },
      showActionSheet: opts => { page._sheetItems = opts.itemList },
    },
  }
  vm.runInNewContext(readFile('pages/academic/academic.js'), sandbox)
  page.setData = v => Object.assign(page.data, v)

  const loading = page.onLoad()
  await new Promise(resolve => setImmediate(resolve))
  // While /latest is in flight, busy must still be true and busyText must reflect reading
  assert.equal(page.data.busy, true)
  assert.equal(page.data.busyText, '正在读取绑定信息…')

  page.onUnload()
  resolveLatest()
  await loading
  assert.equal(page.data.error, '')

  // Reset closed for remaining assertions
  page.closed = false
  page.setData({ busy: false, syncStatus: '同步中', lastSyncedText: '刚刚', bound: { id: 's1' } })
  page.unbindSchool()
  page.unbindSchool()
  assert.equal(modalCount, 1)
  await modalOpts.success({ confirm: true })
  assert.equal(page.data.bound, null)
  assert.equal(page.data.syncStatus, '')
  assert.equal(page.data.lastSyncedText, '')
  assert.equal(storage.has('academic_pending_task_id'), false)

  // restoreSchoolBackup caps actionSheet items at 6
  await page.restoreSchoolBackup()
  assert.equal(page._sheetItems.length, 6)
})

test('others.js choose calls /terms only once and scrolls cleanly via wx.nextTick with auto-clear', async () => {
  let page, timerId = 0
  const timers = new Map()
  const ticks = []
  let termsCalls = 0
  const sandbox = {
    getApp: () => ({
      request: async url => {
        if (url === '/api/academic/others') return { people: [] }
        if (url.endsWith('/terms')) {
          termsCalls++
          return { terms: [] }
        }
        return {}
      },
    }),
    Page: def => { page = def },
    setTimeout: (cb, ms) => { const id = ++timerId; timers.set(id, cb); return id },
    clearTimeout: id => timers.delete(id),
    wx: {
      getStorageSync: () => 'sess-1',
      setStorageSync: () => {},
      nextTick: cb => ticks.push(cb),
    },
  }
  vm.runInNewContext(readFile('pages/others/others.js'), sandbox)
  page.setData = v => Object.assign(page.data, v)
  page.setData({ students: [{ id: 'stu-1', name: '张三' }] })

  await page.choose({ currentTarget: { dataset: { id: 'stu-1' } } })
  assert.equal(termsCalls, 1)
  assert.equal(page.data.scrollIntoView, '')
  assert.equal(ticks.length, 1)
  ticks.shift()()
  assert.equal(page.data.scrollIntoView, 'selected-panel')
  assert.equal(timers.size, 1)
  const [clearCb] = Array.from(timers.values())
  timers.clear()
  clearCb()
  assert.equal(page.data.scrollIntoView, '')
})
