const app = getApp()
const MATERIAL_NAV_COLORS = {
  blue: { light: '#F8FAFD', dark: '#1B1F27' },
  sage: { light: '#F7FAF2', dark: '#1B201A' },
  lavender: { light: '#FEF7FF', dark: '#1E1B24' },
  terracotta: { light: '#FFF8F6', dark: '#241B18' },
  pink: { light: '#FFF8F8', dark: '#231A1E' },
}
function readThemePrefs() {
  if (app && typeof app.getThemeState === 'function') return app.getThemeState()
  const read = key => (typeof wx !== 'undefined' && wx.getStorageSync ? wx.getStorageSync(key) : '')
  const rawStyle = read('ui_style')
  const rawColor = read('material_color')
  return {
    nightMode: read('night_mode') === true,
    backgroundPath: read('schedule_background') || '',
    uiStyle: rawStyle === 'glass' || rawStyle === 'material' ? rawStyle : 'material',
    materialColor: MATERIAL_NAV_COLORS[rawColor] ? rawColor : 'pink',
  }
}
function navBarConfig(theme) {
  if (app && typeof app.getNavBarConfig === 'function') return app.getNavBarConfig(theme)
  const frontColor = theme.nightMode ? '#ffffff' : '#000000'
  if (theme.uiStyle === 'material') {
    const palette = MATERIAL_NAV_COLORS[theme.materialColor] || MATERIAL_NAV_COLORS.pink
    return { frontColor, backgroundColor: theme.nightMode ? palette.dark : palette.light }
  }
  return { frontColor, backgroundColor: theme.nightMode ? '#0b1220' : '#f3f6fb' }
}

Page({
  data: { nightMode: false, backgroundPath: '', uiStyle: 'material', materialColor: 'pink', syncStatus: '', bound: null, lastSyncedText: '', keyword: '', students: [], selected: null, terms: [], termIndex: 0, busy: false, busyText: '', error: '', notice: '', searched: false },
  onShow() {
    const theme = readThemePrefs()
    this.hidden = false
    this.setData(theme)
    if (this.pendingTask) this.followTask(this.pendingTask)
    if (wx.setNavigationBarColor) {
      wx.setNavigationBarColor({
        ...navBarConfig(theme),
        fail: () => {},
      })
    }
  },
  async onLoad() {
    this.setData({ busy: true, busyText: '正在读取绑定信息…' })
    try {
      const binding = await app.request('/api/academic/binding')
      if (this.closed) return
      if (binding.student) {
        wx.setStorageSync('bound_student', binding.student)
        this.setData({ bound: binding.student, selected: binding.student, lastSyncedText: binding.last_synced_at ? new Date(binding.last_synced_at).toLocaleString() : '尚未同步' })
        await this.loadTerms(binding.student)
      } else {
        wx.removeStorageSync('bound_student')
      }
      if (!this.closed && this.data.bound) {
        const latest = await app.request('/api/academic/binding/sync/tasks/latest')
        if (this.closed) return
        if (latest.task && (['queued', 'running'].includes(latest.task.state) || wx.getStorageSync('academic_pending_task_id') === latest.task.id)) await this.followTask(latest.task)
        else if (latest.task && latest.task.state === 'failed') this.setData({ error: latest.task.error })
      }
    }
    catch (e) { if (!this.closed) this.setData({ error: e.message }) }
    finally { if (!this.closed && !this.data.syncStatus) this.setData({ busy: false, busyText: '' }) }
  },
  onHide() { this.pollRevision = (this.pollRevision || 0) + 1; this.hidden = true; clearTimeout(this.pollTimer) },
  onUnload() { this.pollRevision = (this.pollRevision || 0) + 1; this.closed = true; this.hidden = true; clearTimeout(this.pollTimer) },
  inputKeyword(e) { this.setData({ keyword: e.detail.value }) },
  changeTerm(e) { this.setData({ termIndex: Number(e.detail.value) }) },
  async search() {
    if (this.data.busy) return
    const keyword = this.data.keyword.trim()
    if (!keyword) { this.setData({ error: '请输入姓名、专业、班级或年级关键词' }); return }
    this.setData({ busy: true, busyText: '正在查找学生信息…', error: '', notice: '', selected: null, students: [], searched: false })
    try {
      const data = await app.request('/api/academic/students', { data: { q: keyword }, timeout: 120000 })
      if (!this.closed) this.setData({ students: data.students || [], searched: true, notice: data.stale ? '学校暂时无法连接，先为你显示已保存的学生信息。' : data.truncated ? '找到的学生较多，请补充姓名或班级，方便找到自己。' : '' })
    } catch (e) { if (!this.closed) this.setData({ error: e.message }) }
    finally { if (!this.closed) this.setData({ busy: false, busyText: '' }) }
  },
  choose(e) {
    if (this.data.busy) return
    const selected = this.data.students.find(s => s.id === e.currentTarget.dataset.id)
    if (selected) this.setData({ selected, terms: [], error: '' })
  },
  async loadTerms(student) {
    // Default term remains usable if the optional term-list request fails.
    const fallback = student.default_term ? [student.default_term] : []
    if (!this.closed) this.setData({ terms: fallback, termIndex: 0 })
    try {
      const data = await app.request('/api/academic/students/' + encodeURIComponent(student.id) + '/terms', { timeout: 120000 })
      if (!this.closed) {
        const terms = data.terms && data.terms.length ? data.terms : fallback
        this.setData({ terms, termIndex: Math.max(0, terms.indexOf(student.default_term)), notice: '' })
      }
    } catch (e) {
      if (!this.closed) this.setData({ notice: '学校身份已绑定，学期加载失败。' + (fallback.length ? '仍可同步默认学期。' : '请点击重新加载学期。') })
    }
  },
  async retryTerms() {
    if (this.data.busy || !this.data.bound) return
    this.setData({ busy: true })
    try { await this.loadTerms(this.data.bound) }
    finally { if (!this.closed) this.setData({ busy: false }) }
  },
  async bindSchool() {
    if (this.data.busy || !this.data.selected) return
    this.setData({ busy: true, busyText: '正在绑定并提交同步…', error: '' })
    try {
      const data = await app.request('/api/academic/binding', { method: 'PUT', data: { student_id: this.data.selected.id } })
      wx.setStorageSync('bound_student', data.student)
      wx.removeStorageSync('bound_student_sync')
      if (!this.closed) {
        this.setData({ bound: data.student, selected: data.student, lastSyncedText: '尚未同步' })
        const defaultTerm = data.student.default_term
        this.setData({ terms: defaultTerm ? [defaultTerm] : [], termIndex: 0 })
        if (!defaultTerm) await this.loadTerms(data.student)
        if (this.closed) return
        const term = defaultTerm || this.data.terms[this.data.termIndex]
        if (!term) {
          this.setData({ error: '学校身份已绑定，但未找到可同步的学期，请稍后重新进入页面。' })
          return
        }
        const task = await app.request('/api/academic/binding/sync/tasks', { method: 'POST', data: { term } })
        await this.followTask(task)
      }
    } catch (e) { if (!this.closed) this.setData({ error: e.message }) }
    finally { if (!this.closed && !this.data.syncStatus) this.setData({ busy: false, busyText: '' }) }
  },
  async syncSchool() {
    if (this.data.busy || !this.data.bound || !this.data.terms.length) return
    if (this.confirmingSync) return;
    this.confirmingSync = true;
    const term = this.data.terms[this.data.termIndex];
    const confirmed = await new Promise(resolve => wx.showModal({ title: '更新为学校课表？', content: `将同步 ${term} 的学校课表。同步成功后只保留这份课表，其他课表和个人调课会被替换。当前内容会先备份，同步失败时保留原课表。`, confirmText: '同步课表', cancelText: '暂不同步', confirmColor: '#b74343', success: answer => resolve(answer.confirm), fail: () => resolve(false) }));
    this.confirmingSync = false;
    if (!confirmed || this.closed || this.data.busy) return;
    this.setData({ busy: true, error: '' })
    try {
      const task = await app.request('/api/academic/binding/sync/tasks', { method: 'POST', data: { term } })
      await this.followTask(task)
    } catch (e) { if (!this.closed) this.setData({ error: e.message }) }
    finally { if (!this.closed && !this.data.syncStatus) this.setData({ busy: false }) }
  },
  async followTask(task) {
    clearTimeout(this.pollTimer)
    if (task.state === 'succeeded') {
      if (wx.getStorageSync('academic_pending_task_id') === task.id) wx.removeStorageSync('academic_pending_task_id')
      const result = task.result
      wx.setStorageSync('active_schedule_id', result.schedule_id)
      wx.setStorageSync('bound_student_sync', {
        last_synced_at: result.last_synced_at || null,
        last_synced_term: result.term || null,
      })
      const pages = getCurrentPages()
      const previous = pages[pages.length - 2]
      if (previous && typeof previous.load === 'function') await previous.load(result.schedule_id, false, true)
      if (this.closed) return
      this.pollRevision = (this.pollRevision || 0) + 1
      this.pendingTask = null
      this.pollFailures = 0
      this.setData({ syncStatus: '', busy: false, lastSyncedText: new Date(result.last_synced_at).toLocaleString() })
      if (this.hidden) return
      if (result.warnings && result.warnings.length) {
        wx.showModal({ title: '同步完成', content: '课表已同步。\n' + result.warnings.join('；'), showCancel: false, confirmText: '我知道了' })
      } else wx.showToast({ title: result.unchanged ? '课表已是最新' : '已同步到我的课表', icon: 'success' })
      return
    }
    if (task.state === 'failed') {
      if (wx.getStorageSync('academic_pending_task_id') === task.id) wx.removeStorageSync('academic_pending_task_id')
      if (this.closed) return
      this.pollRevision = (this.pollRevision || 0) + 1
      this.pendingTask = null
      this.pollFailures = 0
      this.setData({ busy: false, syncStatus: '', error: task.error || '同步失败，原课表已保留' })
      return
    }
    wx.setStorageSync('academic_pending_task_id', task.id)
    if (this.closed) return
    const revision = this.pollRevision = (this.pollRevision || 0) + 1
    this.pendingTask = task
    if (this.hidden) return
    this.setData({ busy: true, syncStatus: task.state === 'running' ? (task.phase === 'writing' ? '正在备份并保存课表…' : '正在从学校读取课表…') : (task.phase === 'retrying' ? '学校暂未响应，等待自动重试…' : '已加入同步队列，等待处理…') })
    this.pollTimer = setTimeout(async () => {
      if (this.closed || this.hidden || revision !== this.pollRevision) return
      try {
        const next = await app.request('/api/academic/binding/sync/tasks/' + encodeURIComponent(task.id))
        if (this.closed || this.hidden || revision !== this.pollRevision) return
        this.pollFailures = 0
        await this.followTask(next)
      } catch (e) {
        if (this.closed || this.hidden || revision !== this.pollRevision) return
        if ([403, 404].includes(e.statusCode)) {
          this.pendingTask = null
          this.setData({ busy: false, syncStatus: '', error: e.message })
          return
        }
        this.pollFailures = (this.pollFailures || 0) + 1
        this.setData({ syncStatus: '暂时无法查看进度，正在自动重连；同步任务可能仍在进行…' })
        this.pollTimer = setTimeout(() => { if (revision === this.pollRevision) this.followTask(task) }, Math.min(30000, 3000 * this.pollFailures))
      }
    }, task.state === 'queued' ? 3000 : 1500)
  },
  async restoreSchoolBackup() {
    if (this.data.busy || this.closed) return
    this.setData({ busy: true, error: '' })
    try {
      const data = await app.request('/api/academic/backups')
      if (this.closed) return
      const backups = data.backups || []
      if (!backups.length) {
        wx.showToast({ title: '暂无恢复记录', icon: 'none' })
        return
      }
      const visibleBackups = backups.slice(0, 6)
      wx.showActionSheet({ itemList: visibleBackups.map(b => new Date(b.created_at).toLocaleString() + ' · ' + b.schedule_count + '份课表'), success: choice => {
        if (this.closed || !visibleBackups[choice.tapIndex]) return
        wx.showModal({ title: '恢复这份课表？', content: '将恢复所选时间保存的课表，替换当前全部课表和调课。当前内容会先备份，可再次恢复。学校自动同步仍会继续更新课表。', confirmText: '恢复课表', cancelText: '暂不恢复', confirmColor: '#b74343', success: async answer => {
          if (!answer.confirm || this.closed || this.data.busy) return
          this.setData({ busy: true, busyText: '正在恢复课表…', error: '' })
          try {
            const result = await app.request('/api/academic/backups/' + encodeURIComponent(visibleBackups[choice.tapIndex].id) + '/restore', { method: 'POST' })
            if (this.closed) return
            wx.setStorageSync('active_schedule_id', result.schedule_id)
            this.setData({ lastSyncedText: '已恢复同步前课表' })
            const pages = getCurrentPages()
            const previous = pages[pages.length - 2]
            if (previous && typeof previous.load === 'function') await previous.load(result.schedule_id, false, true)
            if (!this.closed) wx.showToast({ title: '已恢复课表和调课', icon: 'success' })
          } catch (e) { if (!this.closed) this.setData({ error: e.message }) }
          finally { if (!this.closed) this.setData({ busy: false, busyText: '' }) }
        } })
      } })
    } catch (e) { if (!this.closed) this.setData({ error: e.message }) }
    finally { if (!this.closed) this.setData({ busy: false, busyText: '' }) }
  },
  unbindSchool() {
    if (this.data.busy || this._confirmingUnbind) return
    this._confirmingUnbind = true
    const release = () => { this._confirmingUnbind = false }
    wx.showModal({ title: '解除学校绑定？', content: '解除后不再自动同步学校课表，已同步的课表会保留。你可以随时重新绑定或选择其他学校身份。', confirmText: '解除绑定', cancelText: '保留绑定', confirmColor: '#b74343', fail: release, complete: release, success: async res => {
      release()
      if (!res.confirm || this.closed || this.data.busy) return
      this.setData({ busy: true, busyText: '正在解除绑定…', error: '' })
      try {
        await app.request('/api/academic/binding', { method: 'DELETE' })
        this.pollRevision = (this.pollRevision || 0) + 1
        if (typeof clearTimeout === 'function') clearTimeout(this.pollTimer)
        this.pendingTask = null
        wx.removeStorageSync('bound_student')
        wx.removeStorageSync('bound_student_sync')
        wx.removeStorageSync('academic_pending_task_id')
        if (!this.closed) this.setData({ bound: null, selected: null, students: [], terms: [], searched: false, syncStatus: '', lastSyncedText: '' })
      } catch (e) { if (!this.closed) this.setData({ error: e.message }) }
      finally { if (!this.closed) this.setData({ busy: false, busyText: '' }) }
    } })
  }
})

