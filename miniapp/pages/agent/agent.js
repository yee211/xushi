const app = getApp()
const config = require('../../config')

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
  data: { loading: true, connecting: false, qrDataUrl: '', loginStatus: '',
    needVerifyCode: false, verifyCode: '', claw: { bound: false },
    account: { linked: false, email: '' }, linkCode: '', linking: false,
    nightMode: false, backgroundPath: '', uiStyle: 'material', materialColor: 'pink',
    confirmModal: { visible: false, title: '', content: '', confirmText: '确定', cancelText: '取消', danger: false } },
  onLoad(options) {
    this.scheduleId = Number(options && options.scheduleId) || 0
    this.loginSession = ''
  },
  onShow() {
    this.closed = false
    const theme = readThemePrefs()
    this.setData(theme)
    if (wx.setNavigationBarColor) {
      wx.setNavigationBarColor({
        ...navBarConfig(theme),
        fail: () => {},
      })
    }
    this.pollCancelled = false
    this.loadStatus()
    // 离开页面（如长按识别二维码跳去微信）会中断轮询链，返回时若有进行中的扫码会话则恢复
    if (this.loginSession && this.data.connecting) this.pollLogin('')
  },
  clearPollTimer() {
    if (this._pollTimer && typeof clearTimeout === 'function') {
      clearTimeout(this._pollTimer)
    }
    this._pollTimer = null
  },
  onHide() {
    this.pollCancelled = true
    this.pollToken = (this.pollToken || 0) + 1
    this.clearPollTimer()
  },
  onUnload() {
    this.closed = true
    this.pollCancelled = true
    this.pollToken = (this.pollToken || 0) + 1
    this.clearPollTimer()
    if (this._modalResolve) {
      const resolve = this._modalResolve
      this._modalResolve = null
      resolve({ confirm: false, cancel: true })
    }
  },
  async loadStatus() {
    this.setData({ loading: true })
    try {
      // 账号互通接口可能先于小程序发版上线（旧后端 404），失败时按未绑定处理
      const [result, link] = await Promise.all([
        app.request('/api/agent-bindings'),
        app.request('/api/account/link').catch(() => null),
      ])
      const byProvider = {}
      for (const item of result.channels || []) byProvider[item.provider] = item
      this.setData({ loading: false,
        claw: byProvider.weixin_ilink || { bound: false },
        account: { linked: !!(link && link.email), email: (link && link.email) || '' } })
    } catch (error) { this.setData({ loading: false }); this.toast(error.message) }
  },
  onLinkCodeInput(event) { this.setData({ linkCode: event.detail.value }) },
  async submitLinkCode() {
    if (this.data.linking) return
    const code = String(this.data.linkCode || '').trim().toUpperCase()
    if (code.length !== 6) return this.toast('请输入六位绑定码')
    this.setData({ linking: true })
    try {
      let result
      let requestData = { code }
      while (!result) {
        try { result = await app.request('/api/account/link', { method: 'POST', data: requestData }) }
        catch (error) {
          if (error.code !== 'SCHOOL_BINDING_CONFLICT') throw error
          const details = error.data
          const identity = student => [student.name, student.class_name, student.major_name].filter(Boolean).join(' · ')
          const picked = await new Promise(resolve => wx.showActionSheet({
            itemList: ['保留 App：' + identity(details.app), '保留微信：' + identity(details.wechat)],
            success: resolve, fail: () => resolve(null)
          }))
          if (!picked) return
          const choice = picked.tapIndex === 0 ? 'app' : 'wechat'
          const confirmed = await this.modal({ title: '确认学校身份与课表覆盖',
            content: `保留${choice === 'app' ? ' App' : '微信'}的学校身份：${identity(details[choice])}。另一端自动解除学校绑定，两端旧课表将统一为所选身份的学校课表，导入内容和个人修改会被覆盖；没有已同步课表时将等待学校同步。`,
            confirmText: '确认覆盖并关联', danger: true })
          if (!confirmed.confirm) return
          requestData = { code, school_choice: choice, conflict_version: details.conflict_version }
        }
      }
      // 账号关联可能替换课表归属，旧账号缓存不能继续展示。
      for (const key of ['schedules_cache', 'schedules_cache_at', 'other_schedules_cache', 'other_sync_dismissed', 'bound_student', 'bound_student_sync', 'latest_import_schedule_id', 'academic_pending_task_id']) wx.removeStorageSync(key)
      if (result.school_conflict_resolved) {
        wx.removeStorageSync('active_schedule_id')
        if (result.schedule_id) wx.setStorageSync('active_schedule_id', result.schedule_id)
      }
      const notes = []
      if (result.schedules_moved > 0) notes.push(`${result.schedules_moved} 张课表已同步`)
      if (result.schedules_discarded > 0) notes.push(`${result.schedules_discarded} 张旧课表已移除`)
      this.setData({ linkCode: '', account: { linked: true, email: result.email || '' } })
      this.toast(notes.length ? `绑定成功，${notes.join('，')}` : '绑定成功')
      this.loadStatus()
    } catch (error) { this.toast(error.message) }
    finally { this.setData({ linking: false }) }
  },
  async unlinkAccount() {
    if (this.data.linking) return
    const result = await this.modal({
      title: '解除绑定',
      content: '解除后，小程序将恢复为独立账号，课表不再与 App 同步。',
      confirmText: '解除绑定',
      danger: true,
    })
    if (!result.confirm) return
    this.setData({ linking: true })
    try {
      await app.request('/api/account/link', { method: 'DELETE' })
      // 服务端已吊销全部会话：清除本地令牌，下次请求静默重新登录为全新账号
      for (const key of ['session_token', 'schedules_cache', 'schedules_cache_at', 'other_schedules_cache', 'other_sync_dismissed', 'bound_student', 'bound_student_sync', 'active_schedule_id', 'latest_import_schedule_id', 'academic_pending_task_id']) wx.removeStorageSync(key)
      this.setData({ account: { linked: false, email: '' } })
      this.toast('已解除绑定')
      this.loadStatus()
    } catch (error) { this.toast(error.message) }
    finally { this.setData({ linking: false }) }
  },
  async connectChannel() {
    if (this.data.connecting) return
    this.pollCancelled = false
    this.clearPollTimer()
    this.setData({ connecting: true, loginStatus: '正在生成二维码…', needVerifyCode: false })
    try {
      const result = await app.request('/api/integrations/weixin/login', { method: 'POST' })
      this.loginSession = result.session_id
      this.setData({
        qrDataUrl: `${app.globalData.apiBaseUrl}${result.qrcode_path}`,
        loginStatus: '请扫码确认授权，或点击放大后扫码' })
      this.pollLogin('')
      // 直接进全屏预览：微信预览态长按即可「识别图中二维码」，省掉「保存到相册→扫一扫→选图」三步
      this.previewQrcode()
    } catch (error) {
      this.loginSession = ''
      this.setData({ connecting: false, qrDataUrl: '', loginStatus: '' }); this.toast(error.message)
    }
  },
  previewQrcode() {
    if (!this.data.qrDataUrl) return
    wx.previewImage({ urls: [this.data.qrDataUrl] })
  },
  async saveQrcode() {
    // 长按识别失败时的兜底：存相册后用微信「扫一扫 → 相册」选取
    if (!this.data.qrDataUrl || this.saving) return
    this.saving = true
    try {
      const { tempFilePath } = await new Promise((resolve, reject) => wx.downloadFile({ url: this.data.qrDataUrl, success: resolve, fail: reject }))
      await new Promise((resolve, reject) => wx.saveImageToPhotosAlbum({ filePath: tempFilePath, success: resolve, fail: reject }))
      this.toast('已存入相册，请用微信扫一扫从相册选择')
    } catch (error) {
      const denied = String((error && error.errMsg) || '').includes('auth')
      this.toast(denied ? '未获得相册权限，请长按二维码保存' : '保存失败，请长按二维码保存')
    } finally { this.saving = false }
  },
  async pollLogin(verifyCode = '') {
    if (this.closed || this.pollCancelled || !this.loginSession) return
    this.clearPollTimer()
    // 每次启动/恢复轮询都递增令牌，使旧轮询链的定时器自动失效，避免 onShow 恢复后出现双链路
    const sessionId = this.loginSession
    const token = (this.pollToken = (this.pollToken || 0) + 1)
    const stale = () => this.closed || this.pollCancelled || token !== this.pollToken || this.loginSession !== sessionId
    try {
      const result = await app.request(`/api/integrations/weixin/login/${sessionId}/poll`,
        { method: 'POST', data: { verify_code: verifyCode } })
      if (stale()) return
      if (result.connected) {
        this.loginSession = ''
        this.setData({ connecting: false, qrDataUrl: '',
          loginStatus: '', needVerifyCode: false, verifyCode: '' })
        this.toast('外部提醒渠道绑定成功')
        this.loadStatus()
        return
      }
      const status = result.status || 'wait'
      if (status === 'need_verifycode') {
        this.setData({ needVerifyCode: true, loginStatus: '请输入微信中显示的数字验证码' })
        return
      }
      if (['expired', 'verify_code_blocked', 'binded_redirect'].includes(status)) {
        const message = status === 'expired' ? '二维码已过期，请重新生成' :
          (status === 'binded_redirect' ? '该渠道已绑定其他账号' : '验证码错误次数过多，请重试')
        this.loginSession = ''
        this.setData({ connecting: false, qrDataUrl: '', loginStatus: message })
        return
      }
      this.setData({ loginStatus: status === 'scaned' ? '已扫码，请在微信中确认连接…' : this.data.loginStatus })
      if (!stale() && typeof setTimeout === 'function') {
        this._pollTimer = setTimeout(() => {
          this._pollTimer = null
          this.pollLogin('')
        }, 1200)
      }
    } catch (error) {
      if (stale()) return
      this.loginSession = ''
      this.setData({ connecting: false, qrDataUrl: '', loginStatus: '' }); this.toast(error.message)
    }
  },
  onVerifyInput(event) { this.setData({ verifyCode: event.detail.value }) },
  submitVerifyCode() {
    const code = String(this.data.verifyCode || '').trim()
    if (!code) return this.toast('请输入验证码')
    this.setData({ needVerifyCode: false, loginStatus: '正在验证…' })
    this.pollLogin(code)
  },
  modal({ title = '', content = '', confirmText = '确定', cancelText = '取消', danger = false }) {
    if (this._modalResolve) {
      const prev = this._modalResolve
      this._modalResolve = null
      prev({ confirm: false, cancel: true })
    }
    return new Promise(resolve => {
      this._modalResolve = resolve
      this.setData({
        confirmModal: { visible: true, title, content, confirmText, cancelText, danger }
      })
    })
  },
  onModalConfirm() {
    this.setData({ 'confirmModal.visible': false })
    if (this._modalResolve) {
      const resolve = this._modalResolve
      this._modalResolve = null
      resolve({ confirm: true, cancel: false })
    }
  },
  onModalCancel() {
    this.setData({ 'confirmModal.visible': false })
    if (this._modalResolve) {
      const resolve = this._modalResolve
      this._modalResolve = null
      resolve({ confirm: false, cancel: true })
    }
  },
  noop() {},
  async unbind(event) {
    const provider = event.currentTarget.dataset.provider
    const result = await this.modal({
      title: '解除绑定',
      content: '解除后，该外部渠道将停止同步读取你的课表数据。',
      confirmText: '解除绑定',
      danger: true,
    })
    if (!result.confirm) return
    try {
      this.pollCancelled = true
      this.pollToken = (this.pollToken || 0) + 1
      this.clearPollTimer()
      this.loginSession = ''
      await app.request(`/api/agent-bindings/${provider}`, { method: 'DELETE' })
      this.setData({ qrDataUrl: '' })
      this.toast('已解除绑定')
      this.loadStatus()
    } catch (error) { this.toast(error.message) }
  },
  toast(title) { wx.showToast({ title: title || '操作失败', icon: 'none' }) },
})
