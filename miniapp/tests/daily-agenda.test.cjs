const test = require('node:test')
const assert = require('node:assert/strict')
const vm = require('node:vm')
const fs = require('node:fs')
const path = require('node:path')
const source = fs.readFileSync(path.join(__dirname, '../pages/index/index.js'), 'utf8')

function harness(request = async () => []) {
  let page, timerId = 0
  const timers = new Map()
  const storage = new Map()
  const sandbox = {
    getApp: () => ({ request }), Page: value => { page = value },
    setInterval: callback => { timers.set(++timerId, callback); return timerId },
    clearInterval: id => timers.delete(id),
    wx: {
      getStorageSync: key => storage.get(key), setStorageSync: (key, value) => storage.set(key, value),
      removeStorageSync: key => storage.delete(key), setNavigationBarTitle: () => {},
      getWindowInfo: () => ({ windowHeight: 800 }),
    },
  }
  vm.runInNewContext(source + '\nthis.agenda = dailyAgenda; this.termState = dailyTermState', sandbox)
  page.setData = value => Object.assign(page.data, value)
  return { page, agenda: sandbox.agenda, termState: sandbox.termState, timers, storage }
}
const course = (overrides = {}) => ({ id: 1, name: '高等数学', teacher: '张老师', room: 'A301', weekday: 4, start_section: 1, end_section: 2, weeks: [13], ...overrides })
const schedule = (courses = [], overrides = {}) => ({ id: 1, name: '秋季课表', start_date: '2026-09-07', end_date: '2027-01-24', courses, ...overrides })
const at = time => new Date('2026-12-03T' + time + ':00')
const event = dataset => ({ currentTarget: { dataset } })

test('selected date determines teaching week and filters weekday and nonconsecutive weeks', () => {
  const { agenda } = harness()
  const data = schedule([course(), course({ id: 2, weekday: 3 }), course({ id: 3, weeks: [12, 14] })])
  const result = agenda(data, '2026-12-03', at('08:30'))
  assert.equal(result.dailyTermLabel, '第13教学周')
  assert.equal(result.dailyWeekday, '星期四')
  assert.equal(result.dailyDateTitle, '12月3日')
  assert.equal(result.dailyCourses.length, 1)
  assert.equal(result.dailyCourses[0].id, 1)
  assert.equal(result.dailyWeekDays.find(day => day.key === '2026-12-02').hasCourses, true)
  assert.equal(result.dailyWeekDays.find(day => day.selected).key, '2026-12-03')
})

test('adjacent lessons merge and daily color and detail keep the timetable convention', () => {
  const { agenda, page } = harness()
  const result = agenda(schedule([course({ end_section: 1 }), course({ id: 2, start_section: 2 })]), '2026-12-03', at('08:30'))
  assert.equal(result.dailyCourses.length, 1)
  assert.equal(result.dailyCourses[0].startTime, '08:20')
  assert.equal(result.dailyCourses[0].endTime, '10:00')
  page.setData({ schedule: schedule([course()]) })
  page.applyWeek(13)
  assert.equal(result.dailyCourses[0].displayColor, page.data.gridCourses[0].displayColor)
  page.openCourseDetail(event({ course: result.dailyCourses[0] }))
  assert.equal(page.data.selectedCourse.timeText, '08:20-10:00')
})

test('weekly adjustment moves the course to the actual day, room, and sections', () => {
  const { agenda } = harness()
  const data = schedule([course({ adjustments: [{ week: 13, weekday: 5, start_section: 3, end_section: 4, room: 'B205' }] })])
  assert.equal(agenda(data, '2026-12-03', at('08:30')).dailyCourses.length, 0)
  const result = agenda(data, '2026-12-04', at('08:30'))
  assert.equal(result.dailyCourses.length, 1)
  assert.equal(result.dailyCourses[0].room, 'B205')
  assert.equal(result.dailyCourses[0].startTime, '10:20')
  assert.equal(result.dailyCourses[0].adjusted, true)
  assert.equal(result.dailyCourses[0].statusText, '')
})

test('today distinguishes current, break, next, ended, and future courses', () => {
  const { agenda } = harness()
  const data = schedule([course(), course({ id: 2, name: '英语', start_section: 3, end_section: 4 }), course({ id: 3, name: '物理', start_section: 5, end_section: 6 })])
  let result = agenda(data, '2026-12-03', at('08:30'))
  assert.equal(result.dailyCourses[0].statusText, '进行中')
  assert.equal(result.dailyCourses[1].statusText, '下一节')
  assert.equal(result.dailyCourses[2].statusText, '未开始')
  assert.equal(result.dailyRemaining, '还剩3次')
  result = agenda(data, '2026-12-03', at('09:10'))
  assert.equal(result.dailyCourses[0].statusText, '课间休息')
  result = agenda(data, '2026-12-03', at('10:00'))
  assert.equal(result.dailyCourses[0].statusText, '已结束')
  assert.equal(result.dailyRemaining, '还剩2次')
  result = agenda(data, '2026-12-03', at('16:00'))
  assert.equal(result.dailyRemaining, '今日课程已结束')
})

test('historical and future days never show current-time course statuses', () => {
  const { agenda } = harness()
  for (const date of ['2026-11-26', '2026-12-10']) {
    const result = agenda(schedule([course({ weeks: [12, 14] })]), date, at('08:30'))
    assert.equal(result.dailyCourses[0].statusText, '')
    assert.equal(result.dailyRemaining, '')
    assert.equal(result.dailyIsToday, false)
  }
})

test('semester boundaries preserve partial weeks and never show phantom classes outside the term', () => {
  const { agenda } = harness()
  const data = schedule([course({ weekday: 1, weeks: [1, 2] }), course({ id: 2, weekday: 3, weeks: [1] })], { start_date: '2026-10-07', end_date: '2026-10-13' })
  let result = agenda(data, '2026-10-05', at('08:30'))
  assert.equal(result.dailyCourses.length, 0)
  assert.equal(result.dailyTermLabel, '尚未开学')
  assert.equal(result.dailyWeekDays.find(day => day.key === '2026-10-07').hasCourses, true)
  result = agenda(data, '2026-10-12', at('08:30'))
  assert.equal(result.dailyTermLabel, '第2教学周')
  assert.equal(result.dailyCourses.length, 1)
  assert.equal(agenda(data, '2026-10-14', at('08:30')).dailyTermLabel, '学期已结束')
})

test('date strip handles year changes and course dots remain empty before semester start', () => {
  const { agenda } = harness()
  const result = agenda(schedule([course({ weeks: [17] })]), '2027-01-01', at('08:30'))
  assert.equal(result.dailyYear, 2027)
  assert.equal(result.dailyWeekDays[0].key, '2026-12-28')
  assert.equal(result.dailyWeekDays[6].key, '2027-01-03')
  const before = agenda(schedule([course({ weeks: [1] })]), '2026-09-03', at('08:30'))
  assert.equal(before.dailyWeekDays.some(day => day.hasCourses), false)
})

test('local calendar week remains correct across daylight-saving transition', () => {
  const previous = process.env.TZ
  try {
    process.env.TZ = 'America/Los_Angeles'
    const { termState } = harness()
    const result = termState(schedule([], { start_date: '2026-03-02', end_date: '2026-05-31' }), new Date(2026, 2, 9))
    assert.equal(result.week, 2)
  } finally {
    if (previous === undefined) delete process.env.TZ
    else process.env.TZ = previous
  }
})

test('missing schedule, missing semester dates, and no-class day have distinct empty states', () => {
  const { agenda } = harness()
  assert.equal(agenda(null, '2026-12-03', at('08:30')).dailyTermLabel, '暂无课表')
  assert.equal(agenda(schedule([], { start_date: null }), '2026-12-03', at('08:30')).dailyEmptyTitle, '学期待设置')
  assert.equal(agenda(schedule(), '2026-12-03', at('08:30')).dailyEmptyTitle, '今天没有课程')
  assert.equal(agenda(schedule(), '2026-12-04', at('08:30')).dailyEmptyTitle, '当天没有课程')
})

test('daily date survives tab changes and refresh without changing timetable week', () => {
  const { page, timers } = harness()
  page.applySchedules([schedule([course()])])
  page.applyWeek(9)
  page.switchTab(event({ tab: 'daily' }))
  page.selectDailyDate({ detail: { value: '2026-12-03' } })
  assert.equal(page.data.dailyCourses.length, 1)
  assert.equal(page.data.week, 9)
  assert.equal(timers.size, 1)
  page.switchTab(event({ tab: 'home' }))
  assert.equal(timers.size, 0)
  assert.equal(page.data.week, 9)
  page.switchTab(event({ tab: 'daily' }))
  assert.equal(page.data.dailyDate, '2026-12-03')
  page.applySchedules([schedule([course({ name: '更新课程' })])])
  assert.equal(page.data.dailyCourses[0].name, '更新课程')
  assert.equal(page.data.dailyDate, '2026-12-03')
  page.onHide()
  assert.equal(timers.size, 0)
})

test('date clicks, week steps, and horizontal swipes keep calendar and courses synchronized', () => {
  const { page } = harness()
  page.setData({ schedule: schedule([course({ weeks: [12, 13, 14] })]), dailyDate: '2026-12-03' })
  page.refreshDaily()
  assert.ok(page.data.dailyStripDays.length > 30)
  assert.equal(page.data.dailyStripDays.find(d => d.key === '2026-12-01').monthLabel, '12月')
  assert.equal(page.data.dailyScrollIntoView, 'daily-day-2026-11-30')
  // 同一天重复刷新时不再重置滚动位置，避免打断用户横向浏览日期条。
  page.setData({ dailyScrollIntoView: '' })
  page.refreshDaily()
  const updates = []
  const origSetData = page.setData
  page.setData = v => { updates.push(v); origSetData(v) }
  page.setData({ dailyScrollIntoView: 'daily-day-2026-11-30' })
  updates.length = 0
  page.refreshDaily()
  assert.equal('dailyScrollIntoView' in updates[0], false)
  page.setData = origSetData

  page.nextDailyWeek()
  assert.equal(page.data.dailyDate, '2026-12-10')
  assert.equal(page.data.dailyTermLabel, '第14教学周')
  page.previousDailyWeek()
  page.selectDailyDate(event({ date: '2026-12-02' }))
  assert.equal(page.data.dailyCourses.length, 0)
  page.onDailySwipeStart({ touches: [{ clientX: 200, clientY: 100 }] })
  page.onDailySwipeEnd({ changedTouches: [{ clientX: 100, clientY: 105 }] })
  assert.equal(page.data.dailyDate, '2026-12-03')
  assert.equal(page.data.dailyCourses.length, 1)
  page.onDailySwipeStart({ touches: [{ clientX: 100, clientY: 100 }] })
  page.onDailySwipeEnd({ changedTouches: [{ clientX: 200, clientY: 105 }] })
  assert.equal(page.data.dailyDate, '2026-12-02')
  page.onDailySwipeStart({ touches: [{ clientX: 200, clientY: 100 }] })
  page.onDailySwipeEnd({ changedTouches: [{ clientX: 190, clientY: 200 }] })
  assert.equal(page.data.dailyDate, '2026-12-02')
  page.goDailyToday()
  assert.equal(page.data.dailyIsToday, true)
})

test('midnight advances today selection while preserving deliberately selected historical dates', () => {
  const { page } = harness()
  page.setData({ dailyDate: '2026-12-03' })
  page.refreshDaily(at('23:59'))
  page.refreshDaily(new Date('2026-12-04T00:01:00'))
  assert.equal(page.data.dailyDate, '2026-12-04')
  page.setData({ dailyDate: '2026-12-01' })
  page.refreshDaily(new Date('2026-12-05T00:01:00'))
  assert.equal(page.data.dailyDate, '2026-12-01')
})

test('opening daily from a peer timetable switches back to own courses', async () => {
  const mine = schedule([course({ name: '我的课程' })])
  const { page, storage } = harness(async () => [mine])
  storage.set('schedules_cache', [mine])
  page.setData({ scheduleScope: 'others', schedule: schedule([course({ name: '同学课程' })]) })
  page.switchTab(event({ tab: 'daily' }))
  await page.loadPromise
  page.selectDailyDate(event({ date: '2026-12-03' }))
  assert.equal(page.data.scheduleScope, 'mine')
  assert.equal(page.data.dailyCourses[0].name, '我的课程')
  page.onUnload()
})

test('today live feedback provides progress, countdown hints, and banner across states', () => {
  const { agenda } = harness()
  const data = schedule([
    course(),
    course({ id: 2, name: '英语', room: 'B102', start_section: 3, end_section: 4 }),
    course({ id: 3, name: '物理', room: 'C201', start_section: 5, end_section: 6 }),
  ])

  let result = agenda(data, '2026-12-03', at('08:30'))
  assert.equal(result.dailyCourses[0].progress, 10)
  assert.equal(result.dailyCourses[0].timeHint, '还有 1 小时 30 分钟 下课')
  assert.equal(result.dailyLive.state, 'now')
  assert.equal(result.dailyLive.badge, '上课中')
  assert.equal(result.dailyLive.progress, 10)

  result = agenda(data, '2026-12-03', at('09:10'))
  assert.equal(result.dailyCourses[0].status, 'break')
  assert.equal(result.dailyCourses[0].timeHint, '5 分钟 后继续第2节')
  assert.equal(result.dailyLive.state, 'break')
  assert.equal(result.dailyLive.badge, '课间')

  result = agenda(data, '2026-12-03', at('10:05'))
  assert.equal(result.dailyCourses[1].status, 'next')
  assert.equal(result.dailyCourses[1].isImminent, true)
  assert.equal(result.dailyCourses[1].timeHint, '15 分钟 后上课')
  assert.equal(result.dailyLive.state, 'imminent')
  assert.equal(result.dailyLive.badge, '即将上课')

  result = agenda(data, '2026-12-03', at('16:00'))
  assert.equal(result.dailyLive.state, 'done')
  assert.equal(result.dailyLive.title, '今日课程已全部结束')
})

test('non-today dates omit dailyLive banner and live course feedback', () => {
  const { agenda } = harness()
  const data = schedule([course({ weeks: [12, 14] })])
  for (const date of ['2026-11-26', '2026-12-10']) {
    const result = agenda(data, date, at('08:30'))
    assert.equal(result.dailyLive, null)
    assert.equal(result.dailyCourses[0].progress, 0)
    assert.equal(result.dailyCourses[0].timeHint, '')
    assert.equal(result.dailyCourses[0].isImminent, false)
  }
})

test('daily body drag tracks finger, snaps back below threshold, and animates directional transitions', () => {
  const { page } = harness()
  page.setData({ schedule: schedule([course({ weeks: [12, 13, 14] })]), dailyDate: '2026-12-03' })
  page.refreshDaily()

  // 横向跟手拖拽，超过阈值松手切到下一天并触发右滑入动画
  page.onDailySwipeStart({ touches: [{ clientX: 220, clientY: 120 }] })
  page.onDailySwipeMove({ touches: [{ clientX: 180, clientY: 122 }] })
  assert.match(page.data.dailyBodyStyle, /translate3d\(-/)
  page.onDailySwipeEnd({ changedTouches: [{ clientX: 150, clientY: 124 }] })
  assert.equal(page.data.dailyDate, '2026-12-04')
  assert.equal(page.data.dailyBodyStyle, '')
  const anim1 = page.data.dailySlideAnim
  assert.match(anim1, /^slide-in-right-[ab]$/)

  // 连续同向再次切换应交替动画类名以重新触发 CSS 关键帧
  page.onDailySwipeStart({ touches: [{ clientX: 220, clientY: 120 }] })
  page.onDailySwipeEnd({ changedTouches: [{ clientX: 150, clientY: 122 }] })
  assert.equal(page.data.dailyDate, '2026-12-05')
  const anim2 = page.data.dailySlideAnim
  assert.match(anim2, /^slide-in-right-[ab]$/)
  assert.notEqual(anim2, anim1)

  // 向右滑切回前一天触发左滑入动画
  page.onDailySwipeStart({ touches: [{ clientX: 120, clientY: 120 }] })
  page.onDailySwipeEnd({ changedTouches: [{ clientX: 200, clientY: 122 }] })
  assert.equal(page.data.dailyDate, '2026-12-04')
  assert.match(page.data.dailySlideAnim, /^slide-in-left-[ab]$/)

  // 未达阈值松手或取消触摸应保持当前日期并弹性回弹
  page.onDailySwipeStart({ touches: [{ clientX: 200, clientY: 120 }] })
  page.onDailySwipeMove({ touches: [{ clientX: 170, clientY: 122 }] })
  assert.match(page.data.dailyBodyStyle, /translate3d\(-/)
  page.onDailySwipeEnd({ changedTouches: [{ clientX: 170, clientY: 122 }] })
  assert.equal(page.data.dailyDate, '2026-12-04')
  assert.match(page.data.dailyBodyStyle, /translate3d\(0,0,0\).*transition:/)

  page.onDailySwipeStart({ touches: [{ clientX: 200, clientY: 120 }] })
  page.onDailySwipeMove({ touches: [{ clientX: 170, clientY: 122 }] })
  page.onDailySwipeCancel()
  assert.equal(page.data.dailyDate, '2026-12-04')
  assert.match(page.data.dailyBodyStyle, /translate3d\(0,0,0\).*transition:/)

  // 纵向滚动不触发横向位移也不切换日期
  page.setData({ dailyBodyStyle: '' })
  page.onDailySwipeStart({ touches: [{ clientX: 200, clientY: 120 }] })
  page.onDailySwipeMove({ touches: [{ clientX: 196, clientY: 180 }] })
  assert.equal(page.data.dailyBodyStyle, '')
  page.onDailySwipeEnd({ changedTouches: [{ clientX: 196, clientY: 200 }] })
  assert.equal(page.data.dailyDate, '2026-12-04')
})

test('switching to daily and tapping today recenter the date strip via wx.nextTick', () => {
  let page
  const ticks = []
  const storage = new Map()
  const sandbox = {
    getApp: () => ({ request: async () => [] }),
    Page: value => { page = value },
    setInterval: () => 1,
    clearInterval: () => {},
    wx: {
      getStorageSync: key => storage.get(key),
      setStorageSync: (key, value) => storage.set(key, value),
      removeStorageSync: key => storage.delete(key),
      setNavigationBarTitle: () => {},
      getWindowInfo: () => ({ windowHeight: 800 }),
      nextTick: cb => ticks.push(cb),
    },
  }
  vm.runInNewContext(source, sandbox)
  page.setData = values => Object.assign(page.data, values)
  page.setData({ schedule: schedule([course()]) })

  page.switchTab(event({ tab: 'daily' }))
  assert.equal(page.data.dailyScrollIntoView, '')
  assert.equal(ticks.length, 1)
  ticks.shift()()
  assert.match(page.data.dailyScrollIntoView, /^daily-day-\d{4}-\d{2}-\d{2}$/)
  const expectedTarget = page.data.dailyScrollIntoView

  page.goDailyToday()
  assert.equal(page.data.dailyScrollIntoView, '')
  assert.equal(ticks.length, 1)
  ticks.shift()()
  assert.equal(page.data.dailyScrollIntoView, expectedTarget)
})

test('date strip scroll-view avoids nested enhanced mode and slow horizontal drags still switch dates and weeks', () => {
  const wxml = fs.readFileSync(path.join(__dirname, '../pages/index/index.wxml'), 'utf8')
  const wxss = fs.readFileSync(path.join(__dirname, '../pages/index/index.wxss'), 'utf8')

  const stripTagMatch = wxml.match(/<scroll-view class="daily-calendar-scroll"[^>]*>/)
  assert.ok(stripTagMatch)
  assert.match(stripTagMatch[0], /\bscroll-x\b/)
  assert.doesNotMatch(stripTagMatch[0], /\benhanced\b/)
  assert.match(wxml, /<view class="timetable"[^>]*bindtouchcancel="onSwipeCancel"/)

  assert.match(wxss, /\.daily-calendar-scroll::-webkit-scrollbar\s*\{[^}]*display:none/)
  assert.match(wxss, /\.daily-strip-track\s*\{[^}]*display:inline-block/)
  assert.match(wxss, /\.daily-day\s*\{[^}]*display:inline-flex/)

  const { page } = harness()
  page.setData({ schedule: schedule([course()]), dailyDate: '2026-12-03' })
  page.refreshDaily()
  page.onDailySwipeStart({ touches: [{ clientX: 220, clientY: 120 }] })
  page.onDailySwipeMove({ touches: [{ clientX: 140, clientY: 124 }] })
  page._dailySwipe.t = Date.now() - 750
  page.onDailySwipeEnd({ changedTouches: [{ clientX: 130, clientY: 125 }] })
  assert.equal(page.data.dailyDate, '2026-12-04')

  page.applySchedules([schedule([course()])])
  page.applyWeek(5)
  page.onSwipeStart({ touches: [{ clientX: 220, clientY: 160 }] })
  page.onSwipeEnd({ changedTouches: [{ clientX: 150, clientY: 170 }] })
  assert.equal(page.data.week, 6)

  page.onSwipeStart({ touches: [{ clientX: 150, clientY: 160 }] })
  page.onSwipeCancel()
  page.onSwipeEnd({ changedTouches: [{ clientX: 240, clientY: 160 }] })
  assert.equal(page.data.week, 6)
})

test('daily header is decoupled from vertical scroll-view, uses backwards fill-mode, and binds WXS swipe', () => {
  const wxml = fs.readFileSync(path.join(__dirname, '../pages/index/index.wxml'), 'utf8')
  const wxss = fs.readFileSync(path.join(__dirname, '../pages/index/index.wxss'), 'utf8')

  assert.match(wxml, /<wxs module="dailySwipe" src="\.\/daily-swipe\.wxs"><\/wxs>/)
  assert.match(wxml, /<view class="daily-page-shell[^"]*">\s*<view class="daily-header-wrap">/)
  assert.match(wxml, /<scroll-view class="daily-calendar-scroll"[^>]*bindtouchstart="onDailyStripTouchStart"/)
  const shellStart = wxml.indexOf('<view class="daily-page-shell')
  const bodyScrollStart = wxml.indexOf('<scroll-view class="daily-body-scroll"')
  const stripIndex = wxml.indexOf('<scroll-view class="daily-calendar-scroll"')
  assert.ok(shellStart !== -1 && bodyScrollStart !== -1 && stripIndex !== -1)
  assert.ok(stripIndex > shellStart && stripIndex < bodyScrollStart)
  assert.match(wxml, /<view class="daily-body" bindtouchstart="\{\{dailySwipe\.onStart\}\}" bindtouchmove="\{\{dailySwipe\.onMove\}\}" bindtouchend="\{\{dailySwipe\.onEnd\}\}" bindtouchcancel="\{\{dailySwipe\.onCancel\}\}">/)
  assert.match(wxml, /<view class="daily-body-inner[^"]*"[^>]*bindanimationend="onDailySlideAnimEnd">/)

  const dailyHeaderRule = wxss.match(/\.daily-header\s*\{[^}]*\}/)
  assert.ok(dailyHeaderRule)
  assert.doesNotMatch(dailyHeaderRule[0], /position\s*:\s*sticky/)
  assert.match(wxss, /\.daily-page-shell\s*\{[^}]*display\s*:\s*flex/)
  assert.match(wxss, /\.daily-body-scroll\s*\{[^}]*flex\s*:\s*1/)
  assert.match(wxss, /\.daily-body-inner\.slide-in-right-a\s*\{[^}]*\bbackwards\s*;/)
  assert.doesNotMatch(wxss, /\.daily-body-inner\.slide-in-[^}]*\bboth\s*;/)
})

test('daily-swipe.wxs uses strict ES5 and handles horizontal drag, diagonal drag, vertical scroll, and multi-touch', () => {
  const wxsSource = fs.readFileSync(path.join(__dirname, '../pages/index/daily-swipe.wxs'), 'utf8')
  assert.doesNotMatch(wxsSource, /\b(let|const)\b/)
  assert.doesNotMatch(wxsSource, /=>/)
  assert.doesNotMatch(wxsSource, /`/)
  assert.doesNotMatch(wxsSource, /\bDate\.now\b/)

  let now = 1000
  const mod = { exports: {} }
  vm.runInNewContext(wxsSource, {
    module: mod,
    getDate: () => ({ getTime: () => now }),
  })
  const wxs = mod.exports

  const instanceState = {}
  const removedClasses = []
  const styles = []
  const calls = []
  const inner = {
    removeClass: name => removedClasses.push(name),
    setStyle: style => styles.push(style),
  }
  const ownerInstance = {
    selectComponent: selector => (selector === '.daily-body-inner' ? inner : null),
    callMethod: (name, arg) => calls.push({ name, arg }),
  }
  const event = (touches, changedTouches = []) => ({
    instance: { getState: () => instanceState },
    touches,
    changedTouches,
  })

  // 1. Horizontal drag: returns false, updates style on render thread without callMethod, commits on release >= 48px
  wxs.onStart(event([{ identifier: 1, clientX: 240, clientY: 160 }]), ownerInstance)
  const moveResult = wxs.onMove(event([{ identifier: 1, clientX: 190, clientY: 164 }]), ownerInstance)
  assert.equal(moveResult, false)
  assert.equal(calls.length, 0)
  assert.ok(removedClasses.includes('slide-in-right-a'))
  assert.match(styles[styles.length - 1].transform, /^translate3d\(-\d+px,0,0\)$/)

  now += 120
  wxs.onEnd(event([], [{ identifier: 1, clientX: 170, clientY: 166 }]), ownerInstance)
  assert.deepEqual(JSON.parse(JSON.stringify(calls)), [{ name: 'onDailySwipeCommit', arg: { offset: 1 } }])
  assert.equal(styles[styles.length - 1].transform, '')

  // 2. Slight diagonal drag (dx = -56, dy = 42, ratio 1.33): locks horizontal and commits
  calls.length = 0
  styles.length = 0
  wxs.onStart(event([{ identifier: 2, clientX: 220, clientY: 140 }]), ownerInstance)
  assert.equal(wxs.onMove(event([{ identifier: 2, clientX: 164, clientY: 182 }]), ownerInstance), false)
  now += 200
  wxs.onEnd(event([], [{ identifier: 2, clientX: 164, clientY: 182 }]), ownerInstance)
  assert.deepEqual(JSON.parse(JSON.stringify(calls)), [{ name: 'onDailySwipeCommit', arg: { offset: 1 } }])

  // 3. Vertical scroll: locks vertical, returns undefined, never calls setStyle or callMethod
  calls.length = 0
  styles.length = 0
  wxs.onStart(event([{ identifier: 3, clientX: 200, clientY: 140 }]), ownerInstance)
  assert.equal(wxs.onMove(event([{ identifier: 3, clientX: 204, clientY: 190 }]), ownerInstance), undefined)
  wxs.onEnd(event([], [{ identifier: 3, clientX: 205, clientY: 220 }]), ownerInstance)
  assert.equal(styles.length, 0)
  assert.equal(calls.length, 0)

  // 4. Multi-touch: second finger start/end does not overwrite first finger or leave card stuck
  calls.length = 0
  styles.length = 0
  wxs.onStart(event([{ identifier: 4, clientX: 200, clientY: 150 }]), ownerInstance)
  wxs.onMove(event([{ identifier: 4, clientX: 170, clientY: 152 }]), ownerInstance)
  // Second finger touches and lifts while finger 4 stays active
  wxs.onStart(event([{ identifier: 4, clientX: 170, clientY: 152 }, { identifier: 5, clientX: 50, clientY: 300 }]), ownerInstance)
  wxs.onEnd(event([{ identifier: 4, clientX: 170, clientY: 152 }], [{ identifier: 5, clientX: 50, clientY: 300 }]), ownerInstance)
  assert.equal(instanceState.active, true)
  assert.equal(calls.length, 0)
  // Finger 4 lifts below threshold -> snaps back smoothly
  wxs.onEnd(event([], [{ identifier: 4, clientX: 170, clientY: 152 }]), ownerInstance)
  assert.equal(instanceState.active, false)
  assert.equal(calls.length, 0)
  assert.equal(styles[styles.length - 1].transform, 'translate3d(0,0,0)')
  assert.match(styles[styles.length - 1].transition, /cubic-bezier/)
})

test('daily strip refresh skips redundant updates, auto-clears scrollIntoView, and batches date navigation', () => {
  let page, timerSeq = 0
  const timeouts = new Map()
  const storage = new Map()
  const setDataCalls = []
  const sandbox = {
    getApp: () => ({ request: async () => [] }),
    Page: value => { page = value },
    setInterval: () => 1,
    clearInterval: () => {},
    setTimeout: (cb, ms) => { const id = ++timerSeq; timeouts.set(id, { cb, ms }); return id },
    clearTimeout: id => timeouts.delete(id),
    wx: {
      getStorageSync: key => storage.get(key),
      setStorageSync: (key, value) => storage.set(key, value),
      removeStorageSync: key => storage.delete(key),
      setNavigationBarTitle: () => {},
      getWindowInfo: () => ({ windowHeight: 800 }),
      nextTick: cb => cb(),
    },
  }
  vm.runInNewContext(source, sandbox)
  page.setData = values => {
    setDataCalls.push(values)
    Object.assign(page.data, values)
  }

  page.setData({ schedule: schedule([course({ weeks: [12, 13, 14] })]), dailyDate: '2026-12-03', currentTab: 'daily' })
  setDataCalls.length = 0
  page.refreshDaily(at('08:30'))
  assert.equal(setDataCalls.length, 1)
  assert.ok(Array.isArray(setDataCalls[0].dailyStripDays))
  assert.equal(page.data.dailyScrollIntoView, 'daily-day-2026-11-30')
  assert.equal(timeouts.size, 1)

  // Unchanged 30s clock refresh omits dailyStripDays and dailyScrollIntoView
  setDataCalls.length = 0
  page.refreshDaily(at('08:31'))
  assert.equal(setDataCalls.length, 1)
  assert.equal('dailyStripDays' in setDataCalls[0], false)
  assert.equal('dailyScrollIntoView' in setDataCalls[0], false)

  // Auto-clear timer resets dailyScrollIntoView and prevents re-centering on same-day refresh
  const [{ cb }] = Array.from(timeouts.values())
  timeouts.clear()
  cb()
  assert.equal(page.data.dailyScrollIntoView, '')
  setDataCalls.length = 0
  page.refreshDaily(at('08:32'))
  assert.equal('dailyScrollIntoView' in setDataCalls[0], false)

  // User touching the date strip cancels pending timer and clears scrollIntoView
  page.navigateDailyDate('2026-12-04')
  assert.equal(page.data.dailyDate, '2026-12-04')
  assert.equal(timeouts.size, 1)
  page.onDailyStripTouchStart()
  assert.equal(timeouts.size, 0)
  assert.equal(page.data.dailyScrollIntoView, '')
  setDataCalls.length = 0
  page.refreshDaily(at('08:33'))
  assert.equal('dailyScrollIntoView' in setDataCalls[0], false)

  // navigateDailyDate executes a single setData call, and onDailySlideAnimEnd clears dailySlideAnim
  setDataCalls.length = 0
  page.navigateDailyDate('2026-12-05')
  assert.equal(setDataCalls.length, 1)
  assert.match(page.data.dailySlideAnim, /^slide-in-right-[ab]$/)
  page.onDailySlideAnimEnd()
  assert.equal(page.data.dailySlideAnim, '')

  // onDailySwipeCommit switches dates and goDailyToday recenters even after scrollIntoView cleared
  page.onDailySwipeCommit({ offset: -1 })
  assert.equal(page.data.dailyDate, '2026-12-04')
  page.onDailySwipeCommit({ offset: 1 })
  assert.equal(page.data.dailyDate, '2026-12-05')
  const today = new Date()
  const pad = n => String(n).padStart(2, '0')
  const todayKey = `${today.getFullYear()}-${pad(today.getMonth() + 1)}-${pad(today.getDate())}`
  page.navigateDailyDate(todayKey)
  page.onDailyStripTouchStart()
  assert.equal(page.data.dailyScrollIntoView, '')
  page.goDailyToday()
  assert.match(page.data.dailyScrollIntoView, /^daily-day-\d{4}-\d{2}-\d{2}$/)

  // onHide and onUnload cancel pending auto-clear timer
  assert.equal(timeouts.size, 1)
  page.onHide()
  assert.equal(timeouts.size, 0)

  // JS fallback multi-touch guard keeps active horizontal drag intact
  page.setData({ dailyDate: '2026-12-03', dailyBodyStyle: '' })
  page.onDailySwipeStart({ touches: [{ identifier: 1, clientX: 200, clientY: 120 }] })
  page.onDailySwipeMove({ touches: [{ identifier: 1, clientX: 165, clientY: 122 }] })
  page.onDailySwipeStart({ touches: [{ identifier: 1, clientX: 165, clientY: 122 }, { identifier: 2, clientX: 40, clientY: 200 }] })
  page.onDailySwipeEnd({ touches: [{ identifier: 1, clientX: 165, clientY: 122 }], changedTouches: [{ identifier: 2, clientX: 40, clientY: 200 }] })
  assert.equal(page.data.dailyDate, '2026-12-03')
  page.onDailySwipeEnd({ touches: [], changedTouches: [{ identifier: 1, clientX: 130, clientY: 124 }] })
  assert.equal(page.data.dailyDate, '2026-12-04')
  page.onUnload()
})
