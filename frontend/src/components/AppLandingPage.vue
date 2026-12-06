<script setup>
import { computed, onMounted, ref } from 'vue';
import { appApi } from '../api/index.js';
import { CURRENT_VERSION_CODE, CURRENT_VERSION_NAME } from '../utils/version.js';

// 兜底版本信息
const defaultVersion = {
  versionCode: CURRENT_VERSION_CODE,
  versionName: CURRENT_VERSION_NAME,
  title: `发现新版本 v${CURRENT_VERSION_NAME}`,
  changelog: [
    '学校身份绑定与课表同步',
    '优化单课表下拉交互与周次浏览状态保持',
    '提升课表助手连接稳定性'
  ],
  downloadUrl: `https://xushi.tanzeng.xyz/downloads/%E5%BA%8F%E6%97%B6_v${CURRENT_VERSION_NAME}.apk`,
  backupDownloadUrl: `https://xushi.tanzeng.xyz/downloads/%E5%BA%8F%E6%97%B6_v${CURRENT_VERSION_NAME}.apk`,
};

const versionData = ref({ ...defaultVersion });
const showModal = ref(false);
const modalTab = ref('wechat'); // 'wechat' | 'android'
const copySuccess = ref(false);
const isDark = ref((() => {
  try {
    return localStorage.getItem('xushi_theme') === 'dark';
  } catch {
    return false;
  }
})());

function applyLandingTheme(dark) {
  if (dark) {
    document.documentElement.dataset.theme = 'dark';
    document.documentElement.dataset.bg = 'night';
  } else {
    delete document.documentElement.dataset.theme;
    delete document.documentElement.dataset.bg;
  }
}

function toggleTheme() {
  isDark.value = !isDark.value;
  try {
    localStorage.setItem('xushi_theme', isDark.value ? 'dark' : 'light');
  } catch {}
  applyLandingTheme(isDark.value);
}

const qrCodeUrl = computed(() => {
  const url = encodeURIComponent(versionData.value.downloadUrl);
  return `https://api.qrserver.com/v1/create-qr-code/?size=240x240&data=${url}`;
});

async function fetchVersion() {
  try {
    const data = await appApi.getVersion();
    if (data && data.versionName) {
      versionData.value = {
        ...defaultVersion,
        ...data,
      };
    }
  } catch {
    // 降级静态配置
  }
}

function openModal(tab = 'wechat') {
  modalTab.value = tab;
  showModal.value = true;
}

function handleDownload(type = 'primary') {
  const target = type === 'backup' && versionData.value.backupDownloadUrl
    ? versionData.value.backupDownloadUrl
    : versionData.value.downloadUrl;
  if (!target) return;
  window.open(target, '_blank');
}

async function copyLink() {
  const link = versionData.value.downloadUrl;
  try {
    if (navigator.clipboard) {
      await navigator.clipboard.writeText(link);
      copySuccess.value = true;
      setTimeout(() => { copySuccess.value = false; }, 2200);
    }
  } catch {}
}

function scrollToTutorial() {
  const el = document.getElementById('tutorial-section');
  if (el) el.scrollIntoView({ behavior: 'smooth', block: 'start' });
}

onMounted(() => {
  applyLandingTheme(isDark.value);
  fetchVersion();
});
</script>

<template>
  <div class="m3-app">
    <!-- M3 顶部导航栏 (Top App Bar) -->
    <header class="m3-top-app-bar">
      <div class="app-bar-inner">
        <div class="app-brand">
          <img src="/app-icon.png" alt="序时 Logo" class="brand-icon" />
          <div class="brand-text">
            <span class="brand-title">序时</span>
            <span class="m3-chip m3-chip-sm">XuShi Schedule</span>
          </div>
        </div>

        <nav class="app-bar-actions" aria-label="主要导航">
          <button
            type="button"
            class="m3-btn m3-btn-icon-only"
            :aria-label="isDark ? '切换为浅色模式' : '切换为深色模式'"
            :title="isDark ? '浅色模式' : '深色模式'"
            @click="toggleTheme"
          >
            <svg v-if="isDark" class="m3-icon" viewBox="0 0 24 24" fill="currentColor" aria-hidden="true">
              <path d="M12 7c-2.76 0-5 2.24-5 5s2.24 5 5 5 5-2.24 5-5-2.24-5-5-5zM2 13h2c.55 0 1-.45 1-1s-.45-1-1-1H2c-.55 0-1 .45-1 1s.45 1 1 1zm18 0h2c.55 0 1-.45 1-1s-.45-1-1-1h-2c-.55 0-1 .45-1 1s.45 1 1 1zM11 2v2c0 .55.45 1 1 1s1-.45 1-1V2c0-.55-.45-1-1-1s-1 .45-1 1zm0 18v2c0 .55.45 1 1 1s1-.45 1-1v-2c0-.55-.45-1-1-1s-1 .45-1 1zM5.99 4.58a.996.996 0 0 0-1.41 0 .996.996 0 0 0 0 1.41l1.06 1.06c.39.39 1.03.39 1.41 0s.39-1.03 0-1.41L5.99 4.58zm12.37 12.37a.996.996 0 0 0-1.41 0 .996.996 0 0 0 0 1.41l1.06 1.06c.39.39 1.03.39 1.41 0a.996.996 0 0 0 0-1.41l-1.06-1.06zm1.06-10.96a.996.996 0 0 0 0-1.41.996.996 0 0 0-1.41 0l-1.06 1.06c-.39.39-.39 1.03 0 1.41s1.03.39 1.41 0l1.06-1.06zM7.05 18.36a.996.996 0 0 0 0-1.41.996.996 0 0 0-1.41 0l-1.06 1.06c-.39.39-.39 1.03 0 1.41s1.03.39 1.41 0l1.06-1.06z"/>
            </svg>
            <svg v-else class="m3-icon" viewBox="0 0 24 24" fill="currentColor" aria-hidden="true">
              <path d="M12 3a9 9 0 1 0 9 9c0-.46-.04-.92-.1-1.36a5.389 5.389 0 0 1-4.4 2.26 5.403 5.403 0 0 1-3.14-9.8c-.44-.06-.9-.1-1.36-.1z"/>
            </svg>
          </button>
          <a class="m3-btn m3-btn-text" href="/?mode=app">打开网页版</a>
          <button class="m3-btn m3-btn-text" @click="scrollToTutorial">
            <svg class="m3-icon" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round">
              <path d="M2 3h6a4 4 0 0 1 4 4v14a3 3 0 0 0-3-3H2z"/>
              <path d="M22 3h-6a4 4 0 0 0-4 4v14a3 3 0 0 1 3-3h7z"/>
            </svg>
            <span>使用教程</span>
          </button>
          <button class="m3-btn m3-btn-tonal" @click="openModal('wechat')">
            <svg class="m3-icon" viewBox="0 0 24 24" fill="currentColor">
              <path d="M9.5 4C5.36 4 2 6.69 2 10c0 1.89 1.08 3.56 2.78 4.66l-.7 2.1 2.45-1.23c.86.24 1.78.37 2.74.37h.36a6.08 6.08 0 0 1-.25-1.73c0-3.31 3.02-6 6.74-6 .24 0 .47.01.7.03C16.22 5.75 13.14 4 9.5 4zM7.3 8.6a.9.9 0 1 1 0-1.8.9.9 0 0 1 0 1.8zm4.4 0a.9.9 0 1 1 0-1.8.9.9 0 0 1 0 1.8z"/>
              <path d="M22 14.17c0-2.74-2.69-4.96-6-4.96s-6 2.22-6 4.96 2.69 4.96 6 4.96c.72 0 1.42-.1 2.06-.29l2.24 1.12-.66-1.99A4.62 4.62 0 0 0 22 14.17zm-8.06-.58a.82.82 0 1 1 0-1.64.82.82 0 0 1 0 1.64zm4.12 0a.82.82 0 1 1 0-1.64.82.82 0 0 1 0 1.64z"/>
            </svg>
            <span>微信小程序</span>
          </button>
          <button class="m3-btn m3-btn-filled" @click="openModal('android')">
            <svg class="m3-icon" viewBox="0 0 24 24" fill="currentColor">
              <path d="M17 6h-2V5h1.37c.24-.62.32-1.3.13-2.02A2.73 2.73 0 0 0 14.86 1c-.83 0-1.55.37-2.06.94A2.73 2.73 0 0 0 10.74 1 2.73 2.73 0 0 0 8.1 2.98c-.19.72-.11 1.4.13 2.02H7c-.55 0-1 .45-1 1v3h12V7c0-.55-.45-1-1-1zM10.74 4.25c-.69 0-1.25-.56-1.25-1.25S10.05 1.75 10.74 1.75s1.25.56 1.25 1.25-.56 1.25-1.25 1.25zm2.52 0c-.69 0-1.25-.56-1.25-1.25s.56-1.25 1.25-1.25 1.25.56 1.25 1.25-.56 1.25-1.25 1.25z"/>
              <path d="M6 11v10.5c0 .83.67 1.5 1.5 1.5h2c.28 0 .5-.22.5-.5V19h2v3.5c0 .28.22.5.5.5h2c.83 0 1.5-.67 1.5-1.5V11H6zM3.5 10c-.83 0-1.5.67-1.5 1.5v5c0 .83.67 1.5 1.5 1.5S5 17.33 5 16.5v-5c0-.83-.67-1.5-1.5-1.5zm17 0c-.83 0-1.5.67-1.5 1.5v5c0 .83.67 1.5 1.5 1.5s1.5-.67 1.5-1.5v-5c0-.83-.67-1.5-1.5-1.5z"/>
            </svg>
            <span>下载 Android 版</span>
          </button>
        </nav>
      </div>
    </header>

    <!-- 主体区域 -->
    <main class="m3-main">
      <!-- Hero 区域 -->
      <section class="m3-hero">

        <h1 class="m3-hero-headline">
          把课表安排好，<br />
          <span class="m3-hero-accent">把时间留给生活。</span>
        </h1>

        <p class="m3-hero-subhead">
          序时，让一周课程清晰可见。微信小程序即开即用，Android 随身查看，网页打开就能管理。
          绑定学校身份，同步学期课表，随时查看每天的课程安排。
        </p>

        <p class="platform-label">微信小程序 · Android · Web</p>
        <div class="m3-hero-cta">
          <button class="m3-btn m3-btn-large m3-btn-wx-filled" @click="openModal('wechat')">
            <svg class="m3-icon m3-icon-lg" viewBox="0 0 24 24" fill="currentColor">
              <path d="M9.5 4C5.36 4 2 6.69 2 10c0 1.89 1.08 3.56 2.78 4.66l-.7 2.1 2.45-1.23c.86.24 1.78.37 2.74.37h.36a6.08 6.08 0 0 1-.25-1.73c0-3.31 3.02-6 6.74-6 .24 0 .47.01.7.03C16.22 5.75 13.14 4 9.5 4zM7.3 8.6a.9.9 0 1 1 0-1.8.9.9 0 0 1 0 1.8zm4.4 0a.9.9 0 1 1 0-1.8.9.9 0 0 1 0 1.8z"/>
              <path d="M22 14.17c0-2.74-2.69-4.96-6-4.96s-6 2.22-6 4.96 2.69 4.96 6 4.96c.72 0 1.42-.1 2.06-.29l2.24 1.12-.66-1.99A4.62 4.62 0 0 0 22 14.17zm-8.06-.58a.82.82 0 1 1 0-1.64.82.82 0 0 1 0 1.64zm4.12 0a.82.82 0 1 1 0-1.64.82.82 0 0 1 0 1.64z"/>
            </svg>
            <span>使用微信小程序</span>
          </button>

          <button class="m3-btn m3-btn-large m3-btn-android-filled" @click="handleDownload('primary')">
            <svg class="m3-icon m3-icon-lg" viewBox="0 0 24 24" fill="currentColor">
              <path d="M17 6h-2V5h1.37c.24-.62.32-1.3.13-2.02A2.73 2.73 0 0 0 14.86 1c-.83 0-1.55.37-2.06.94A2.73 2.73 0 0 0 10.74 1 2.73 2.73 0 0 0 8.1 2.98c-.19.72-.11 1.4.13 2.02H7c-.55 0-1 .45-1 1v3h12V7c0-.55-.45-1-1-1zM10.74 4.25c-.69 0-1.25-.56-1.25-1.25S10.05 1.75 10.74 1.75s1.25.56 1.25 1.25-.56 1.25-1.25 1.25zm2.52 0c-.69 0-1.25-.56-1.25-1.25s.56-1.25 1.25-1.25 1.25.56 1.25 1.25-.56 1.25-1.25 1.25z"/>
              <path d="M6 11v10.5c0 .83.67 1.5 1.5 1.5h2c.28 0 .5-.22.5-.5V19h2v3.5c0 .28.22.5.5.5h2c.83 0 1.5-.67 1.5-1.5V11H6zM3.5 10c-.83 0-1.5.67-1.5 1.5v5c0 .83.67 1.5 1.5 1.5S5 17.33 5 16.5v-5c0-.83-.67-1.5-1.5-1.5zm17 0c-.83 0-1.5.67-1.5 1.5v5c0 .83.67 1.5 1.5 1.5s1.5-.67 1.5-1.5v-5c0-.83-.67-1.5-1.5-1.5z"/>
            </svg>
            <span>下载 Android APK (v{{ versionData.versionName }})</span>
          </button>
        </div>
      </section>

      <section class="quick-access" aria-label="小程序与网页入口">
        <div class="quick-access-code">
          <img src="/miniapp-code.jpg" width="160" height="160" alt="序时微信小程序码，用微信扫一扫打开" />
          <div><span class="m3-chip m3-chip-wx">微信扫一扫</span><h2>课表，就在微信里。</h2><p>电脑上用微信扫码；手机上保存图片后，在微信扫一扫中从相册选择。</p><a href="/miniapp-code.jpg" download="序时小程序码.jpg" class="m3-btn m3-btn-wx-tonal">保存小程序码</a></div>
        </div>
        <div class="quick-access-web"><span class="m3-chip">浏览器直接使用</span><h2>大屏整理，更从容。</h2><p>登录邮箱账号，绑定学校身份、同步并查看课表。绑定微信后，与小程序共用课表。</p><a href="/?mode=app" class="m3-btn m3-btn-filled">进入网页版 →</a></div>
      </section>
      <!-- 双端核心入口 (M3 Elevated Cards) -->
      <section class="m3-platforms">
        <div class="m3-platform-grid">
          <!-- 微信小程序卡片 -->
          <div class="m3-card m3-card-wx">
            <div class="m3-card-header">
              <div class="m3-icon-avatar m3-avatar-wx">
                <svg viewBox="0 0 24 24" width="28" height="28" fill="currentColor">
                  <path d="M9.5 4C5.36 4 2 6.69 2 10c0 1.89 1.08 3.56 2.78 4.66l-.7 2.1 2.45-1.23c.86.24 1.78.37 2.74.37h.36a6.08 6.08 0 0 1-.25-1.73c0-3.31 3.02-6 6.74-6 .24 0 .47.01.7.03C16.22 5.75 13.14 4 9.5 4zM7.3 8.6a.9.9 0 1 1 0-1.8.9.9 0 0 1 0 1.8zm4.4 0a.9.9 0 1 1 0-1.8.9.9 0 0 1 0 1.8z"/>
                  <path d="M22 14.17c0-2.74-2.69-4.96-6-4.96s-6 2.22-6 4.96 2.69 4.96 6 4.96c.72 0 1.42-.1 2.06-.29l2.24 1.12-.66-1.99A4.62 4.62 0 0 0 22 14.17zm-8.06-.58a.82.82 0 1 1 0-1.64.82.82 0 0 1 0 1.64zm4.12 0a.82.82 0 1 1 0-1.64.82.82 0 0 1 0 1.64z"/>
                </svg>
              </div>
              <div class="m3-header-meta">
                <span class="m3-chip m3-chip-wx">微信生态 · 即开即用</span>
                <h2 class="m3-card-title">微信小程序</h2>
                <p class="m3-card-sub">免安装 · 微信扫码打开</p>
              </div>
            </div>

            <div class="m3-card-body">
              <ul class="m3-feature-list">
                <li>
                  <div class="m3-list-icon m3-list-icon-wx">✓</div>
                  <div class="m3-list-text">
                    <strong>微信静默登录</strong>
                    <span>无需注册繁琐账号，微信生态一键直达</span>
                  </div>
                </li>
                <li>
                  <div class="m3-list-icon m3-list-icon-wx">✓</div>
                  <div class="m3-list-text">
                    <strong>连接微信课表助手</strong>
                    <span>在小程序连接助手后，在微信里问“明天有什么课”</span>
                  </div>
                </li>
                <li>
                  <div class="m3-list-icon m3-list-icon-wx">✓</div>
                  <div class="m3-list-text">
                    <strong>绑定账号，多端共用</strong>
                    <span>绑定网页或 Android 账号后，共用同一份云端课表</span>
                  </div>
                </li>
              </ul>
            </div>

            <div class="m3-card-footer">
              <button class="m3-btn m3-btn-wx-tonal m3-btn-full" @click="openModal('wechat')">
                <span>扫码使用小程序</span>
                <span class="m3-arrow">→</span>
              </button>
            </div>
          </div>

          <!-- Android 客户端卡片 -->
          <div class="m3-card m3-card-android">
            <div class="m3-card-header">
              <div class="m3-icon-avatar m3-avatar-android">
                <svg viewBox="0 0 24 24" width="28" height="28" fill="currentColor">
                  <path d="M17 6h-2V5h1.37c.24-.62.32-1.3.13-2.02A2.73 2.73 0 0 0 14.86 1c-.83 0-1.55.37-2.06.94A2.73 2.73 0 0 0 10.74 1 2.73 2.73 0 0 0 8.1 2.98c-.19.72-.11 1.4.13 2.02H7c-.55 0-1 .45-1 1v3h12V7c0-.55-.45-1-1-1zM10.74 4.25c-.69 0-1.25-.56-1.25-1.25S10.05 1.75 10.74 1.75s1.25.56 1.25 1.25-.56 1.25-1.25 1.25zm2.52 0c-.69 0-1.25-.56-1.25-1.25s.56-1.25 1.25-1.25 1.25.56 1.25 1.25-.56 1.25-1.25 1.25z"/>
                  <path d="M6 11v10.5c0 .83.67 1.5 1.5 1.5h2c.28 0 .5-.22.5-.5V19h2v3.5c0 .28.22.5.5.5h2c.83 0 1.5-.67 1.5-1.5V11H6zM3.5 10c-.83 0-1.5.67-1.5 1.5v5c0 .83.67 1.5 1.5 1.5S5 17.33 5 16.5v-5c0-.83-.67-1.5-1.5-1.5zm17 0c-.83 0-1.5.67-1.5 1.5v5c0 .83.67 1.5 1.5 1.5s1.5-.67 1.5-1.5v-5c0-.83-.67-1.5-1.5-1.5z"/>
                </svg>
              </div>
              <div class="m3-header-meta">
                <span class="m3-chip m3-chip-android">v{{ versionData.versionName }} · Android</span>
                <h2 class="m3-card-title">Android 客户端</h2>
                <p class="m3-card-sub">学校课表同步 · 随身查看</p>
              </div>
            </div>

            <div class="m3-card-body">
              <ul class="m3-feature-list">
                <li>
                  <div class="m3-list-icon m3-list-icon-android">✓</div>
                  <div class="m3-list-text">
                    <strong>绑定学校，同步课表</strong>
                    <span>选择自己的学校身份，更新学期课程与上课地点</span>
                  </div>
                </li>
                <li>
                  <div class="m3-list-icon m3-list-icon-android">✓</div>
                  <div class="m3-list-text">
                    <strong>连堂大课合并排版</strong>
                    <span>2 节连堂与 4 节大课自动合为整块卡片</span>
                  </div>
                </li>
                <li>
                  <div class="m3-list-icon m3-list-icon-android">✓</div>
                  <div class="m3-list-text">
                    <strong>已缓存课表离线查看</strong>
                    <span>网络暂不可用时，仍可查看最近一次已加载的课表</span>
                  </div>
                </li>
              </ul>
            </div>

            <div class="m3-card-footer m3-footer-actions">
              <button class="m3-btn m3-btn-android-filled m3-btn-grow" @click="handleDownload('primary')">
                <span>下载 APK 安装包</span>
                <span class="m3-arrow">↓</span>
              </button>
              <button class="m3-btn m3-btn-outlined" @click="openModal('android')">
                <span>扫码安装</span>
              </button>
            </div>
          </div>
        </div>
      </section>

      <!-- 使用教程链路 (M3 Tutorial Stepper Cards) -->
      <section id="tutorial-section" class="m3-tutorial">
        <div class="m3-section-header">
          <span class="m3-chip m3-chip-neutral">使用教程</span>
          <h2 class="m3-section-title">三步上手，让课表跟着你</h2>
          <p class="m3-section-sub">绑定学校身份，同步账号，在微信中查询课程</p>
        </div>

        <div class="m3-tutorial-grid">
          <!-- 步骤 1 -->
          <div class="m3-step-card">
            <div class="m3-step-badge-wrap">
              <span class="m3-step-num">01</span>
              <span class="m3-chip m3-chip-android">学校身份 · 课表同步</span>
            </div>
            <h3 class="m3-step-title">绑定学校，获取课表</h3>
            <p class="m3-step-desc">在「我的 → 学校身份绑定」中选择自己的姓名和班级，再选择学期同步课表。学校连接暂不可用时，可使用 Excel 备用导入。</p>
            <div class="m3-step-path">
              <span class="m3-path-node">选择学校身份</span>
              <span class="m3-path-arrow">→</span>
              <span class="m3-path-node">选择学期</span>
              <span class="m3-path-arrow">→</span>
              <span class="m3-path-node highlight-blue">同步课表</span>
            </div>
            <div class="m3-step-tip">
              <strong>💡 优势：</strong>学校同步会替换现有课表及个人调课，覆盖前保留最近 5 次恢复记录；同步失败时保留原课表。
            </div>
          </div>

          <!-- 步骤 2 -->
          <div class="m3-step-card">
            <div class="m3-step-badge-wrap">
              <span class="m3-step-num">02</span>
              <span class="m3-chip m3-chip-wx">跨端打通 · 微信绑定</span>
            </div>
            <h3 class="m3-step-title">绑定微信，三端共用</h3>
            <p class="m3-step-desc">在网页或 Android 的个人中心生成 6 位微信绑定码，再到小程序「课表助手」输入绑定，三端即可使用同一份课表。</p>
            <div class="m3-step-path">
              <span class="m3-path-node">获取绑定码</span>
              <span class="m3-path-arrow">→</span>
              <span class="m3-path-node">课表助手</span>
              <span class="m3-path-arrow">→</span>
              <span class="m3-path-node highlight-green">三端共用课表</span>
            </div>
            <div class="m3-step-tip">
              <strong>💡 贴士：</strong>微信登录和邮箱登录需先绑定才能共用课表；修改后若未显示，可手动同步刷新。
            </div>
          </div>

          <!-- 步骤 3 -->
          <div class="m3-step-card">
            <div class="m3-step-badge-wrap">
              <span class="m3-step-num">03</span>
              <span class="m3-chip m3-chip-amber">微信助手 · 聊天查课</span>
            </div>
            <h3 class="m3-step-title">连接微信课表助手</h3>
            <p class="m3-step-desc">进入小程序「我的 → 课表助手」，生成微信 ClawBot 连接二维码，识别并确认后，就能在微信聊天中查询课程。</p>
            <div class="m3-step-path">
              <span class="m3-path-node">课表助手</span>
              <span class="m3-path-arrow">→</span>
              <span class="m3-path-node">扫码连接</span>
              <span class="m3-path-arrow">→</span>
              <span class="m3-path-node highlight-amber">聊天查课</span>
            </div>
            <div class="m3-step-tip">
              <strong>💡 便捷：</strong>连接后试着问“今天下午有什么课？”或“下一节课是什么？”。
            </div>
          </div>
        </div>
      </section>

      <!-- 4 大核心特性网格 (M3 Tonal Surface Cards) -->
      <section class="m3-features">
        <div class="m3-section-header">
          <span class="m3-chip m3-chip-neutral">专为课表打造</span>
          <h2 class="m3-section-title">核心特性，简洁而从容</h2>
        </div>

        <div class="m3-features-grid">
          <div class="m3-feature-card">
            <div class="m3-feature-icon-box m3-icon-box-blue">
              <svg viewBox="0 0 24 24" width="24" height="24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round">
                <path d="M22 10v6M2 10l10-5 10 5-10 5z"/>
                <path d="M6 12v5c3 3 9 3 12 0v-5"/>
              </svg>
            </div>
            <h3>学校身份绑定与同步</h3>
            <p>已接入学校支持按姓名、班级选择自己的身份，同步学期课表并查看同步状态与恢复记录。可用范围取决于学校接入情况。</p>
          </div>

          <div class="m3-feature-card">
            <div class="m3-feature-icon-box m3-icon-box-green">
              <svg viewBox="0 0 24 24" width="24" height="24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round">
                <polyline points="17 1 21 5 17 9"/>
                <path d="M3 11V9a4 4 0 0 1 4-4h14"/>
                <polyline points="7 23 3 19 7 15"/>
                <path d="M21 13v2a4 4 0 0 1-4 4H3"/>
              </svg>
            </div>
            <h3>按周查看课程</h3>
            <p>切换周次、回到本周，查看课程时间与教室。连续节次合并显示，一周安排清晰呈现。</p>
          </div>

          <div class="m3-feature-card">
            <div class="m3-feature-icon-box m3-icon-box-amber">
              <svg viewBox="0 0 24 24" width="24" height="24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round">
                <path d="M21 15a2 2 0 0 1-2 2H7l-4 4V5a2 2 0 0 1 2-2h14a2 2 0 0 1 2 2z"/>
                <circle cx="9" cy="10" r="1"/>
                <circle cx="12" cy="10" r="1"/>
                <circle cx="15" cy="10" r="1"/>
              </svg>
            </div>
            <h3>微信课表助手</h3>
            <p>在小程序中扫码连接微信课表助手，用自然语言查询今天、明天或本周的课程安排。</p>
          </div>

          <div class="m3-feature-card">
            <div class="m3-feature-icon-box m3-icon-box-purple">
              <svg viewBox="0 0 24 24" width="24" height="24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round">
                <path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8z"/>
                <polyline points="14 2 14 8 20 8"/>
                <line x1="8" y1="13" x2="16" y2="13"/>
                <line x1="8" y1="17" x2="13" y2="17"/>
              </svg>
            </div>
            <h3>Excel 备用导入</h3>
            <p>支持教务导出的 .xlsx、.xlsm、.xls 课表文件。学校连接暂不可用时，也能通过文件准备课表。</p>
          </div>
        </div>
      </section>
    </main>

    <!-- M3 极简页脚 -->
    <footer class="m3-footer">
      <div class="m3-footer-inner">
        <div class="m3-footer-brand">
          <img src="/app-icon.png" alt="Logo" class="m3-footer-logo" />
          <span>序时 (XuShi) · 极简智能大学课表</span>
        </div>
        <div class="m3-footer-links">
          <a :href="versionData.downloadUrl" target="_blank">Android 下载</a>
          <span class="m3-sep">•</span>
          <span>纯粹无广告</span>
        </div>
      </div>
    </footer>

    <!-- M3 风格弹窗 (Material 3 Dialog) -->
    <div v-if="showModal" class="m3-dialog-scrim" @click="showModal = false">
      <div class="m3-dialog" @click.stop>
        <!-- 弹窗标签切换 (Segmented Button) -->
        <div class="m3-segmented-control">
          <button
            class="m3-segment-btn"
            :class="{ active: modalTab === 'wechat' }"
            @click="modalTab = 'wechat'"
          >
            微信小程序
          </button>
          <button
            class="m3-segment-btn"
            :class="{ active: modalTab === 'android' }"
            @click="modalTab = 'android'"
          >
            Android 安装包
          </button>
        </div>

        <button class="m3-dialog-close" @click="showModal = false" aria-label="关闭">
          ✕
        </button>

        <!-- 微信小程序内容 -->
        <div v-if="modalTab === 'wechat'" class="m3-dialog-content">
          <div class="m3-dialog-center">
            <div class="m3-qr-card-wx">
              <img src="/miniapp-code.jpg" width="240" height="240" alt="序时微信小程序码" class="miniapp-code" />
              <h3 class="m3-dialog-title">序时课表</h3>
              <p class="m3-dialog-sub">微信小程序 · 免安装即开即用</p>
            </div>

            <div class="m3-search-guide">
              <a href="/miniapp-code.jpg" download="序时小程序码.jpg" class="m3-btn m3-btn-wx-tonal">保存小程序码</a><span class="m3-guide-label">使用方式</span>
              <div class="m3-search-input-sim">
                <span class="m3-sim-icon">🔍</span>
                <span>用微信扫一扫；同一手机可保存图片后从相册识别</span>
              </div>
            </div>
          </div>
        </div>

        <!-- Android 下载内容 -->
        <div v-else class="m3-dialog-content">
          <div class="m3-dialog-center">
            <div class="m3-qr-box">
              <img :src="qrCodeUrl" alt="APK 下载二维码" class="m3-qr-img" />
              <p class="m3-qr-hint">使用手机自带相机或浏览器扫码直链下载</p>
            </div>

            <div class="m3-dialog-actions">
              <button class="m3-btn m3-btn-android-filled m3-btn-full" @click="handleDownload('primary')">
                <span>下载 APK (v{{ versionData.versionName }})</span>
                <span>↓</span>
              </button>
              <button class="m3-btn m3-btn-tonal m3-btn-full" @click="copyLink">
                {{ copySuccess ? '✓ 已复制下载链接！' : '复制下载直链' }}
              </button>
            </div>


          </div>
        </div>
      </div>
    </div>
  </div>
</template>

<style scoped>
.platform-label { color: var(--md-sys-color-primary); font-size: .85rem; letter-spacing: .08em; margin: 24px 0 0; font-weight: 600; }
.quick-access { display: grid; grid-template-columns: 1.25fr 1fr; gap: 24px; margin-bottom: 32px; }
.quick-access-code, .quick-access-web {
  background: var(--md-sys-color-surface-container-lowest);
  border: 1px solid var(--md-sys-color-outline-variant);
  border-radius: 24px;
  padding: 28px;
}
.quick-access-code { display: flex; align-items: center; gap: 24px; }
.quick-access-code img {
  flex: 0 0 auto;
  width: 160px;
  height: 160px;
  object-fit: contain;
  border-radius: 16px;
  background: #ffffff;
  padding: 6px;
}
.quick-access h2 { font-size: 1.35rem; margin: 14px 0 10px; color: var(--md-sys-color-on-surface); }
.quick-access p { color: var(--md-sys-color-on-surface-variant); line-height: 1.8; font-size: .9rem; margin: 0 0 18px; }
.miniapp-code { display: block; width: 240px; max-width: 100%; height: auto; margin: 0 auto 16px; border-radius: 16px; background: #ffffff; padding: 8px; }
.m3-btn:focus-visible, .m3-segment-btn:focus-visible { outline: 2px solid var(--md-sys-color-primary); outline-offset: 3px; }
@media (max-width: 860px) { .quick-access { grid-template-columns: 1fr; } .app-bar-inner { flex-wrap: wrap; gap: 12px; } .app-bar-actions { display: flex; flex-wrap: wrap; gap: 8px; align-items: center; } }
@media (max-width: 520px) { .quick-access-code { flex-direction: column; text-align: center; } .quick-access-code, .quick-access-web { padding: 24px 20px; } .app-bar-actions .m3-btn:not(.m3-btn-icon-only) { padding: 8px 12px; font-size: .78rem; } .brand-text .m3-chip { display: none; } }

.m3-app {
  min-height: 100vh;
  background-color: var(--md-sys-color-surface);
  color: var(--md-sys-color-on-surface);
  font-family: var(--md-sys-typescale-font-plain);
  -webkit-font-smoothing: antialiased;
  display: flex;
  flex-direction: column;
}

/* 顶部 Top App Bar */
.m3-top-app-bar {
  position: sticky;
  top: 0;
  z-index: 50;
  background: var(--md-sys-color-surface-container-low);
  border-bottom: 1px solid var(--md-sys-color-outline-variant);
}
.app-bar-inner {
  max-width: 1100px;
  margin: 0 auto;
  padding: 12px 24px;
  display: flex;
  align-items: center;
  justify-content: space-between;
}
.app-brand {
  display: flex;
  align-items: center;
  gap: 12px;
}
.brand-icon {
  width: 38px;
  height: 38px;
  border-radius: 12px;
}
.brand-text {
  display: flex;
  align-items: center;
  gap: 8px;
}
.brand-title {
  font-size: 1.25rem;
  font-weight: 600;
  color: var(--md-sys-color-on-surface);
  letter-spacing: -0.02em;
}
.app-bar-actions {
  display: flex;
  align-items: center;
  gap: 8px;
}

/* M3 通用按钮系统 (Pill Shape) */
.m3-btn {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  gap: 8px;
  padding: 10px 20px;
  border-radius: 9999px;
  font-size: 0.88rem;
  font-weight: 500;
  cursor: pointer;
  border: 1px solid transparent;
  transition: background-color 0.2s cubic-bezier(0.2, 0, 0, 1), box-shadow 0.2s cubic-bezier(0.2, 0, 0, 1), border-color 0.2s cubic-bezier(0.2, 0, 0, 1);
  text-decoration: none;
}
.m3-btn-icon-only {
  width: 40px;
  height: 40px;
  padding: 0;
  background: transparent;
  color: var(--md-sys-color-on-surface-variant);
}
.m3-btn-icon-only:hover {
  background: var(--md-sys-state-hover-on-surface);
  color: var(--md-sys-color-on-surface);
}
.m3-icon {
  width: 18px;
  height: 18px;
  flex-shrink: 0;
}
.m3-icon-lg {
  width: 20px;
  height: 20px;
}

.m3-btn-filled {
  background: var(--md-sys-color-primary);
  color: var(--md-sys-color-on-primary);
}
.m3-btn-filled:hover {
  box-shadow: var(--md-sys-elevation-1);
  background: color-mix(in srgb, var(--md-sys-color-primary) 92%, var(--md-sys-color-on-primary));
}

.m3-btn-tonal {
  background: var(--md-sys-color-secondary-container);
  color: var(--md-sys-color-on-secondary-container);
}
.m3-btn-tonal:hover {
  box-shadow: var(--md-sys-elevation-1);
  background: color-mix(in srgb, var(--md-sys-color-secondary-container) 92%, var(--md-sys-color-on-secondary-container));
}

.m3-btn-outlined {
  background: transparent;
  border-color: var(--md-sys-color-outline);
  color: var(--md-sys-color-primary);
}
.m3-btn-outlined:hover {
  background: var(--md-sys-state-hover-primary);
  border-color: var(--md-sys-color-primary);
}

.m3-btn-text {
  background: transparent;
  color: var(--md-sys-color-on-surface-variant);
}
.m3-btn-text:hover {
  background: var(--md-sys-state-hover-on-surface);
  color: var(--md-sys-color-on-surface);
}

.m3-btn-wx-filled {
  background: var(--md-sys-color-tertiary);
  color: var(--md-sys-color-on-tertiary);
}
.m3-btn-wx-filled:hover {
  box-shadow: var(--md-sys-elevation-1);
  background: color-mix(in srgb, var(--md-sys-color-tertiary) 92%, var(--md-sys-color-on-tertiary));
}

.m3-btn-android-filled {
  background: var(--md-sys-color-primary);
  color: var(--md-sys-color-on-primary);
}
.m3-btn-android-filled:hover {
  box-shadow: var(--md-sys-elevation-1);
  background: color-mix(in srgb, var(--md-sys-color-primary) 92%, var(--md-sys-color-on-primary));
}

.m3-btn-wx-tonal {
  background: var(--md-sys-color-tertiary-container);
  color: var(--md-sys-color-on-tertiary-container);
}
.m3-btn-wx-tonal:hover {
  box-shadow: var(--md-sys-elevation-1);
  background: color-mix(in srgb, var(--md-sys-color-tertiary-container) 92%, var(--md-sys-color-on-tertiary-container));
}

.m3-btn-large {
  padding: 14px 28px;
  font-size: 0.96rem;
  border-radius: 9999px;
}
.m3-btn-full {
  width: 100%;
}
.m3-btn-grow {
  flex: 1;
}

/* M3 Chips */
.m3-chip {
  display: inline-flex;
  align-items: center;
  font-size: 0.75rem;
  font-weight: 600;
  padding: 4px 10px;
  border-radius: 8px;
}
.m3-chip-sm {
  padding: 2px 8px;
  font-size: 0.7rem;
  background: var(--md-sys-color-surface-container-high);
  color: var(--md-sys-color-on-surface-variant);
}
.m3-chip-wx {
  background: var(--md-sys-color-tertiary-container);
  color: var(--md-sys-color-on-tertiary-container);
}
.m3-chip-android {
  background: var(--md-sys-color-primary-container);
  color: var(--md-sys-color-on-primary-container);
}
.m3-chip-neutral {
  background: var(--md-sys-color-surface-container-high);
  color: var(--md-sys-color-on-surface-variant);
}
.m3-chip-amber {
  background: var(--md-sys-color-warning-container);
  color: var(--md-sys-color-on-warning-container);
}

/* 主内容区域 */
.m3-main {
  flex: 1;
  max-width: 1100px;
  width: 100%;
  margin: 0 auto;
  padding: 50px 24px 70px;
  box-sizing: border-box;
}

/* Hero 区域 */
.m3-hero {
  text-align: center;
  padding: 20px 0 55px;
}

.m3-hero-headline {
  font-size: 2.85rem;
  line-height: 1.25;
  font-weight: 700;
  letter-spacing: -0.03em;
  color: var(--md-sys-color-on-surface);
  margin: 0 0 18px;
}
.m3-hero-accent {
  color: var(--md-sys-color-primary);
}
.m3-hero-subhead {
  max-width: 640px;
  margin: 0 auto 36px;
  font-size: 1.08rem;
  line-height: 1.65;
  color: var(--md-sys-color-on-surface-variant);
}
.m3-hero-cta {
  display: flex;
  align-items: center;
  justify-content: center;
  gap: 16px;
  flex-wrap: wrap;
}

/* M3 双端卡片系统 */
.m3-platforms {
  margin-bottom: 60px;
}
.m3-platform-grid {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 28px;
}

.m3-card {
  background: var(--md-sys-color-surface-container-lowest);
  border-radius: 28px;
  padding: 32px;
  display: flex;
  flex-direction: column;
  border: 1px solid var(--md-sys-color-outline-variant);
  transition: box-shadow 0.25s cubic-bezier(0.2, 0, 0, 1), border-color 0.25s cubic-bezier(0.2, 0, 0, 1);
}
.m3-card:hover {
  box-shadow: var(--md-sys-elevation-2);
  border-color: var(--md-sys-color-outline);
}

.m3-card-header {
  display: flex;
  align-items: flex-start;
  gap: 16px;
  margin-bottom: 24px;
}
.m3-icon-avatar {
  width: 54px;
  height: 54px;
  border-radius: 16px;
  display: flex;
  align-items: center;
  justify-content: center;
  flex-shrink: 0;
}
.m3-avatar-wx {
  background: var(--md-sys-color-tertiary-container);
  color: var(--md-sys-color-on-tertiary-container);
}
.m3-avatar-android {
  background: var(--md-sys-color-primary-container);
  color: var(--md-sys-color-on-primary-container);
}

.m3-header-meta {
  display: flex;
  flex-direction: column;
  gap: 4px;
}
.m3-card-title {
  font-size: 1.35rem;
  font-weight: 600;
  color: var(--md-sys-color-on-surface);
  margin: 2px 0 0;
}
.m3-card-sub {
  font-size: 0.88rem;
  color: var(--md-sys-color-on-surface-variant);
  margin: 0;
}

.m3-card-body {
  flex: 1;
  margin-bottom: 28px;
}
.m3-feature-list {
  list-style: none;
  padding: 0;
  margin: 0;
  display: flex;
  flex-direction: column;
  gap: 16px;
}
.m3-feature-list li {
  display: flex;
  align-items: flex-start;
  gap: 12px;
}
.m3-list-icon {
  width: 20px;
  height: 20px;
  border-radius: 50%;
  display: flex;
  align-items: center;
  justify-content: center;
  font-size: 0.75rem;
  font-weight: 700;
  flex-shrink: 0;
  margin-top: 2px;
}
.m3-list-icon-wx {
  background: var(--md-sys-color-tertiary-container);
  color: var(--md-sys-color-on-tertiary-container);
}
.m3-list-icon-android {
  background: var(--md-sys-color-primary-container);
  color: var(--md-sys-color-on-primary-container);
}
.m3-list-text {
  display: flex;
  flex-direction: column;
}
.m3-list-text strong {
  font-size: 0.95rem;
  color: var(--md-sys-color-on-surface);
}
.m3-list-text span {
  font-size: 0.84rem;
  color: var(--md-sys-color-on-surface-variant);
  line-height: 1.4;
}

.m3-card-footer {
  margin-top: auto;
}
.m3-footer-actions {
  display: flex;
  gap: 10px;
}
.m3-arrow {
  font-weight: 700;
}

/* 使用教程链路 */
.m3-tutorial {
  margin-bottom: 60px;
}
.m3-section-sub {
  font-size: 0.95rem;
  color: var(--md-sys-color-on-surface-variant);
  margin: 8px 0 0;
}
.m3-tutorial-grid {
  display: grid;
  grid-template-columns: repeat(3, minmax(0, 1fr));
  gap: 24px;
}
.m3-step-card {
  background: var(--md-sys-color-surface-container-lowest);
  border-radius: 24px;
  border: 1px solid var(--md-sys-color-outline-variant);
  padding: 28px 24px;
  display: flex;
  flex-direction: column;
  transition: box-shadow 0.25s cubic-bezier(0.2, 0, 0, 1), border-color 0.25s cubic-bezier(0.2, 0, 0, 1);
}
.m3-step-card:hover {
  box-shadow: var(--md-sys-elevation-1);
  border-color: var(--md-sys-color-outline);
}
.m3-step-badge-wrap {
  display: flex;
  align-items: center;
  justify-content: space-between;
  margin-bottom: 16px;
}
.m3-step-num {
  font-size: 1.6rem;
  font-weight: 700;
  color: var(--md-sys-color-primary);
  letter-spacing: -0.04em;
}
.m3-step-title {
  font-size: 1.2rem;
  font-weight: 600;
  color: var(--md-sys-color-on-surface);
  margin: 0 0 10px;
}
.m3-step-desc {
  font-size: 0.88rem;
  line-height: 1.6;
  color: var(--md-sys-color-on-surface-variant);
  margin: 0 0 18px;
  flex: 1;
}
.m3-step-path {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 6px;
  background: var(--md-sys-color-surface-container-low);
  padding: 10px 12px;
  border-radius: 12px;
  margin-bottom: 16px;
  font-size: 0.78rem;
  font-weight: 600;
}
.m3-path-node {
  color: var(--md-sys-color-on-surface-variant);
}
.m3-path-arrow {
  color: var(--md-sys-color-outline);
  font-weight: 700;
}
.highlight-blue {
  color: var(--md-sys-color-primary);
}
.highlight-green {
  color: var(--md-sys-color-tertiary);
}
.highlight-amber {
  color: var(--md-sys-color-warning);
}
.m3-step-tip {
  background: var(--md-sys-color-surface-container-low);
  border-left: 3px solid var(--md-sys-color-primary);
  padding: 10px 12px;
  border-radius: 0 8px 8px 0;
  font-size: 0.8rem;
  line-height: 1.5;
  color: var(--md-sys-color-on-surface-variant);
}
.m3-step-card:nth-child(2) .m3-step-tip {
  border-left-color: var(--md-sys-color-tertiary);
}
.m3-step-card:nth-child(3) .m3-step-tip {
  border-left-color: var(--md-sys-color-warning);
}

/* 4 大核心特性网格 */
.m3-features {
  padding-top: 10px;
}
.m3-section-header {
  text-align: center;
  margin-bottom: 32px;
}
.m3-section-title {
  font-size: 1.6rem;
  font-weight: 600;
  color: var(--md-sys-color-on-surface);
  margin: 10px 0 0;
}

.m3-features-grid {
  display: grid;
  grid-template-columns: repeat(4, minmax(0, 1fr));
  gap: 18px;
}
.m3-feature-card {
  background: var(--md-sys-color-surface-container-lowest);
  border-radius: 20px;
  padding: 24px 20px;
  border: 1px solid var(--md-sys-color-outline-variant);
  transition: box-shadow 0.2s cubic-bezier(0.2, 0, 0, 1), border-color 0.2s cubic-bezier(0.2, 0, 0, 1);
}
.m3-feature-card:hover {
  box-shadow: var(--md-sys-elevation-1);
  border-color: var(--md-sys-color-outline);
}
.m3-feature-icon-box {
  width: 44px;
  height: 44px;
  border-radius: 12px;
  display: flex;
  align-items: center;
  justify-content: center;
  margin-bottom: 16px;
}
.m3-icon-box-blue {
  background: var(--md-sys-color-primary-container);
  color: var(--md-sys-color-on-primary-container);
}
.m3-icon-box-green {
  background: var(--md-sys-color-tertiary-container);
  color: var(--md-sys-color-on-tertiary-container);
}
.m3-icon-box-amber {
  background: var(--md-sys-color-warning-container);
  color: var(--md-sys-color-on-warning-container);
}
.m3-icon-box-purple {
  background: var(--md-sys-color-secondary-container);
  color: var(--md-sys-color-on-secondary-container);
}
.m3-feature-card h3 {
  font-size: 1.05rem;
  font-weight: 600;
  color: var(--md-sys-color-on-surface);
  margin: 0 0 8px;
}
.m3-feature-card p {
  font-size: 0.84rem;
  line-height: 1.6;
  color: var(--md-sys-color-on-surface-variant);
  margin: 0;
}

/* 页脚 */
.m3-footer {
  border-top: 1px solid var(--md-sys-color-outline-variant);
  background: var(--md-sys-color-surface-container-low);
  padding: 24px;
  margin-top: auto;
}
.m3-footer-inner {
  max-width: 1100px;
  margin: 0 auto;
  display: flex;
  align-items: center;
  justify-content: space-between;
  font-size: 0.85rem;
  color: var(--md-sys-color-on-surface-variant);
  flex-wrap: wrap;
  gap: 12px;
}
.m3-footer-brand {
  display: flex;
  align-items: center;
  gap: 8px;
}
.m3-footer-logo {
  width: 22px;
  height: 22px;
  border-radius: 6px;
}
.m3-footer-links {
  display: flex;
  align-items: center;
  gap: 10px;
}
.m3-footer-links a {
  color: var(--md-sys-color-primary);
  text-decoration: none;
}
.m3-footer-links a:hover {
  text-decoration: underline;
}
.m3-sep {
  color: var(--md-sys-color-outline);
}

/* M3 弹窗系统 */
.m3-dialog-scrim {
  position: fixed;
  inset: 0;
  background: var(--md-sys-color-scrim);
  display: flex;
  align-items: center;
  justify-content: center;
  z-index: 100;
  padding: 20px;
}
.m3-dialog {
  background: var(--md-sys-color-surface-container-lowest);
  border: 1px solid var(--md-sys-color-outline-variant);
  border-radius: 28px;
  width: 100%;
  max-width: 420px;
  padding: 28px;
  position: relative;
  box-shadow: var(--md-sys-elevation-3);
  box-sizing: border-box;
  color: var(--md-sys-color-on-surface);
}
.m3-dialog-close {
  position: absolute;
  top: 16px;
  right: 16px;
  background: transparent;
  border: none;
  width: 36px;
  height: 36px;
  border-radius: 50%;
  color: var(--md-sys-color-on-surface-variant);
  font-size: 1rem;
  cursor: pointer;
  display: flex;
  align-items: center;
  justify-content: center;
  transition: background-color 0.2s;
}
.m3-dialog-close:hover {
  background: var(--md-sys-state-hover-on-surface);
  color: var(--md-sys-color-on-surface);
}

/* M3 Segmented Button */
.m3-segmented-control {
  display: flex;
  background: var(--md-sys-color-surface-container-low);
  border: 1px solid var(--md-sys-color-outline-variant);
  border-radius: 9999px;
  padding: 4px;
  margin-bottom: 24px;
  margin-right: 40px;
}
.m3-segment-btn {
  flex: 1;
  padding: 8px 12px;
  border-radius: 9999px;
  font-size: 0.85rem;
  font-weight: 500;
  border: none;
  background: transparent;
  color: var(--md-sys-color-on-surface-variant);
  cursor: pointer;
  transition: background-color 0.2s cubic-bezier(0.2, 0, 0, 1), color 0.2s cubic-bezier(0.2, 0, 0, 1);
}
.m3-segment-btn.active {
  background: var(--md-sys-color-secondary-container);
  color: var(--md-sys-color-on-secondary-container);
  font-weight: 600;
}

.m3-dialog-center {
  display: flex;
  flex-direction: column;
  align-items: center;
  text-align: center;
}

.m3-qr-card-wx {
  background: var(--md-sys-color-surface-container-low);
  border: 1px solid var(--md-sys-color-outline-variant);
  border-radius: 20px;
  padding: 24px;
  width: 100%;
  box-sizing: border-box;
  margin-bottom: 18px;
}
.m3-dialog-title {
  font-size: 1.25rem;
  font-weight: 600;
  color: var(--md-sys-color-on-surface);
  margin: 0 0 4px;
}
.m3-dialog-sub {
  font-size: 0.85rem;
  color: var(--md-sys-color-tertiary);
  margin: 0;
  font-weight: 500;
}

.m3-search-guide {
  width: 100%;
  display: flex;
  flex-direction: column;
  gap: 8px;
}
.m3-guide-label {
  font-size: 0.8rem;
  color: var(--md-sys-color-on-surface-variant);
  font-weight: 600;
  text-align: left;
}
.m3-search-input-sim {
  background: var(--md-sys-color-surface-container-low);
  border: 1px solid var(--md-sys-color-outline-variant);
  border-radius: 12px;
  padding: 12px 16px;
  font-size: 0.9rem;
  color: var(--md-sys-color-on-surface);
  display: flex;
  align-items: center;
  gap: 8px;
  text-align: left;
}
.m3-sim-icon {
  font-size: 1rem;
}

.m3-qr-box {
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: 12px;
  margin-bottom: 20px;
}
.m3-qr-img {
  width: 180px;
  height: 180px;
  border-radius: 16px;
  background: #ffffff;
  padding: 10px;
  border: 1px solid var(--md-sys-color-outline-variant);
}
.m3-qr-hint {
  font-size: 0.82rem;
  color: var(--md-sys-color-on-surface-variant);
  margin: 0;
}

.m3-dialog-actions {
  width: 100%;
  display: flex;
  flex-direction: column;
  gap: 10px;
}

/* 响应式断点 */
@media (max-width: 860px) {
  .m3-hero-headline {
    font-size: 2.3rem;
  }
  .m3-platform-grid {
    grid-template-columns: 1fr;
    gap: 20px;
  }
  .m3-tutorial-grid {
    grid-template-columns: 1fr;
    gap: 18px;
  }
  .m3-features-grid {
    grid-template-columns: repeat(2, minmax(0, 1fr));
  }
}

@media (max-width: 520px) {
  .m3-main {
    padding: 30px 16px 50px;
  }
  .app-bar-inner {
    padding: 12px 16px;
  }
  .m3-hero-headline {
    font-size: 1.85rem;
  }
  .m3-hero-subhead {
    font-size: 0.95rem;
  }
  .m3-hero-cta {
    flex-direction: column;
    width: 100%;
  }
  .m3-btn-large {
    width: 100%;
  }
  .m3-features-grid {
    grid-template-columns: 1fr;
  }
  .m3-card {
    padding: 24px 20px;
  }
  .m3-footer-inner {
    flex-direction: column;
    text-align: center;
    gap: 10px;
  }
}
</style>
