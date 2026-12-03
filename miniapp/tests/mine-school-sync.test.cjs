const test = require('node:test')
const assert = require('node:assert/strict')
const vm = require('node:vm')
const fs = require('node:fs')
const path = require('node:path')

const source = fs.readFileSync(path.join(__dirname, '../pages/index/index.js'), 'utf8')

function harness(request = async () => ({}), { confirm = true } = {}) {
  let page, timerId = 0, intervalId = 0
  const timers = new Map()
  const intervals = new Map()
  const storage = new Map()
  const loads = []
  const navigations = []
  const navTitles = []
  const toasts = []
  const sandbox = {
    getApp: () => ({ request }),
    Page: value => { page = value },
    setTimeout: callback => { const id = ++timerId; timers.set(id, callback); return id },
    clearTimeout: id => timers.delete(id),
    setInterval: callback => { const id = ++intervalId; intervals.set(id, callback); return id },
    clearInterval: id => intervals.delete(id),
    wx: {
      getStorageSync: key => storage.get(key),
      setStorageSync: (key, value) => storage.set(key, value),
      removeStorageSync: key => storage.delete(key),
      showToast: options => toasts.push(options),
      showModal: options => options.success?.({ confirm }),
      navigateTo: options => navigations.push(options.url),
      setNavigationBarTitle: options => navTitles.push(options.title),
      getWindowInfo: () => ({ windowHeight: 800 }),
    },
  }
  vm.runInNewContext(source + '\nthis.relTime = relativeSyncTime; this.syncView = schoolSyncView', sandbox)
  page.setData = values => Object.assign(page.data, values)
  page.load = async id => loads.push(id)
  page.modal = async () => ({ confirm })
  return {
    page,
    relTime: sandbox.relTime,
    syncView: sandbox.syncView,
    storage,
    loads,
    navigations,
    navTitles,
    toasts,
    hasTimers: () => timers.size > 0,
    tick: async () => {
      const pending = [...timers.entries()]
      timers.clear()
      for (const [, cb] of pending) await cb()
    },
  }
}

test('relativeSyncTime formats recent, same-day, yesterday, and invalid values', () => {
  const { relTime } = harness()
  const now = new Date(2026, 11, 3, 15, 0, 0)
  assert.equal(relTime(new Date(now.getTime() - 30 * 1000).toISOString(), now), '刚刚')
  assert.equal(relTime(new Date(now.getTime() - 5 * 60 * 1000).toISOString(), now), '5 分钟前')
  assert.equal(relTime(new Date(now.getTime() - 3 * 3600 * 1000).toISOString(), now), '3 小时前')
  assert.equal(relTime(new Date(2026, 11, 2, 21, 5, 0).toISOString(), now), '昨天 21:05')
  assert.equal(relTime('', now), '')
  assert.equal(relTime('not-a-date', now), '')
})

test('schoolSyncView returns expected state and text for every state', () => {
  const { syncView } = harness()
  const now = new Date(2026, 11, 3, 15, 0, 0)
  const plain = value => JSON.parse(JSON.stringify(value))
  assert.deepEqual(plain(syncView({ bound: false }, now)), {
    schoolSyncing: false,
    schoolSyncState: 'unbound',
    schoolSyncText: '绑定学校教务，自动同步课表与学期',
  })
  assert.deepEqual(plain(syncView({ bound: true, syncing: true, phaseText: '正在从学校读取课表…' }, now)), {
    schoolSyncing: true,
    schoolSyncState: 'syncing',
    schoolSyncText: '正在从学校读取课表…',
  })
  assert.deepEqual(plain(syncView({ bound: true, failed: true }, now)), {
    schoolSyncing: false,
    schoolSyncState: 'failed',
    schoolSyncText: '上次同步失败 · 点「同步」重试',
  })
  assert.deepEqual(plain(syncView({ bound: true, lastSyncedAt: new Date(now.getTime() - 120 * 1000).toISOString() }, now)), {
    schoolSyncing: false,
    schoolSyncState: 'ok',
    schoolSyncText: '已同步 · 2 分钟前',
  })
  assert.deepEqual(plain(syncView({ bound: true }, now)), {
    schoolSyncing: false,
    schoolSyncState: 'idle',
    schoolSyncText: '尚未同步学校课表',
  })
})

test('syncSchoolFromMine submits sync, polls to success, updates state and reloads timetable', async () => {
  const calls = []
  const syncedAt = new Date().toISOString()
  const h = harness(async (url, opts) => {
    calls.push({ url, opts })
    if (url === '/api/academic/binding/sync/tasks') {
      assert.equal(opts.method, 'POST')
      assert.equal(opts.data.term, '2026-2027-1')
      return { id: 'job-1', state: 'queued' }
    }
    assert.equal(url, '/api/academic/binding/sync/tasks/job-1')
    return {
      id: 'job-1',
      state: 'succeeded',
      result: { schedule_id: 42, last_synced_at: syncedAt },
    }
  })
  h.page.setData({ boundStudent: { id: 'stu-1', name: '谭锃', default_term: '2026-2027-1' } })

  await h.page.syncSchoolFromMine()
  assert.equal(h.page.data.schoolSyncing, true)
  assert.equal(h.page.data.schoolSyncState, 'syncing')
  assert.equal(h.storage.get('academic_pending_task_id'), 'job-1')

  await h.tick()
  assert.deepEqual(h.loads, [42])
  assert.equal(h.storage.get('active_schedule_id'), 42)
  assert.equal(h.storage.has('academic_pending_task_id'), false)
  assert.equal(h.page.data.schoolSyncing, false)
  assert.equal(h.page.data.schoolSyncState, 'ok')
  assert.equal(h.storage.get('bound_student_sync').last_synced_at, syncedAt)
  assert.equal(h.hasTimers(), false)
  assert.equal(calls.length, 2)
})

test('syncSchoolFromMine does nothing when confirmation is cancelled', async () => {
  const h = harness(async () => assert.fail('must not send request when cancelled'), { confirm: false })
  h.page.setData({
    boundStudent: { id: 'stu-1', name: '谭锃', default_term: '2026-2027-1' },
    schoolSyncState: 'idle',
    schoolSyncText: '尚未同步学校课表',
  })

  await h.page.syncSchoolFromMine()
  assert.equal(h.page.data.schoolSyncing, false)
  assert.equal(h.page.data.schoolSyncState, 'idle')
  assert.equal(h.page.data.schoolSyncText, '尚未同步学校课表')
  assert.equal(h.hasTimers(), false)
})

test('syncSchoolFromMine navigates to academic page when unbound', async () => {
  const h = harness(async () => assert.fail('must not send request when unbound'))
  h.page.setData({ boundStudent: null })

  await h.page.syncSchoolFromMine()
  assert.deepEqual(h.navigations, ['/pages/academic/academic'])
})

test('syncSchoolFromMine navigates to academic page when term is missing or invalid', async () => {
  const h = harness(async () => assert.fail('must not send request without valid term'))
  h.page.setData({ boundStudent: { id: 'stu-1', name: '谭锃' } })

  await h.page.syncSchoolFromMine()
  assert.deepEqual(h.navigations, ['/pages/academic/academic'])
})

test('syncSchoolFromMine marks failed and clears pending on failed task', async () => {
  const h = harness(async url => {
    if (url === '/api/academic/binding/sync/tasks') return { id: 'job-fail', state: 'queued' }
    return { id: 'job-fail', state: 'failed', error: '教务系统超时' }
  })
  h.page.setData({ boundStudent: { id: 'stu-1', name: '谭锃', default_term: '2026-2027-1' } })

  await h.page.syncSchoolFromMine()
  assert.equal(h.storage.get('academic_pending_task_id'), 'job-fail')

  await h.tick()
  assert.equal(h.page.data.schoolSyncState, 'failed')
  assert.equal(h.page.data.schoolSyncing, false)
  assert.equal(h.storage.has('academic_pending_task_id'), false)
})

test('onHide stops polling so subsequent ticks make no requests', async () => {
  const h = harness(async url => {
    if (url === '/api/academic/binding/sync/tasks') return { id: 'job-hide', state: 'queued' }
    assert.fail('must not poll after onHide')
  })
  h.page.setData({ boundStudent: { id: 'stu-1', name: '谭锃', default_term: '2026-2027-1' } })

  await h.page.syncSchoolFromMine()
  h.page.onHide()
  assert.equal(h.hasTimers(), false)
  await h.tick()
})

test('switchTab to daily sets navigation title to 日程', () => {
  const h = harness()
  h.page.setData({ schedule: null, currentTab: 'home' })
  h.page.switchTab({ currentTarget: { dataset: { tab: 'daily' } } })
  assert.deepEqual(h.navTitles, ['日程'])
  h.page.onUnload()
})

test('syncSchoolFromMine prefers last_synced_term over stale student.default_term', async () => {
  const postedTerms = []
  const h = harness(async (url, opts) => {
    if (url === '/api/academic/binding/sync/tasks') {
      postedTerms.push(opts.data.term)
      return { id: 'job-new-term', state: 'succeeded', result: { schedule_id: 99, term: opts.data.term } }
    }
    return {}
  })
  h.storage.set('bound_student_sync', { last_synced_term: '2026-2027-1', last_synced_at: '2026-12-01T00:00:00Z' })
  h.page.setData({ boundStudent: { id: 'stu-1', name: '谭锃', default_term: '2025-2026-1' } })

  await h.page.syncSchoolFromMine()
  assert.deepEqual(postedTerms, ['2026-2027-1'])
  assert.deepEqual(h.loads, [99])
})

test('syncSchoolFromMine persists pending task id when POST resolves while hidden and resumes on return', async () => {
  let resolvePost
  const postPromise = new Promise(resolve => { resolvePost = resolve })
  const calls = []
  const h = harness(async (url, opts) => {
    calls.push({ url, opts })
    if (url === '/api/academic/binding/sync/tasks') return postPromise
    if (url === '/api/academic/binding/sync/tasks/latest') return { task: { id: 'job-bg', state: 'running', phase: 'fetching' } }
    if (url === '/api/academic/binding/sync/tasks/job-bg') return { id: 'job-bg', state: 'succeeded', result: { schedule_id: 77 } }
    return {}
  })
  h.page.setData({ boundStudent: { id: 'stu-1', name: '谭锃', default_term: '2026-2027-1' } })

  const syncPromise = h.page.syncSchoolFromMine()
  await Promise.resolve()
  h.page.onHide()
  resolvePost({ id: 'job-bg', state: 'queued' })
  await syncPromise

  assert.equal(h.storage.get('academic_pending_task_id'), 'job-bg')
  assert.equal(h.hasTimers(), false)

  h.page._schoolSyncHidden = false
  await h.page.resumeSchoolSync()
  assert.equal(h.page.data.schoolSyncing, true)
  assert.equal(h.hasTimers(), true)

  await h.tick()
  assert.deepEqual(h.loads, [77])
  assert.equal(h.storage.has('academic_pending_task_id'), false)
  assert.equal(h.page.data.schoolSyncing, false)
})

test('resumeSchoolSync schedules retry on transient failure and recovers on next tick', async () => {
  let latestAttempts = 0
  const h = harness(async url => {
    if (url === '/api/academic/binding/sync/tasks/latest') {
      latestAttempts += 1
      if (latestAttempts === 1) throw new Error('network timeout')
      return { task: { id: 'job-retry', state: 'succeeded', result: { schedule_id: 88 } } }
    }
    return {}
  })
  h.storage.set('academic_pending_task_id', 'job-retry')
  h.page.setData({ boundStudent: { id: 'stu-1', name: '谭锃', default_term: '2026-2027-1' } })

  await h.page.resumeSchoolSync()
  assert.equal(latestAttempts, 1)
  assert.equal(h.page.data.schoolSyncing, true)
  assert.match(h.page.data.schoolSyncText, /重查/)
  assert.equal(h.hasTimers(), true)

  await h.tick()
  assert.equal(latestAttempts, 2)
  assert.deepEqual(h.loads, [88])
  assert.equal(h.page.data.schoolSyncing, false)
  assert.equal(h.storage.has('academic_pending_task_id'), false)
})

test('syncSchoolFromMine triggers immediate progress re-check after resumeSchoolSync fails', async () => {
  let latestAttempts = 0
  let postCount = 0
  const h = harness(async url => {
    if (url === '/api/academic/binding/sync/tasks') { postCount += 1; return {} }
    if (url === '/api/academic/binding/sync/tasks/latest') {
      latestAttempts += 1
      if (latestAttempts === 1) throw new Error('network down')
      return { task: { id: 'job-recheck', state: 'succeeded', result: { schedule_id: 66 } } }
    }
    return {}
  })
  h.storage.set('academic_pending_task_id', 'job-recheck')
  h.page.setData({ boundStudent: { id: 'stu-1', name: '谭锃', default_term: '2026-2027-1' } })

  await h.page.resumeSchoolSync()
  assert.equal(h.page.data.schoolSyncing, true)

  await h.page.syncSchoolFromMine()
  assert.equal(postCount, 0)
  assert.equal(latestAttempts, 2)
  assert.deepEqual(h.loads, [66])
  assert.equal(h.page.data.schoolSyncing, false)
  assert.equal(h.storage.has('academic_pending_task_id'), false)
})

test('fetchBoundStudent resolving while syncSchoolFromMine POST is in flight does not clear syncing state', async () => {
  let resolveBinding
  let resolvePost
  let markPostStarted
  const bindingPromise = new Promise(resolve => { resolveBinding = resolve })
  const postPromise = new Promise(resolve => { resolvePost = resolve })
  const postStarted = new Promise(resolve => { markPostStarted = resolve })
  const student = { id: 'stu-1', name: '谭锃', default_term: '2026-2027-1' }
  const h = harness(async url => {
    if (url === '/api/academic/binding') return bindingPromise
    if (url === '/api/academic/binding/sync/tasks') {
      markPostStarted()
      return postPromise
    }
    return {}
  })
  h.page.setData({ boundStudent: student })

  const fetchPromise = h.page.fetchBoundStudent()
  const syncPromise = h.page.syncSchoolFromMine()
  await postStarted
  assert.equal(h.page.data.schoolSyncing, true)

  resolveBinding({ student, last_synced_at: '2026-12-01T00:00:00Z', last_synced_term: '2026-2027-1' })
  await fetchPromise
  assert.equal(h.page.data.schoolSyncing, true)

  resolvePost({ id: 'job-race', state: 'succeeded', result: { schedule_id: 55 } })
  await syncPromise
  assert.deepEqual(h.loads, [55])
  assert.equal(h.page.data.schoolSyncing, false)
})

test('fetchBoundStudent reloads when displayed schedule has previous student or older sync', async () => {
  let binding = {
    student: { id: 'stu-b', name: '李四' },
    last_synced_at: '2026-10-02T00:00:00Z',
    last_synced_term: '2026-2027-1',
  }
  const h = harness(async url => {
    if (url === '/api/academic/binding') return binding
    throw new Error('unexpected ' + url)
  })
  h.page.setData({
    schedule: { id: 10, academic_student_id: 'stu-a', academic_synced_at: '2026-10-01T00:00:00Z', courses: [] },
  })
  await h.page.fetchBoundStudent()
  assert.equal(h.loads.length, 1)

  h.page.setData({
    schedule: { id: 10, academic_student_id: 'stu-b', academic_synced_at: '2026-10-02T00:00:00Z', courses: [] },
  })
  binding = {
    student: { id: 'stu-b', name: '李四' },
    last_synced_at: '2026-10-03T00:00:00Z',
    last_synced_term: '2026-2027-1',
  }
  await h.page.fetchBoundStudent()
  assert.equal(h.loads.length, 2)
})

test('fetchBoundStudent probes latest sync task when switching to unsynced student without local task id', async () => {
  const h = harness(async url => {
    if (url === '/api/academic/binding') {
      return { student: { id: 'stu-c', name: '王五' }, last_synced_at: null }
    }
    if (url === '/api/academic/binding/sync/tasks/latest') {
      return { task: { id: 'job-c', state: 'running' } }
    }
    throw new Error('unexpected ' + url)
  })
  h.page.setData({
    schedule: { id: 10, academic_student_id: 'stu-a', academic_synced_at: '2026-10-01T00:00:00Z', courses: [] },
  })
  await h.page.fetchBoundStudent()
  await new Promise(resolve => setImmediate(resolve))
  assert.equal(h.storage.get('academic_pending_task_id'), 'job-c')
  assert.equal(h.page.data.schoolSyncing, true)
  assert.equal(h.hasTimers(), true)
})

test('forced load bypasses in-flight schedule fetch even when schedule_id stays identical', async () => {
  let page
  const storage = new Map([['active_schedule_id', 10]])
  const resolvers = []
  let calls = 0
  const sandbox = {
    getApp: () => ({
      request: async url => {
        if (url === '/api/schedules') {
          calls += 1
          return new Promise(resolve => resolvers.push(resolve))
        }
        return []
      },
    }),
    Page: value => { page = value },
    wx: {
      getStorageSync: key => storage.get(key),
      setStorageSync: (key, value) => storage.set(key, value),
      removeStorageSync: key => storage.delete(key),
      getWindowInfo: () => ({ windowHeight: 800 }),
    },
  }
  vm.runInNewContext(fs.readFileSync(path.join(__dirname, '../pages/index/index.js'), 'utf8'), sandbox)
  page.setData = value => Object.assign(page.data, value)

  const staleLoad = page.load(10, true)
  const forcedLoad = page.load(10, false, true)
  assert.equal(calls, 2)

  resolvers[1]([
    { id: 10, name: '校历', variant_type: 'original', academic_student_id: 'stu-b', academic_synced_at: '2026-10-02T00:00:00Z', courses: [{ name: '高数B', weekday: 1, start_period: 1, end_period: 2, week_numbers: [1] }], start_date: '2026-09-07', end_date: '2027-01-24' },
  ])
  await forcedLoad
  resolvers[0]([
    { id: 10, name: '校历', variant_type: 'original', academic_student_id: 'stu-a', academic_synced_at: '2026-10-01T00:00:00Z', courses: [{ name: '旧课程A', weekday: 1, start_period: 1, end_period: 2, week_numbers: [1] }], start_date: '2026-09-07', end_date: '2027-01-24' },
  ])
  await staleLoad

  assert.equal(page.data.schedule.academic_student_id, 'stu-b')
  assert.equal(page.data.schedule.courses[0].name, '高数B')
})
