<script setup>
defineProps({
  open: { type: Boolean, default: false },
});

const emit = defineEmits(['close', 'select-excel', 'select-academic']);
</script>

<template>
  <div v-if="open" class="backdrop" @click.self="emit('close')">
    <section class="modal import-source-modal">
      <div class="modal-head">
        <div>
          <p>导入课表</p>
          <h2>备用导入</h2>
        </div>
        <button type="button" class="icon" @click="emit('close')">×</button>
      </div>

      <div class="source-options">
        <!-- 选项 1: Excel 课表导入 -->
        <button
          type="button"
          class="source-card minimal-card"
          @click="emit('select-excel'); emit('close')"
        >
          <div class="source-card-icon excel-icon">
            <svg width="24" height="24" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round">
              <path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8z"/>
              <polyline points="14 2 14 8 20 8"/>
              <line x1="16" y1="13" x2="8" y2="13"/>
              <line x1="16" y1="17" x2="8" y2="17"/>
              <polyline points="10 9 9 9 8 9"/>
            </svg>
          </div>
          <div class="source-card-info">
            <div class="source-card-title-row">
              <span class="source-title">Excel 文件导入</span>
              <span class="source-tag">离线解析</span>
            </div>
            <p class="source-desc">支持 .xlsx / .xlsm / .xls 格式的课表，本地解析 + AI 兜底</p>
          </div>
          <span class="source-arrow">›</span>
        </button>

        <!-- 选项 2: 教务系统在线导入 -->
        <button
          type="button"
          class="source-card minimal-card highlight-academic"
          @click="emit('select-academic'); emit('close')"
        >
          <div class="source-card-icon academic-icon">
            <svg width="24" height="24" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round">
              <path d="M22 10v6M2 10l10-5 10 5-10 5z"/>
              <path d="M6 12v5c3 3 9 3 12 0v-5"/>
            </svg>
          </div>
          <div class="source-card-info">
            <div class="source-card-title-row">
              <span class="source-title">登录教务导入</span>
              <span class="source-tag academic-tag">备用更新</span>
            </div>
            <p class="source-desc">登录长沙工业学院教务网关，进入课表页一键提取导入</p>
          </div>
          <span class="source-arrow">›</span>
        </button>
      </div>

      <div class="modal-actions">
        <span></span>
        <button class="uiverse-button" type="button" @click="emit('close')">取消</button>
      </div>
    </section>
  </div>
</template>

<style scoped>
.import-source-modal {
  max-width: 440px;
}

.source-options {
  display: flex;
  flex-direction: column;
  gap: 12px;
  margin: 18px 0 20px 0;
}

.source-card {
  display: flex;
  align-items: center;
  gap: 14px;
  width: 100%;
  padding: 16px 14px;
  border-radius: 16px;
  text-align: left;
  background: var(--md-sys-color-surface-container-low);
  border: 1px solid var(--md-sys-color-outline-variant);
  cursor: pointer;
  transition: background-color 0.18s ease, border-color 0.18s ease;
}

.source-card:hover {
  background: var(--md-sys-color-surface-container-high);
  border-color: var(--md-sys-color-outline);
}

.source-card:active {
  transform: scale(0.99);
}

.highlight-academic {
  background: var(--md-sys-color-primary-container);
  border-color: transparent;
}

.highlight-academic:hover {
  background: color-mix(in srgb, var(--md-sys-color-primary-container) 92%, var(--md-sys-color-on-primary-container));
  border-color: var(--md-sys-color-primary);
}

.source-card-icon {
  display: flex;
  align-items: center;
  justify-content: center;
  width: 44px;
  height: 44px;
  border-radius: 12px;
  flex-shrink: 0;
}

.excel-icon {
  background: var(--md-sys-color-tertiary-container);
  color: var(--md-sys-color-on-tertiary-container);
}

.academic-icon {
  background: var(--md-sys-color-surface-container-lowest);
  color: var(--md-sys-color-primary);
}

.source-card-info {
  flex: 1;
  min-width: 0;
}

.source-card-title-row {
  display: flex;
  align-items: center;
  gap: 8px;
  margin-bottom: 4px;
}

.source-title {
  font-size: 15px;
  font-weight: 600;
  color: var(--md-sys-color-on-surface);
}

.source-tag {
  font-size: 11px;
  padding: 2px 8px;
  border-radius: 8px;
  background: var(--md-sys-color-surface-container-high);
  color: var(--md-sys-color-on-surface-variant);
  font-weight: 500;
}

.academic-tag {
  background: var(--md-sys-color-surface-container-lowest);
  color: var(--md-sys-color-primary);
}

.source-desc {
  font-size: 12px;
  line-height: 1.4;
  color: var(--md-sys-color-on-surface-variant);
  margin: 0;
}

.source-arrow {
  font-size: 20px;
  color: var(--md-sys-color-on-surface-variant);
  opacity: 0.8;
  padding-right: 4px;
}
</style>
