const { test } = require('node:test')
const assert = require('node:assert/strict')
const vm = require('node:vm')
const fs = require('node:fs')
const path = require('node:path')

const root = path.resolve(__dirname, '..')

function loadAppContext(initialStorage = {}) {
  const storage = { ...initialStorage }
  let appDef = null
  const sandbox = {
    console,
    require: () => ({ apiBaseUrl: 'https://example.test', devLogin: false }),
    App: def => { appDef = def },
    wx: {
      getRealtimeLogManager: () => null,
      getStorageSync: key => (Object.prototype.hasOwnProperty.call(storage, key) ? storage[key] : ''),
      setStorageSync: (key, val) => { storage[key] = val },
      removeStorageSync: key => { delete storage[key] },
    },
  }
  vm.runInNewContext(fs.readFileSync(path.join(root, 'app.js'), 'utf8'), sandbox)
  return { app: appDef, storage }
}

function loadPage(relPath, { initialStorage = {}, appInstance = null, extraGlobals = {} } = {}) {
  const storage = { ...initialStorage }
  const navCalls = []
  let pageDef = null
  const sandbox = {
    console,
    Date,
    Math,
    Map,
    Set,
    Array,
    JSON,
    Number,
    String,
    Boolean,
    Promise,
    parseInt,
    require: () => ({}),
    getApp: () => appInstance || { request: async () => ({}) },
    getCurrentPages: () => [],
    setTimeout,
    clearTimeout,
    setInterval,
    clearInterval,
    Page: def => { pageDef = def },
    wx: {
      getStorageSync: key => (Object.prototype.hasOwnProperty.call(storage, key) ? storage[key] : ''),
      setStorageSync: (key, val) => { storage[key] = val },
      removeStorageSync: key => { delete storage[key] },
      setNavigationBarColor: opts => { navCalls.push(opts) },
      setNavigationBarTitle: () => {},
      onNeedPrivacyAuthorization: () => {},
      offNeedPrivacyAuthorization: () => {},
      getWindowInfo: () => ({ windowHeight: 800 }),
      showToast: () => {},
      nextTick: fn => fn && fn(),
    },
    ...extraGlobals,
  }
  const src = fs.readFileSync(path.join(root, relPath), 'utf8')
  vm.runInNewContext(src, sandbox)
  const page = {
    ...pageDef,
    data: JSON.parse(JSON.stringify(pageDef.data)),
    setData(updates) {
      Object.entries(updates).forEach(([key, value]) => {
        if (key.includes('.')) {
          const parts = key.split('.')
          let target = this.data
          for (let i = 0; i < parts.length - 1; i++) target = target[parts[i]]
          target[parts[parts.length - 1]] = value
        } else {
          this.data[key] = value
        }
      })
    },
  }
  return { page, storage, navCalls, sandbox }
}

test('app.js getThemeState sanitizes invalid values and defaults to material + pink', () => {
  const { app, storage } = loadAppContext({ ui_style: 'unknown', material_color: 'neon', night_mode: false })
  assert.deepEqual({ ...app.getThemeState() }, {
    nightMode: false,
    backgroundPath: '',
    uiStyle: 'material',
    materialColor: 'pink',
  })

  storage.ui_style = 'material'
  storage.material_color = 'lavender'
  storage.night_mode = true
  storage.schedule_background = '/tmp/wall.jpg'
  assert.deepEqual({ ...app.getThemeState() }, {
    nightMode: true,
    backgroundPath: '/tmp/wall.jpg',
    uiStyle: 'material',
    materialColor: 'lavender',
  })
})

test('app.js getNavBarConfig returns exact palette colors for glass and all 4 Material themes', () => {
  const { app } = loadAppContext()
  assert.deepEqual({ ...app.getNavBarConfig() }, { frontColor: '#000000', backgroundColor: '#FFF8F8' })
  assert.deepEqual({ ...app.getNavBarConfig({ nightMode: false, uiStyle: 'glass' }) }, { frontColor: '#000000', backgroundColor: '#f3f6fb' })
  assert.deepEqual({ ...app.getNavBarConfig({ nightMode: true, uiStyle: 'glass' }) }, { frontColor: '#ffffff', backgroundColor: '#0b1220' })

  const expected = {
    blue: ['#F8FAFD', '#1B1F27'],
    sage: ['#F7FAF2', '#1B201A'],
    lavender: ['#FEF7FF', '#1E1B24'],
    terracotta: ['#FFF8F6', '#241B18'],
    pink: ['#FFF8F8', '#231A1E'],
  }
  for (const [color, [light, dark]] of Object.entries(expected)) {
    assert.deepEqual({ ...app.getNavBarConfig({ nightMode: false, uiStyle: 'material', materialColor: color }) }, { frontColor: '#000000', backgroundColor: light })
    assert.deepEqual({ ...app.getNavBarConfig({ nightMode: true, uiStyle: 'material', materialColor: color }) }, { frontColor: '#ffffff', backgroundColor: dark })
  }
})

test('index appearance sheet switches uiStyle, materialColor, nightMode, and background flow', () => {
  const { app, storage } = loadAppContext({ schedule_background: '/tmp/bg.jpg' })
  app.request = async () => ({ schedules: [], student: null })
  const { page, navCalls } = loadPage('pages/index/index.js', {
    initialStorage: storage,
    appInstance: app,
  })
  page.wx = undefined
  page.load = async () => {}
  page.fetchBoundStudent = async () => {}
  // Rebind storage mock on global sandbox used by page
  page.onLoad()
  assert.equal(page.data.uiStyle, 'material')
  assert.equal(page.data.materialColor, 'pink')
  assert.equal(page.data.themeSummary, 'Material 3 · 樱花粉 · 日间')
  assert.equal(page.data.themeOpen, false)

  page.openThemeSheet()
  assert.equal(page.data.themeOpen, true)

  page.selectUiStyle({ currentTarget: { dataset: { style: 'glass' } } })
  assert.equal(page.data.uiStyle, 'glass')
  assert.equal(page.data.themeSummary, '液态玻璃 · 日间')
  assert.equal(navCalls[navCalls.length - 1].backgroundColor, '#f3f6fb')

  page.selectUiStyle({ currentTarget: { dataset: { style: 'material' } } })
  assert.equal(page.data.uiStyle, 'material')
  assert.equal(page.data.themeSummary, 'Material 3 · 樱花粉 · 日间')
  assert.equal(navCalls[navCalls.length - 1].backgroundColor, '#FFF8F8')

  page.selectMaterialColor({ currentTarget: { dataset: { color: 'blue' } } })
  assert.equal(page.data.materialColor, 'blue')
  assert.equal(page.data.themeSummary, 'Material 3 · 谷歌蓝 · 日间')
  assert.equal(navCalls[navCalls.length - 1].backgroundColor, '#F8FAFD')

  page.selectMaterialColor({ currentTarget: { dataset: { color: 'sage' } } })
  assert.equal(page.data.materialColor, 'sage')
  assert.equal(page.data.themeSummary, 'Material 3 · 鼠尾草绿 · 日间')
  assert.equal(navCalls[navCalls.length - 1].backgroundColor, '#F7FAF2')

  page.selectMaterialColor({ currentTarget: { dataset: { color: 'pink' } } })
  assert.equal(page.data.materialColor, 'pink')
  assert.equal(page.data.themeSummary, 'Material 3 · 樱花粉 · 日间')
  assert.equal(navCalls[navCalls.length - 1].backgroundColor, '#FFF8F8')

  page.selectMaterialColor({ currentTarget: { dataset: { color: 'sage' } } })

  page.setNightModeChoice({ currentTarget: { dataset: { night: 'true' } } })
  assert.equal(page.data.nightMode, true)
  assert.equal(page.data.themeSummary, 'Material 3 · 鼠尾草绿 · 夜间')
  assert.equal(navCalls[navCalls.length - 1].frontColor, '#ffffff')
  assert.equal(navCalls[navCalls.length - 1].backgroundColor, '#1B201A')

  page.toggleNightMode()
  assert.equal(page.data.nightMode, false)
  assert.equal(page.data.themeSummary, 'Material 3 · 鼠尾草绿 · 日间')

  page.selectUiStyle({ currentTarget: { dataset: { style: 'glass' } } })
  assert.equal(page.data.uiStyle, 'glass')
  assert.equal(page.data.themeSummary, '液态玻璃 · 日间')
  assert.equal(navCalls[navCalls.length - 1].backgroundColor, '#f3f6fb')

  let bgCalled = false
  page.chooseBackground = () => { bgCalled = true }
  page.openThemeSheet()
  page.chooseBackgroundFromSheet()
  assert.equal(page.data.themeOpen, false)
  assert.equal(bgCalled, true)
})

test('academic, agent, and others sync uiStyle, materialColor, and nav bar on onShow', () => {
  for (const rel of ['pages/academic/academic.js', 'pages/agent/agent.js', 'pages/others/others.js']) {
    const { page, navCalls } = loadPage(rel, {
      initialStorage: {
        ui_style: 'material',
        material_color: 'terracotta',
        night_mode: true,
        schedule_background: '/tmp/user-bg.jpg',
      },
    })
    page.loadStatus = async () => {}
    page.loadSavedPeople = async () => []
    page.onShow()
    assert.equal(page.data.uiStyle, 'material', `${rel} uiStyle`)
    assert.equal(page.data.materialColor, 'terracotta', `${rel} materialColor`)
    assert.equal(page.data.nightMode, true, `${rel} nightMode`)
    assert.equal(page.data.backgroundPath, '/tmp/user-bg.jpg', `${rel} backgroundPath`)
    assert.equal(navCalls[navCalls.length - 1].frontColor, '#ffffff', `${rel} frontColor`)
    assert.equal(navCalls[navCalls.length - 1].backgroundColor, '#241B18', `${rel} bgColor`)
  }
})

test('displayCourses generates Material light/dark styles alongside jellyStyle without breaking dailyAgenda', () => {
  const src = fs.readFileSync(path.join(root, 'pages/index/index.js'), 'utf8')
  const sandbox = {
    console, Date, Math, Map, Set, Array, JSON, Number, String, Boolean, parseInt,
    getApp: () => ({}),
    Page: () => {},
    wx: { getStorageSync: () => '' },
  }
  vm.runInNewContext(src + '\nthis.displayCourses = displayCourses; this.dailyAgenda = dailyAgenda;', sandbox)
  const schedule = {
    id: 1,
    name: '2026-2027-1',
    start_date: '2026-09-07',
    end_date: '2027-01-24',
    courses: [
      { id: 10, name: '数据结构', weekday: 1, start_section: 1, end_section: 2, weeks: [1], room: 'A101', teacher: '王老师' },
    ],
  }
  const courses = sandbox.displayCourses(schedule, 1, 10, { '数据结构': '#3B82F6' }, 100)
  assert.equal(courses.length, 1)
  assert.match(courses[0].jellyStyle, /linear-gradient/)
  assert.match(courses[0].materialLightStyle, /background:rgb\(/)
  assert.match(courses[0].materialLightStyle, /box-shadow:none;/)
  assert.match(courses[0].materialDarkStyle, /background:rgb\(/)
  assert.notEqual(courses[0].materialLightStyle, courses[0].materialDarkStyle)

  const agenda = sandbox.dailyAgenda(schedule, new Date(2026, 8, 7, 8, 30), new Date(2026, 8, 7, 8, 30))
  assert.equal(agenda.dailyCourses.length, 1)
  assert.match(agenda.dailyCourses[0].materialLightStyle, /background:rgb\(/)
  assert.match(agenda.dailyCourses[0].materialDarkStyle, /background:rgb\(/)
})
