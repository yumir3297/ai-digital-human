<template>
  <div class="admin-login-page">
    <header class="login-hero">
      <div>
        <h1>灵山胜境</h1>
        <p>景区运营工作台</p>
      </div>
    </header>

    <section class="login-body">
      <div class="login-card">
        <div class="login-card-head">
          <h2>管理员登录</h2>
          <p>使用管理密码继续</p>
        </div>

        <form @submit.prevent="handleLogin" class="login-form">
          <div class="form-group">
            <label class="form-label" for="admin-password">管理密码</label>
            <div class="password-wrap">
              <input
                id="admin-password"
                ref="passwordInputRef"
                v-model="password"
                :type="showPassword ? 'text' : 'password'"
                placeholder="请输入管理密码"
                class="password-input"
                autocomplete="current-password"
                spellcheck="false"
              />
              <button type="button" class="eye-toggle" @click="showPassword = !showPassword" aria-label="切换密码可见性">
                <svg v-if="!showPassword" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><path d="M1 12s4-8 11-8 11 8 11 8-4 8-11 8-11-8-11-8z"/><circle cx="12" cy="12" r="3"/></svg>
                <svg v-else viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><path d="M17.94 17.94A10.07 10.07 0 0112 20c-7 0-11-8-11-8a18.45 18.45 0 015.06-5.94M9.9 4.24A9.12 9.12 0 0112 4c7 0 11 8 11 8a18.5 18.5 0 01-2.16 3.19m-6.72-1.07a3 3 0 11-4.24-4.24"/><line x1="1" y1="1" x2="23" y2="23"/></svg>
              </button>
            </div>
          </div>

          <p v-if="errorMsg" class="login-error" role="alert" aria-live="polite">{{ errorMsg }}</p>

          <button type="submit" class="login-submit" :disabled="loading">
            <span v-if="loading" class="submit-spinner"></span>
            <span>{{ loading ? '验证中…' : '登录管理后台' }}</span>
          </button>
        </form>
      </div>

      <a v-if="touristAppUrl" class="back-link" :href="touristAppUrl" target="_blank" rel="noopener noreferrer">
        <svg viewBox="0 0 20 20" fill="currentColor" class="back-arrow"><path fill-rule="evenodd" d="M9.707 16.707a1 1 0 01-1.414 0l-6-6a1 1 0 010-1.414l6-6a1 1 0 011.414 1.414L5.414 9H17a1 1 0 110 2H5.414l4.293 4.293a1 1 0 010 1.414z"/></svg>
        返回游客端首页
      </a>
    </section>
  </div>
</template>

<script setup>
import { ref, onMounted } from "vue";
import { useRouter, useRoute } from "vue-router";
import { useAuthStore } from "../../stores/auth";
import { touristAppUrl } from "../../utils/appLinks.js";

const router = useRouter();
const route = useRoute();
const authStore = useAuthStore();

const password = ref("");
const loading = ref(false);
const errorMsg = ref("");
const showPassword = ref(false);
const passwordInputRef = ref(null);

onMounted(() => {
  passwordInputRef.value?.focus();
});

async function handleLogin() {
  if (loading.value) return;
  if (!password.value) {
    errorMsg.value = "请输入管理密码";
    return;
  }
  loading.value = true;
  errorMsg.value = "";
  try {
    await authStore.login(password.value);
    const redirect = route.query.redirect || "/admin/dashboard";
    router.push(redirect);
  } catch (err) {
    errorMsg.value = err.message || "密码错误，请重试";
  } finally {
    loading.value = false;
  }
}

</script>

<style scoped>
.admin-login-page {
  --sp-1: 4px;
  --sp-2: 8px;
  --sp-3: 12px;
  --sp-4: 16px;
  --sp-6: 24px;
  --sp-8: 32px;
  --ink-strong: #17231e;
  --ink-body: #33433b;
  --ink-muted: #5d6c64;
  --pine: #163329;
  --pine-hover: #214739;
  --gold: #b58d4d;
  --gold-soft: rgba(181, 141, 77, 0.52);
  --paper-canvas: #f4f0e6;
  --paper-card: #fcfaf4;
  --paper-line: #ddd5c3;
  --svg-lattice-subtle: url("data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' width='56' height='56' viewBox='0 0 56 56' fill='none'%3E%3Cpath d='M28 2L54 28L28 54L2 28Z M28 13L43 28L28 43L13 28Z' stroke='%23163329' stroke-width='0.6' stroke-opacity='0.038'/%3E%3C/svg%3E");

  display: flex;
  flex-direction: column;
  min-height: 100vh;
  background:
    var(--svg-lattice-subtle) center / 56px 56px repeat,
    radial-gradient(circle at 50% 0%, rgba(181, 141, 77, 0.12), transparent 52%),
    linear-gradient(180deg, #f6f3ea 0%, var(--paper-canvas) 100%);
  color: var(--ink-strong);
}

.login-hero {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: var(--sp-4);
  padding: var(--sp-4) var(--sp-8);
  border-bottom: 1px solid var(--paper-line);
  background: rgba(252, 250, 244, 0.92);
  backdrop-filter: blur(12px);
}

.login-hero > div {
  display: flex;
  flex-direction: column;
  gap: var(--sp-1);
}

.login-hero h1 {
  margin: 0;
  color: var(--pine);
  font-family: "Folio XiaoWei", "STSong", "Noto Serif SC", "Songti SC", serif;
  font-size: 20px;
  font-weight: 400;
  font-synthesis: none;
  line-height: 1.2;
  letter-spacing: 0.08em;
}

.login-hero p {
  margin: 0;
  color: var(--ink-muted);
  font-size: 12px;
  line-height: 1.4;
  letter-spacing: 0.04em;
}

.login-body {
  flex: 1;
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  gap: var(--sp-3);
  padding: 48px var(--sp-8);
}

.login-card {
  position: relative;
  width: min(420px, 100%);
  border: 1px solid var(--paper-line);
  border-top: 2px solid var(--gold);
  border-radius: 4px;
  background: var(--paper-card);
  box-shadow:
    0 16px 36px rgba(22, 51, 41, 0.08),
    inset 0 1px 0 rgba(255, 255, 255, 0.85);
}

.login-card::before,
.login-card::after {
  content: "";
  position: absolute;
  width: 12px;
  height: 12px;
  pointer-events: none;
  border-color: var(--gold-soft);
  border-style: solid;
}

.login-card::before {
  top: 8px;
  left: 8px;
  border-width: 1px 0 0 1px;
}

.login-card::after {
  right: 8px;
  bottom: 8px;
  border-width: 0 1px 1px 0;
}

.login-card-head {
  display: flex;
  flex-direction: column;
  gap: var(--sp-1);
  padding: var(--sp-6) var(--sp-6) var(--sp-4);
  border-bottom: 1px solid rgba(221, 213, 195, 0.72);
}

.login-card-head h2 {
  margin: 0;
  font-family: "Folio XiaoWei", "STSong", "Noto Serif SC", "Songti SC", serif;
  font-size: 24px;
  font-weight: 400;
  font-synthesis: none;
  line-height: 1.2;
  letter-spacing: 0.06em;
  color: var(--pine);
}

.login-card-head p {
  margin: 0;
  color: var(--ink-muted);
  font-size: 13px;
  line-height: 1.4;
}

.login-form {
  display: flex;
  flex-direction: column;
  gap: var(--sp-4);
  padding: var(--sp-6);
}

.form-group {
  display: flex;
  flex-direction: column;
  gap: var(--sp-2);
}

.form-label {
  color: var(--ink-body);
  font-size: 13px;
  font-weight: 600;
  line-height: 1.4;
}

.password-wrap {
  position: relative;
}

.password-input {
  width: 100%;
  height: 44px;
  padding: 0 44px 0 var(--sp-3);
  border: 1px solid rgba(22, 51, 41, 0.24);
  border-radius: 4px;
  background: #fffdf8;
  color: var(--ink-strong);
  font-size: 14px;
  font-family: inherit;
  box-sizing: border-box;
  transition: border-color 0.16s ease, box-shadow 0.16s ease;
}

.password-input:focus {
  border-color: var(--pine);
  box-shadow: 0 0 0 3px rgba(181, 141, 77, 0.24);
  outline: none;
}

.password-input::placeholder {
  color: #6d7a72;
}

.eye-toggle {
  position: absolute;
  right: var(--sp-1);
  top: 50%;
  transform: translateY(-50%);
  display: flex;
  align-items: center;
  justify-content: center;
  width: 36px;
  height: 36px;
  padding: 0;
  border: none;
  border-radius: 4px;
  background: transparent;
  color: var(--ink-muted);
  cursor: pointer;
  transition: color 0.16s ease, background 0.16s ease;
}

.eye-toggle:hover {
  color: var(--pine);
  background: rgba(22, 51, 41, 0.06);
}

.eye-toggle:focus-visible {
  outline: 2px solid var(--pine);
  outline-offset: 2px;
}

.eye-toggle svg {
  width: 18px;
  height: 18px;
}

.login-error {
  margin: 0;
  padding: var(--sp-2) var(--sp-3);
  border: 1px solid #e2bdb6;
  border-radius: 4px;
  background: #fff4f1;
  color: #9b3325;
  font-size: 12px;
  line-height: 1.5;
}

.login-submit {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  gap: var(--sp-2);
  min-height: 44px;
  padding: 0 var(--sp-6);
  border: 1px solid var(--pine);
  border-radius: 4px;
  background: linear-gradient(180deg, #1d4235 0%, var(--pine) 100%);
  color: #faf6ec;
  font-size: 14px;
  font-weight: 600;
  font-family: inherit;
  letter-spacing: 0.06em;
  cursor: pointer;
  box-shadow: inset 0 1px 0 rgba(236, 206, 148, 0.28);
  transition: background 0.16s ease, border-color 0.16s ease;
}

.login-submit:hover:not(:disabled) {
  background: linear-gradient(180deg, #255242 0%, var(--pine-hover) 100%);
  border-color: var(--pine-hover);
}

.login-submit:focus-visible {
  outline: 2px solid var(--pine);
  outline-offset: 2px;
}

.login-submit:disabled {
  opacity: 0.7;
  cursor: not-allowed;
}

.submit-spinner {
  width: 16px;
  height: 16px;
  border: 2px solid rgba(250, 246, 236, 0.32);
  border-top-color: #faf6ec;
  border-radius: 50%;
  animation: spin 0.6s linear infinite;
}

@keyframes spin {
  to { transform: rotate(360deg); }
}

.back-link {
  display: inline-flex;
  align-items: center;
  gap: var(--sp-1);
  margin: 0;
  min-height: 44px;
  padding: 0 var(--sp-3);
  border: none;
  border-radius: 4px;
  background: transparent;
  color: #47564e;
  font-size: 13px;
  font-family: inherit;
  text-decoration: none;
  cursor: pointer;
  transition: color 0.16s ease, background 0.16s ease;
}

.back-link:hover {
  color: var(--pine);
  background: rgba(22, 51, 41, 0.05);
}

.back-link:focus-visible {
  outline: 2px solid var(--pine);
  outline-offset: 2px;
}

.back-arrow {
  width: 14px;
  height: 14px;
}

@media (max-width: 900px) {
  .login-hero {
    padding: var(--sp-4) var(--sp-6);
  }

  .login-body {
    padding: var(--sp-8) var(--sp-6);
  }
}

@media (max-width: 640px) {
  .login-card {
    width: 100%;
  }

  .password-input {
    font-size: 16px;
  }
}

@media (prefers-reduced-motion: reduce) {
  .submit-spinner {
    animation: none;
  }
}
</style>
