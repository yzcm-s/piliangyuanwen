const state = {
  auth: null,
  accounts: [],
  schedules: [],
  schedulesVisible: false,
  selectedScheduleId: "",
  config: null,
  tasks: [],
  selectedId: "",
  selectedIds: new Set(),
  pendingRuleSuggestions: null,
  pendingOpeningItem: null,
  activeProcessJobId: "",
  queueStatus: null,
  queueStatusController: null,
  queueStatusPromise: null,
  tasksRenderDigest: "",
  lastQueueStatusAt: 0,
taskViewScope: "default",
taskViewDate: "",
taskIdQuery: "",
  tasksRequestSeq: 0,
  tasksRefreshController: null,
  tasksRefreshStartedAt: 0,
  tasksRefreshFailures: 0,
  tasksRefreshPromise: null,
  tasksRefreshTimer: null,
  batchRetryInFlight: false,
  layoutJobId: "",
  layoutJobPolling: false,
  taskLayoutPreview: { bookId: "", requestSeq: 0, controller: null, result: null, view: "reading", counts: {} },
  detailRequestSeq: 0,
  detailController: null,
  realtimeTimer: null,
  realtimeStatus: null,
  realtimeController: null,
  realtimePromise: null,
  realtimeFailures: 0,
};

const DEFAULT_COLUMN_ORDER = "书籍ID,书名,推荐理由,男女频,标签,评级";
const WORK_FORM_STORAGE_KEY = "batchRewrite.workForm.v1";
const PROCESS_START_STORAGE_KEY = "batchRewrite.pendingStart.v1";
const LAYOUT_JOB_STORAGE_KEY = "batchRewrite.layoutJob.v1";
const REWRITE_METHOD_OPTIONS = [
  { id: "", name: "自动轮换" },
  { id: "high_imitation", name: "高仿文章库" },
  { id: "opening_instruction", name: "爆款开头词库" },
  { id: "instruction", name: "批量改文指令库" },
];
let workFormSaveTimer = null;
const TASKS_QUIET_REFRESH_MS = 10000;
const QUEUE_STATUS_REFRESH_MS = 5000;
const TASKS_REQUEST_TIMEOUT_MS = 25000;
const TASKS_FAILURE_SLOW_MS = 20000;
const TASKS_FAILURE_BACKOFF_MS = 30000;
const REALTIME_REFRESH_MS = 2000;
const REALTIME_FAILURE_SLOW_MS = 5000;
const REALTIME_FAILURE_BACKOFF_MS = 15000;
const STATUS_REQUEST_TIMEOUT_MS = 10000;
const QUEUE_STATUS_REQUEST_TIMEOUT_MS = 20000;
const BOOKID_FETCH_SOURCE = "changdu_bookid_fetch";
const BOOKID_PARSE_MODE = "bookid_only";

const $ = (id) => document.getElementById(id);

function pretty(value) {
  return JSON.stringify(value, null, 2);
}

function clone(value) {
  return JSON.parse(JSON.stringify(value || {}));
}

function numberValue(id, fallback) {
  const value = Number($(id).value);
  return Number.isFinite(value) ? value : fallback;
}

async function api(path, options = {}) {
  let response;
  try {
    response = await fetch(path, {
      headers: { "Content-Type": "application/json" },
      cache: "no-store",
      ...options,
    });
  } catch (error) {
    if (error?.name === "AbortError") throw error;
    throw new Error("本地服务未连接，请重新启动系统窗口");
  }
  const text = await response.text();
  let data = {};
  try {
    data = text ? JSON.parse(text) : {};
  } catch {
    data = { raw: text };
  }
  if (!response.ok) {
    if (response.status === 401 && (data.detail === "login_required" || data.detail)) {
      showLoginPanel(data.detail || "请先登录");
    }
    const message = typeof data.detail === "string" ? data.detail : (data.detail?.message || data.raw || `HTTP ${response.status}`);
    const error = new Error(message);
    error.status = response.status;
    error.detail = data.detail;
    throw error;
  }
  return data;
}

function localDateString(date = new Date()) {
  const year = date.getFullYear();
  const month = String(date.getMonth() + 1).padStart(2, "0");
  const day = String(date.getDate()).padStart(2, "0");
  return `${year}-${month}-${day}`;
}

function localDateTimeInputValue(date = new Date(Date.now() + 60 * 60 * 1000)) {
  const year = date.getFullYear();
  const month = String(date.getMonth() + 1).padStart(2, "0");
  const day = String(date.getDate()).padStart(2, "0");
  const hour = String(date.getHours()).padStart(2, "0");
  const minute = String(date.getMinutes()).padStart(2, "0");
  return `${year}-${month}-${day}T${hour}:${minute}`;
}

function shiftDateText(value, days) {
  const base = value ? new Date(`${value}T00:00:00`) : new Date();
  if (Number.isNaN(base.getTime())) return localDateString();
  base.setDate(base.getDate() + days);
  return localDateString(base);
}

function currentTaskQueryPath() {
  const params = new URLSearchParams();
  params.set("scope", state.taskViewScope || "default");
  if (state.taskIdQuery) params.set("q", state.taskIdQuery);
  if (state.taskViewScope === "date") {
    params.set("date", state.taskViewDate || localDateString());
  }
  return `/api/tasks?${params.toString()}`;
}

function taskViewLabelText(data = {}) {
  const scope = data.scope || state.taskViewScope || "default";
  const date = data.date || state.taskViewDate || localDateString();
  if (scope === "date") return `日期视图：${date}`;
  if (state.auth?.mode === "portal" || state.auth?.admin_impersonating) {
    return "默认视图：近3天成功 + 历史未完成";
  }
  return "默认视图：今天推送 + 历史未完成";
}

function renderTaskViewLabel(data = {}) {
  if ($("taskViewLabel")) $("taskViewLabel").textContent = taskViewLabelText(data);
  if ($("taskDateInput")) $("taskDateInput").value = state.taskViewDate || localDateString();
  if ($("taskIdSearchInput")) $("taskIdSearchInput").value = state.taskIdQuery || "";
}

function applyTaskIdSearch() {
  state.taskIdQuery = String($("taskIdSearchInput")?.value || "").trim();
  loadTasks({ force: true });
}

function canManagePushIntegrations() {
  return Boolean(state.auth?.is_local_admin && !state.auth?.admin_impersonating);
}

function activateTab(name) {
  document.querySelectorAll(".tab").forEach((button) => {
    button.classList.toggle("active", button.dataset.tab === name);
  });
  document.querySelectorAll(".panel").forEach((panel) => {
    panel.classList.toggle("active", panel.id === name);
  });
}

function applyAuthUi() {
  const auth = state.auth || {};
  const authenticated = auth.authenticated !== false;
  if ($("loginPanel")) $("loginPanel").classList.toggle("hidden", authenticated);
  document.querySelectorAll(".admin-only").forEach((item) => {
    item.classList.toggle("hidden", !auth.is_local_admin);
  });
  document.querySelectorAll(".local-admin-only").forEach((item) => {
    item.classList.toggle("hidden", !auth.is_local_admin || Boolean(auth.admin_impersonating));
  });
  document.querySelectorAll(".visitor-only").forEach((item) => {
    item.classList.toggle("hidden", !(auth.mode === "portal" && auth.authenticated));
  });
  if ($("summaryText") && auth.admin_impersonating && auth.impersonating_user) {
    $("summaryText").textContent = `本机管理员代管：${auth.impersonating_user.display_name || auth.impersonating_user.username || ""}`;
  }
  if ($("summaryText") && auth.mode === "portal" && auth.user) {
    $("summaryText").textContent = `当前账号：${auth.user.display_name || auth.user.username || ""}`;
  }
}

function renderAdminSwitchStatus() {
  const auth = state.auth || {};
  if ($("adminSwitchStatus")) {
    $("adminSwitchStatus").textContent = auth.admin_impersonating && auth.impersonating_user
      ? `正在代管：${auth.impersonating_user.display_name || auth.impersonating_user.username || ""}`
      : "未切换访问用户";
  }
  if ($("clearAdminSwitchBtn")) {
    $("clearAdminSwitchBtn").disabled = !(auth.admin_impersonating && auth.impersonating_user);
  }
}

async function logout() {
  await api("/api/auth/logout", { method: "POST" });
  window.location.reload();
}

function showLoginPanel(message = "") {
  state.auth = { authenticated: false, mode: "portal", is_local_admin: false };
  applyAuthUi();
  if ($("loginStatus")) $("loginStatus").textContent = message === "login_required" ? "请先登录" : message;
  if (state.tasksRefreshTimer) clearTimeout(state.tasksRefreshTimer);
  if (state.realtimeTimer) clearTimeout(state.realtimeTimer);
}

async function loadAuth() {
  const result = await api("/api/auth/me");
  state.auth = result;
  applyAuthUi();
  renderAdminSwitchStatus();
  return result;
}

function bindAuthControls() {
  if ($("loginForm")) {
    $("loginForm").onsubmit = async (event) => {
      event.preventDefault();
      if ($("loginStatus")) $("loginStatus").textContent = "登录中...";
      try {
        await api("/api/auth/login", {
          method: "POST",
          body: JSON.stringify({
            username: $("loginUsername").value,
            password: $("loginPassword").value,
          }),
        });
        window.location.reload();
      } catch (error) {
        if ($("loginStatus")) $("loginStatus").textContent = error.message;
      }
    };
  }
}

async function loadAccounts() {
  if (!state.auth?.is_local_admin) return;
  try {
    const result = await api("/api/admin/accounts");
    state.accounts = result.accounts || [];
    renderAccounts();
  } catch (error) {
    if ($("accountsStatus")) $("accountsStatus").textContent = error.message;
  }
}

function renderAccounts() {
  if (!$("accountsBody")) return;
  $("accountsBody").innerHTML = (state.accounts || [])
    .map((account) => {
      const status = account.deleted ? "已删除" : account.enabled ? "启用" : "停用";
      const toggleLabel = account.enabled ? "停用" : "启用";
      const localAdmin = account.is_local_admin === true;
      return `
        <tr>
          <td>${escapeHtml(account.username || "")}</td>
          <td>${escapeHtml(account.display_name || "")}</td>
          <td>${escapeHtml(status)}</td>
          <td>${escapeHtml(account.created_at || "")}</td>
          <td>${escapeHtml(account.last_login_at || "")}</td>
          <td>
            <button data-account-action="switch" data-user-id="${escapeHtml(account.user_id)}">切换到此账号</button>
            ${localAdmin ? "" : `<button data-account-action="toggle" data-user-id="${escapeHtml(account.user_id)}">${toggleLabel}</button>`}
            ${localAdmin ? "" : `<button data-account-action="reset" data-user-id="${escapeHtml(account.user_id)}">重置密码</button>`}
            ${localAdmin ? "" : `<button class="danger" data-account-action="delete" data-user-id="${escapeHtml(account.user_id)}">删除</button>`}
          </td>
        </tr>`;
    })
    .join("");
}

async function createAccount() {
  if (!$("accountUsername") || !$("accountPassword")) return;
  const username = $("accountUsername").value.trim();
  const displayName = $("accountDisplayName").value.trim();
  const password = $("accountPassword").value;
  if (!username) {
    if ($("accountsStatus")) $("accountsStatus").textContent = "请输入账号";
    $("accountUsername").focus();
    return;
  }
  if (!password || password.length < 6) {
    if ($("accountsStatus")) $("accountsStatus").textContent = "初始密码至少 6 位";
    $("accountPassword").focus();
    return;
  }
  const button = $("createAccountBtn");
  if (button) button.disabled = true;
  if ($("accountsStatus")) $("accountsStatus").textContent = "正在新增账号...";
  try {
    await api("/api/admin/accounts", {
      method: "POST",
      body: JSON.stringify({
        username,
        display_name: displayName,
        password,
      }),
    });
    $("accountUsername").value = "";
    $("accountDisplayName").value = "";
    $("accountPassword").value = "";
    await loadAccounts();
    if ($("accountsStatus")) $("accountsStatus").textContent = "账号已创建";
  } catch (error) {
    if ($("accountsStatus")) $("accountsStatus").textContent = error.message;
  } finally {
    if (button) button.disabled = false;
  }
}

async function handleAccountAction(action, userId) {
  const account = (state.accounts || []).find((item) => item.user_id === userId);
  if (!account) return;
  try {
    if (action === "switch") {
      if ($("accountsStatus")) $("accountsStatus").textContent = "正在切换访问用户...";
      await api("/api/admin/switch-user", {
        method: "POST",
        body: JSON.stringify({ user_id: userId }),
      });
      window.location.reload();
      return;
    }
    if (action === "toggle") {
      const result = await api(`/api/admin/accounts/${encodeURIComponent(userId)}`, {
        method: "PATCH",
        body: JSON.stringify({ enabled: !account.enabled }),
      });
      state.accounts = result.accounts || state.accounts;
    }
    if (action === "delete") {
      const result = await api(`/api/admin/accounts/${encodeURIComponent(userId)}`, {
        method: "PATCH",
        body: JSON.stringify({ deleted: true }),
      });
      state.accounts = result.accounts || state.accounts;
    }
    if (action === "reset") {
      const password = window.prompt("请输入新密码，至少 6 位");
      if (!password) return;
      await api(`/api/admin/accounts/${encodeURIComponent(userId)}/reset-password`, {
        method: "POST",
        body: JSON.stringify({ password }),
      });
      if ($("accountsStatus")) $("accountsStatus").textContent = "密码已重置";
    }
    renderAccounts();
  } catch (error) {
    if ($("accountsStatus")) $("accountsStatus").textContent = error.message;
  }
}

async function clearAdminSwitch() {
  const button = $("clearAdminSwitchBtn");
  if (button) button.disabled = true;
  if ($("accountsStatus")) $("accountsStatus").textContent = "正在退出切换...";
  try {
    await api("/api/admin/switch-user/clear", { method: "POST" });
    window.location.reload();
  } catch (error) {
    if ($("accountsStatus")) $("accountsStatus").textContent = error.message;
    if (button) button.disabled = false;
  }
}

function visiblePlatforms() {
  const items = state.config?.platforms || [];
  return items.filter((item) => item.visible !== false);
}

function renderOptions(select, items, valueKey = "id", labelKey = "name") {
  select.innerHTML = "";
  for (const item of items) {
    const option = document.createElement("option");
    option.value = item[valueKey];
    option.textContent = item[labelKey];
    select.appendChild(option);
  }
}

function collectWorkFormState() {
  return {
    platform_id: $("platformSelect")?.value || "",
    parse_mode: $("parseModeSelect")?.value || "smart",
    column_preset_id: $("columnPresetSelect")?.value || "",
    column_order: $("columnOrderInput")?.value || DEFAULT_COLUMN_ORDER,
    input_text: $("inputText")?.value || "",
    updated_at: new Date().toISOString(),
  };
}

function saveWorkFormState() {
  const formState = collectWorkFormState();
  try {
    localStorage.setItem(WORK_FORM_STORAGE_KEY, JSON.stringify(formState));
  } catch {
    // localStorage may be unavailable in some locked-down browsers.
  }
  clearTimeout(workFormSaveTimer);
  workFormSaveTimer = setTimeout(() => {
    api("/api/work-form", {
      method: "POST",
      body: JSON.stringify({ state: formState }),
    }).catch(() => {});
  }, 800);
}

async function saveWorkFormStateNow() {
  const formState = collectWorkFormState();
  try {
    localStorage.setItem(WORK_FORM_STORAGE_KEY, JSON.stringify(formState));
  } catch {
    // ignore local save failure
  }
  const controller = new AbortController();
  const timeoutId = setTimeout(() => controller.abort(), 5000);
  try {
    await api("/api/work-form", {
      method: "POST",
      body: JSON.stringify({ state: formState }),
      signal: controller.signal,
    });
  } catch {} finally {
    clearTimeout(timeoutId);
  }
}

function newerWorkFormState(localState, serverState) {
  if (!localState) return serverState || null;
  if (!serverState) return localState;
  const localTime = Date.parse(localState.updated_at || "") || 0;
  const serverTime = Date.parse(serverState.updated_at || "") || 0;
  return localTime >= serverTime ? localState : serverState;
}

function restoreWorkFormState() {
  let localState = null;
  try {
    localState = JSON.parse(localStorage.getItem(WORK_FORM_STORAGE_KEY) || "null");
  } catch {
    localState = null;
  }
  const saved = newerWorkFormState(localState, state.config?.work_form || null);
  if (!saved || typeof saved !== "object") return;
  const platformSelect = $("platformSelect");
  if (saved.platform_id && [...platformSelect.options].some((option) => option.value === String(saved.platform_id))) {
    platformSelect.value = String(saved.platform_id);
  }
  const parseModeSelect = $("parseModeSelect");
  if (saved.parse_mode && [...parseModeSelect.options].some((option) => option.value === String(saved.parse_mode))) {
    parseModeSelect.value = String(saved.parse_mode);
  }
  const columnPresetSelect = $("columnPresetSelect");
  if ([...columnPresetSelect.options].some((option) => option.value === String(saved.column_preset_id || ""))) {
    columnPresetSelect.value = String(saved.column_preset_id || "");
  }
  if (typeof saved.column_order === "string") $("columnOrderInput").value = saved.column_order || DEFAULT_COLUMN_ORDER;
  if (typeof saved.input_text === "string") $("inputText").value = saved.input_text;
}

function bindWorkFormPersistence() {
  for (const id of ["platformSelect", "parseModeSelect", "columnPresetSelect"]) {
    const element = $(id);
    if (element) element.addEventListener("change", saveWorkFormState);
  }
  for (const id of ["columnOrderInput", "inputText"]) {
    const element = $(id);
    if (element) element.addEventListener("input", saveWorkFormState);
  }
}

function presetOptions() {
  const presets = state.config?.app_config?.ai_presets || [];
  return [
    { id: "__current__", name: "当前AI配置" },
    ...presets.map((item) => ({ id: item.id, name: `${item.name || item.id} (${item.model || "未填模型"})` })),
  ];
}

function renderAiSlotMethodControls(rewrite = {}) {
  const box = $("aiSlotMethods");
  if (!box) return;
  const slotMethods = rewrite.ai_slot_methods || {};
  box.innerHTML = "";
  const maxCount = Math.max(1, Math.min(Number(rewrite.max_ai_count || 5), 20));
  for (let index = 1; index <= Math.min(maxCount, 5); index += 1) {
    const label = document.createElement("label");
    label.textContent = `AI${index}`;
    const select = document.createElement("select");
    select.id = `aiSlotMethod${index}`;
    for (const item of REWRITE_METHOD_OPTIONS) {
      const option = document.createElement("option");
      option.value = item.id;
      option.textContent = item.name;
      select.appendChild(option);
    }
    select.value = slotMethods[`ai${index}`] || "";
    label.appendChild(select);
    box.appendChild(label);
  }
}

function readAiSlotMethods() {
  const result = {};
  for (let index = 1; index <= 5; index += 1) {
    const element = $(`aiSlotMethod${index}`);
    const value = element?.value || "";
    if (value) result[`ai${index}`] = value;
  }
  return result;
}

function renderConfig() {
  const appCfg = state.config.app_config || {};
  ensureKnowledgeConfig();
  ensureSensitiveConfig();
  ensureWebSubmitConfig();

  const platformSelect = $("platformSelect");
  platformSelect.innerHTML = "";
  for (const item of visiblePlatforms()) {
    const option = document.createElement("option");
    option.value = item.id;
    option.textContent = `${item.name} (${item.id})`;
    platformSelect.appendChild(option);
  }

  renderOptions($("parseModeSelect"), state.config.parse_modes || [{ id: "smart", name: "智能识别" }]);
  $("parseModeSelect").value = appCfg.parser?.default_parse_mode || "smart";

  $("columnPresetSelect").innerHTML = `<option value="">不使用预设</option>`;
  for (const item of state.config.column_presets || []) {
    const option = document.createElement("option");
    option.value = item.id;
    option.textContent = item.name;
    $("columnPresetSelect").appendChild(option);
  }
  $("columnPresetSelect").value = appCfg.parser?.default_column_preset_id || "sample_input";
  $("columnOrderInput").value = appCfg.parser?.custom_column_order || DEFAULT_COLUMN_ORDER;

  renderWorkflowConfig(appCfg);
  renderAiConfig(appCfg);
  renderPresetControls(appCfg);
  renderKnowledgeSummary(state.config.knowledge_summary || {});
  renderLibraryManager();
  renderRuleEditor();
  renderWebSubmitConfig(state.config.web_submit || {});

  $("platformsText").value = pretty(state.config.platforms || []);
  $("stylesText").value = pretty(state.config.styles || []);
  restoreWorkFormState();
  updatePlatformHint();
}

function renderWorkflowConfig(appCfg) {
  const workflow = appCfg.workflow || {};
  const fetch = appCfg.fetch || {};
  const rewrite = appCfg.rewrite || {};
  const storage = appCfg.storage || {};
  const integrations = appCfg.integrations || {};
  $("workflowAutoClassify").checked = workflow.auto_classify_missing !== false;
  $("workflowAutoFetch").checked = workflow.auto_fetch_original !== false;
  $("workflowAutoRewrite").checked = workflow.auto_rewrite_after_fetch !== false;
  $("workflowAutoSubmit").checked = workflow.auto_submit_after_rewrite !== false;
  $("workflowAutoSyncStyles").checked = workflow.auto_sync_site_styles !== false;
  $("workflowAutoReclassifyStyle").checked = workflow.auto_reclassify_invalid_style !== false;
  $("storageAutoCleanup").checked = storage.auto_cleanup_enabled !== false;
  $("cleanupKeepDays").value = storage.cleanup_keep_days || 3;
  $("cleanupIntervalHours").value = storage.cleanup_interval_hours || 1;
  $("fetchEndpoint").value = fetch.endpoint || "https://txt.121w.com/api.php";
  $("fetchMaxTxt").value = fetch.default_max_txt || 4000;
  if ($("workflowMinOriginalChars")) $("workflowMinOriginalChars").value = workflow.min_original_chars || 2000;
  if ($("autoSubmitBatchSize")) $("autoSubmitBatchSize").value = workflow.auto_submit_batch_size || 12;
  if ($("autoSubmitFlushSeconds")) $("autoSubmitFlushSeconds").value = workflow.auto_submit_flush_seconds || 5;
  $("fetchConcurrency").value = fetch.concurrency || 4;
  $("fetchRetries").value = fetch.retries ?? 1;
  $("fetchTimeout").value = fetch.timeout_seconds || 30;
  if ($("integrationWorkbenchPushEnabled")) $("integrationWorkbenchPushEnabled").checked = integrations.workbench_push_enabled !== false;
  if ($("integrationBookIdFetchEnabled")) $("integrationBookIdFetchEnabled").checked = integrations.bookid_fetch_enabled === true;
  if ($("bookIdFetchUrl")) $("bookIdFetchUrl").value = integrations.bookid_fetch_url || "http://changdu.author.121w.com/bookid.txt";
  if ($("bookIdFetchInterval")) $("bookIdFetchInterval").value = integrations.bookid_fetch_interval_minutes || 5;
  if ($("bookIdFetchPlatformId")) $("bookIdFetchPlatformId").value = integrations.bookid_fetch_platform_id || "2";
  $("aiCountDefault").value = rewrite.default_ai_count || 1;
  $("aiCountMax").value = rewrite.max_ai_count || 5;
  if ($("batchAiCount")) $("batchAiCount").value = rewrite.default_ai_count || 1;
  $("processLineCount").value = rewrite.process_line_count || 5;
  $("anchorLineCount").value = rewrite.anchor_line_count || 5;
  $("rewriteTemp").value = rewrite.temperature ?? 0.45;
  $("rewriteStrategy").value = rewrite.strategy || "instruction";
  $("methodSequenceInput").value = Array.isArray(rewrite.method_sequence)
    ? rewrite.method_sequence.join(",")
    : (rewrite.method_sequence || "high_imitation,opening_instruction,instruction");
  renderAiSlotMethodControls(rewrite);
  $("openingPhraseMode").value = rewrite.opening_phrase_mode || "auto";
  $("highImitationMode").value = rewrite.high_imitation_mode || "auto";
  renderRewriteTemplateOptions(rewrite.default_template_id || "");
  $("rewritePrompt").value = rewrite.prompt || "";
}

function asArray(value) {
  if (Array.isArray(value)) return value;
  if (value === undefined || value === null || value === "") return [];
  return [value];
}

function splitLooseList(value) {
  return String(value || "")
    .split(/[\n,，、|/]+/)
    .map((item) => item.trim())
    .filter(Boolean);
}

function joinLooseList(value) {
  return asArray(value).map((item) => String(item || "").trim()).filter(Boolean).join("，");
}

function ensureKnowledgeConfig() {
  state.config.knowledge = state.config.knowledge || {};
  state.config.knowledge.high_imitation = state.config.knowledge.high_imitation || { prompts: [], references: [] };
  state.config.knowledge.high_imitation.prompts = asArray(state.config.knowledge.high_imitation.prompts);
  state.config.knowledge.high_imitation.references = asArray(state.config.knowledge.high_imitation.references);
  state.config.knowledge.opening_phrases = state.config.knowledge.opening_phrases || { items: [] };
  state.config.knowledge.opening_phrases.items = asArray(state.config.knowledge.opening_phrases.items);
  state.config.knowledge.opening_analyzer = state.config.knowledge.opening_analyzer || {};
  state.config.knowledge.rewrite_templates = state.config.knowledge.rewrite_templates || { profiles: [], temporary_instructions: [] };
  state.config.knowledge.rewrite_templates.profiles = asArray(state.config.knowledge.rewrite_templates.profiles);
  state.config.knowledge.layout_rules = state.config.knowledge.layout_rules || {};
  state.config.knowledge.chapter_rules = state.config.knowledge.chapter_rules || { chapter_exact_rules: [], chapter_inline_rules: [] };
  state.config.knowledge.symbol_rules = state.config.knowledge.symbol_rules || { symbol_rules: [], pair_fill_rules: [] };
}

function ensureSensitiveConfig() {
  const current = state.config.sensitive;
  if (Array.isArray(current)) {
    state.config.sensitive = {
      groups: [
        {
          name: "默认敏感词组",
          enabled: true,
          apply_to_original: true,
          apply_to_ai: true,
          rules: current,
        },
      ],
    };
  }
  if (!state.config.sensitive || typeof state.config.sensitive !== "object") {
    state.config.sensitive = { groups: [] };
  }
  state.config.sensitive.groups = asArray(state.config.sensitive.groups);
  if (!state.config.sensitive.groups.length) {
    state.config.sensitive.groups.push({
      name: "默认敏感词组",
      enabled: true,
      apply_to_original: true,
      apply_to_ai: true,
      rules: [],
    });
  }
  for (const group of state.config.sensitive.groups) {
    group.rules = asArray(group.rules);
  }
}

function ensureSensitiveAiConfig() {
  const appCfg = state.config.app_config = state.config.app_config || {};
  const current = appCfg.sensitive_ai || {};
  appCfg.sensitive_ai = {
    enabled: Boolean(current.enabled),
    group_hits: current.group_hits !== false,
    context_chars: current.context_chars ?? 12,
    max_hits_per_task: current.max_hits_per_task ?? 80,
    concurrency: current.concurrency ?? 4,
    retries: current.retries ?? 1,
    temperature: current.temperature ?? 0.2,
    prompt: current.prompt || [
      "你是内容合规改写助手。请只改写下面命中敏感词的小段内容。",
      "要求：保留原剧情意思、人物关系和情绪；不增加新剧情；去掉违规、擦边、色情、低俗表达。",
      "只返回改写后的小段，不要解释。",
      "",
      "任务ID：{book_id}",
      "命中词：{keyword}",
      "",
      "原片段：",
      "{snippet}",
    ].join("\n"),
  };
  return appCfg.sensitive_ai;
}

function sensitiveModeToggleHtml(scope = "rules") {
  const groupMode = ensureSensitiveAiConfig().group_hits !== false;
  return `
    <div class="segmented sensitive-mode-toggle" data-sensitive-mode-scope="${escapeHtml(scope)}" role="group" aria-label="敏感词AI发送方式">
      <button type="button" data-sensitive-mode="group" class="${groupMode ? "active" : ""}">整组一次发送</button>
      <button type="button" data-sensitive-mode="single" class="${groupMode ? "" : "active"}">逐条并发发送</button>
    </div>
  `;
}

function setSensitiveGroupMode(groupMode) {
  const sensitiveAi = ensureSensitiveAiConfig();
  sensitiveAi.group_hits = Boolean(groupMode);
  syncSensitiveModeControls();
}

function syncSensitiveModeControls() {
  const sensitiveAi = ensureSensitiveAiConfig();
  const groupMode = sensitiveAi.group_hits !== false;
  document.querySelectorAll("[data-sensitive-mode]").forEach((button) => {
    button.classList.toggle("active", button.dataset.sensitiveMode === (groupMode ? "group" : "single"));
  });
  const concurrency = $("sensitiveAiConcurrency");
  if (concurrency) {
    concurrency.disabled = groupMode;
    concurrency.closest("label")?.classList.toggle("muted-field", groupMode);
  }
  const summary = $("sensitiveModeSummary");
  if (summary) summary.textContent = groupMode ? "当前：整组一次发送，减少请求次数" : "当前：逐条并发发送，按命中逐条修复";
}

function ensureWebSubmitConfig() {
  state.config = state.config || {};
  const current = state.config.web_submit || {};
  const submitVersions = asArray(current.submit_versions).length ? asArray(current.submit_versions) : ["ai1"];
  state.config.web_submit = {
    enabled: current.enabled !== false,
    base_url: current.base_url || "http://two.121w.com/tttadmin/booklist.php",
    username: current.username || "",
    password: "",
    password_masked: Boolean(current.password_masked),
    python_path: current.python_path || "{ROOT}/runtime/python/python.exe",
    browser_executable_path: current.browser_executable_path || "{ROOT}/runtime/chrome-win64/chrome.exe",
    browser_mode: current.browser_mode || (current.browser_background === false ? "visible" : "headless"),
    parallel_upload_workers: current.parallel_upload_workers || 1,
    retries: current.retries ?? 1,
    min_file_size: current.min_file_size ?? 3072,
    skip_submitted: current.skip_submitted !== false,
    selected_profile: current.selected_profile || "",
    submit_versions: submitVersions,
    upload_profiles: asArray(current.upload_profiles),
    style_catalog: asArray(current.style_catalog),
    profile_bindings: current.profile_bindings || {},
  };
  return state.config.web_submit;
}

const WEB_PROFILE_BINDING_FIELDS = [
  { version: "original", id: "webBindOriginal" },
  { version: "ai1", id: "webBindAi1", alias: "ai" },
  { version: "ai2", id: "webBindAi2" },
  { version: "ai3", id: "webBindAi3" },
];

function webProfileName(item) {
  return String(item?.name || item?.config_name || item?.config_id || "").trim();
}

function webProfileOptionsHtml(profiles, selectedValue = "", allowFollowDefault = false) {
  const selected = String(selectedValue || "");
  const options = [];
  if (allowFollowDefault) {
    options.push(`<option value="" ${selected ? "" : "selected"}>跟随默认配置档</option>`);
  }
  for (const item of profiles) {
    const name = webProfileName(item) || "未命名配置";
    const isSelected = selected === name ? "selected" : "";
    options.push(`<option value="${escapeHtml(name)}" ${isSelected}>${escapeHtml(name)}</option>`);
  }
  if (!profiles.length && !allowFollowDefault) {
    options.push(`<option value="">暂无配置档</option>`);
  }
  return options.join("");
}

function renderWebProfileBindings(cfg, profiles) {
  const bindings = cfg.profile_bindings || {};
  for (const field of WEB_PROFILE_BINDING_FIELDS) {
    const select = $(field.id);
    if (!select) continue;
    const saved = bindings[field.version] || (field.alias ? bindings[field.alias] : "");
    select.innerHTML = webProfileOptionsHtml(profiles, saved, true);
    const exists = profiles.some((item) => webProfileName(item) === String(saved || ""));
    select.value = exists ? saved : "";
  }
}

function webProfileBindingsFromForm() {
  const result = {};
  for (const field of WEB_PROFILE_BINDING_FIELDS) {
    const select = $(field.id);
    const value = String(select?.value || "").trim();
    if (value) result[field.version] = value;
  }
  if (result.ai1) result.ai = result.ai1;
  return result;
}

function getHighPrompt() {
  ensureKnowledgeConfig();
  const prompts = state.config.knowledge.high_imitation.prompts;
  if (!prompts.length) {
    prompts.push({
      id: "mimic_prompt_default",
      name: "高仿专用指令",
      content: "请学习参考文案的开口方式、节奏和冲突表达，再根据原文进行高仿改写。不能照搬参考剧情，不能新增重大设定。",
      enabled: true,
    });
  }
  return prompts[0];
}

function setHighPromptContent(content) {
  const prompt = getHighPrompt();
  prompt.content = content;
  prompt.prompt = content;
  prompt.system_prompt = content;
}

function libraryDefinition(type = "") {
  ensureKnowledgeConfig();
  const defs = {
    high_imitation: {
      title: "高仿文章库",
      getItems: () => state.config.knowledge.high_imitation.references,
      setItems: (items) => {
        state.config.knowledge.high_imitation.references = items;
      },
      create: () => ({
        id: `mimic_${Date.now()}`,
        name: "新的高仿参考",
        gender: "",
        style: "",
        tags: [],
        reference_text: "",
        analysis: "",
        enabled: true,
      }),
      label: (item, index) => `${item.name || item.id || `高仿参考${index + 1}`} / ${item.style || "未分类"} / ${item.gender || "未分频"}`,
      renderForm: (item) => {
        const prompt = getHighPrompt();
        return `
          <div class="notice">高仿文章库是单独一套改文方法，只给“高仿文章”方案调用。</div>
          <label>
            高仿专用指令
            <textarea id="libHighPrompt" class="small-area" spellcheck="false">${escapeHtml(prompt.content || prompt.prompt || prompt.system_prompt || "")}</textarea>
          </label>
          <div class="control-grid two">
            ${inputField("libId", "条目ID", item.id)}
            ${inputField("libName", "名称", item.name)}
            ${inputField("libStyle", "风格类型", item.style)}
            ${inputField("libGender", "男女频", item.gender)}
            ${inputField("libTags", "标签", joinLooseList(item.tags))}
            ${checkboxField("libEnabled", "启用", item.enabled !== false)}
          </div>
          <label>
            高仿参考正文
            <textarea id="libReferenceText" class="large-area" spellcheck="false">${escapeHtml(item.reference_text || "")}</textarea>
          </label>
          <label>
            拆解备注
            <textarea id="libAnalysis" class="small-area" spellcheck="false">${escapeHtml(item.analysis || "")}</textarea>
          </label>
        `;
      },
      readForm: (oldItem) => {
        setHighPromptContent($("libHighPrompt").value);
        return {
          ...oldItem,
          id: $("libId").value.trim() || oldItem.id || `mimic_${Date.now()}`,
          name: $("libName").value.trim(),
          style: $("libStyle").value.trim(),
          gender: $("libGender").value.trim(),
          tags: splitLooseList($("libTags").value),
          reference_text: $("libReferenceText").value,
          analysis: $("libAnalysis").value,
          enabled: $("libEnabled").checked,
        };
      },
    },
    opening_phrases: {
      title: "爆款开头词库",
      getItems: () => state.config.knowledge.opening_phrases.items,
      setItems: (items) => {
        state.config.knowledge.opening_phrases.items = items;
      },
      create: () => ({
        id: `opening_${Date.now()}`,
        name: "新的开头词",
        style: "",
        content: "",
        analysis: "",
        slot_hint: "",
        tags: [],
        enabled: true,
        linked_template_ids: [],
      }),
      label: (item, index) => `${item.name || item.id || `开头词${index + 1}`} / ${item.style || item.category || "自动风格"}`,
      renderForm: (item) => `
        <div class="notice">爆款开头词库会配合“批量改文指令库”使用，不单独替代整套改文指令。</div>
        <div class="control-grid two">
          ${inputField("libId", "条目ID", item.id)}
          ${inputField("libName", "名称", item.name)}
          ${openingStyleSelect("libStyle", "适用风格类型", item.style || item.category || "")}
          ${inputField("libTags", "标签", joinLooseList(item.tags))}
          ${inputField("libLinkedTemplates", "绑定指令模板ID", joinLooseList(item.linked_template_ids))}
          ${checkboxField("libEnabled", "启用", item.enabled !== false)}
        </div>
        <label>
          开头词骨架
          <textarea id="libContent" class="large-area" spellcheck="false">${escapeHtml(item.content || "")}</textarea>
        </label>
        <label>
          拆解说明
          <textarea id="libAnalysis" class="small-area" spellcheck="false">${escapeHtml(item.analysis || "")}</textarea>
        </label>
        <label>
          槽位 / 适配提示
          <textarea id="libSlotHint" class="small-area" spellcheck="false">${escapeHtml(item.slot_hint || "")}</textarea>
        </label>
      `,
      readForm: (oldItem) => ({
        id: $("libId").value.trim() || oldItem.id || `opening_${Date.now()}`,
        name: $("libName").value.trim(),
        style: $("libStyle").value.trim(),
        tags: splitLooseList($("libTags").value),
        linked_template_ids: splitLooseList($("libLinkedTemplates").value),
        content: $("libContent").value,
        analysis: $("libAnalysis").value,
        slot_hint: $("libSlotHint").value,
        enabled: $("libEnabled").checked,
      }),
    },
    rewrite_templates: {
      title: "批量改文指令库",
      getItems: () => state.config.knowledge.rewrite_templates.profiles,
      setItems: (items) => {
        state.config.knowledge.rewrite_templates.profiles = items;
      },
      create: () => ({
        id: `rewrite_${Date.now()}`,
        name: "新的改文指令",
        system_prompt: "",
        user_prompt_template: "",
        required_variables: ["content_id", "book_name", "style", "gender", "full_text", "target_lines_text", "anchor_lines_text", "line_count", "extra_instruction"],
        response_mode: "changed_lines_json",
        enabled: true,
      }),
      label: (item, index) => `${item.name || item.id || `改文指令${index + 1}`} / ${item.response_mode || "普通输出"}`,
      renderForm: (item) => `
        <div class="notice">这里就是 AI指令模板与提示词逻辑。用户提示词模板会直接参与 AI 改文。</div>
        <div class="control-grid two">
          ${inputField("libId", "模板ID", item.id)}
          ${inputField("libName", "模板名称", item.name)}
          <label>
            返回方式
            <select id="libResponseMode">
              <option value="changed_lines_json" ${item.response_mode === "changed_lines_json" ? "selected" : ""}>只返回改写块JSON</option>
              <option value="plain" ${item.response_mode === "plain" ? "selected" : ""}>直接返回正文</option>
            </select>
          </label>
          ${checkboxField("libEnabled", "启用", item.enabled !== false)}
        </div>
        <label>
          系统提示词
          <textarea id="libSystemPrompt" class="large-area" spellcheck="false">${escapeHtml(item.system_prompt || "")}</textarea>
        </label>
        <label>
          用户提示词模板
          <textarea id="libUserPromptTemplate" class="large-area" spellcheck="false">${escapeHtml(item.user_prompt_template || "")}</textarea>
        </label>
        <label>
          可用变量
          <input id="libRequiredVariables" value="${escapeHtml(joinLooseList(item.required_variables))}" />
        </label>
      `,
      readForm: (oldItem) => ({
        ...oldItem,
        id: $("libId").value.trim() || oldItem.id || `rewrite_${Date.now()}`,
        name: $("libName").value.trim(),
        system_prompt: $("libSystemPrompt").value,
        user_prompt_template: $("libUserPromptTemplate").value,
        required_variables: splitLooseList($("libRequiredVariables").value),
        response_mode: $("libResponseMode").value,
        enabled: $("libEnabled").checked,
      }),
    },
  };
  return defs[type] || defs.high_imitation;
}

function inputField(id, label, value = "") {
  return `<label>${escapeHtml(label)}<input id="${escapeHtml(id)}" value="${escapeHtml(value || "")}" /></label>`;
}

function checkboxField(id, label, checked = false) {
  return `<label class="inline-check"><input id="${escapeHtml(id)}" type="checkbox" ${checked ? "checked" : ""} /> ${escapeHtml(label)}</label>`;
}

function textAreaField(id, label, value = "", className = "small-area") {
  return `<label>${escapeHtml(label)}<textarea id="${escapeHtml(id)}" class="${escapeHtml(className)}" spellcheck="false">${escapeHtml(value || "")}</textarea></label>`;
}

function openingStyleSelect(id, label, selected = "") {
  const options = asArray(state.config?.styles).map((style) => {
    const value = String(style || "").trim();
    return `<option value="${escapeHtml(value)}" ${value === selected ? "selected" : ""}>${escapeHtml(value)}</option>`;
  }).join("");
  return `
    <label>
      ${escapeHtml(label)}
      <select id="${escapeHtml(id)}">
        <option value="">自动选择</option>
        ${options}
      </select>
    </label>
  `;
}

function renderLibraryManager(selectedIndex = null) {
  const select = $("libraryItemSelect");
  const form = $("libraryForm");
  if (!select || !form) return;
  const type = $("libraryTypeSelect")?.value || "high_imitation";
  renderOpeningAnalyzerPanel(type);
  const def = libraryDefinition(type);
  const items = def.getItems();
  const keyword = ($("librarySearchInput")?.value || "").trim().toLowerCase();
  const filtered = items
    .map((item, index) => ({ item, index }))
    .filter(({ item }) => !keyword || JSON.stringify(item).toLowerCase().includes(keyword));
  select.innerHTML = "";
  for (const { item, index } of filtered) {
    const option = document.createElement("option");
    option.value = String(index);
    option.textContent = def.label(item, index);
    select.appendChild(option);
  }
  if (!filtered.length) {
    select.innerHTML = `<option value="">暂无条目</option>`;
    form.innerHTML = `<div class="detail-empty">没有找到条目，可以新增一个。</div>`;
    return;
  }
  const wanted = selectedIndex === null ? Number(select.value || filtered[0].index) : selectedIndex;
  const match = filtered.find((entry) => entry.index === wanted) || filtered[0];
  select.value = String(match.index);
  form.innerHTML = def.renderForm(items[match.index], match.index);
}

function renderOpeningAnalyzerPanel(type = "") {
  const panel = $("openingAnalyzerSection");
  if (!panel) return;
  panel.classList.toggle("hidden", type !== "opening_phrases");
  if (type !== "opening_phrases") return;
  const select = $("openingAnalyzeStyle");
  if (!select) return;
  const currentValue = select.value || "";
  select.innerHTML = `<option value="">AI自动选择适用风格</option>`;
  for (const style of asArray(state.config?.styles)) {
    const value = String(style || "").trim();
    if (!value) continue;
    const option = document.createElement("option");
    option.value = value;
    option.textContent = value;
    select.appendChild(option);
  }
  select.value = currentValue;
}

function captureCurrentLibraryForm() {
  const select = $("libraryItemSelect");
  const form = $("libraryForm");
  if (!select || !form || !form.querySelector("input, textarea, select")) return false;
  const type = $("libraryTypeSelect")?.value || "high_imitation";
  const def = libraryDefinition(type);
  const items = [...def.getItems()];
  const index = Number(select.value);
  if (!items.length || !Number.isFinite(index) || !items[index]) return false;
  items[index] = def.readForm(items[index]);
  def.setItems(items);
  return true;
}

function addLibraryItem() {
  captureCurrentLibraryForm();
  const type = $("libraryTypeSelect").value;
  const def = libraryDefinition(type);
  const items = [...def.getItems(), def.create()];
  def.setItems(items);
  renderLibraryManager(items.length - 1);
  $("knowledgeStatus").textContent = "已新增，记得保存知识库配置";
}

function duplicateLibraryItem() {
  captureCurrentLibraryForm();
  const type = $("libraryTypeSelect").value;
  const def = libraryDefinition(type);
  const items = [...def.getItems()];
  const index = Number($("libraryItemSelect").value);
  if (!items[index]) return;
  const next = clone(items[index]);
  next.id = `${next.id || "copy"}_${Date.now()}`;
  next.name = `${next.name || "复制条目"} 副本`;
  items.splice(index + 1, 0, next);
  def.setItems(items);
  renderLibraryManager(index + 1);
  $("knowledgeStatus").textContent = "已复制，记得保存知识库配置";
}

function saveLibraryItem(silent = false) {
  const selectedRewriteTemplateId = $("rewriteTemplateSelect").value || "";
  if (!captureCurrentLibraryForm()) return;
  renderLibraryManager(Number($("libraryItemSelect").value || 0));
  renderRewriteTemplateOptions(selectedRewriteTemplateId);
  if (!silent) $("knowledgeStatus").textContent = "条目已保存到页面，记得保存知识库配置";
}

function deleteLibraryItem() {
  const type = $("libraryTypeSelect").value;
  const def = libraryDefinition(type);
  const items = [...def.getItems()];
  const index = Number($("libraryItemSelect").value);
  if (!items.length || !Number.isFinite(index) || !items[index]) return;
  if (!confirm("确认删除当前知识库条目？")) return;
  items.splice(index, 1);
  def.setItems(items);
  renderLibraryManager(Math.max(0, index - 1));
  $("knowledgeStatus").textContent = "条目已删除，记得保存知识库配置";
}

async function optimizeLibraryItem() {
  if (!captureCurrentLibraryForm()) return;
  const type = $("libraryTypeSelect").value;
  const def = libraryDefinition(type);
  const items = [...def.getItems()];
  const index = Number($("libraryItemSelect").value);
  if (!items[index]) return;
  $("knowledgeStatus").textContent = "AI优化中...";
  try {
    const result = await api("/api/knowledge/optimize", {
      method: "POST",
      body: JSON.stringify({
        library_type: type,
        item: items[index],
        goal: $("promptImproveGoal").value,
      }),
    });
    items[index] = { ...items[index], ...(result.item || {}) };
    def.setItems(items);
    renderLibraryManager(index);
    $("knowledgeStatus").textContent = "AI建议已填入，确认后保存配置";
  } catch (error) {
    $("knowledgeStatus").textContent = error.message;
  }
}

function ruleList(type) {
  ensureKnowledgeConfig();
  ensureSensitiveConfig();
  if (type === "chapter_exact_rules") return state.config.knowledge.chapter_rules.chapter_exact_rules = asArray(state.config.knowledge.chapter_rules.chapter_exact_rules);
  if (type === "chapter_inline_rules") return state.config.knowledge.chapter_rules.chapter_inline_rules = asArray(state.config.knowledge.chapter_rules.chapter_inline_rules);
  if (type === "symbol_rules") return state.config.knowledge.symbol_rules.symbol_rules = asArray(state.config.knowledge.symbol_rules.symbol_rules);
  if (type === "pair_fill_rules") return state.config.knowledge.symbol_rules.pair_fill_rules = asArray(state.config.knowledge.symbol_rules.pair_fill_rules);
  return [];
}

function renderRuleSelect(list, selectedIndex = 0) {
  const options = list.map((item, index) => `<option value="${index}" ${index === selectedIndex ? "selected" : ""}>${escapeHtml(item.find || item.name || `规则${index + 1}`)}${item.enabled === false ? "（停用）" : ""}</option>`).join("");
  return `<select id="ruleItemSelect" class="list-select" size="10">${options || `<option value="">暂无规则</option>`}</select>`;
}

function ruleHelp(type) {
  return {
    sensitive: "敏感词规则统一管理命中词：开启AI时本任务全部命中片段会整组交给AI修复；关闭AI时才按替换内容处理。",
    layout_rules: "先清理空行和行首缩进，再根据字体和目标行宽模拟并实际调整换行。",
    chapter_exact_rules: "整行命中章节规则时删除整行。",
    chapter_inline_rules: "行内命中章节规则时按设置清洗。",
    symbol_rules: "字位符号会按位置把句子切开或清理。",
    pair_fill_rules: "成对补符号会自动补齐左右符号。",
  }[type] || "添加规则后保存配置";
}

function ruleAiMeta(type) {
  return {
    sensitive: {
      title: "敏感词AI助手",
      sample: "粘贴一段原文或AI文案，AI会提取需要命中的敏感词。",
      goal: "例如：提取违规称呼、敏感动作、平台敏感词；开启AI处理时只需要命中词。",
    },
    layout_rules: {
      title: "智能排版",
      sample: "粘贴你想对标的排版样本文案，或填入当前处理效果。",
      goal: "智能排版在本机模拟，不需要调用AI。",
    },
    chapter_exact_rules: {
      title: "章节整行清洗AI助手",
      sample: "粘贴带章节标题的文本，AI会生成整行删除规则。",
      goal: "例如：识别“第1章”“第一章 标题”“章节序号”这类整行清洗规则。",
    },
    chapter_inline_rules: {
      title: "章节行内清洗AI助手",
      sample: "粘贴章节序号和正文在同一行的文本。",
      goal: "例如：识别行内开头的章节序号并生成替换为空的规则。",
    },
    symbol_rules: {
      title: "字位符号AI助手",
      sample: "粘贴符号位置异常、需要按指定位置切句的文本。",
      goal: "例如：分析哪些符号要切分、命中第几位、是否允许相邻命中。",
    },
    pair_fill_rules: {
      title: "成对补符号AI助手",
      sample: "粘贴缺引号、缺括号、符号不成对的文本。",
      goal: "例如：生成左符号和右符号补齐规则。",
    },
  }[type] || {};
}

function renderRuleAiAssistant(type) {
  const meta = ruleAiMeta(type);
  if ($("ruleAiTitle")) $("ruleAiTitle").textContent = meta.title || "规则AI助手";
  if ($("ruleAiSample")) $("ruleAiSample").placeholder = meta.sample || "粘贴样本文案";
  if ($("ruleAiGoal")) $("ruleAiGoal").placeholder = meta.goal || "填写AI处理要求";
  if ($("ruleAiStatus")) $("ruleAiStatus").textContent = "";
  if ($("ruleAiResult")) $("ruleAiResult").textContent = "AI生成后会显示待加入规则。";
}

function renderRuleEditor(selectedIndex = 0) {
  const box = $("ruleManager");
  if (!box) return;
  ensureKnowledgeConfig();
  ensureSensitiveConfig();
  const type = $("ruleTypeSelect")?.value || "sensitive";
  $("ruleHelpText").value = ruleHelp(type);
  if ($("ruleAiAssistantBox")) $("ruleAiAssistantBox").hidden = type === "layout_rules";
  if ($("layoutPreviewPanel")) $("layoutPreviewPanel").hidden = true;
  state.pendingRuleSuggestions = null;
  renderRuleAiAssistant(type);
  if (type === "sensitive") {
    renderSensitiveRuleEditor();
    return;
  }
  if (type === "layout_rules") {
    renderLayoutRuleEditor();
    return;
  }
  if (type === "chapter_exact_rules" || type === "chapter_inline_rules") {
    renderChapterRuleEditor(type, selectedIndex);
    return;
  }
  renderSymbolRuleEditor(type, selectedIndex);
}

function renderSensitiveRuleEditor() {
  const groups = state.config.sensitive.groups;
  const groupIndex = Math.max(0, Math.min(Number($("sensitiveGroupSelect")?.value || 0), groups.length - 1));
  const group = groups[groupIndex];
  const rules = asArray(group.rules);
  const ruleIndex = Math.max(0, Math.min(Number($("sensitiveRuleSelect")?.value || 0), Math.max(rules.length - 1, 0)));
  const rule = rules[ruleIndex] || { find: "", replace: "", enabled: true };
  const sensitiveAi = ensureSensitiveAiConfig();
  $("ruleManager").innerHTML = `
    <div class="notice">
      敏感词规则只有一个入口：开启 AI 处理时，可选择“整组一次发送”或“逐条并发发送”；关闭 AI 处理时，才按“查找内容 → 替换为”直接替换。
    </div>
    <div class="mode-panel">
      <div class="field-title">敏感词AI发送方式</div>
      ${sensitiveModeToggleHtml("rules")}
      <span id="sensitiveModeSummary" class="hint"></span>
    </div>
    <div class="control-grid two">
      ${checkboxField("sensitiveAiEnabled", "启用敏感词AI处理（只处理原文）", sensitiveAi.enabled)}
      ${inputField("sensitiveAiConcurrency", "逐条模式并发数", sensitiveAi.concurrency)}
      ${inputField("sensitiveAiMaxHits", "每任务最大命中数", sensitiveAi.max_hits_per_task)}
      ${inputField("sensitiveAiRetries", "AI修复重试次数", sensitiveAi.retries)}
      ${inputField("sensitiveAiContext", "命中句前后扩展字数", sensitiveAi.context_chars)}
      ${inputField("sensitiveAiTemperature", "AI修复温度", sensitiveAi.temperature)}
    </div>
    <label>
      逐条模式AI修复提示词
      <textarea id="sensitiveAiPrompt" class="small-area" spellcheck="false">${escapeHtml(sensitiveAi.prompt || "")}</textarea>
    </label>
    <div class="control-grid two">
      <label>
        敏感词组
        <select id="sensitiveGroupSelect">${groups.map((item, index) => `<option value="${index}" ${index === groupIndex ? "selected" : ""}>${escapeHtml(item.name || `词组${index + 1}`)}</option>`).join("")}</select>
      </label>
      ${inputField("sensitiveGroupName", "词组名称", group.name)}
      ${checkboxField("sensitiveGroupEnabled", "启用词组", group.enabled !== false)}
      ${checkboxField("sensitiveApplyOriginal", "处理原文", group.apply_to_original !== false)}
      ${checkboxField("sensitiveApplyAi", "处理AI文案", group.apply_to_ai !== false)}
    </div>
    <div class="actions">
      <button data-rule-action="add-sensitive-group">新增词组</button>
      <button data-rule-action="delete-sensitive-group" class="danger">删除词组</button>
    </div>
    <div class="manager-grid">
      <div>
        <label>规则列表</label>
        <select id="sensitiveRuleSelect" class="list-select" size="10">${rules.map((item, index) => `<option value="${index}" ${index === ruleIndex ? "selected" : ""}>${escapeHtml(item.find || `敏感词${index + 1}`)}${item.enabled === false ? "（停用）" : ""}</option>`).join("") || `<option value="">暂无规则</option>`}</select>
      </div>
      <div class="form-stack">
        ${inputField("sensitiveFind", "查找内容 / 敏感词", rule.find)}
        ${inputField("sensitiveReplace", sensitiveAi.enabled ? "替换为（AI开启时不生效）" : "替换为", rule.replace)}
        ${checkboxField("sensitiveRuleEnabled", "启用规则", rule.enabled !== false)}
        <div class="actions">
          <button data-rule-action="add-sensitive-rule">新增敏感词</button>
          <button data-rule-action="delete-sensitive-rule" class="danger">删除敏感词</button>
        </div>
      </div>
    </div>
    <label>
      批量添加敏感词
      <textarea id="sensitiveBulkText" class="large-area" spellcheck="false" placeholder="一行一个：敏感词 或 敏感词=>替换词。开启AI处理时只使用敏感词命中，替换词不会生效。"></textarea>
    </label>
    <div class="actions">
      <button data-rule-action="bulk-sensitive-rule">批量加入当前词组</button>
    </div>
  `;
  syncSensitiveModeControls();
}

function renderLayoutRuleEditor() {
  const cfg = state.config.app_config = state.config.app_config || {};
  const layoutCfg = cfg.layout = cfg.layout || {};
  const smart = layoutCfg.smart = { enabled: true, columns: 17, prefix_lines: 0, font: "微软雅黑", pair_fill: true, ...(layoutCfg.smart || {}) };
  const fonts = asArray(state.config.layout_fonts);
  const choices = (fonts.length ? fonts : [{ name: "微软雅黑", available: true }]).map((item) =>
    `<option value="${escapeHtml(item.name)}" ${item.name === smart.font ? "selected" : ""}>${escapeHtml(item.name)}${item.available === false ? "（服务器未安装，将回退）" : ""}</option>`
  ).join("");
  const prefix = Number(smart.prefix_lines || 0);
  $("ruleManager").innerHTML = `
    <div class="notice">先清理空行和行首缩进，再按所选字体、行宽及段首两字模拟阅读。只有出现标点单独占行时才尝试合并下一段，问题消失后停止；保存的文本不包含模拟缩进。</div>
    <div class="control-grid two">
      ${checkboxField("layoutApplyOriginal", "自动处理原文", layoutCfg.apply_to_original !== false)}
      ${checkboxField("layoutApplyAi", "自动处理全部AI文案", layoutCfg.apply_to_ai !== false)}
      ${checkboxField("layoutSmartEnabled", "启用智能合并与换行", smart.enabled !== false)}
      ${checkboxField("layoutPairFill", "必要时补齐对话符号", smart.pair_fill !== false)}
      <label>模拟字体<select id="layoutSmartFont">${choices}</select></label>
      <label>每行目标字宽<input id="layoutSmartColumns" type="number" min="6" max="80" value="${escapeHtml(smart.columns)}" /></label>
      <label>智能排版范围<select id="layoutSmartRange"><option value="all" ${prefix ? "" : "selected"}>全文</option><option value="prefix" ${prefix ? "selected" : ""}>清理后的前 N 行</option></select></label>
      <label>前 N 行<input id="layoutSmartLines" type="number" min="1" max="200000" value="${prefix || 20}" ${prefix ? "" : "disabled"} /></label>
      <label>模拟段首缩进<input value="2 字宽（不写入正文）" disabled /></label>
    </div>
    <div class="notice">敏感词与章节清洗是独立规则，启用后可能改变文字；排版本身不删改原有文字和标点。</div>
    <div class="control-grid two">
      ${checkboxField("layoutApplySensitive", "启用独立敏感词规则", layoutCfg.apply_sensitive !== false)}
      ${checkboxField("layoutApplyChapter", "启用独立章节清洗", layoutCfg.apply_chapter_cleanup !== false)}
    </div>
  `;
  $("layoutSmartRange").onchange = () => { $("layoutSmartLines").disabled = $("layoutSmartRange").value !== "prefix"; };
}

function renderChapterRuleEditor(type, selectedIndex = 0) {
  const chapter = state.config.knowledge.chapter_rules;
  const list = ruleList(type);
  const index = Math.max(0, Math.min(selectedIndex, Math.max(list.length - 1, 0)));
  const rule = list[index] || { find: "", replace: "", enabled: true };
  $("ruleManager").innerHTML = `
    <div class="control-grid two">
      ${checkboxField("chapterEnabled", "启用章节清洗", chapter.chapter_cleanup_enabled !== false)}
      ${checkboxField("chapterRemoveStandalone", "删除独立章节行", chapter.chapter_remove_standalone !== false)}
      ${checkboxField("chapterRemoveInline", "启用行内章节规则", Boolean(chapter.chapter_remove_inline))}
      ${inputField("chapterMaxN", "最大章节序号", chapter.chapter_max_n ?? 200)}
    </div>
    <div class="manager-grid">
      <div>
        <label>章节规则列表</label>
        ${renderRuleSelect(list, index)}
      </div>
      <div class="form-stack">
        ${textAreaField("ruleFind", "命中规则", rule.find)}
        ${textAreaField("ruleReplace", "替换为", rule.replace)}
        ${checkboxField("ruleEnabled", "启用规则", rule.enabled !== false)}
        <div class="actions">
          <button data-rule-action="add-generic-rule">新增规则</button>
          <button data-rule-action="delete-generic-rule" class="danger">删除规则</button>
        </div>
      </div>
    </div>
  `;
}

function renderSymbolRuleEditor(type, selectedIndex = 0) {
  const symbol = state.config.knowledge.symbol_rules;
  const list = ruleList(type);
  const index = Math.max(0, Math.min(selectedIndex, Math.max(list.length - 1, 0)));
  const rule = list[index] || { find: "", replace: "", enabled: true };
  const title = type === "pair_fill_rules" ? "成对补符号规则" : "字位符号规则";
  $("ruleManager").innerHTML = `
    ${type === "symbol_rules" ? `
      <div class="control-grid two">
        ${checkboxField("symbolTrimEnabled", "启用字位符号切分", Boolean(symbol.enable_symbol_trim))}
        ${checkboxField("symbolAllowAdjacent", "允许相邻位置命中", Boolean(symbol.symbol_trim_allow_adjacent))}
        ${inputField("symbolTrimPositions", "命中位置", symbol.symbol_trim_positions)}
      </div>
    ` : ""}
    <div class="manager-grid">
      <div>
        <label>${title}列表</label>
        ${renderRuleSelect(list, index)}
      </div>
      <div class="form-stack">
        ${textAreaField("ruleFind", type === "pair_fill_rules" ? "左符号" : "符号", rule.find)}
        ${textAreaField("ruleReplace", type === "pair_fill_rules" ? "右符号" : "替换为", rule.replace)}
        ${checkboxField("ruleEnabled", "启用规则", rule.enabled !== false)}
        <div class="actions">
          <button data-rule-action="add-generic-rule">新增规则</button>
          <button data-rule-action="delete-generic-rule" class="danger">删除规则</button>
        </div>
      </div>
    </div>
  `;
}

function captureCurrentRuleForm() {
  const type = $("ruleTypeSelect")?.value || "sensitive";
  ensureKnowledgeConfig();
  ensureSensitiveConfig();
  if (type === "sensitive") {
    const sensitiveAi = ensureSensitiveAiConfig();
    sensitiveAi.enabled = $("sensitiveAiEnabled").checked;
    sensitiveAi.group_hits = sensitiveAi.group_hits !== false;
    sensitiveAi.concurrency = numberValue("sensitiveAiConcurrency", 4);
    sensitiveAi.max_hits_per_task = numberValue("sensitiveAiMaxHits", 80);
    sensitiveAi.retries = numberValue("sensitiveAiRetries", 1);
    sensitiveAi.context_chars = numberValue("sensitiveAiContext", 12);
    sensitiveAi.temperature = numberValue("sensitiveAiTemperature", 0.2);
    sensitiveAi.prompt = $("sensitiveAiPrompt").value;
    const groupIndex = Number($("sensitiveGroupSelect")?.value || 0);
    const group = state.config.sensitive.groups[groupIndex];
    if (!group) return false;
    group.name = $("sensitiveGroupName").value.trim() || group.name || `词组${groupIndex + 1}`;
    group.enabled = $("sensitiveGroupEnabled").checked;
    group.apply_to_original = $("sensitiveApplyOriginal").checked;
    group.apply_to_ai = $("sensitiveApplyAi").checked;
    const ruleIndex = Number($("sensitiveRuleSelect")?.value || 0);
    if (group.rules[ruleIndex]) {
      group.rules[ruleIndex] = {
        ...group.rules[ruleIndex],
        find: $("sensitiveFind").value,
        replace: $("sensitiveReplace").value,
        enabled: $("sensitiveRuleEnabled").checked,
      };
    }
    return true;
  }
  if (type === "layout_rules") {
    const cfg = state.config.app_config = state.config.app_config || {};
    const layoutCfg = cfg.layout = cfg.layout || {};
    layoutCfg.apply_to_original = $("layoutApplyOriginal").checked;
    layoutCfg.apply_to_ai = $("layoutApplyAi").checked;
    layoutCfg.apply_sensitive = $("layoutApplySensitive").checked;
    layoutCfg.apply_chapter_cleanup = $("layoutApplyChapter").checked;
    layoutCfg.smart = {
      ...(layoutCfg.smart || {}),
      enabled: $("layoutSmartEnabled").checked,
      columns: Math.max(6, Math.min(80, numberValue("layoutSmartColumns", 17))),
      prefix_lines: $("layoutSmartRange").value === "prefix" ? Math.max(1, Math.min(200000, numberValue("layoutSmartLines", 20))) : 0,
      font: $("layoutSmartFont").value,
      virtual_indent: 2,
      pair_fill: $("layoutPairFill").checked,
    };
    return true;
  }
  if (type === "chapter_exact_rules" || type === "chapter_inline_rules") {
    const chapter = state.config.knowledge.chapter_rules;
    chapter.chapter_cleanup_enabled = $("chapterEnabled").checked;
    chapter.chapter_remove_standalone = $("chapterRemoveStandalone").checked;
    chapter.chapter_remove_inline = $("chapterRemoveInline").checked;
    chapter.chapter_max_n = Number($("chapterMaxN").value || 200);
  }
  if (type === "symbol_rules") {
    const symbol = state.config.knowledge.symbol_rules;
    symbol.enable_symbol_trim = $("symbolTrimEnabled").checked;
    symbol.symbol_trim_allow_adjacent = $("symbolAllowAdjacent").checked;
    symbol.symbol_trim_positions = $("symbolTrimPositions").value;
  }
  const list = ruleList(type);
  const index = Number($("ruleItemSelect")?.value || 0);
  if (list[index]) {
    list[index] = {
      ...list[index],
      find: $("ruleFind").value,
      replace: $("ruleReplace").value,
      enabled: $("ruleEnabled").checked,
    };
  }
  return true;
}

function saveRuleEditor(silent = false) {
  if (!captureCurrentRuleForm()) return;
  if (!silent) $("ruleEditorStatus").textContent = "规则已保存到页面，记得保存处理规则配置";
}

function handleRuleAction(action) {
  captureCurrentRuleForm();
  const type = $("ruleTypeSelect").value;
  if (action === "add-sensitive-group") {
    state.config.sensitive.groups.push({ name: "新词组", enabled: true, apply_to_original: true, apply_to_ai: true, rules: [] });
    renderSensitiveRuleEditor();
    return;
  }
  if (action === "delete-sensitive-group") {
    if (state.config.sensitive.groups.length <= 1) return;
    state.config.sensitive.groups.splice(Number($("sensitiveGroupSelect").value || 0), 1);
    renderSensitiveRuleEditor();
    return;
  }
  if (action === "add-sensitive-rule") {
    const group = state.config.sensitive.groups[Number($("sensitiveGroupSelect").value || 0)];
    group.rules.push({ find: "", replace: "", enabled: true });
    renderSensitiveRuleEditor();
    return;
  }
  if (action === "delete-sensitive-rule") {
    const group = state.config.sensitive.groups[Number($("sensitiveGroupSelect").value || 0)];
    group.rules.splice(Number($("sensitiveRuleSelect").value || 0), 1);
    renderSensitiveRuleEditor();
    return;
  }
  if (action === "bulk-sensitive-rule") {
    const group = state.config.sensitive.groups[Number($("sensitiveGroupSelect").value || 0)];
    const lines = $("sensitiveBulkText").value.split(/\n+/).map((line) => line.trim()).filter(Boolean);
    for (const line of lines) {
      const parts = line.split(/=>|=|→/);
      group.rules.push({ find: (parts[0] || "").trim(), replace: (parts[1] || "").trim(), enabled: true });
    }
    renderSensitiveRuleEditor();
    return;
  }
  if (action === "add-generic-rule") {
    const list = ruleList(type);
    list.push({ find: "", replace: "", enabled: true });
    renderRuleEditor(list.length - 1);
    return;
  }
  if (action === "delete-generic-rule") {
    const list = ruleList(type);
    list.splice(Number($("ruleItemSelect")?.value || 0), 1);
    renderRuleEditor(0);
  }
}

function currentRuleConfigForAi(type) {
  ensureKnowledgeConfig();
  ensureSensitiveConfig();
  if (type === "sensitive") {
    const group = state.config.sensitive.groups[Number($("sensitiveGroupSelect")?.value || 0)] || {};
    return { group_name: group.name || "", ai_fix: ensureSensitiveAiConfig(), rules: group.rules || [] };
  }
  if (type === "layout_rules") {
    return {
      layout: state.config.app_config?.layout || {},
      layout_rules: state.config.knowledge.layout_rules || {},
    };
  }
  if (type === "chapter_exact_rules" || type === "chapter_inline_rules") {
    return state.config.knowledge.chapter_rules || {};
  }
  return state.config.knowledge.symbol_rules || {};
}

async function suggestCurrentRuleWithAi() {
  const type = $("ruleTypeSelect").value || "sensitive";
  saveRuleEditor(true);
  $("ruleAiStatus").textContent = "AI生成中...";
  $("ruleAiResult").textContent = "正在分析样本文案...";
  try {
    const result = await api("/api/rules/ai-suggest", {
      method: "POST",
      body: JSON.stringify({
        rule_type: type,
        sample_text: $("ruleAiSample").value,
        goal: $("ruleAiGoal").value,
        current_config: currentRuleConfigForAi(type),
      }),
    });
    state.pendingRuleSuggestions = result.suggestions || null;
    renderRuleSuggestionResult();
    $("ruleAiStatus").textContent = "已生成，确认后加入规则";
  } catch (error) {
    state.pendingRuleSuggestions = null;
    $("ruleAiStatus").textContent = error.message;
    $("ruleAiResult").textContent = error.message;
  }
}

function renderRuleSuggestionResult() {
  const box = $("ruleAiResult");
  const suggestions = state.pendingRuleSuggestions;
  if (!box) return;
  if (!suggestions) {
    box.textContent = "AI生成后会显示待加入规则。";
    return;
  }
  const rows = [];
  for (const key of ["rules", "chapter_exact_rules", "chapter_inline_rules", "symbol_rules", "pair_fill_rules"]) {
    for (const item of asArray(suggestions[key])) {
      if (!item || typeof item !== "object") continue;
      rows.push(`<div class="suggestion-item"><b>${escapeHtml(key)}</b><span>${escapeHtml(item.find || "")}${item.replace ? ` → ${escapeHtml(item.replace)}` : ""}</span></div>`);
    }
  }
  if (suggestions.layout_rules || suggestions.layout) {
    rows.push(`<div class="suggestion-item"><b>排版参数</b><span>${escapeHtml(Object.keys(suggestions.layout_rules || {}).concat(Object.keys(suggestions.layout || {})).join("，") || "无")}</span></div>`);
  }
  box.innerHTML = rows.join("") || `<div class="suggestion-item"><b>没有生成可加入规则</b><span>可以调整样本文案或AI处理要求后重试。</span></div>`;
}

function appendRulesUnique(target, incoming) {
  const list = asArray(target);
  const seen = new Set(list.map((item) => `${item?.find || ""}=>${item?.replace || ""}`));
  for (const item of asArray(incoming)) {
    if (!item || typeof item !== "object" || !String(item.find || "").trim()) continue;
    const next = { find: String(item.find || "").trim(), replace: String(item.replace || ""), enabled: item.enabled !== false };
    const key = `${next.find}=>${next.replace}`;
    if (seen.has(key)) continue;
    list.push(next);
    seen.add(key);
  }
  return list;
}

function applyRuleSuggestions() {
  const suggestions = state.pendingRuleSuggestions;
  if (!suggestions) {
    $("ruleAiStatus").textContent = "还没有AI生成的规则";
    return;
  }
  const type = suggestions.rule_type || $("ruleTypeSelect").value || "sensitive";
  ensureKnowledgeConfig();
  ensureSensitiveConfig();
  if (type === "sensitive") {
    const group = state.config.sensitive.groups[Number($("sensitiveGroupSelect")?.value || 0)] || state.config.sensitive.groups[0];
    group.rules = appendRulesUnique(group.rules, suggestions.rules);
    $("ruleAiStatus").textContent = `已加入 ${asArray(suggestions.rules).length} 条敏感词规则`;
    renderSensitiveRuleEditor();
  } else if (type === "layout_rules") {
    state.config.knowledge.layout_rules = {
      ...(state.config.knowledge.layout_rules || {}),
      ...(suggestions.layout_rules || {}),
    };
    state.config.app_config = state.config.app_config || {};
    state.config.app_config.layout = {
      ...(state.config.app_config.layout || {}),
      ...(suggestions.layout || {}),
    };
    $("ruleAiStatus").textContent = "已应用排版参数";
    renderLayoutRuleEditor();
  } else if (type === "chapter_exact_rules" || type === "chapter_inline_rules") {
    const chapter = state.config.knowledge.chapter_rules;
    chapter.chapter_exact_rules = appendRulesUnique(chapter.chapter_exact_rules, suggestions.chapter_exact_rules);
    chapter.chapter_inline_rules = appendRulesUnique(chapter.chapter_inline_rules, suggestions.chapter_inline_rules);
    if (suggestions.settings && typeof suggestions.settings === "object") {
      Object.assign(chapter, suggestions.settings);
    }
    renderRuleEditor(0);
    $("ruleAiStatus").textContent = "已加入章节清洗规则";
  } else if (type === "symbol_rules") {
    const symbol = state.config.knowledge.symbol_rules;
    symbol.symbol_rules = appendRulesUnique(symbol.symbol_rules, suggestions.symbol_rules);
    if (suggestions.settings && typeof suggestions.settings === "object") {
      Object.assign(symbol, suggestions.settings);
    }
    renderRuleEditor(0);
    $("ruleAiStatus").textContent = "已加入字位符号规则";
  } else if (type === "pair_fill_rules") {
    const symbol = state.config.knowledge.symbol_rules;
    symbol.pair_fill_rules = appendRulesUnique(symbol.pair_fill_rules, suggestions.pair_fill_rules);
    renderRuleEditor(0);
    $("ruleAiStatus").textContent = "已加入成对补符号规则";
  }
  state.pendingRuleSuggestions = null;
  if ($("ruleAiResult")) $("ruleAiResult").textContent = "已加入对应规则，记得保存处理规则配置。";
}

function renderRewriteTemplateOptions(selectedId = "") {
  const select = $("rewriteTemplateSelect");
  const profiles = state.config?.knowledge?.rewrite_templates?.profiles || [];
  const options = profiles
    .filter((item) => item && item.enabled !== false)
    .map((item) => ({ id: item.id || "", name: item.name || item.id || "" }));
  select.innerHTML = `<option value="">自动选择</option>`;
  for (const item of options) {
    const option = document.createElement("option");
    option.value = item.id || "";
    option.textContent = item.name || item.id || "";
    select.appendChild(option);
  }
  select.value = selectedId || "";
}

function renderKnowledgeSummary(summary) {
  const box = $("knowledgeSummary");
  if (!box) return;
  const items = [
    ["开头词", summary.opening_phrases || 0],
    ["适用风格", summary.opening_styles || summary.opening_categories || 0],
    ["改文模板", summary.rewrite_profiles || 0],
    ["临时指令", summary.temporary_instructions || 0],
    ["高仿提示词", summary.high_imitation_prompts || 0],
    ["高仿参考", summary.high_imitation_references || 0],
    ["敏感词", summary.sensitive_rules || 0],
    ["字位符号", summary.symbol_rules || 0],
    ["成对补符号", summary.pair_fill_rules || 0],
    ["章节整行", summary.chapter_exact_rules || 0],
    ["章节开头", summary.chapter_inline_rules || 0],
  ];
  box.innerHTML = items.map(([label, value]) => `
    <div class="knowledge-pill">
      <b>${escapeHtml(label)}</b>
      <span>${escapeHtml(value)}</span>
    </div>
  `).join("");
}

function renderAiConfig(appCfg) {
  ensureSensitiveAiConfig();
  applyAiSettingsToForm(appCfg.ai || {});
  const mount = $("sensitiveModeConfigMount");
  if (mount) {
    mount.innerHTML = sensitiveModeToggleHtml("config");
    syncSensitiveModeControls();
  }
}

function renderPresetControls(appCfg) {
  const presets = appCfg.ai_presets || [];
  const presetSelect = $("presetSelect");
  presetSelect.innerHTML = "";
  if (!presets.length) {
    presetSelect.innerHTML = `<option value="">暂无预设</option>`;
  } else {
    for (const preset of presets) {
      const option = document.createElement("option");
      option.value = preset.id;
      option.textContent = `${preset.name || preset.id} (${preset.model || "未填模型"})`;
      presetSelect.appendChild(option);
    }
  }

  const assignmentOptions = presetOptions();
  renderOptions($("classifierSelect"), assignmentOptions);
  renderOptions($("rewriteSelect"), assignmentOptions);
  if ($("sensitiveFixSelect")) renderOptions($("sensitiveFixSelect"), assignmentOptions);
  const assignments = appCfg.ai_assignments || {};
  $("classifierSelect").value = assignments.classifier || "__current__";
  $("rewriteSelect").value = assignments.rewrite || "__current__";
  if ($("sensitiveFixSelect")) $("sensitiveFixSelect").value = assignments.sensitive_fix || "__current__";
}

function applyAiSettingsToForm(settings) {
  $("aiBaseUrl").value = settings.base_url || "";
  $("aiApiKey").value = settings.api_key || "";
  $("aiModel").value = settings.model || "";
  $("aiTimeout").value = settings.timeout_seconds || 180;
  $("aiConcurrency").value = settings.max_concurrency || 6;
  $("aiRetries").value = settings.retry_times ?? 2;
  $("aiStream").checked = Boolean(settings.stream);
  $("aiJsonMode").checked = Boolean(settings.json_mode);
  $("aiMaxTokens").value = settings.max_tokens || 1200;
  $("aiTemperature").value = settings.temperature ?? 0.45;
  $("aiTopP").value = settings.top_p ?? 0.9;
  $("aiPresence").value = settings.presence_penalty ?? 0;
  $("aiFrequency").value = settings.frequency_penalty ?? 0;
  $("aiEnableThinking").checked = Boolean(settings.enable_thinking);
  $("aiDisableThinking").checked = Boolean(settings.disable_thinking);
  $("aiForceSerial").checked = Boolean(settings.force_serial_batch);
  $("aiExtraJson").value = settings.extra_body_json || "";
}

function readAiSettingsFromForm() {
  return {
    base_url: $("aiBaseUrl").value.trim(),
    api_key: $("aiApiKey").value.trim(),
    model: $("aiModel").value.trim(),
    timeout_seconds: numberValue("aiTimeout", 180),
    max_concurrency: numberValue("aiConcurrency", 6),
    retry_times: numberValue("aiRetries", 2),
    stream: $("aiStream").checked,
    json_mode: $("aiJsonMode").checked,
    max_tokens: numberValue("aiMaxTokens", 1200),
    temperature: numberValue("aiTemperature", 0.45),
    top_p: numberValue("aiTopP", 0.9),
    presence_penalty: numberValue("aiPresence", 0),
    frequency_penalty: numberValue("aiFrequency", 0),
    enable_thinking: $("aiEnableThinking").checked,
    disable_thinking: $("aiDisableThinking").checked,
    force_serial_batch: $("aiForceSerial").checked,
    extra_body_json: $("aiExtraJson").value.trim(),
  };
}

function updatePlatformHint() {
  const id = $("platformSelect").value;
  const found = (state.config?.platforms || []).find((item) => String(item.id) === String(id));
  $("platformHint").textContent = found ? `平台ID：${found.id}` : "";
}

function renderWebSubmitConfig(settings = {}) {
  if (!$("webBaseUrl")) return;
  const cfg = ensureWebSubmitConfig();
  Object.assign(cfg, settings || {});
  $("webBaseUrl").value = cfg.base_url || "";
  $("webUsername").value = cfg.username || "";
  $("webPassword").value = "";
  $("webBrowserMode").value = cfg.browser_mode || "headless";
  $("webPythonPath").value = cfg.python_path || "";
  $("webBrowserPath").value = cfg.browser_executable_path || "";
  $("webWorkers").value = cfg.parallel_upload_workers || 1;
  $("webRetries").value = cfg.retries ?? 1;
  $("webMinFileSize").value = cfg.min_file_size ?? 3072;
  $("webEnabled").checked = cfg.enabled !== false;
  $("webSkipSubmitted").checked = cfg.skip_submitted !== false;

  const profiles = asArray(cfg.upload_profiles).filter((item) => item && typeof item === "object");
  $("webProfileSelect").innerHTML = webProfileOptionsHtml(profiles, cfg.selected_profile, false);
  if (cfg.selected_profile && profiles.some((item) => webProfileName(item) === String(cfg.selected_profile))) {
    $("webProfileSelect").value = cfg.selected_profile;
  }
  renderWebProfileBindings(cfg, profiles);

  const versionSet = new Set(asArray(cfg.submit_versions).map((item) => String(item || "").toLowerCase()));
  document.querySelectorAll(".web-version").forEach((input) => {
    input.checked = versionSet.has(String(input.value || "").toLowerCase());
  });
  if (!document.querySelector(".web-version:checked")) {
    const ai1 = document.querySelector('.web-version[value="ai1"]');
    if (ai1) ai1.checked = true;
  }
  $("webProfileCount").textContent = String(profiles.length);
  $("webStyleCount").textContent = String(asArray(cfg.style_catalog).length);
  $("webPasswordState").textContent = cfg.password_masked ? "已保存" : "未保存";
}

function webSubmitVersionsFromForm() {
  const versions = [...document.querySelectorAll(".web-version:checked")]
    .map((input) => String(input.value || "").trim())
    .filter(Boolean);
  return versions.length ? versions : ["ai1"];
}

function syncFormToWebSubmitConfig() {
  const cfg = clone(ensureWebSubmitConfig());
  cfg.enabled = $("webEnabled").checked;
  cfg.base_url = $("webBaseUrl").value.trim() || "http://two.121w.com/tttadmin/booklist.php";
  cfg.username = $("webUsername").value.trim();
  cfg.password = $("webPassword").value.trim();
  cfg.python_path = $("webPythonPath").value.trim();
  cfg.browser_executable_path = $("webBrowserPath").value.trim();
  cfg.browser_mode = $("webBrowserMode").value || "headless";
  cfg.browser_background = cfg.browser_mode !== "visible";
  cfg.parallel_upload_workers = numberValue("webWorkers", 1);
  cfg.retries = numberValue("webRetries", 1);
  cfg.min_file_size = numberValue("webMinFileSize", 3072);
  cfg.skip_submitted = $("webSkipSubmitted").checked;
  cfg.selected_profile = $("webProfileSelect").value || "";
  cfg.submit_versions = webSubmitVersionsFromForm();
  cfg.profile_bindings = webProfileBindingsFromForm();
  return cfg;
}

function setSiteSubmitStatus(text) {
  if ($("siteSubmitStatus")) $("siteSubmitStatus").textContent = text || "";
}

async function saveWebSubmitConfig(silent = false) {
  if (!silent) setSiteSubmitStatus("网站提交配置保存中...");
  try {
    const result = await api("/api/web-submit/config", {
      method: "POST",
      body: JSON.stringify({ settings: syncFormToWebSubmitConfig() }),
    });
    state.config.web_submit = result.settings || state.config.web_submit;
    renderWebSubmitConfig(state.config.web_submit);
    if (result.tasks) await loadTasks({ force: true });
    if (!silent) setSiteSubmitStatus("网站提交配置已保存");
    return result;
  } catch (error) {
    if (!silent) setSiteSubmitStatus(error.message);
    if (silent) throw error;
    return null;
  }
}

async function syncWebSubmit(kind) {
  const label = kind === "styles" ? "风格类型" : "网站配置档";
  setSiteSubmitStatus(`正在同步${label}...`);
  try {
    await saveWebSubmitConfig(true);
    const result = await api(kind === "styles" ? "/api/web-submit/sync-styles" : "/api/web-submit/sync-configs", {
      method: "POST",
      body: "{}",
    });
    state.config.web_submit = result.settings || state.config.web_submit;
    if (result.styles) state.config.styles = result.styles;
    renderWebSubmitConfig(state.config.web_submit);
    const styleText = result.style_sync
      ? `，AI风格 ${result.style_sync.new_count || 0} 个，新增 ${result.style_sync.added?.length || 0}，删除 ${result.style_sync.removed?.length || 0}`
      : "";
    setSiteSubmitStatus(`已同步${label}${styleText}`);
    renderWebSubmitGroups(result);
  } catch (error) {
    setSiteSubmitStatus(error.message);
  }
}

async function checkWebEnvironment() {
  setSiteSubmitStatus("正在检查内置运行环境...");
  try {
    await saveWebSubmitConfig(true);
    const result = await api("/api/web-submit/environment");
    const rows = asArray(result.checks).map((item) => `
      <div class="site-skipped-row">
        <code>${escapeHtml(item.ok ? "正常" : "异常")}</code>
        <span>${escapeHtml(item.name || "")}</span>
        <span>${escapeHtml(item.detail || "")}</span>
      </div>
    `).join("");
    $("siteSubmitGroups").innerHTML = `
      <div class="site-group-card">
        <div class="site-group-head"><b>环境自检</b><span class="${result.ok ? "status-ok" : "status-error"}">${result.ok ? "通过" : "存在问题"}</span></div>
        <div class="site-skipped-list">${rows}</div>
      </div>
    `;
    setSiteSubmitStatus(result.ok ? "环境自检通过" : "环境自检发现问题");
  } catch (error) {
    setSiteSubmitStatus(error.message);
  }
}

async function testVisibleWebFlow() {
  setSiteSubmitStatus("正在启动有头浏览器测试网站流程...");
  try {
    await saveWebSubmitConfig(true);
    const result = await api("/api/web-submit/test-visible", {
      method: "POST",
      body: JSON.stringify(webSubmitRequestPayload(state.selectedIds.size ? "selected" : "all", true)),
    });
    const checks = result.result?.checks || {};
    const checkRows = Object.keys(checks).map((key) => `
      <div class="site-skipped-row">
        <code>${escapeHtml(key)}</code>
        <span>${escapeHtml(String(checks[key]))}</span>
      </div>
    `).join("");
    $("siteSubmitGroups").innerHTML = `
      <div class="site-group-card">
        <div class="site-group-head"><b>有头测试网站流程</b><span class="${result.ok ? "status-ok" : "status-error"}">${result.ok ? "完成" : "失败"}</span></div>
        <div class="site-skipped-list">${checkRows || "暂无检查项"}</div>
        <pre class="site-output">${escapeHtml(asArray(result.output).join("\n"))}</pre>
      </div>
    `;
    setSiteSubmitStatus(result.ok ? "有头测试完成，未上传文件" : "有头测试失败");
  } catch (error) {
    setSiteSubmitStatus(error.message);
  }
}

function clearWebPreview() {
  if ($("siteSubmitGroups")) $("siteSubmitGroups").innerHTML = "";
  setSiteSubmitStatus("预览已隐藏，不影响任务和提交记录");
}

function webSubmitRequestPayload(mode, force = false) {
  const ids = mode === "selected" ? selectedTaskIds() : [];
  return {
    mode,
    ids,
    versions: webSubmitVersionsFromForm(),
    force,
    grouped: true,
  };
}

async function previewWebSubmit(mode) {
  if (mode === "selected" && !selectedTaskIds().length) {
    setSiteSubmitStatus("先选择任务");
    return;
  }
  setSiteSubmitStatus("正在预览网站提交分组...");
  try {
    await saveWebSubmitConfig(true);
    const result = await api("/api/web-submit/preview", {
      method: "POST",
      body: JSON.stringify(webSubmitRequestPayload(mode, false)),
    });
    renderWebSubmitGroups(result);
    setSiteSubmitStatus(`预览完成：${result.groups?.length || 0} 个提交组，跳过 ${result.skipped?.length || 0} 条`);
  } catch (error) {
    setSiteSubmitStatus(error.message);
  }
}

async function submitWebSubmit(mode) {
  if (mode === "selected" && !selectedTaskIds().length) {
    setSiteSubmitStatus("先选择任务");
    return;
  }
  const label = mode === "all" ? "全部任务" : (mode === "failed" ? "提交失败任务" : `${selectedTaskIds().length} 个选中任务`);
  if (!confirm(`确认提交${label}到网站？系统会按平台、男女频、风格类型自动分组上传。`)) return;
  setSiteSubmitStatus(`正在提交${label}...`);
  try {
    await saveWebSubmitConfig(true);
    const result = await api("/api/web-submit/submit", {
      method: "POST",
      body: JSON.stringify(webSubmitRequestPayload(mode, false)),
    });
    renderWebSubmitGroups(result);
    await loadTasks({ force: true });
    const waiting = asArray(result.skipped).filter((item) => item.reason === "schedule_not_due").length;
    setSiteSubmitStatus(`提交完成：成功组 ${result.success_groups || 0}，失败组 ${result.failed_groups || 0}${waiting ? `，定时未到 ${waiting} 本` : ""}`);
  } catch (error) {
    setSiteSubmitStatus(error.message);
    await loadTasks({ force: true });
  }
}

function siteSubmitText(task) {
  if (task.original_too_short || task.ai_status === "skipped_short_original") return `跳过：原文不足${task.original_min_chars || 2000}`;
  const done = asArray(task.site_submit_done_versions);
  const failedRaw = asArray(task.site_submit_failed_versions);
  const partial = asArray(task.site_submit_partial_versions);
  const counts = task.site_submit_counts || {};
  const parts = [];
  if (partial.length) {
    parts.push(`部分接收：${partial.map((version) => {
      const count = counts[version] || {};
      const accepted = count.success_count ?? "?";
      const requested = count.requested_count ?? "?";
      return `${version} ${accepted}/${requested}`;
    }).join(",")}`);
  }
  const failed = failedRaw.filter((version) => !partial.includes(version));
  const extraDone = asArray(task.site_submit_extra_done_versions);
  const waitingGenerate = asArray(task.site_submit_waiting_generate_versions);
  const pending = asArray(task.site_submit_pending_versions || task.site_submit_missing_versions);
  const expected = asArray(task.site_submit_expected_versions);
  const accounted = new Set([...done, ...failed, ...waitingGenerate, ...pending]);
  const unknown = task.site_submit_status === "unknown"
    ? expected.filter((version) => !accounted.has(version))
    : [];
  if (task.site_submit_status === "skipped_short_original") return `跳过：原文不足${task.original_min_chars || 2000}`;
  if (failed.length) parts.push(`失败：${failed.join(",")}`);
  if (done.length) parts.push(`已确认：${done.join(",")}`);
  if (extraDone.length) parts.push(`额外已确认：${extraDone.join(",")}`);
  if (unknown.length) parts.push(`待远端核验：${unknown.join(",")}`);
  else if (task.site_submit_status === "unknown") parts.push("待远端核验");
  if (waitingGenerate.length) parts.push(`待生成：${waitingGenerate.join(",")}`);
  if (pending.length) parts.push(`待提交：${pending.join(",")}`);
  if (parts.length) return parts.join("；");
  if (task.site_submit_status) return task.site_submit_status;
  return "未提交";
}

function groupCardHtml(group) {
  const summary = group.summary || {};
  const items = asArray(group.items);
  const status = group.status || "";
  const requestedCount = Number(group.requested_count ?? items.length ?? group.count ?? 0);
  const receivedCount = group.success_count === null || group.success_count === undefined
    ? (status === "submitted" ? requestedCount : null)
    : Number(group.success_count);
  const chunkLabel = `${group.chunk_index || 1}/${group.chunk_count || 1}`;
  const itemRows = items.slice(0, 24).map((item) => `
    <div class="site-file-row">
      <code>${escapeHtml(item.id || "")}</code>
      <span>${escapeHtml(item.version || group.version || "")}</span>
      <span>${escapeHtml(item.size ? `${item.size}字节` : "")}</span>
    </div>
  `).join("");
  return `
    <div class="site-group-card">
      <div class="site-group-head">
        <b>${escapeHtml(group.group_id || "提交组")}</b>
        <span class="${statusClass(status)}">${escapeHtml(status || "待提交")}</span>
      </div>
      <div class="meta-grid compact">
        ${metaItem("平台", `${summary.platform_name || ""} ${summary.platform_id || ""}`)}
        ${metaItem("男女频", `${summary.gender || ""} ${summary.gender_value || ""}`)}
        ${metaItem("风格", `${summary.style || ""} ${summary.style_value || ""}`)}
        ${metaItem("版本", group.version || summary.version || "")}
        ${metaItem("配置档", summary.profile_name || group.profile?.name || "")}
        ${metaItem("任务数", String(requestedCount))}
        ${metaItem("接收数", receivedCount === null ? "待确认" : `${receivedCount}/${requestedCount}`)}
        ${metaItem("分片", chunkLabel)}
        ${metaItem("时长", summary.duration || "")}
        ${metaItem("错误", group.error || "")}
      </div>
      <div class="site-file-list">${itemRows || "暂无文件"}</div>
      ${group.helper_output ? `<pre class="site-output">${escapeHtml(asArray(group.helper_output).join("\n"))}</pre>` : ""}
    </div>
  `;
}

function renderWebSubmitGroups(data = {}) {
  if (!$("siteSubmitGroups")) return;
  const groups = asArray(data.groups || data.results);
  const skipped = asArray(data.skipped);
  const skippedRows = skipped.slice(0, 80).map((item) => `
    <div class="site-skipped-row">
      <code>${escapeHtml(item.id || "")}</code>
      <span>${escapeHtml(item.version || "")}</span>
      <span>${escapeHtml(item.status || "")}</span>
      <span>${escapeHtml(item.error || "")}</span>
    </div>
  `).join("");
  $("siteSubmitGroups").innerHTML = `
    ${groups.map(groupCardHtml).join("") || `<div class="detail-empty small">暂无可提交分组。请先选择任务、确认AI文案文件和网站风格映射。</div>`}
    ${skippedRows ? `
      <div class="site-group-card">
        <div class="site-group-head"><b>跳过/待配置</b><span>${escapeHtml(String(skipped.length))} 条</span></div>
        <div class="site-skipped-list">${skippedRows}</div>
      </div>
    ` : ""}
  `;
}

function statusClass(value) {
  const text = String(value || "");
  if (text.includes("failed") || text.includes("失败")) return "status-error";
  if (text.includes("waiting") || text.includes("unknown") || text.includes("等待") || text.includes("待") || text.includes("核验") || text.includes("排队") || text.includes("处理中") || text.includes("partial") || text.includes("submitting") || text.includes("dry_run")) return "status-warn";
  if (text.includes("done") || text.includes("完成") || text.includes("classified") || text.includes("submitted") || text.includes("已提交")) return "status-ok";
  return "";
}

function taskIsProblem(task) {
  const text = [
    task.status,
    task.original_status,
    task.ai_status,
    task.classify_status,
    task.error,
  ].filter(Boolean).join(" ").toLowerCase();
  return text.includes("failed") || text.includes("失败") || text.includes("waiting") || text.includes("等待") || text.includes("unknown") || text.includes("核验") || text.includes("partial");
}

function classifyStatusText(task) {
  const status = String(task.classify_status || "").trim();
  if (status === "waiting_bookinfo") return "待抓取书籍信息";
  if (status === "waiting_ai_service" && String(task.error || "").includes("AI 返回异常")) return "AI异常立即重试中";
  if (status === "waiting_ai_service") return "AI待人工重试";
  if (status === "waiting_ai_config") return "等待AI配置";
  if (status === "classified") return "classified";
  if (status === "failed") return "failed";
  return status || task.classifier_model || "";
}

function updateSelectedCount() {
  const count = state.selectedIds.size;
  $("selectedCount").textContent = `已选 ${count} 个`;
  const allBox = $("selectAllTasks");
  if (allBox) {
    allBox.checked = Boolean(state.tasks.length) && state.tasks.every((task) => state.selectedIds.has(String(task.id || "")));
    allBox.indeterminate = count > 0 && !allBox.checked;
  }
}

function originalStatusText(task) {
  if (task.original_too_short || task.original_status === "too_short" || task.original_status === "skipped_short_original") {
    const chars = task.original_raw_chars || task.original_chars || 0;
    return `raw已抓 ${chars}字 / 已跳过`;
  }
  if (task.original_status === "waiting_fetch_retry") {
    return task.original_fetch_next_retry_at
      ? `抓取失败 / 下次 ${task.original_fetch_next_retry_at}`
      : "抓取失败 / 等待下次抓取";
  }
  if (task.original_status === "done") return `${task.original_chars || 0}字`;
  if (task.original_status === "waiting_sensitive_ai") {
    return `等待敏感词AI${task.original_raw_chars ? ` / raw ${task.original_raw_chars}字` : ""}`;
  }
  if (task.original_status === "process_failed") {
    return `raw已抓${task.original_raw_chars ? ` ${task.original_raw_chars}字` : ""} / 规则失败`;
  }
  if (task.original_raw_status === "done" && String(task.original_status || "").includes("failed")) {
    return `raw已抓${task.original_raw_chars ? ` ${task.original_raw_chars}字` : ""} / 规则失败`;
  }
  if (task.original_raw_status === "done") {
    return `raw已抓${task.original_raw_chars ? ` ${task.original_raw_chars}字` : ""} / 待处理`;
  }
  return task.original_status || "未抓取";
}

function classifyDisplayText(task, field) {
  const value = String(task[field] || "").trim();
  if (value) return value;
  const status = String(task.classify_status || "");
  if (status === "waiting_bookinfo") return "待抓取";
  if (status === "waiting_ai_service" && String(task.error || "").includes("AI 返回异常")) return "待判断（立即重试中）";
  if (status === "waiting_ai_service") return "待判断（可立即重试）";
  if (status.includes("waiting") || status.includes("failed") || status.includes("待")) return "待判断";
  return "";
}

function aiStatusText(task) {
  const expected = Number(task.ai_expected_count || task.ai_count || 1);
  const ready = Number(task.ai_ready_count ?? asArray(task.ai_files).filter((item) => Number(item.chars || 0) > 0).length);
  const status = String(task.ai_status || "").trim();
  const error = String(task.error || "");
  if (task.original_too_short || status === "skipped_short_original") return `跳过：原文不足${task.original_min_chars || 2000}`;
  if (status === "done") return expected > 1 ? `done ${ready}/${expected}` : "done";
  if (status === "waiting_ai_service" && error.includes("AI 返回异常")) return `AI异常立即重试中 ${ready}/${expected}`;
  if (status === "waiting_ai_service") return `AI待人工重试 ${ready}/${expected}`;
  if (status === "waiting_generate") return `待生成 ${ready}/${expected}`;
  if (status === "waiting_ai_config") return `等待AI配置 ${ready}/${expected}`;
  if (status === "partial" && error.includes("AI 返回异常")) return `立即自动补齐 ${ready}/${expected}`;
  if (status === "partial") return `待补齐 ${ready}/${expected}`;
  if (status) return `${status} ${ready}/${expected}`;
  return `${ready}/${expected}`;
}

function pendingQueueText(task, prefix) {
  const aiStatus = String(task.ai_status || "").trim();
  if (task.original_too_short || aiStatus === "skipped_short_original" || task.site_submit_status === "skipped_short_original") return "";
  if (task.classify_status === "waiting_bookinfo") return `${prefix}：待抓取书籍信息`;
  if (task.original_status === "waiting_fetch") return `${prefix}：待抓原文`;
  if (aiStatus === "waiting_original") return `${prefix}：等原文`;
  if (aiStatus === "waiting_ai_config") return `${prefix}：等待AI配置`;
  if (aiStatus === "waiting_ai_service" && String(task.error || "").includes("AI 返回异常")) return `${prefix}：AI异常，立即自动重试`;
  if (aiStatus === "waiting_ai_service") return `${prefix}：可选中立即重试AI`;
  if (aiStatus === "partial" && String(task.error || "").includes("AI 返回异常")) return `${prefix}：立即自动补齐AI`;
  if (aiStatus === "waiting_generate" || aiStatus === "partial" || asArray(task.ai_missing_versions).length) {
    return `${prefix}：待生成AI`;
  }
  if (asArray(task.site_submit_waiting_generate_versions).length) return `${prefix}：待生成AI`;
  if (asArray(task.site_submit_pending_versions || task.site_submit_missing_versions).length) return `${prefix}：待提交`;
  return "";
}

function queueStatusText(task) {
  const queue = String(task.queue_status || "").trim();
  if (queue === "scheduled_waiting") {
    if (task.stored_queue_status === "done") return `定时未到（已有处理结果）：${task.scheduled_execute_at || ""}`;
    return task.scheduled_execute_at ? `定时待执行：${task.scheduled_execute_at}` : "定时待执行";
  }
  if (queue === "manual_pending" || queue === "scheduled_cancelled") {
    return "待处理";
  }
  if (queue === "unknown" || String(task.site_submit_status || "") === "unknown") {
    return "待远端核验";
  }
  if (queue === "fetch_retry_waiting" || String(task.original_status || "") === "waiting_fetch_retry") {
    return task.original_fetch_next_retry_at
      ? `等待下次抓取：${task.original_fetch_next_retry_at}`
      : "等待下次抓取";
  }
  if (task.original_too_short || String(task.ai_status || "") === "skipped_short_original" || String(task.site_submit_status || "") === "skipped_short_original") {
    return "已跳过";
  }
  if (
    queue === "failed" ||
    String(task.ai_status || "") === "failed" ||
    String(task.classify_status || "") === "failed" ||
    String(task.original_status || "").includes("failed") ||
    String(task.site_submit_status || "") === "failed" ||
    asArray(task.site_submit_failed_versions).length
  ) {
    return "失败";
  }
  if (queue === "processing") {
    return pendingQueueText(task, "处理中") || "处理中";
  }
  if (queue === "pending") {
    return pendingQueueText(task, "排队中") || "排队中";
  }
  const pendingText = pendingQueueText(task, "待处理");
  if (pendingText) return pendingText;
  if (queue === "done") return "完成";
  return task.status || queue || "";
}

function sensitiveStrategyText(strategy, mode) {
  return ({
    group: "整组一次发送",
    single: "逐条并发发送",
    local: "本地直接替换",
  }[strategy] || (mode === "replace" ? "本地直接替换" : ""));
}

function sensitiveStatusText(status) {
  if (status === "waiting_ai_service") return "AI待人工重试";
  if (status === "waiting_ai_config") return "等待AI配置";
  return status || "";
}

function tasksRenderDigest(tasks) {
  const selected = [...state.selectedIds].sort().join(",");
  const rows = (tasks || []).map((task) => [
    task.id,
    task.updated_at,
    task.status,
    task.queue_status,
    task.original_status,
    task.original_chars,
    task.original_raw_status,
    task.original_raw_chars,
    task.ai_status,
    task.ai_ready_count,
    task.ai_expected_count,
    asArray(task.ai_missing_versions).join(","),
    task.classify_status,
    task.queue_source,
    task.source_display,
    task.style,
    task.gender,
    task.pushed_at,
    task.scheduled_execute_at,
    task.first_processing_started_at,
    task.site_submit_status,
    asArray(task.site_submit_done_versions).join(","),
    asArray(task.site_submit_failed_versions).join(","),
    asArray(task.site_submit_pending_versions).join(","),
    asArray(task.site_submit_waiting_generate_versions).join(","),
    asArray(task.site_submit_expected_versions).join(","),
  ].map((value) => String(value ?? "")).join("\u001f")).join("\u001e");
  return `${rows}\u001d${selected}`;
}

function taskBookNameText(task) {
  const name = String(task.book_name || "").trim();
  if (name) return name;
  if (task.queue_source === BOOKID_FETCH_SOURCE || task.parse_mode === BOOKID_PARSE_MODE) return "待抓取书名";
  return "";
}

function taskSourceText(task) {
  if (task.source_display) return task.source_display;
  if (task.queue_source === BOOKID_FETCH_SOURCE || task.parse_mode === BOOKID_PARSE_MODE) return "书城ID接口";
  if (task.queue_source === "workbench_push" || task.parse_mode === "workbench_push") return "最终版推送";
  return task.parse_mode || task.queue_source || "";
}

function renderTasks(tasks, options = {}) {
  state.tasks = tasks || [];
  const visibleIds = new Set(state.tasks.map((task) => String(task.id || "")));
  state.selectedIds = new Set([...state.selectedIds].filter((id) => visibleIds.has(id)));
  const body = $("tasksBody");
  const digest = tasksRenderDigest(state.tasks);
  if (!options.force && state.tasksRenderDigest === digest && body.children.length) {
    updateSelectedCount();
    return;
  }
  state.tasksRenderDigest = digest;
  if (!state.tasks.length) {
    body.innerHTML = `<tr><td colspan="14">暂无任务</td></tr>`;
    updateSelectedCount();
    return;
  }
  const fragment = document.createDocumentFragment();
  for (const task of state.tasks) {
    const id = String(task.id || "");
    const displayId = String(task.display_book_id || task.source_book_id || task.book_id || id);
    const tr = document.createElement("tr");
    const originalText = originalStatusText(task);
    const styleText = classifyDisplayText(task, "style");
    const genderText = classifyDisplayText(task, "gender");
    const classifyText = classifyStatusText(task);
    const aiText = aiStatusText(task);
    const siteText = siteSubmitText(task);
    const queueText = queueStatusText(task);
    const bookName = taskBookNameText(task);
    const sourceText = taskSourceText(task);
    tr.innerHTML = `
      <td><input class="task-check" type="checkbox" data-id="${escapeHtml(id)}" ${state.selectedIds.has(id) ? "checked" : ""} /></td>
      <td class="id-cell">${escapeHtml(displayId)}</td>
      <td>${escapeHtml(bookName)}</td>
      <td>${escapeHtml(task.platform_name || "")}</td>
      <td>${escapeHtml(sourceText)}</td>
      <td>${escapeHtml(task.pushed_at || "")}${task.scheduled_execute_at ? `<div>预约：${escapeHtml(task.scheduled_execute_at)}</div><div>开始：${escapeHtml(task.first_processing_started_at || task.queue_started_at || "暂无记录")}</div>` : ""}</td>
      <td class="${statusClass(styleText)}">${escapeHtml(styleText)}</td>
      <td class="${statusClass(genderText)}">${escapeHtml(genderText)}</td>
      <td class="${statusClass(task.classify_status)}">${escapeHtml(classifyText)}</td>
      <td class="${statusClass(task.original_status)}">${escapeHtml(originalText)}</td>
      <td class="${statusClass(task.ai_status)}">${escapeHtml(aiText)}</td>
      <td class="${statusClass(siteText)}">${escapeHtml(siteText)}</td>
      <td class="${statusClass(queueText || task.status)}">${escapeHtml(queueText || "")}</td>
      <td class="task-actions">
        <button data-action="detail" data-id="${escapeHtml(id)}">查看</button>
        <button data-action="fetch" data-id="${escapeHtml(id)}">抓原文</button>
        <button data-action="ai" data-id="${escapeHtml(id)}">生成AI</button>
        <button data-action="sensitive" data-id="${escapeHtml(id)}">敏感日志 ${escapeHtml(task.sensitive_hit_count || 0)}/${escapeHtml(task.sensitive_fixed_count || 0)}/${escapeHtml(task.sensitive_failed_count || 0)}</button>
        <button data-action="siteLog" data-id="${escapeHtml(id)}">提交日志</button>
        ${state.config?.task_layout_preview_available ? `<button data-action="layoutPreview" data-id="${escapeHtml(id)}">预览排版</button>` : ""}
      </td>
    `;
    fragment.appendChild(tr);
  }
  body.replaceChildren(fragment);
  updateSelectedCount();
}

function renderDetail(data) {
  const meta = data.meta || {};
  const contentLoaded = data.content_loaded !== false;
  $("detailTitle").textContent = meta.display_book_id || meta.source_book_id || meta.book_id || meta.id || "详情";
  const knowledgeHistory = meta.rewrite_knowledge_history || [];
  const sensitiveFixed = data.sensitive_fixed || {};
  const sensitiveHits = data.sensitive_hits || {};
  const layoutRestoreVersions = new Set(asArray(data.layout_restore_versions));
  const sensitiveMode = sensitiveFixed.mode || sensitiveHits.mode || meta.sensitive_mode || "";
  const sensitiveItems = asArray(sensitiveFixed.items).filter((item) => item && ["done", "fallback", "local_replace"].includes(item.status));
  const sensitiveRows = sensitiveItems.map((item) => `
    <div class="meta-item">
      <b>${escapeHtml(`敏感词${item.hit_index || ""}`)}</b>
      <span>${escapeHtml(item.keyword || "")}</span>
    </div>
  `).join("");
  const aiBlocks = contentLoaded ? (data.ai_texts || []).map((item) => `
    <div class="text-block">
      <h3>${escapeHtml(item.name)} ${layoutRestoreVersions.has(item.name) ? `<button data-restore-layout="${escapeHtml(item.name)}">恢复排版前</button>` : ""}</h3>
      <pre>${escapeHtml(item.text || "")}</pre>
    </div>
  `).join("") : `<div class="detail-empty">正文、敏感词明细和处理日志正在异步加载。</div>`;
  const knowledge = meta.rewrite_knowledge || {};
  const knowledgeRows = knowledgeHistory.map((item) => `
    <div class="meta-item">
      <b>${escapeHtml(`AI${item.ai_index || ""}`)}</b>
      <span>${escapeHtml(item.strategy_name || item.strategy || "")}${item.opening_phrase_name ? ` / ${escapeHtml(item.opening_phrase_name)}` : ""}${item.high_imitation_reference_name ? ` / ${escapeHtml(item.high_imitation_reference_name)}` : ""}</span>
    </div>
  `).join("");
  $("detail").className = "detail-box";
  $("detail").innerHTML = `
    <div class="meta-grid">
${metaItem("ID", meta.display_book_id || meta.source_book_id || meta.book_id || meta.id)}
      ${metaItem("书名", meta.book_name)}
      ${metaItem("平台", `${meta.platform_name || ""} ${meta.platform_id || ""}`)}
      ${metaItem("解析", meta.parse_mode)}
      ${metaItem("风格", meta.style)}
      ${metaItem("男女频", meta.gender)}
      ${metaItem("AI判断", meta.classify_status)}
      ${metaItem("分类模型", meta.classifier_model)}
      ${metaItem("状态", meta.status)}
      ${metaItem("原文字数", meta.original_chars || 0)}
      ${metaItem("敏感词处理", `${meta.sensitive_mode || ""} ${meta.sensitive_status || ""}`)}
      ${metaItem("敏感词发送方式", sensitiveStrategyText(sensitiveFixed.strategy || sensitiveHits.strategy, sensitiveMode))}
      ${metaItem("命中/修复", `${meta.sensitive_hit_count || 0} / ${meta.sensitive_fixed_count || 0}`)}
      ${metaItem("AI状态", meta.ai_status || "")}
      ${metaItem("改文模型", meta.rewrite_model)}
      ${metaItem("改文方案", knowledge.strategy_name || knowledge.strategy || "")}
      ${metaItem("改文模板", knowledge.rewrite_template_name || "")}
      ${metaItem("开头词", knowledge.opening_phrase_name || "")}
      ${metaItem("高仿参考", knowledge.high_imitation_reference_name || "")}
    </div>
    ${knowledgeRows ? `<div class="meta-grid">${knowledgeRows}</div>` : ""}
    ${sensitiveRows ? `<div class="meta-grid">${sensitiveRows}</div>` : ""}
    <div class="actions">
      <button id="detailFetchBtn">重新抓原文</button>
      <button id="detailAiBtn">生成AI文案</button>
      <button id="detailTraceBtn">规则追踪</button>
      ${data.has_original_raw ? `<button id="detailRestoreBtn">从备份恢复原文</button>` : ""}
      ${layoutRestoreVersions.has("original") ? `<button data-restore-layout="original">恢复排版前原文</button>` : ""}
    </div>
    <div class="text-block">
      <h3>处理后原文</h3>
      <pre>${escapeHtml(contentLoaded ? (data.original || "") : "正文正在异步加载...")}</pre>
    </div>
    ${aiBlocks}
  `;
  $("detailFetchBtn").onclick = () => refetchTask(meta.book_id || meta.id);
  $("detailAiBtn").onclick = () => generateAi(meta.book_id || meta.id);
  $("detailTraceBtn").onclick = () => showRulesTrace(meta.book_id || meta.id);
  const restoreBtn = $("detailRestoreBtn");
  if (restoreBtn) restoreBtn.onclick = () => restoreOriginal(meta.book_id || meta.id);
  $("detail").querySelectorAll("[data-restore-layout]").forEach((button) => {
    button.onclick = () => restoreLayoutVersion(meta.book_id || meta.id, button.dataset.restoreLayout);
  });
}

function renderSensitiveLog(data) {
  const meta = data.meta || {};
  const hitsData = data.sensitive_hits || {};
  const fixedData = data.sensitive_fixed || {};
  const sourceLabel = (source, status) => ({
    ai_group: "AI整组处理",
    ai_single: "AI逐条处理",
    local_fallback: "本地兜底替换",
    local_replace: "本地直接替换",
  }[source] || (status === "waiting_ai_service" ? "等待AI服务" : (status === "fallback" ? "本地兜底替换" : "")));
  const hits = asArray(hitsData.hits);
  const fixedItems = asArray(fixedData.items);
  const fixedByIndex = new Map(fixedItems.map((item) => [String(item.hit_index || ""), item]));
  const rows = hits.map((hit) => {
    const fixed = fixedByIndex.get(String(hit.hit_index || "")) || {};
    const status = fixed.status || fixedData.status || hitsData.status || "";
    const sourceText = sourceLabel(fixed.source, status);
  const afterText = status === "waiting_ai_service" ? "本次自动重试已用完；调整本账号AI配置后，可选中任务立即重试。当前没有执行本地兜底替换。" : (fixed.after || "暂无替换内容");
    return `
      <div class="sensitive-log-card">
        <div class="sensitive-log-head">
          <b>#${escapeHtml(hit.hit_index || "")} ${escapeHtml(hit.keyword || "")}</b>
          <span class="${statusClass(status)}">${escapeHtml(sensitiveStatusText(status) || "命中")}</span>
        </div>
        <div class="meta-grid compact">
          ${metaItem("命中位置", `${hit.start ?? ""} - ${hit.end ?? ""}`)}
          ${metaItem("处理来源", sourceText)}
          ${metaItem("处理模型", fixed.model || "")}
          ${metaItem("尝试次数", fixed.attempt || "")}
          ${metaItem("错误", fixed.error || "")}
        </div>
        <div class="compare-grid">
          <div class="text-block">
            <h3>命中片段</h3>
            <pre>${escapeHtml(hit.snippet || fixed.before || "")}</pre>
          </div>
          <div class="text-block">
            <h3>${escapeHtml(sourceText || "替换结果")}</h3>
            <pre>${escapeHtml(afterText)}</pre>
          </div>
        </div>
      </div>
    `;
  }).join("");
  const eventRows = asArray(data.logs).map((item) => `
    <div class="log-row">
      <code>${escapeHtml(item.time || "")}</code>
      ${escapeHtml(item.event || item.raw || "")}
      ${item.data ? `<pre>${escapeHtml(JSON.stringify(item.data, null, 2))}</pre>` : ""}
    </div>
  `).join("");
  $("detailTitle").textContent = `${meta.book_id || meta.id || "任务"} 敏感日志`;
  $("detail").className = "detail-box";
  $("detail").innerHTML = `
    <div class="meta-grid">
      ${metaItem("ID", meta.book_id || meta.id)}
      ${metaItem("书名", meta.book_name || "")}
      ${metaItem("处理模式", hitsData.mode || fixedData.mode || meta.sensitive_mode || "")}
      ${metaItem("发送方式", sensitiveStrategyText(fixedData.strategy || hitsData.strategy, fixedData.mode || hitsData.mode))}
      ${metaItem("处理状态", sensitiveStatusText(hitsData.status || fixedData.status || meta.sensitive_status || ""))}
      ${metaItem("命中数量", hitsData.hit_count ?? meta.sensitive_hit_count ?? hits.length)}
      ${metaItem("已处理数量", fixedData.fixed_count ?? meta.sensitive_fixed_count ?? fixedItems.length)}
      ${metaItem("命中更新时间", hitsData.updated_at || "")}
      ${metaItem("替换更新时间", fixedData.updated_at || "")}
    </div>
    ${rows || `<div class="detail-empty small">暂无敏感词命中记录。抓取原文或规则处理后，如果命中敏感词，会在这里显示命中片段和替换结果。</div>`}
    <div class="text-block">
      <h3>相关处理日志</h3>
      <div class="logs-list">${eventRows || `<div class="log-row">暂无相关日志</div>`}</div>
    </div>
  `;
}

function renderRulesTrace(data) {
  const meta = data.meta || {};
  const stages = asArray(data.stages);
  const rows = stages.map((stage, index) => {
    const samples = asArray(stage.samples).map((sample) => `
      <div class="log-row">
        <b>第 ${escapeHtml(sample.line || "")} 行</b>
        <div class="compare-grid">
          <div class="text-block">
            <h3>处理前</h3>
            <pre>${escapeHtml(sample.before || "")}</pre>
          </div>
          <div class="text-block">
            <h3>处理后</h3>
            <pre>${escapeHtml(sample.after || "")}</pre>
          </div>
        </div>
      </div>
    `).join("");
    return `
      <div class="text-block">
        <h3>${index + 1}. ${escapeHtml(stage.title || stage.name || "")}</h3>
        <div class="meta-grid compact">
          ${metaItem("字数", stage.chars ?? 0)}
          ${metaItem("行数", stage.lines ?? 0)}
          ${metaItem("是否改动", stage.changed ? "有改动" : "无改动")}
        </div>
        ${samples ? `<div>${samples}</div>` : `<div class="detail-empty small">这一步没有产生可见改动。</div>`}
        <pre>${escapeHtml(stage.preview || "")}</pre>
      </div>
    `;
  }).join("");
  $("detailTitle").textContent = `${meta.book_id || meta.id || "任务"} 规则追踪`;
  $("detail").className = "detail-box";
  $("detail").innerHTML = `
    <div class="meta-grid">
      ${metaItem("ID", meta.book_id || meta.id)}
      ${metaItem("书名", meta.book_name || "")}
      ${metaItem("追踪来源", data.source || "")}
      ${metaItem("来源字数", data.source_chars || 0)}
      ${metaItem("当前原文字数", data.saved_original_chars || 0)}
      ${metaItem("说明", "只追踪系统规则，不触发AI改文")}
    </div>
    ${rows || `<div class="detail-empty small">暂无规则追踪内容。</div>`}
  `;
}

function renderSiteSubmitLog(data) {
  const meta = data.meta || {};
  const result = data.result || {};
  const versions = result.versions || {};
  const versionRows = Object.keys(versions).map((key) => {
    const item = versions[key] || {};
    return `
      <div class="sensitive-log-card">
        <div class="sensitive-log-head">
          <b>${escapeHtml(key)}</b>
          <span class="${statusClass(item.status)}">${escapeHtml(item.status || "")}</span>
        </div>
        <div class="meta-grid compact">
          ${metaItem("提交组", item.group_id || "")}
          ${metaItem("文件", item.file || "")}
          ${metaItem("更新时间", item.updated_at || "")}
          ${metaItem("错误", item.error || "")}
        </div>
        ${item.profile ? `<pre class="site-output">${escapeHtml(JSON.stringify(item.profile, null, 2))}</pre>` : ""}
      </div>
    `;
  }).join("");
  const eventRows = asArray(data.logs).map((item) => `
    <div class="log-row">
      <code>${escapeHtml(item.time || "")}</code>
      ${escapeHtml(item.event || item.raw || "")}
      ${item.data ? `<pre>${escapeHtml(JSON.stringify(item.data, null, 2))}</pre>` : ""}
    </div>
  `).join("");
  $("detailTitle").textContent = `${meta.book_id || meta.id || "任务"} 网站提交日志`;
  $("detail").className = "detail-box";
  $("detail").innerHTML = `
    <div class="meta-grid">
      ${metaItem("ID", meta.book_id || meta.id)}
      ${metaItem("书名", meta.book_name || "")}
      ${metaItem("平台", `${meta.platform_name || ""} ${meta.platform_id || ""}`)}
      ${metaItem("风格", meta.style || "")}
      ${metaItem("男女频", meta.gender || "")}
      ${metaItem("总状态", result.status || "未提交")}
      ${metaItem("最后提交组", result.last_group_id || "")}
      ${metaItem("错误", result.error || "")}
    </div>
    ${versionRows || `<div class="detail-empty small">暂无网站提交记录。提交后会显示每个版本的状态和对应上传组。</div>`}
    <div class="text-block">
      <h3>上传过程日志</h3>
      <div class="logs-list">${eventRows || `<div class="log-row">暂无相关日志</div>`}</div>
    </div>
  `;
}

function metaItem(label, value) {
  return `<div class="meta-item"><b>${escapeHtml(label)}</b><span>${escapeHtml(String(value || ""))}</span></div>`;
}

function escapeHtml(value) {
  return String(value || "")
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;");
}

async function loadConfig() {
  state.config = await api("/api/config");
  renderConfig();
  void resumeLayoutJob();
  if (canManagePushIntegrations()) {
    refreshBookIdFetchStatus();
  } else if ($("bookIdFetchStatus")) {
    $("bookIdFetchStatus").textContent = "";
  }
}

function bookIdFetchStatusText(data) {
  if (!data) return "书城ID接口状态未加载";
  const last = data.last_result || {};
  if (data.enabled === false) {
    return `书城ID接口已关闭；地址 ${data.url || ""}；全自动 ${data.auto_queue_enabled ? "开启" : "暂停"}`;
  }
  const parts = [
    "书城ID接口已开启",
    `地址 ${data.url || ""}`,
    `间隔 ${data.interval_minutes || 0} 分钟`,
    `全自动 ${data.auto_queue_enabled ? "开启" : "暂停"}`,
    data.will_process ? "新增后会自动处理" : "新增后只入库不处理",
    data.next_run_at ? `下次 ${data.next_run_at}` : (data.due_now ? "等待后台立即获取" : ""),
    last.run_at ? `上次 ${last.run_at}` : "",
    last.fetched_count !== undefined ? `抓到 ${last.fetched_count || 0}` : "",
    last.unique_count !== undefined ? `去重后 ${last.unique_count || 0}` : "",
    last.accepted !== undefined ? `新增 ${last.accepted || 0}` : "",
    last.skipped_duplicate !== undefined ? `跳过重复 ${last.skipped_duplicate || 0}` : "",
    last.failed !== undefined ? `失败 ${last.failed || 0}` : "",
    last.queued_count !== undefined ? `入队 ${last.queued_count || 0}` : "",
    last.queue_status ? `队列 ${last.queue_status}` : "",
    last.job_id ? `任务 ${last.job_id}` : "",
    data.last_error ? `错误：${data.last_error}` : "",
  ].filter(Boolean);
  return parts.join("；");
}

function bookIdFetchRunText(data) {
  const parts = [
    "获取完成",
    `抓到 ${data.fetched_count || 0}`,
    `去重后 ${data.unique_count || 0}`,
    `新增 ${data.accepted || 0}`,
    `跳过重复 ${data.skipped_duplicate || 0}`,
    `失败 ${data.failed || 0}`,
    `入队 ${data.queued_count || 0}`,
    data.auto_queue_enabled ? "全自动已开启" : "全自动暂停",
    data.will_process ? "会继续全流程处理" : "只入库未执行",
    data.queue_status ? `队列 ${data.queue_status}` : "",
    data.job_id ? `任务 ${data.job_id}` : "",
    data.next_run_at ? `下次 ${data.next_run_at}` : "",
    data.last_error ? `错误：${data.last_error}` : "",
  ].filter(Boolean);
  return parts.join("；");
}

async function refreshBookIdFetchStatus() {
  if (!$("bookIdFetchStatus")) return;
  if (!canManagePushIntegrations()) {
    $("bookIdFetchStatus").textContent = "";
    return;
  }
  try {
    const data = await api("/api/integrations/changdu/bookid-fetch/status");
    $("bookIdFetchStatus").textContent = bookIdFetchStatusText(data);
  } catch (error) {
    $("bookIdFetchStatus").textContent = error.message || "状态获取失败";
  }
}

async function saveAppConfigOnly() {
  const data = await api("/api/config", {
    method: "POST",
    body: JSON.stringify({ app_config: syncFormToAppConfig() }),
  });
  state.config = data.config;
  renderConfig();
  return data;
}

async function runBookIdFetchNow() {
  if (!$("bookIdFetchStatus")) return;
  if (!canManagePushIntegrations()) {
    $("bookIdFetchStatus").textContent = "";
    return;
  }
  $("bookIdFetchStatus").textContent = "正在获取书城ID...";
  try {
    await saveAppConfigOnly();
    const data = await api("/api/integrations/changdu/bookid-fetch/run", {
      method: "POST",
      body: JSON.stringify({
        force: true,
        url: $("bookIdFetchUrl") ? $("bookIdFetchUrl").value.trim() : "",
        platform_id: $("bookIdFetchPlatformId") ? $("bookIdFetchPlatformId").value.trim() : "",
      }),
    });
    $("bookIdFetchStatus").textContent = bookIdFetchRunText(data);
    if ((data.accepted || 0) > 0) {
      state.taskViewScope = "default";
      state.taskIdQuery = "";
      state.tasksRenderDigest = "";
      activateTab("tasks");
    }
    await loadTasks({ force: true });
    await refreshBookIdFetchStatus();
  } catch (error) {
    $("bookIdFetchStatus").textContent = error.message || "获取失败";
  }
}

let sharedConfigSyncTimer = null;
let sharedConfigSnapshot = "";

function startSharedConfigSync() {
  if (sharedConfigSyncTimer) clearInterval(sharedConfigSyncTimer);
  sharedConfigSyncTimer = setInterval(async () => {
    try {
      const latest = await api("/api/config");
      const snapshot = JSON.stringify({ sensitive: latest.sensitive, knowledge: latest.knowledge });
      if (!sharedConfigSnapshot) {
        sharedConfigSnapshot = snapshot;
        return;
      }
      if (snapshot !== sharedConfigSnapshot) {
        sharedConfigSnapshot = snapshot;
        state.config = latest;
        renderConfig();
        if ($("configStatus")) $("configStatus").textContent = "共享知识库/处理规则已实时同步";
      }
    } catch (_) {
      // The next interval retries without interrupting task/realtime updates.
    }
  }, 2000);
}

function isTasksPanelActive() {
  const panel = $("tasks");
  return Boolean(!document.hidden && panel && panel.classList.contains("active"));
}

function setTaskSyncStatus(text) {
  if ($("taskSyncStatus")) $("taskSyncStatus").textContent = text || "";
}

function currentTasksRefreshDelay() {
  if (state.tasksRefreshFailures >= 3) return TASKS_FAILURE_BACKOFF_MS;
  if (state.tasksRefreshFailures >= 2) return TASKS_FAILURE_SLOW_MS;
  return TASKS_QUIET_REFRESH_MS;
}

function scheduleTasksRefresh(delay = currentTasksRefreshDelay()) {
  if (state.tasksRefreshTimer) clearTimeout(state.tasksRefreshTimer);
  state.tasksRefreshTimer = setTimeout(async () => {
    try {
      if (isTasksPanelActive()) {
        await loadTasks({ queueStatus: false });
      }
    } finally {
      scheduleTasksRefresh();
    }
  }, delay);
}

async function loadTasks(options = {}) {
  const force = Boolean(options.force);
  const previous = state.tasksRefreshController;
  if (previous && !previous.signal.aborted) {
    const age = Date.now() - state.tasksRefreshStartedAt;
    if (!force && age < TASKS_REQUEST_TIMEOUT_MS) {
      return state.tasksRefreshPromise;
    }
    state.tasksRequestSeq += 1;
    previous.abort();
  }

  const seq = state.tasksRequestSeq + 1;
  state.tasksRequestSeq = seq;
  const controller = new AbortController();
  let timedOut = false;
  const timeoutId = setTimeout(() => {
    timedOut = true;
    controller.abort();
  }, TASKS_REQUEST_TIMEOUT_MS);
  state.tasksRefreshController = controller;
  state.tasksRefreshStartedAt = Date.now();

  const promise = (async () => {
    try {
      const data = await api(currentTaskQueryPath(), { signal: controller.signal });
      if (seq !== state.tasksRequestSeq) return data;
      renderTasks(data.tasks || []);
      renderTaskViewLabel(data);
      if ($("summaryText")) {
        $("summaryText").textContent = `本地任务 ${data.tasks?.length || 0} 个，${taskViewLabelText(data)}`;
      }
      state.tasksRefreshFailures = 0;
      setTaskSyncStatus(`任务表已同步：${data.tasks?.length || 0} 个，${new Date().toLocaleTimeString()}`);
      if (options.queueStatus !== false) await refreshQueueStatus(true);
      return data;
    } catch (error) {
      if (seq !== state.tasksRequestSeq) return null;
      state.tasksRefreshFailures += 1;
      if (error.message && error.message.includes("启动恢复")) {
        setTaskSyncStatus(error.message);
      } else if (error.message && error.message.includes("正在恢复任务状态")) {
        setTaskSyncStatus(error.message);
      } else if (timedOut || error.name === "AbortError") {
        setTaskSyncStatus("任务表同步超时，已自动换新请求；实时动态仍在更新");
      } else if (state.tasksRefreshFailures >= 3) {
        setTaskSyncStatus("任务表同步较慢，保留当前列表并后台重试；实时动态仍在更新");
      } else {
        setTaskSyncStatus("任务表同步较慢，实时动态仍在更新");
      }
      return null;
    } finally {
      clearTimeout(timeoutId);
      if (seq === state.tasksRequestSeq && state.tasksRefreshController === controller) {
        state.tasksRefreshController = null;
        state.tasksRefreshStartedAt = 0;
        state.tasksRefreshPromise = null;
      }
    }
  })();
  state.tasksRefreshPromise = promise;
  return promise;
}

async function refreshTasksQuietly(options = {}) {
  await loadTasks({ ...options, force: false });
}

function realtimeEventLabel(event) {
  return ({
    workbench_push_accepted: "推送接收",
    workbench_push_queued: "入队",
    workbench_push_duplicate: "重复跳过",
    workbench_push_existing: "已有任务",
    workbench_push_failed: "推送失败",
    bookid_fetch_accepted: "书城ID新增",
    bookid_fetch_duplicate: "书城ID重复",
    bookid_fetch_failed: "书城ID失败",
    schedule_created: "定时处理创建",
    schedule_tasks_created: "定时任务入库",
    schedule_created_task: "定时任务入库",
    schedule_released_task: "定时到点释放",
    schedule_started: "定时处理启动",
    schedule_paused: "定时处理暂停",
    schedule_busy: "定时处理等待",
    schedule_cancelled: "定时处理取消",
    schedule_failed: "定时处理失败",
    short_original_skipped: "短原文跳过",
    process_step: "处理步骤",
  }[event] || event || "动态");
}

function realtimeEventLine(item) {
  const data = item?.data || {};
  const title = data.book_name || data.book_id || data.step || data.message || data.status || "";
  const detail = data.message || data.error || data.status || data.trigger || "";
  const suffix = [title, detail && detail !== title ? detail : ""].filter(Boolean).join(" / ");
  return `${item?.time || ""} ${realtimeEventLabel(item?.event)}${suffix ? `：${suffix}` : ""}`;
}

function renderRealtimeStatus(status) {
  const box = $("realtimeStatus");
  if (!box) return;
  if (!status) {
    box.textContent = "实时动态等待同步...";
    return;
  }
  if (status.recovery && status.recovery.status !== "ready") {
    box.textContent = `${status.recovery.message || "系统正在恢复任务状态"}\n当前阶段：${status.recovery.stage || "准备中"}；更新时间：${status.updated_at || "-"}`;
    return;
  }
  const active = status.active_job || {};
  const latest = status.latest_job || {};
  const lines = [
    `全自动：${status.auto_queue_enabled ? "已开启" : "已暂停"}；当前任务：${status.active_job_id || "无"}；更新时间：${status.updated_at || "-"}`,
  ];
  if (active.latest_step?.message || active.latest_step?.step || active.status) {
    lines.push(`当前处理：${active.status || "-"} ${active.latest_step?.message || active.latest_step?.step || ""}`.trim());
  } else if (latest.id) {
    lines.push(`最近任务：${latest.status || "-"} ${latest.id}`);
  }
  const pushes = asArray(status.recent_pushes).slice(0, 6).map(realtimeEventLine);
  lines.push("最近推送：" + (pushes.length ? "" : " 暂无"));
  if (pushes.length) lines.push(...pushes);
  const steps = asArray(status.recent_steps).slice(0, 8).map(realtimeEventLine);
  lines.push("最近处理：" + (steps.length ? "" : " 暂无"));
  if (steps.length) lines.push(...steps);
  if (status.recent_error?.event) {
    lines.push(`最近错误：${realtimeEventLine(status.recent_error)}`);
  }
  box.textContent = lines.join("\n");
}

async function loadRealtimeStatus() {
  if (state.realtimePromise) return state.realtimePromise;
  const controller = new AbortController();
  let timedOut = false;
  const timeoutId = setTimeout(() => {
    timedOut = true;
    controller.abort();
  }, STATUS_REQUEST_TIMEOUT_MS);
  state.realtimeController = controller;
  const promise = (async () => {
    try {
      const status = await api("/api/realtime/status", { signal: controller.signal });
      state.realtimeStatus = status;
      state.realtimeFailures = 0;
      renderRealtimeStatus(status);
      return status;
    } catch (error) {
      if (controller.signal.aborted && document.hidden && !timedOut) return null;
      state.realtimeFailures += 1;
      if ($("realtimeStatus")) {
        const current = $("realtimeStatus").textContent.replace(/(?:^|\n)实时动态读取失败：[^\n]*/g, "").trim();
        const message = timedOut ? "请求超时，稍后自动重试" : error.message;
        $("realtimeStatus").textContent = `${current || "实时动态暂未同步"}\n实时动态读取失败：${message}`;
      }
      return null;
    } finally {
      clearTimeout(timeoutId);
      if (state.realtimeController === controller) state.realtimeController = null;
      if (state.realtimePromise === promise) state.realtimePromise = null;
    }
  })();
  state.realtimePromise = promise;
  return promise;
}

function realtimeRefreshDelay() {
  if (state.realtimeFailures >= 3) return REALTIME_FAILURE_BACKOFF_MS;
  if (state.realtimeFailures >= 1) return REALTIME_FAILURE_SLOW_MS;
  return REALTIME_REFRESH_MS;
}

function startRealtimeRefresh() {
  if (state.realtimeTimer) clearTimeout(state.realtimeTimer);
  state.realtimeTimer = null;
  if (document.hidden) return;
  const tick = async () => {
    try {
      await loadRealtimeStatus();
    } finally {
      if (!document.hidden) {
        state.realtimeTimer = setTimeout(tick, realtimeRefreshDelay());
      }
    }
  };
  state.realtimeTimer = setTimeout(tick, 0);
}

function handlePageVisibilityChange() {
  if (document.hidden) {
    if (state.realtimeTimer) clearTimeout(state.realtimeTimer);
    state.realtimeTimer = null;
    if (state.realtimeController) state.realtimeController.abort();
    if (state.queueStatusController) state.queueStatusController.abort();
    return;
  }
  startRealtimeRefresh();
  void refreshQueueStatus(true, { force: true });
  void loadTasks({ queueStatus: false });
}

async function setTaskView(scope, date) {
  state.taskViewScope = scope === "date" ? "date" : "default";
  state.taskViewDate = date || state.taskViewDate || localDateString();
  state.tasksRenderDigest = "";
  renderTaskViewLabel({ scope: state.taskViewScope, date: state.taskViewDate });
  await loadTasks({ force: true });
  scheduleTasksRefresh();
}

async function loadLogs() {
  const data = await api("/api/logs");
  const list = $("logsList");
  list.innerHTML = "";
  for (const item of data.logs || []) {
    const div = document.createElement("div");
    div.className = "log-row";
    div.innerHTML = `<code>${escapeHtml(item.book_id || "")}</code> ${escapeHtml(item.time || "")} ${escapeHtml(item.event || "")}<br>${escapeHtml(JSON.stringify(item.data || item.raw || {}, null, 0))}`;
    list.appendChild(div);
  }
  if (!list.innerHTML) list.textContent = "暂无日志";
}

function renderProcessResult(result) {
  const lines = [
    "处理完成",
    `解析行数：${result.parsed || 0}`,
    `有效任务：${result.unique_tasks || 0}`,
    `重复ID：${result.duplicate_count || 0}`,
    `空ID行：${result.empty_id_count || 0}`,
    `raw原文抓到：${result.raw_fetched || 0}`,
    `原文处理成功：${result.fetched || 0}`,
    `系统规则/敏感词处理失败：${result.process_failed || 0}`,
    `接口抓取失败：${result.fetch_failed || 0}`,
    `AI文案：${result.generated_ai_files || 0}`,
  ];
  if (result.style_sync?.style_sync) {
    lines.push(`网站风格同步：新增 ${result.style_sync.style_sync.added?.length || 0}，删除 ${result.style_sync.style_sync.removed?.length || 0}`);
  } else if (result.style_sync?.error) {
    lines.push(`网站风格同步失败：${result.style_sync.error}`);
  }
  if (result.site_submit?.requested !== undefined) {
    lines.push(`网站提交：提交组 ${result.site_submit.group_count || 0}，成功 ${result.site_submit.success_groups || 0}，失败 ${result.site_submit.failed_groups || 0}`);
  } else if (result.site_submit?.error) {
    lines.push(`网站提交失败：${result.site_submit.error}`);
  }
  if (result.classify_errors?.length) {
    lines.push(`分类提示：${result.classify_errors.join("；")}`);
  }
  const steps = Array.isArray(result.steps) ? result.steps : [];
  if (steps.length) {
    lines.push("", "执行明细：");
    steps.forEach((item, index) => {
      const label = {
        done: "完成",
        warning: "注意",
        failed: "失败",
        skipped: "跳过",
      }[item.status] || item.status || "状态";
      lines.push(`${index + 1}. ${label}：${item.message || ""}`);
    });
  }
  lines.push("", "任务列表已刷新，可切换到“任务”查看每个ID。");
  return lines.filter((line) => line !== "").join("\n");
}

function scheduleStatusText(value) {
  return ({
    creating: "正在创建任务",
    pending: "等待创建任务",
    waiting_execute: "定时待执行",
    waiting_retry: "等待下次抓取",
    paused: "已暂停，等待开启",
    running: "正在自动处理",
    done: "已完成",
    partial: "部分完成",
    stopped: "已停止",
    ingested: "已入库",
    cancelled: "已取消",
    canceled: "已取消",
    failed: "失败",
  }[value] || value || "");
}

function scheduleCanCancel(item) {
  return ["creating", "pending", "waiting_execute", "paused", "waiting_retry"].includes(String(item?.status || ""));
}

function scheduleCanDelete(item) {
  return ["cancelled", "canceled", "done", "partial", "failed", "stopped"].includes(String(item?.status || ""));
}

function selectedSchedule() {
  return (state.schedules || []).find((item) => String(item.schedule_id || "") === state.selectedScheduleId) || null;
}

function renderScheduleActionState() {
  const item = selectedSchedule();
  const cancelBtn = $("cancelSelectedScheduleBtn");
  const deleteBtn = $("deleteSelectedScheduleBtn");
  if (cancelBtn) {
    cancelBtn.disabled = !item || !scheduleCanCancel(item);
    cancelBtn.title = !item
      ? "先在定时列表里选择一条记录"
      : scheduleCanCancel(item)
        ? "取消自动执行时间，已入库任务保留"
        : "当前状态不能取消";
  }
  if (deleteBtn) {
    deleteBtn.disabled = !item || !scheduleCanDelete(item);
    deleteBtn.title = !item
      ? "先在定时列表里选择一条记录"
      : scheduleCanDelete(item)
        ? "删除定时记录，已入库任务保留"
        : "只能删除已取消、已完成或失败的定时记录";
  }
}

function renderSchedules() {
  const box = $("schedulesList");
  if (!box) return;
  const rows = state.schedules || [];
  if (!rows.length) {
    state.selectedScheduleId = "";
    box.innerHTML = `<div class="detail-empty small">暂无定时处理记录</div>`;
    renderScheduleActionState();
    return;
  }
  if (state.selectedScheduleId && !rows.some((item) => String(item.schedule_id || "") === state.selectedScheduleId)) {
    state.selectedScheduleId = "";
  }
  box.innerHTML = rows
    .map((item) => {
      const scheduleId = String(item.schedule_id || "");
      const selected = scheduleId && scheduleId === state.selectedScheduleId;
      const canCancel = scheduleCanCancel(item);
      const canDelete = scheduleCanDelete(item);
      const counts = `行 ${item.input_line_count || 0} / 任务 ${item.created_count || 0} / 已释放 ${item.released_count || 0} / 跳过 ${item.skipped_duplicate || 0} / 失败 ${item.failed || 0}`;
      const retryText = item.retry_waiting_count
        ? ` / 等待重抓 ${item.retry_waiting_count} 本${item.next_retry_at ? ` / 下次 ${item.next_retry_at}` : ""}`
        : "";
      const errorText = item.last_fetch_error || item.error || "";
      const ownerText = item.owner_name && state.auth?.is_local_admin && !state.auth?.admin_impersonating ? ` / ${item.owner_name}` : "";
      return `
        <div class="schedule-row${selected ? " selected" : ""}" data-schedule-row-id="${escapeHtml(scheduleId)}">
          <div>
            <b>${escapeHtml(item.run_at || "")}</b>
            <span>${escapeHtml(scheduleId)}${escapeHtml(ownerText)}</span>
          </div>
          <span class="${statusClass(item.status)}">${escapeHtml(scheduleStatusText(item.status))}</span>
          <span>${escapeHtml(counts + retryText)}${errorText ? ` / ${escapeHtml(errorText)}` : ""}</span>
          <div class="schedule-actions">
            <button data-schedule-action="select" data-schedule-id="${escapeHtml(scheduleId)}">${selected ? "已选中" : "选择"}</button>
            ${canCancel ? `<button data-schedule-action="cancel" data-schedule-id="${escapeHtml(scheduleId)}">取消定时</button>` : ""}
            ${canDelete ? `<button class="danger" data-schedule-action="delete" data-schedule-id="${escapeHtml(scheduleId)}">删除记录</button>` : ""}
          </div>
        </div>`;
    })
    .join("");
  renderScheduleActionState();
}

async function loadSchedules() {
  if (!$("schedulesList")) return;
  if ($("schedulesStatus")) $("schedulesStatus").textContent = "正在读取定时处理...";
  try {
    const result = await api("/api/schedules");
    state.schedules = result.schedules || [];
    renderSchedules();
    if ($("schedulesStatus")) $("schedulesStatus").textContent = `已同步 ${state.schedules.length} 条定时处理 / 服务器北京时间 ${result.server_now || ""}`;
  } catch (error) {
    if ($("schedulesStatus")) $("schedulesStatus").textContent = error.message;
    renderScheduleActionState();
  }
}

async function createSchedule() {
  const runAt = $("scheduleRunAt")?.value || "";
  const inputText = $("inputText")?.value || "";
  if (!runAt) {
    if ($("schedulesStatus")) $("schedulesStatus").textContent = "请选择定时处理时间";
    $("scheduleRunAt")?.focus();
    return;
  }
  if (!inputText.trim()) {
    if ($("schedulesStatus")) $("schedulesStatus").textContent = "请先填写要定时处理的书籍信息";
    $("inputText")?.focus();
    return;
  }
  await saveWorkFormStateNow();
  const button = $("createScheduleBtn");
  if (button) button.disabled = true;
  if ($("schedulesStatus")) $("schedulesStatus").textContent = "正在添加定时处理...";
  try {
    const clock = await api("/api/schedules?limit=1");
    if (clock.server_now && runAt <= clock.server_now) {
      throw new Error(`定时时间必须晚于服务器当前时间（北京时间 ${clock.server_now}），请重新选择。`);
    }
    const payload = {
        run_at: runAt,
        platform_id: $("platformSelect").value,
        input_text: inputText,
        parse_mode: $("parseModeSelect").value,
        column_preset_id: $("columnPresetSelect").value,
        column_order: $("columnOrderInput").value,
    };
    let result;
    try {
      result = await api("/api/schedules", { method: "POST", body: JSON.stringify(payload) });
    } catch (error) {
      if (error.status !== 409 || error.detail?.code !== "schedule_duplicates") throw error;
      const duplicates = asArray(error.detail.duplicates);
      const lines = duplicates.map((item) => `${item.book_id}${item.book_name ? ` ${item.book_name}` : ""}（${item.status || "已有任务"}）`);
      if (!window.confirm(`${error.message}\n\n${lines.join("\n")}\n\n确定：跳过以上书籍，只为其余书籍创建定时。\n取消：不创建定时。`)) {
        if ($("schedulesStatus")) $("schedulesStatus").textContent = "已取消创建定时，已有任务未修改。";
        return;
      }
      result = await api("/api/schedules", { method: "POST", body: JSON.stringify({ ...payload, allow_skip_duplicates: true }) });
    }
    state.schedules = result.schedules || [];
    state.schedulesVisible = true;
    state.selectedScheduleId = result.schedule?.schedule_id || state.selectedScheduleId;
    $("schedulesPanel")?.classList.remove("hidden");
    if ($("toggleSchedulesBtn")) $("toggleSchedulesBtn").textContent = "隐藏定时处理";
    renderSchedules();
    if ($("schedulesStatus")) $("schedulesStatus").textContent = `定时已创建：${result.schedule?.created_count || 0} 本，跳过已有任务 ${result.schedule?.skipped_duplicate || 0} 本，失败 ${result.schedule?.failed || 0} 本。`;
  } catch (error) {
    if ($("schedulesStatus")) $("schedulesStatus").textContent = error.message;
  } finally {
    if (button) button.disabled = false;
  }
}

function selectSchedule(scheduleId) {
  state.selectedScheduleId = scheduleId || "";
  renderSchedules();
}

async function cancelSchedule(scheduleId) {
  if (!scheduleId) return;
  if ($("schedulesStatus")) $("schedulesStatus").textContent = "正在取消定时处理...";
  try {
    const result = await api(`/api/schedules/${encodeURIComponent(scheduleId)}`, {
      method: "PATCH",
      body: JSON.stringify({ status: "cancelled" }),
    });
    state.schedules = result.schedules || [];
    renderSchedules();
    await loadTasks({ force: true });
    if ($("schedulesStatus")) $("schedulesStatus").textContent = `定时已取消，保留任务 ${result.preserved_count || 0} 本，可手动处理。`;
  } catch (error) {
    if ($("schedulesStatus")) $("schedulesStatus").textContent = error.message;
  }
}

async function deleteSchedule(scheduleId) {
  if (!scheduleId) return;
  if ($("schedulesStatus")) $("schedulesStatus").textContent = "正在删除定时记录...";
  try {
    const result = await api(`/api/schedules/${encodeURIComponent(scheduleId)}`, {
      method: "DELETE",
    });
    state.schedules = result.schedules || [];
    if (state.selectedScheduleId === scheduleId) state.selectedScheduleId = "";
    renderSchedules();
    if ($("schedulesStatus")) $("schedulesStatus").textContent = "定时记录已删除，已入库任务保留";
  } catch (error) {
    if ($("schedulesStatus")) $("schedulesStatus").textContent = error.message;
    renderScheduleActionState();
  }
}

async function cancelSelectedSchedule() {
  const item = selectedSchedule();
  if (!item) {
    if ($("schedulesStatus")) $("schedulesStatus").textContent = "请先选择一条定时处理记录";
    return;
  }
  if (!scheduleCanCancel(item)) {
    if ($("schedulesStatus")) $("schedulesStatus").textContent = "当前状态不能取消定时";
    return;
  }
  await cancelSchedule(item.schedule_id);
}

async function deleteSelectedSchedule() {
  const item = selectedSchedule();
  if (!item) {
    if ($("schedulesStatus")) $("schedulesStatus").textContent = "请先选择一条定时处理记录";
    return;
  }
  if (!scheduleCanDelete(item)) {
    if ($("schedulesStatus")) $("schedulesStatus").textContent = "只能删除已取消、已完成或失败的定时记录";
    return;
  }
  await deleteSchedule(item.schedule_id);
}

async function toggleSchedules() {
  state.schedulesVisible = !state.schedulesVisible;
  $("schedulesPanel")?.classList.toggle("hidden", !state.schedulesVisible);
  if ($("toggleSchedulesBtn")) $("toggleSchedulesBtn").textContent = state.schedulesVisible ? "隐藏定时处理" : "查看定时处理";
  if (state.schedulesVisible) await loadSchedules();
}

function sleep(ms) {
  return new Promise((resolve) => setTimeout(resolve, ms));
}

function renderProcessJob(job) {
  if (job.result) return renderProcessResult(job.result);
  const lines = [
    `处理中：${job.id || ""}`,
    `状态：${job.status || "running"}`,
  ];
  const steps = Array.isArray(job.steps) ? job.steps : [];
  if (steps.length) {
    lines.push("", "实时进度：");
    steps.forEach((item, index) => {
      const label = {
        done: "完成",
        running: "执行中",
        queued: "排队中",
        warning: "注意",
        failed: "失败",
        skipped: "跳过",
      }[item.status] || item.status || "状态";
      lines.push(`${index + 1}. ${label}：${item.message || ""}`);
    });
  } else {
    lines.push("", "正在准备执行...");
  }
  if (job.error) lines.push("", `错误：${job.error}`);
  return lines.join("\n");
}

async function restoreLatestProcessJob() {
  const box = $("processResult");
  if (!box) return;
  try {
    const data = await requestProcessStatus("/api/process/jobs/latest");
    if (data.recovery && data.recovery.status !== "ready") {
      box.textContent = data.recovery.message || "系统正在恢复任务状态。";
      return;
    }
    const job = data.latest || {};
    if (!job.id) {
      await refreshQueueStatus(true);
      if (!box.textContent.trim()) box.textContent = queueStatusDetailText() || "暂无处理记录。";
      return;
    }
    state.activeProcessJobId = job.id;
    box.textContent = renderProcessJob(job);
    if (["running", "stopping"].includes(job.status)) {
      const result = await pollProcessJob(job.id);
      if (state.activeProcessJobId === job.id) {
        box.textContent = renderProcessResult(result);
        void loadTasks({ force: true });
      }
    }
  } catch (error) {
    await refreshQueueStatus(true);
    if (!box.textContent.trim()) box.textContent = (queueStatusDetailText() || "最近处理记录读取失败：") + (queueStatusDetailText() ? "" : error.message);
  }
}

async function requestProcessStatus(path) {
  const controller = new AbortController();
  let timedOut = false;
  const timeoutId = setTimeout(() => {
    timedOut = true;
    controller.abort();
  }, STATUS_REQUEST_TIMEOUT_MS);
  try {
    return await api(path, { signal: controller.signal });
  } catch (error) {
    if (timedOut) throw new Error("处理进度请求超时");
    throw error;
  } finally {
    clearTimeout(timeoutId);
  }
}

async function pollProcessJob(jobId) {
  let latest = null;
  let lastTaskRefreshAt = 0;
  let lastQueueRefreshAt = 0;
  let acceptedTasksVisible = false;
  let statusFailures = 0;
  for (;;) {
    if (document.hidden) {
      await sleep(1000);
      continue;
    }
    try {
      latest = await requestProcessStatus(`/api/process/jobs/${encodeURIComponent(jobId)}`);
      statusFailures = 0;
    } catch (error) {
      if (error.status && error.status < 500) throw error;
      statusFailures += 1;
      const retryDelay = statusFailures >= 3 ? 10000 : Math.min(5000, statusFailures * 2000);
      const previous = latest ? renderProcessJob(latest) : "正在恢复处理进度...";
      $("processResult").textContent = `${previous}\n\n进度同步暂时失败，${Math.ceil(retryDelay / 1000)} 秒后重试：${error.message}`;
      await sleep(retryDelay);
      continue;
    }
    $("processResult").textContent = renderProcessJob(latest);
    const now = Date.now();
    const acceptedTasksReady = Array.isArray(latest.steps)
      && latest.steps.some((step) => step?.type === "parse" && step?.status === "done");
    if (acceptedTasksReady && !acceptedTasksVisible) {
      acceptedTasksVisible = true;
      void refreshTasksQuietly({ queueStatus: false });
      lastTaskRefreshAt = now;
    } else if (now - lastTaskRefreshAt >= TASKS_QUIET_REFRESH_MS) {
      void refreshTasksQuietly({ queueStatus: false });
      lastTaskRefreshAt = Date.now();
    }
    if (now - lastQueueRefreshAt >= QUEUE_STATUS_REFRESH_MS) {
      void refreshQueueStatus(true);
      lastQueueRefreshAt = Date.now();
    }
    if (["done", "partial", "stopped"].includes(latest.status)) {
      await refreshQueueStatus(true, { force: true });
      return latest.result || {};
    }
    if (latest.status === "failed") {
      const error = new Error(latest.error || "处理失败");
      error.processJobTerminal = true;
      throw error;
    }
    await sleep(1000);
  }
}

function pendingProcessRequestId(payload) {
  const payloadText = JSON.stringify(payload);
  let pending = state.pendingProcessStart || null;
  try {
    pending = JSON.parse(sessionStorage.getItem(PROCESS_START_STORAGE_KEY) || "null") || pending;
  } catch {}
  if (pending?.payload === payloadText && pending.id) return pending.id;
  const id = globalThis.crypto?.randomUUID?.() || `${Date.now()}-${Math.random().toString(36).slice(2)}`;
  pending = { id, payload: payloadText };
  state.pendingProcessStart = pending;
  try { sessionStorage.setItem(PROCESS_START_STORAGE_KEY, JSON.stringify(pending)); } catch {}
  return id;
}

function clearPendingProcessRequest(id) {
  if (state.pendingProcessStart?.id === id) state.pendingProcessStart = null;
  try {
    const pending = JSON.parse(sessionStorage.getItem(PROCESS_START_STORAGE_KEY) || "null");
    if (pending?.id === id) sessionStorage.removeItem(PROCESS_START_STORAGE_KEY);
  } catch {}
}

async function processInput() {
  const button = $("processBtn");
  let requestId = "";
  button.disabled = true;
  $("processResult").textContent = [
    "处理中...",
    "1. 正在解析输入内容",
    "2. 正在补齐缺失的风格类型/男女频",
    "3. 正在按所选平台抓取原文",
    "4. 正在执行系统规则和敏感词处理",
  ].join("\n");
  try {
    await saveWorkFormStateNow();
    const payload = {
      platform_id: $("platformSelect").value,
      input_text: $("inputText").value,
      parse_mode: $("parseModeSelect").value,
      column_preset_id: $("columnPresetSelect").value,
      column_order: $("columnOrderInput").value,
    };
    requestId = pendingProcessRequestId(payload);
    payload.request_id = requestId;
    const controller = new AbortController();
    const timeoutId = setTimeout(() => controller.abort(), 15000);
    let job;
    try {
      job = await api("/api/process/start", {
        method: "POST",
        body: JSON.stringify(payload),
        signal: controller.signal,
      });
    } catch (error) {
      if (error?.name === "AbortError") throw new Error("处理请求响应超时，可再次点击处理；系统会识别同一请求，避免重复创建。");
      throw error;
    } finally {
      clearTimeout(timeoutId);
    }
    state.activeProcessJobId = job.id;
    $("processResult").textContent = renderProcessJob(job);
    void refreshTasksQuietly();
    const result = await pollProcessJob(job.id);
    clearPendingProcessRequest(requestId);
    $("processResult").textContent = renderProcessResult(result);
    void loadTasks({ force: true });
  } catch (error) {
    if (error.processJobTerminal && requestId) clearPendingProcessRequest(requestId);
    $("processResult").textContent = error.message;
  } finally {
    void refreshTasksQuietly();
    button.disabled = false;
  }
}

async function showTask(id) {
  state.selectedId = id;
  activateTab("work");
  const requestSeq = ++state.detailRequestSeq;
  if (state.detailController) state.detailController.abort();
  const controller = new AbortController();
  state.detailController = controller;
  renderDetail({ meta: { book_id: id }, content_loaded: false });
  try {
    const summaryPromise = api(`/api/tasks/${id}/summary`, { signal: controller.signal });
    const contentPromise = api(`/api/tasks/${id}/content`, { signal: controller.signal })
      .then((data) => ({ data }))
      .catch((error) => ({ error }));
    const summary = await summaryPromise;
    if (requestSeq !== state.detailRequestSeq) return;
    renderDetail(summary);
    const contentResult = await contentPromise;
    if (contentResult.error) throw contentResult.error;
    const content = contentResult.data;
    if (requestSeq !== state.detailRequestSeq) return;
    renderDetail({ ...summary, ...content, content_loaded: true });
  } catch (error) {
    if (requestSeq !== state.detailRequestSeq || controller.signal.aborted) return;
    $("detail").innerHTML = `<div class="detail-empty">${escapeHtml(error.message || "加载详情失败")}</div>`;
  } finally {
    if (requestSeq === state.detailRequestSeq) state.detailController = null;
  }
}

function taskLayoutPreviewFonts(selectedFont) {
  const select = $("taskLayoutPreviewFont");
  const fonts = asArray(state.config?.layout_fonts);
  select.replaceChildren();
  for (const item of fonts.length ? fonts : [{ name: "微软雅黑", available: true }]) {
    const option = document.createElement("option");
    option.value = item.name;
    option.textContent = `${item.name}${item.available === false ? "（服务器未安装，将回退）" : ""}`;
    select.appendChild(option);
  }
  select.value = selectedFont || "微软雅黑";
}

function taskLayoutPreviewSetBusy(busy) {
  for (const id of ["taskLayoutPreviewVersion", "taskLayoutPreviewFont", "taskLayoutPreviewColumns", "taskLayoutPreviewRange", "taskLayoutPreviewEnabled", "taskLayoutPreviewPairFill", "runTaskLayoutPreviewBtn"]) {
    $(id).disabled = busy;
  }
  $("taskLayoutPreviewLines").disabled = busy || $("taskLayoutPreviewRange").value !== "prefix";
}

function taskLayoutPreviewSetSettings(settings) {
  taskLayoutPreviewFonts(settings.font || "微软雅黑");
  $("taskLayoutPreviewColumns").value = settings.columns || 17;
  $("taskLayoutPreviewRange").value = Number(settings.prefix_lines || 0) ? "prefix" : "all";
  $("taskLayoutPreviewLines").value = settings.prefix_lines || 20;
  $("taskLayoutPreviewEnabled").checked = settings.enabled !== false;
  $("taskLayoutPreviewPairFill").checked = settings.pair_fill !== false;
}

function taskLayoutPreviewShowMore(kind) {
  const preview = state.taskLayoutPreview;
  const result = preview.result;
  if (!result) return;
  const basic = kind === "basic";
  const lines = preview.lines[kind] || [];
  const box = $(basic ? "taskLayoutPreviewBasicReader" : "taskLayoutPreviewSmartReader");
  const button = $(basic ? "taskLayoutPreviewBasicMore" : "taskLayoutPreviewSmartMore");
  const start = preview.counts[kind] || 0;
  const end = Math.min(lines.length, start + 150);
  const fragment = document.createDocumentFragment();
  for (let index = start; index < end; index += 1) {
    const paragraph = document.createElement("div");
    paragraph.className = "task-layout-preview-paragraph";
    paragraph.textContent = lines[index];
    fragment.appendChild(paragraph);
  }
  box.appendChild(fragment);
  preview.counts[kind] = end;
  button.textContent = `显示更多（剩余 ${lines.length - end} 段）`;
  button.hidden = preview.view !== "reading" || end >= lines.length;
}

function taskLayoutPreviewSetView(view) {
  const preview = state.taskLayoutPreview;
  preview.view = view === "text" ? "text" : "reading";
  const showText = preview.view === "text";
  for (const kind of ["Basic", "Smart"]) {
    const key = kind.toLowerCase();
    const reader = $(`taskLayoutPreview${kind}Reader`);
    const text = $(`taskLayoutPreview${kind}Text`);
    const more = $(`taskLayoutPreview${kind}More`);
    reader.hidden = showText;
    text.hidden = !showText;
    text.textContent = showText ? String(preview.result?.[key === "basic" ? "basic" : "formatted"] || "") : "";
    more.hidden = showText || (preview.counts[key] || 0) >= (preview.lines?.[key]?.length || 0);
  }
  for (const [id, active] of [["taskLayoutPreviewReadingBtn", !showText], ["taskLayoutPreviewTextBtn", showText]]) {
    $(id).classList.toggle("active", active);
    $(id).setAttribute("aria-pressed", String(active));
  }
}

function renderTaskLayoutPreview(result) {
  const preview = state.taskLayoutPreview;
  preview.result = result;
  preview.lines = {
    basic: result.basic ? String(result.basic).split("\n") : [],
    smart: result.formatted ? String(result.formatted).split("\n") : [],
  };
  preview.counts = { basic: 0, smart: 0 };
  const versionSelect = $("taskLayoutPreviewVersion");
  versionSelect.replaceChildren();
  for (const version of asArray(result.versions)) {
    const option = document.createElement("option");
    option.value = version;
    option.textContent = version === "original" ? "原文" : version.toUpperCase();
    versionSelect.appendChild(option);
  }
  versionSelect.value = result.version || "";
  taskLayoutPreviewSetSettings(result.settings || {});
  $("taskLayoutPreviewBook").textContent = [result.display_book_id || "", result.book_name || ""].filter(Boolean).join(" · ");
  const stats = result.stats || {};
  const versionName = result.version === "original" ? "原文" : String(result.version || "").toUpperCase();
  const origin = result.source_recorded ? "已匹配当前文案的排版前记录。" : "没有可核验的排版前记录，以当前文案作为模拟起点，无法还原历史换行。";
  const fontNote = result.font_available === false ? `所选字体未安装，模拟使用 ${result.font_used || "默认字体"}。` : "";
  const disabled = result.settings?.enabled === false ? "智能排版当前未启用，右侧仅显示基础处理。" : "";
  const orphanNote = stats.unresolved_orphans ? `仍有 ${stats.unresolved_orphans} 处孤立标点风险（含范围边界）。` : "";
  $("taskLayoutPreviewStats").textContent = `当前展示：${versionName}。${origin} 清理后 ${stats.cleaned_lines || 0} 行，智能处理 ${stats.processed_lines || 0} 行；合并 ${stats.merged || 0} 处，换行 ${stats.split || 0} 处，补齐 ${stats.added_pairs || 0} 对符号。${orphanNote}${disabled}${fontNote} 实际显示会受浏览器字体影响。`;
  for (const kind of ["Basic", "Smart"]) {
    const box = $(`taskLayoutPreview${kind}Reader`);
    box.replaceChildren();
    box.style.width = `${Number(result.settings?.columns || 17)}em`;
    box.style.fontFamily = `"${result.font_css || "Microsoft YaHei"}", sans-serif`;
    $(`taskLayoutPreview${kind}Text`).textContent = "";
  }
  $("taskLayoutPreviewResults").hidden = false;
  taskLayoutPreviewShowMore("basic");
  taskLayoutPreviewShowMore("smart");
  taskLayoutPreviewSetView(preview.view);
}

async function runTaskLayoutPreview(initial = false) {
  const preview = state.taskLayoutPreview;
  const dialog = $("taskLayoutPreviewDialog");
  if (!preview.bookId || !dialog.open) return;
  const params = new URLSearchParams();
  if (!initial) {
    const columns = Number($("taskLayoutPreviewColumns").value);
    const lines = Number($("taskLayoutPreviewLines").value);
    if (!Number.isInteger(columns) || columns < 6 || columns > 80) {
      $("taskLayoutPreviewStatus").textContent = "每行目标字宽请输入 6 至 80。";
      return;
    }
    if ($("taskLayoutPreviewRange").value === "prefix" && (!Number.isInteger(lines) || lines < 1 || lines > 200000)) {
      $("taskLayoutPreviewStatus").textContent = "前 N 行请输入 1 至 200000。";
      return;
    }
    if ($("taskLayoutPreviewVersion").value) params.set("version", $("taskLayoutPreviewVersion").value);
    params.set("font", $("taskLayoutPreviewFont").value);
    params.set("columns", String(columns));
    params.set("prefix_lines", $("taskLayoutPreviewRange").value === "prefix" ? String(lines) : "0");
    params.set("enabled", String($("taskLayoutPreviewEnabled").checked));
    params.set("pair_fill", String($("taskLayoutPreviewPairFill").checked));
  }
  if (preview.controller) preview.controller.abort();
  const controller = new AbortController();
  const seq = ++preview.requestSeq;
  preview.controller = controller;
  const timer = setTimeout(() => controller.abort(), 18000);
  taskLayoutPreviewSetBusy(true);
  $("taskLayoutPreviewResults").hidden = true;
  $("taskLayoutPreviewStatus").textContent = "正在读取并模拟当前版本...";
  try {
    const query = params.toString();
    const result = await api(`/api/tasks/${encodeURIComponent(preview.bookId)}/layout-preview${query ? `?${query}` : ""}`, { signal: controller.signal });
    if (seq !== preview.requestSeq || !dialog.open) return;
    renderTaskLayoutPreview(result);
    $("taskLayoutPreviewStatus").textContent = "模拟完成，结果仅用于对比。";
  } catch (error) {
    if (seq !== preview.requestSeq || !dialog.open) return;
    $("taskLayoutPreviewStatus").textContent = error?.name === "AbortError" ? "预览超时，请稍后重新模拟。" : (error.message || "预览失败，请稍后重试。");
  } finally {
    clearTimeout(timer);
    if (seq === preview.requestSeq && dialog.open) {
      preview.controller = null;
      taskLayoutPreviewSetBusy(false);
    }
  }
}

async function openTaskLayoutPreview(id) {
  if (!id) return;
  const dialog = $("taskLayoutPreviewDialog");
  if (dialog.open) clearTaskLayoutPreview();
  const preview = state.taskLayoutPreview;
  preview.bookId = String(id);
  preview.result = null;
  preview.lines = {};
  preview.counts = {};
  preview.view = "reading";
  $("taskLayoutPreviewBook").textContent = "";
  $("taskLayoutPreviewResults").hidden = true;
  $("taskLayoutPreviewVersion").replaceChildren();
  taskLayoutPreviewSetSettings(state.config?.app_config?.layout?.smart || {});
  taskLayoutPreviewSetView("reading");
  if (!dialog.open) dialog.showModal();
  await runTaskLayoutPreview(true);
}

function clearTaskLayoutPreview() {
  const preview = state.taskLayoutPreview;
  preview.requestSeq += 1;
  if (preview.controller) preview.controller.abort();
  preview.controller = null;
  preview.bookId = "";
  preview.result = null;
  preview.lines = {};
  preview.counts = {};
  for (const id of ["taskLayoutPreviewBasicReader", "taskLayoutPreviewSmartReader", "taskLayoutPreviewBasicText", "taskLayoutPreviewSmartText", "taskLayoutPreviewBook", "taskLayoutPreviewStats", "taskLayoutPreviewStatus"]) $(id).replaceChildren();
  $("taskLayoutPreviewResults").hidden = true;
}

function closeTaskLayoutPreview() {
  clearTaskLayoutPreview();
  const dialog = $("taskLayoutPreviewDialog");
  if (dialog.open) dialog.close();
}

function bindTaskLayoutPreview() {
  const dialog = $("taskLayoutPreviewDialog");
  if (!dialog) return;
  $("closeTaskLayoutPreviewBtn").onclick = closeTaskLayoutPreview;
  $("runTaskLayoutPreviewBtn").onclick = () => runTaskLayoutPreview(false);
  $("taskLayoutPreviewReadingBtn").onclick = () => taskLayoutPreviewSetView("reading");
  $("taskLayoutPreviewTextBtn").onclick = () => taskLayoutPreviewSetView("text");
  $("taskLayoutPreviewBasicMore").onclick = () => taskLayoutPreviewShowMore("basic");
  $("taskLayoutPreviewSmartMore").onclick = () => taskLayoutPreviewShowMore("smart");
  for (const id of ["taskLayoutPreviewVersion", "taskLayoutPreviewFont", "taskLayoutPreviewColumns", "taskLayoutPreviewRange", "taskLayoutPreviewLines", "taskLayoutPreviewEnabled", "taskLayoutPreviewPairFill"]) {
    $(id).addEventListener("change", () => {
      $("taskLayoutPreviewLines").disabled = $("taskLayoutPreviewRange").value !== "prefix";
      if (state.taskLayoutPreview.result) $("taskLayoutPreviewStatus").textContent = "设置已更改，点击“重新模拟”查看新结果。";
    });
  }
  dialog.addEventListener("click", (event) => { if (event.target === dialog) closeTaskLayoutPreview(); });
  dialog.addEventListener("cancel", (event) => { event.preventDefault(); closeTaskLayoutPreview(); });
  dialog.addEventListener("close", () => { if (!dialog.open) clearTaskLayoutPreview(); });
}

async function showSensitiveLog(id) {
  state.selectedId = id;
  const data = await api(`/api/tasks/${id}/sensitive-log`);
  renderSensitiveLog(data);
  activateTab("work");
}

async function showRulesTrace(id) {
  state.selectedId = id;
  const data = await api(`/api/tasks/${id}/rules-trace`);
  renderRulesTrace(data);
  activateTab("work");
}

async function showSiteSubmitLog(id) {
  state.selectedId = id;
  const data = await api(`/api/tasks/${id}/site-submit-log`);
  renderSiteSubmitLog(data);
  activateTab("work");
}

async function refetchTask(id) {
  if (!id) return;
  await api(`/api/tasks/${id}/fetch`, { method: "POST", body: "{}" });
  await loadTasks({ force: true });
  await showTask(id);
}

async function restoreOriginal(id) {
  if (!id) return;
  if (!confirm("确认从备份恢复原文？恢复时会自动重新套用系统处理规则。")) return;
  await api(`/api/tasks/${id}/restore-original`, { method: "POST", body: "{}" });
  await loadTasks({ force: true });
  await showTask(id);
}

async function restoreLayoutVersion(id, version) {
  if (!id || !version) return;
  if (!confirm(`恢复 ${version === "original" ? "原文" : version} 排版前的内容？当前内容也会另存一份。`)) return;
  try {
    await api(`/api/tasks/${encodeURIComponent(id)}/restore-layout/${encodeURIComponent(version)}`, { method: "POST" });
    await loadTasks({ force: true });
    await showTask(id);
  } catch (error) {
    alert(error.message || "恢复失败，请稍后重试");
  }
}

async function generateAi(id) {
  if (!id) return;
  const count = Number(state.config?.app_config?.rewrite?.default_ai_count || 1);
  await api(`/api/tasks/${id}/generate-ai`, {
    method: "POST",
    body: JSON.stringify({ count }),
  });
  await loadTasks({ force: true });
  await showTask(id);
}

function selectedTaskIds() {
  return [...state.selectedIds];
}

function setBatchStatus(text) {
  $("batchStatus").textContent = text || "";
}

function renderQueueStatus(status = state.queueStatus) {
  if (!$("batchStatus") || !status) return;
  if (status.recovery && status.recovery.status !== "ready") {
    setBatchStatus(status.recovery.message || "系统正在恢复任务状态。");
    return;
  }
  const latest = status.latest_job || {};
  const parts = [
    status.auto_queue_enabled ? "自动队列已开启" : "自动队列已暂停",
    status.active_job_id ? `当前任务 ${status.active_job_id}` : "当前无运行任务",
    `处理中 ${status.processing_count || 0} 个`,
    `排队 ${status.pending_count || 0} 个`,
  ];
  if (latest.id) parts.push(`最近任务 ${latest.status || "-"}：${latest.id}`);
  if (status.updated_at) parts.push(`刷新 ${status.updated_at}`);
  setBatchStatus(parts.join("；"));
}

function queueStatusDetailText(status = state.queueStatus) {
  if (!status) return "";
  if (status.recovery && status.recovery.status !== "ready") {
    return status.recovery.message || "系统正在恢复任务状态。";
  }
  const latest = status.latest_job || {};
  const lines = [
    `队列状态：${status.auto_queue_enabled ? "已开启" : "已暂停"}`,
    `当前任务：${status.active_job_id || "无"}`,
    `处理中：${status.processing_count || 0} 个`,
    `排队等待：${status.pending_count || 0} 个`,
  ];
  if (latest.id) lines.push(`最近任务：${latest.status || "-"} ${latest.id}`);
  if (status.updated_at) lines.push(`刷新时间：${status.updated_at}`);
  return lines.join("\n");
}

async function refreshQueueStatus(silent = false, options = {}) {
  const now = Date.now();
  if (!options.force && state.queueStatus && now - state.lastQueueStatusAt < QUEUE_STATUS_REFRESH_MS) {
    renderQueueStatus(state.queueStatus);
    return state.queueStatus;
  }
  if (state.queueStatusPromise) return state.queueStatusPromise;
  const controller = new AbortController();
  let timedOut = false;
  const timeoutId = setTimeout(() => {
    timedOut = true;
    controller.abort();
  }, QUEUE_STATUS_REQUEST_TIMEOUT_MS);
  state.queueStatusController = controller;
  const promise = (async () => {
    try {
      state.queueStatus = await api("/api/process/queue/status", { signal: controller.signal });
      state.lastQueueStatusAt = Date.now();
      renderQueueStatus(state.queueStatus);
      return state.queueStatus;
    } catch (error) {
      if (controller.signal.aborted && document.hidden && !timedOut) return state.queueStatus;
      if (!silent) {
        setBatchStatus("队列状态读取失败：" + (timedOut ? "请求超时，稍后自动重试" : error.message));
      }
      return state.queueStatus;
    } finally {
      clearTimeout(timeoutId);
      if (state.queueStatusController === controller) state.queueStatusController = null;
      if (state.queueStatusPromise === promise) state.queueStatusPromise = null;
    }
  })();
  state.queueStatusPromise = promise;
  return promise;
}

async function batchDelete(mode, permanent = false) {
  const ids = mode === "selected" ? selectedTaskIds() : [];
  if (mode === "selected" && !ids.length) {
    setBatchStatus("先选择任务");
    return;
  }
  const label = mode === "all" ? "全部任务" : (mode === "failed" ? "失败任务" : `${ids.length} 个选中任务`);
  if (!confirm(`确认删除${label}？会删除对应 ID 的本地内容文件。`)) return;
  setBatchStatus("删除中...");
  try {
    const result = await api(permanent ? "/api/tasks/permanent-delete" : "/api/tasks/batch-delete", {
      method: "POST",
      body: JSON.stringify({ mode, ids }),
    });
    state.selectedIds.clear();
    if (state.selectedId && (mode === "all" || ids.includes(String(state.selectedId)))) {
      state.selectedId = "";
      $("detailTitle").textContent = "未选择";
      $("detail").className = "detail-empty";
      $("detail").textContent = "点击任务 ID 查看内容";
    }
    await loadTasks({ force: true });
    const firstFailure = (result.results || []).find((item) => item && item.ok === false);
    const failureDetail = firstFailure?.error ? `：${firstFailure.error}` : "";
    setBatchStatus(`已删除 ${result.deleted || 0} 个，失败 ${result.failed || 0} 个${failureDetail}`);
  } catch (error) {
    setBatchStatus(error.message);
  }
}

async function batchRetry(mode) {
  if (state.batchRetryInFlight) return;
  const ids = mode === "selected" ? selectedTaskIds() : [];
  const requestIds = [...ids];
  if (mode === "selected" && !requestIds.length) {
    setBatchStatus("先选择任务");
    return;
  }
  const label = mode === "failed" ? "失败任务" : `${requestIds.length} 个选中任务`;
  const retryButtons = [$("retrySelectedBtn"), $("retryFailedBtn")].filter(Boolean);
  const previousDisabled = retryButtons.map((button) => button.disabled);
  state.batchRetryInFlight = true;
  retryButtons.forEach((button) => { button.disabled = true; });
  setBatchStatus(`正在立即重试${label}，直接连接当前账号的AI配置...`);
  try {
    const result = await api("/api/tasks/batch-retry", {
      method: "POST",
      body: JSON.stringify({ mode, ids: requestIds }),
    });
    await loadTasks({ force: true });
    const firstFailure = (result.results || []).find((item) => item && item.ok === false);
    const failureDetail = firstFailure?.error ? `：${firstFailure.error}` : "";
    setBatchStatus([
      `重试完成，实际处理 ${result.retried || 0} 个`,
      `重新排队 ${result.requeued || 0} 个`,
      `完成版本 ${result.submitted_count || 0} 个`,
      `待处理版本 ${result.pending_count || 0} 个`,
      `无需处理 ${result.no_op || 0} 个`,
      `失败 ${result.failed || 0} 个${failureDetail}`,
    ].join("；"));
  } catch (error) {
    setBatchStatus(error.message);
  } finally {
    state.batchRetryInFlight = false;
    retryButtons.forEach((button, index) => { button.disabled = previousDisabled[index]; });
  }
}

async function batchUpdateAiCount(mode) {
  const ids = mode === "selected" ? selectedTaskIds() : [];
  if (mode === "selected" && !ids.length) {
    setBatchStatus("先选择任务");
    return;
  }
  const count = Math.max(1, Math.min(Number($("batchAiCount")?.value || 1), Number(state.config?.app_config?.rewrite?.max_ai_count || 5), 20));
  const label = mode === "failed" ? "待处理任务" : `${ids.length} 个选中任务`;
  setBatchStatus(`调整${label}AI文案数...`);
  try {
    const result = await api("/api/tasks/batch-ai-count", {
      method: "POST",
      body: JSON.stringify({ mode, ids, count }),
    });
    await loadTasks({ force: true });
    const waitingGenerate = new Set();
    const pendingSubmit = new Set();
    asArray(result.results).forEach((item) => {
      asArray(item.waiting_generate_versions).forEach((version) => waitingGenerate.add(`${item.id}:${version}`));
      asArray(item.pending_submit_versions).forEach((version) => pendingSubmit.add(`${item.id}:${version}`));
    });
    setBatchStatus(`AI文案数已设为 ${result.count || count}，已更新 ${result.updated || 0} 个，失败 ${result.failed || 0} 个；待生成 ${waitingGenerate.size} 个版本，待提交 ${pendingSubmit.size} 个版本`);
  } catch (error) {
    setBatchStatus(error.message);
  }
}

async function stopCurrentProcess() {
  setBatchStatus("正在暂停全自动...");
  try {
    const result = await api("/api/process/stop", {
      method: "POST",
      body: JSON.stringify({ job_id: state.activeProcessJobId || "", pause_auto_queue: true }),
    });
    if (state.config?.app_config?.workflow) state.config.app_config.workflow.auto_queue_enabled = false;
    if (result.job) $("processResult").textContent = renderProcessJob(result.job);
    if (result.tasks) await loadTasks({ force: true });
    state.activeProcessJobId = result.status === "stopping" ? (result.job_id || state.activeProcessJobId) : "";
    setBatchStatus(`已暂停全自动，退回 ${result.released_processing_count || 0} 个处理中任务；新推送只入队不处理`);
    await refreshQueueStatus(true);
  } catch (error) {
    setBatchStatus(error.message);
  }
}

async function startQueueProcess() {
  const ids = selectedTaskIds();
  const payload = ids.length ? { mode: "selected", ids } : { mode: "failed", ids: [] };
  setBatchStatus(ids.length ? `正在开启全自动并处理选中的 ${ids.length} 个任务...` : "正在开启全自动...");
  try {
    const result = await api("/api/process/queue/start", {
      method: "POST",
      body: JSON.stringify(payload),
    });
    if (state.config?.app_config?.workflow) state.config.app_config.workflow.auto_queue_enabled = true;
    if (result.tasks) await loadTasks({ force: true });
    if (result.started && result.job_id) {
      state.activeProcessJobId = result.job_id;
      $("processResult").textContent = renderProcessJob({ id: result.job_id, status: result.status || "running" });
      setBatchStatus(`已开启全自动：${result.job_id}，本轮处理 ${result.queued_count || 0} 个`);
      await refreshQueueStatus(true);
      pollProcessJob(result.job_id)
        .then(async (done) => {
          if (state.activeProcessJobId === result.job_id) {
            $("processResult").textContent = renderProcessResult(done);
            await loadTasks({ force: true });
          }
        })
        .catch((error) => {
          $("processResult").textContent = error.message;
        });
    } else {
      setBatchStatus(result.status === "busy" ? `全自动正在运行：${result.job_id || "-"}` : "全自动已开启，当前暂无待处理任务；后续推送会自动处理");
      await refreshQueueStatus(true);
    }
  } catch (error) {
    setBatchStatus(error.message);
  }
}

async function pollLayoutJob(jobId) {
  if (state.layoutJobPolling) return;
  state.layoutJobPolling = true;
  state.layoutJobId = jobId;
  const buttons = [$("applyRulesSelectedBtn"), $("applyRulesAllBtn")].filter(Boolean);
  buttons.forEach((button) => { button.disabled = true; });
  if ($("cancelLayoutJobBtn")) $("cancelLayoutJobBtn").hidden = false;
  try {
    while (state.layoutJobId === jobId) {
      let job;
      try {
        const controller = new AbortController();
        const timer = setTimeout(() => controller.abort(), 10000);
        try {
          job = await api(`/api/layout/jobs/${encodeURIComponent(jobId)}`, { signal: controller.signal });
        } finally {
          clearTimeout(timer);
        }
      } catch (error) {
        if (error.status === 403 || error.status === 404 || error.status === 401) {
          try { sessionStorage.removeItem(LAYOUT_JOB_STORAGE_KEY); } catch {}
          throw error;
        }
        setBatchStatus("排版进度读取较慢，后台任务仍会继续，正在重试");
        await new Promise((resolve) => setTimeout(resolve, 3000));
        continue;
      }
      setBatchStatus(`智能排版 ${job.processed || 0}/${job.requested || 0}，完成 ${job.applied || 0}，跳过 ${job.skipped || 0}，失败 ${job.failed || 0}`);
      if (["done", "failed", "cancelled"].includes(job.status)) {
        try { sessionStorage.removeItem(LAYOUT_JOB_STORAGE_KEY); } catch {}
        state.layoutJobId = "";
        await loadTasks({ force: true });
        const firstError = asArray(job.errors)[0];
        setBatchStatus(`智能排版${job.status === "cancelled" ? "已停止" : job.status === "failed" ? "未完成" : "完成"}：处理 ${job.applied || 0}，跳过 ${job.skipped || 0}，失败 ${job.failed || 0}${firstError?.error ? `；${firstError.error}` : ""}`);
        break;
      }
      await new Promise((resolve) => setTimeout(resolve, 1000));
    }
  } finally {
    state.layoutJobPolling = false;
    buttons.forEach((button) => { button.disabled = false; });
    if ($("cancelLayoutJobBtn")) $("cancelLayoutJobBtn").hidden = true;
  }
}

async function resumeLayoutJob() {
  if (state.layoutJobPolling) return;
  try {
    const pending = JSON.parse(sessionStorage.getItem(LAYOUT_JOB_STORAGE_KEY) || "null");
    if (pending?.job_id) await pollLayoutJob(pending.job_id);
  } catch (error) {
    setBatchStatus(error.message);
  }
}

async function cancelLayoutJob() {
  if (!state.layoutJobId) return;
  try {
    await api(`/api/layout/jobs/${encodeURIComponent(state.layoutJobId)}/cancel`, { method: "POST" });
    setBatchStatus("已请求停止，正在完成当前文案");
  } catch (error) {
    setBatchStatus(error.message);
  }
}

async function applyRules(mode) {
  if (state.layoutJobPolling) return;
  const ids = mode === "selected" ? selectedTaskIds() : [];
  if (mode === "selected" && !ids.length) {
    setBatchStatus("先选择任务");
    return;
  }
  const payload = { mode, ids, scope: $("ruleApplyScope").value || "both" };
  const payloadKey = JSON.stringify(payload);
  let previous = null;
  try { previous = JSON.parse(sessionStorage.getItem(LAYOUT_JOB_STORAGE_KEY) || "null"); } catch {}
  const requestId = previous?.payload_key === payloadKey && previous.request_id
    ? previous.request_id
    : (globalThis.crypto?.randomUUID?.() || `${Date.now()}-${Math.random().toString(36).slice(2)}`);
  const pending = { payload_key: payloadKey, request_id: requestId };
  try { sessionStorage.setItem(LAYOUT_JOB_STORAGE_KEY, JSON.stringify(pending)); } catch {}
  const buttons = [$("applyRulesSelectedBtn"), $("applyRulesAllBtn")].filter(Boolean);
  buttons.forEach((button) => { button.disabled = true; });
  setBatchStatus("正在提交智能排版任务...");
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), 10000);
  try {
    const job = await api("/api/layout/jobs", {
      method: "POST",
      body: JSON.stringify({ ...payload, request_id: requestId }),
      signal: controller.signal,
    });
    clearTimeout(timer);
    pending.job_id = job.id;
    try { sessionStorage.setItem(LAYOUT_JOB_STORAGE_KEY, JSON.stringify(pending)); } catch {}
    await pollLayoutJob(job.id);
  } catch (error) {
    setBatchStatus(error?.name === "AbortError" ? "提交响应超时，可再次点击原按钮安全查询同一任务" : error.message);
  } finally {
    clearTimeout(timer);
    if (!state.layoutJobPolling) buttons.forEach((button) => { button.disabled = false; });
  }
}

function selectAllVisibleTasks() {
  for (const task of state.tasks) {
    if (task.id) state.selectedIds.add(String(task.id));
  }
  renderTasks(state.tasks);
}

function clearSelectedTasks() {
  state.selectedIds.clear();
  renderTasks(state.tasks);
}

function syncFormToAppConfig() {
  const cfg = clone(state.config.app_config || {});
  cfg.parser = {
    ...(cfg.parser || {}),
    default_parse_mode: $("parseModeSelect").value || "smart",
    default_column_preset_id: $("columnPresetSelect").value || "",
    custom_column_order: $("columnOrderInput").value || DEFAULT_COLUMN_ORDER,
  };
  cfg.workflow = {
    ...(cfg.workflow || {}),
    auto_classify_missing: $("workflowAutoClassify").checked,
    auto_fetch_original: $("workflowAutoFetch").checked,
    auto_rewrite_after_fetch: $("workflowAutoRewrite").checked,
    auto_submit_after_rewrite: $("workflowAutoSubmit").checked,
    auto_sync_site_styles: $("workflowAutoSyncStyles").checked,
    auto_reclassify_invalid_style: $("workflowAutoReclassifyStyle").checked,
    min_original_chars: numberValue("workflowMinOriginalChars", 2000),
    auto_submit_batch_size: numberValue("autoSubmitBatchSize", 12),
    auto_submit_flush_seconds: numberValue("autoSubmitFlushSeconds", 5),
  };
  cfg.fetch = {
    ...(cfg.fetch || {}),
    endpoint: $("fetchEndpoint").value.trim() || "https://txt.121w.com/api.php",
    default_max_txt: numberValue("fetchMaxTxt", 4000),
    concurrency: numberValue("fetchConcurrency", 4),
    retries: numberValue("fetchRetries", 1),
    timeout_seconds: numberValue("fetchTimeout", 30),
  };
  if (canManagePushIntegrations()) {
    cfg.integrations = {
      ...(cfg.integrations || {}),
      workbench_push_enabled: $("integrationWorkbenchPushEnabled") ? $("integrationWorkbenchPushEnabled").checked : true,
      bookid_fetch_enabled: $("integrationBookIdFetchEnabled") ? $("integrationBookIdFetchEnabled").checked : false,
      bookid_fetch_url: $("bookIdFetchUrl") ? $("bookIdFetchUrl").value.trim() : "http://changdu.author.121w.com/bookid.txt",
      bookid_fetch_interval_minutes: numberValue("bookIdFetchInterval", 5),
      bookid_fetch_platform_id: $("bookIdFetchPlatformId") ? $("bookIdFetchPlatformId").value.trim() || "2" : "2",
    };
  } else {
    delete cfg.integrations;
  }
  cfg.storage = {
    ...(cfg.storage || {}),
    auto_cleanup_enabled: $("storageAutoCleanup").checked,
    cleanup_keep_days: numberValue("cleanupKeepDays", 3),
    cleanup_interval_hours: numberValue("cleanupIntervalHours", 1),
  };
  cfg.rewrite = {
    ...(cfg.rewrite || {}),
    default_ai_count: numberValue("aiCountDefault", 1),
    max_ai_count: numberValue("aiCountMax", 5),
    process_line_count: numberValue("processLineCount", 5),
    anchor_line_count: numberValue("anchorLineCount", 5),
    temperature: numberValue("rewriteTemp", 0.45),
    strategy: $("rewriteStrategy").value || "instruction",
    method_sequence: $("methodSequenceInput").value.split(/[\s,，、|\/]+/).map((item) => item.trim()).filter(Boolean),
    ai_slot_methods: readAiSlotMethods(),
    default_template_id: $("rewriteTemplateSelect").value || "",
    opening_phrase_mode: $("openingPhraseMode").value || "auto",
    high_imitation_mode: $("highImitationMode").value || "auto",
    prompt: $("rewritePrompt").value,
  };
  cfg.ai = readAiSettingsFromForm();
  cfg.ai_assignments = {
    classifier: $("classifierSelect").value || "__current__",
    rewrite: $("rewriteSelect").value || "__current__",
    sensitive_fix: $("sensitiveFixSelect")?.value || "__current__",
  };
  cfg.ai_presets = cfg.ai_presets || [];
  return cfg;
}

async function saveConfig() {
  $("configStatus").textContent = "保存中...";
  try {
    saveLibraryItem(true);
    saveRuleEditor(true);
    const payload = {
      app_config: syncFormToAppConfig(),
      platforms: JSON.parse($("platformsText").value),
      styles: JSON.parse($("stylesText").value),
      sensitive: state.config.sensitive || { groups: [] },
      knowledge: state.config.knowledge || {},
    };
    const data = await api("/api/config", {
      method: "POST",
      body: JSON.stringify(payload),
    });
    state.config = data.config;
    renderConfig();
    refreshBookIdFetchStatus();
    $("configStatus").textContent = "已保存";
    const knowledgeSave = $("knowledgeSaveStatus");
    if (knowledgeSave) knowledgeSave.textContent = "已保存";
    const rulesSave = $("rulesSaveStatus");
    if (rulesSave) rulesSave.textContent = "已保存";
  } catch (error) {
    $("configStatus").textContent = error.message;
  }
}

async function saveCurrentPreset() {
  const cfg = syncFormToAppConfig();
  const presets = cfg.ai_presets || [];
  const selectedId = $("presetSelect").value;
  const name = $("presetName").value.trim() || $("aiModel").value.trim() || `预设${presets.length + 1}`;
  let id = selectedId && selectedId !== "" ? selectedId : `preset_${Date.now()}`;
  if (!presets.some((item) => item.id === id)) {
    id = `preset_${Date.now()}`;
  }
  const nextPreset = { ...readAiSettingsFromForm(), id, name };
  const index = presets.findIndex((item) => item.id === id);
  if (index >= 0) {
    presets[index] = nextPreset;
  } else {
    presets.push(nextPreset);
  }
  state.config.app_config = { ...cfg, ai_presets: presets };
  renderPresetControls(state.config.app_config);
  $("presetSelect").value = id;
  await saveConfig();
  $("configStatus").textContent = "预设已保存";
}

function applySelectedPreset() {
  const id = $("presetSelect").value;
  const preset = (state.config?.app_config?.ai_presets || []).find((item) => item.id === id);
  if (!preset) return;
  applyAiSettingsToForm(preset);
  $("presetName").value = preset.name || "";
  $("configStatus").textContent = "已应用预设，记得保存配置";
}

async function deleteSelectedPreset() {
  const id = $("presetSelect").value;
  if (!id) return;
  const cfg = syncFormToAppConfig();
  cfg.ai_presets = (cfg.ai_presets || []).filter((item) => item.id !== id);
  if (cfg.ai_assignments?.classifier === id) cfg.ai_assignments.classifier = "__current__";
  if (cfg.ai_assignments?.rewrite === id) cfg.ai_assignments.rewrite = "__current__";
  if (cfg.ai_assignments?.sensitive_fix === id) cfg.ai_assignments.sensitive_fix = "__current__";
  state.config.app_config = cfg;
  renderPresetControls(cfg);
  await saveConfig();
  $("configStatus").textContent = "预设已删除并保存";
}

async function testAi() {
  $("aiTestStatus").textContent = "测试中...";
  try {
    const result = await api("/api/ai/test", {
      method: "POST",
      body: JSON.stringify({
        purpose: "classifier",
        settings: readAiSettingsFromForm(),
      }),
    });
    $("aiTestStatus").textContent = `成功：${result.content || "ok"}`;
  } catch (error) {
    $("aiTestStatus").textContent = error.message;
  }
}

async function refreshKnowledge() {
  $("knowledgeStatus").textContent = "刷新中...";
  try {
    const result = await api("/api/knowledge");
    state.config.knowledge_summary = result.summary || {};
    renderKnowledgeSummary(state.config.knowledge_summary);
    renderRewriteTemplateOptions(state.config?.app_config?.rewrite?.default_template_id || "");
    $("knowledgeStatus").textContent = "已刷新";
  } catch (error) {
    $("knowledgeStatus").textContent = error.message;
  }
}

async function analyzeOpeningPhrase() {
  const button = $("openingAnalyzeBtn");
  const status = $("openingAnalyzeStatus");
  const resultBox = $("openingAnalyzeResult");
  button.disabled = true;
  status.textContent = "拆解中...";
  resultBox.value = "";
  state.pendingOpeningItem = null;
  try {
    const result = await api("/api/opening/analyze", {
      method: "POST",
      body: JSON.stringify({
        source_text: $("openingSourceText").value,
        style: $("openingAnalyzeStyle").value,
        extra_requirement: $("openingAnalyzeExtra").value,
      }),
    });
    state.pendingOpeningItem = result.item || null;
    resultBox.value = pretty(result.item || {});
    status.textContent = `已拆解${result.model ? `，模型：${result.model}` : ""}`;
  } catch (error) {
    status.textContent = error.message;
  } finally {
    button.disabled = false;
  }
}

async function saveAnalyzedOpeningPhrase() {
  const status = $("openingAnalyzeStatus");
  let item = state.pendingOpeningItem;
  if (!item) {
    try {
      item = JSON.parse($("openingAnalyzeResult").value || "{}");
    } catch {
      status.textContent = "拆解结果不是有效格式";
      return;
    }
  }
  if (!item || !item.content) {
    status.textContent = "没有可入库的开头词内容";
    return;
  }
  status.textContent = "入库中...";
  try {
    const result = await api("/api/opening/save", {
      method: "POST",
      body: JSON.stringify({ item }),
    });
    state.config = result.config || state.config;
    state.pendingOpeningItem = null;
    $("libraryTypeSelect").value = "opening_phrases";
    renderConfig();
    status.textContent = "已加入开头词库";
  } catch (error) {
    status.textContent = error.message;
  }
}

async function normalizeOpeningLibrary() {
  const status = $("knowledgeStatus");
  status.textContent = "矫正中...";
  try {
    const result = await api("/api/opening/normalize", { method: "POST" });
    state.config = result.config || state.config;
    $("libraryTypeSelect").value = "opening_phrases";
    renderConfig();
    status.textContent = `已矫正开头词库：${result.summary?.opening_phrases || 0} 条`;
  } catch (error) {
    status.textContent = error.message;
  }
}

function clearOpeningAnalyzer() {
  $("openingSourceText").value = "";
  $("openingAnalyzeExtra").value = "";
  $("openingAnalyzeResult").value = "";
  $("openingAnalyzeStatus").textContent = "";
  state.pendingOpeningItem = null;
}

async function previewRuleResult() {
  saveRuleEditor(true);
  const input = $("rulePreviewInput").value;
  $("rulePreviewOutput").value = "处理中...";
  try {
    if ($("ruleTypeSelect").value === "layout_rules") {
      const settings = clone(state.config?.app_config?.layout?.smart || {});
      const result = await api("/api/rules/preview", {
        method: "POST",
        body: JSON.stringify({ text: input, scope: "original", layout: settings }),
      });
      $("rulePreviewOutput").value = result.processed || "";
      const detail = result.layout || {};
      const warning = detail.font_available === false ? `；所选字体不可用，模拟使用 ${detail.font_used || "默认字体"}` : "";
      const orphanNote = detail.unresolved_orphans ? `；仍有 ${detail.unresolved_orphans} 处孤立标点风险（含范围边界）` : "";
      $("layoutPreviewStats").textContent = `清理后 ${detail.cleaned_lines || 0} 行，智能处理 ${detail.processed_lines || 0} 行，保留 ${detail.untouched_lines || 0} 行；合并 ${detail.merged || 0} 处，换行 ${detail.split || 0} 处，补齐 ${detail.added_pairs || 0} 对符号${orphanNote}${warning}${detail.visual_truncated ? "；仅显示前 300 个模拟行" : ""}`;
      const box = $("layoutPreviewVisual");
      box.replaceChildren();
      for (const row of asArray(detail.visual_lines)) {
        const line = document.createElement("div");
        line.textContent = row.text || "";
        line.style.fontFamily = `"${detail.font_css || "Microsoft YaHei"}", sans-serif`;
        line.style.fontSize = "18px";
        line.style.lineHeight = "1.6";
        line.style.whiteSpace = "pre";
        line.style.paddingLeft = `${Number(row.indent || 0)}em`;
        box.appendChild(line);
      }
      $("layoutPreviewPanel").hidden = false;
      return;
    }
    await saveConfig();
    const result = await api("/api/rules/preview", {
      method: "POST",
      body: JSON.stringify({
        text: input,
        scope: $("ruleTypeSelect").value === "sensitive" ? "original" : "ai",
      }),
    });
    $("rulePreviewOutput").value = result.processed || "";
  } catch (error) {
    $("rulePreviewOutput").value = error.message;
  }
}

async function saveLayoutConfig() {
  if (!captureCurrentRuleForm()) return;
  $("rulesSaveStatus").textContent = "保存中...";
  try {
    const result = await api("/api/config/layout", {
      method: "POST",
      body: JSON.stringify({ layout: state.config.app_config.layout }),
    });
    state.config.app_config.layout = result.layout;
    $("rulesSaveStatus").textContent = "当前账号智能排版配置已保存";
    $("ruleEditorStatus").textContent = "已保存";
  } catch (error) {
    $("rulesSaveStatus").textContent = error.message;
  }
}

document.addEventListener("click", async (event) => {
  const button = event.target.closest("button");
  if (!button) return;
  if (button.dataset.sensitiveMode) {
    setSensitiveGroupMode(button.dataset.sensitiveMode === "group");
    return;
  }
  if (button.dataset.ruleAction) {
    handleRuleAction(button.dataset.ruleAction);
    return;
  }
  if (button.classList.contains("tab")) {
    activateTab(button.dataset.tab);
    if (button.dataset.tab === "tasks") await loadTasks({ force: true });
    if (button.dataset.tab === "knowledge") renderLibraryManager(Number($("libraryItemSelect")?.value || 0));
    if (button.dataset.tab === "rules") renderRuleEditor();
    if (button.dataset.tab === "siteSubmit") renderWebSubmitConfig(state.config?.web_submit || {});
    if (button.dataset.tab === "accounts") await loadAccounts();
    if (button.dataset.tab === "logs") await loadLogs();
    return;
  }
  if (button.dataset.accountAction) {
    await handleAccountAction(button.dataset.accountAction, button.dataset.userId || "");
    return;
  }
  if (button.dataset.scheduleAction) {
    if (button.dataset.scheduleAction === "select") {
      selectSchedule(button.dataset.scheduleId || "");
    }
    if (button.dataset.scheduleAction === "cancel") {
      await cancelSchedule(button.dataset.scheduleId || "");
    }
    if (button.dataset.scheduleAction === "delete") {
      await deleteSchedule(button.dataset.scheduleId || "");
    }
    return;
  }
  const action = button.dataset.action;
  const id = button.dataset.id;
  if (action === "detail") await showTask(id);
  if (action === "fetch") await refetchTask(id);
  if (action === "ai") await generateAi(id);
  if (action === "sensitive") await showSensitiveLog(id);
  if (action === "siteLog") await showSiteSubmitLog(id);
  if (action === "layoutPreview") await openTaskLayoutPreview(id);
});

document.addEventListener("change", (event) => {
  const target = event.target;
  if (!target) return;
  if (target.id === "libraryItemSelect") renderLibraryManager(Number(target.value || 0));
  if (target.id === "sensitiveGroupSelect" || target.id === "sensitiveRuleSelect") renderSensitiveRuleEditor();
  if (target.id === "sensitiveAiEnabled") {
    captureCurrentRuleForm();
    renderSensitiveRuleEditor();
  }
  if (target.id === "ruleItemSelect") renderRuleEditor(Number(target.value || 0));
});

document.addEventListener("change", (event) => {
  const input = event.target.closest("input");
  if (!input) return;
  if (input.id === "selectAllTasks") {
    if (input.checked) {
      selectAllVisibleTasks();
    } else {
      clearSelectedTasks();
    }
  }
  if (input.classList.contains("task-check")) {
    const id = String(input.dataset.id || "");
    if (!id) return;
    if (input.checked) {
      state.selectedIds.add(id);
    } else {
      state.selectedIds.delete(id);
    }
    updateSelectedCount();
  }
});

window.addEventListener("DOMContentLoaded", async () => {
  bindAuthControls();
  bindTaskLayoutPreview();
  await loadAuth();
  if (state.auth && state.auth.authenticated === false) {
    return;
  }
  bindWorkFormPersistence();
  if ($("logoutBtn")) $("logoutBtn").onclick = logout;
  $("processBtn").onclick = processInput;
  $("refreshBtn").onclick = () => loadTasks({ force: true });
  if ($("scheduleRunAt")) $("scheduleRunAt").value = localDateTimeInputValue();
  if ($("createScheduleBtn")) $("createScheduleBtn").onclick = createSchedule;
  if ($("toggleSchedulesBtn")) $("toggleSchedulesBtn").onclick = toggleSchedules;
  if ($("cancelSelectedScheduleBtn")) $("cancelSelectedScheduleBtn").onclick = cancelSelectedSchedule;
  if ($("deleteSelectedScheduleBtn")) $("deleteSelectedScheduleBtn").onclick = deleteSelectedSchedule;
  $("taskRefreshBtn").onclick = () => loadTasks({ force: true });
  if ($("taskIdSearchBtn")) $("taskIdSearchBtn").onclick = applyTaskIdSearch;
  if ($("taskIdSearchInput")) $("taskIdSearchInput").addEventListener("keydown", (event) => {
    if (event.key === "Enter") applyTaskIdSearch();
  });
  $("taskTodayBtn").onclick = () => setTaskView("date", localDateString());
  $("taskPrevDayBtn").onclick = () => setTaskView("date", shiftDateText(state.taskViewDate || localDateString(), -1));
  $("taskNextDayBtn").onclick = () => setTaskView("date", shiftDateText(state.taskViewDate || localDateString(), 1));
  $("taskDateViewBtn").onclick = () => setTaskView("date", $("taskDateInput").value || localDateString());
  $("taskDefaultViewBtn").onclick = () => setTaskView("default", localDateString());
  $("selectAllBtn").onclick = selectAllVisibleTasks;
  $("clearSelectedBtn").onclick = clearSelectedTasks;
  $("retrySelectedBtn").onclick = () => batchRetry("selected");
  $("retryFailedBtn").onclick = () => batchRetry("failed");
  $("submitTaskSelectedBtn").onclick = () => submitWebSubmit("selected");
  $("submitTaskAllBtn").onclick = () => submitWebSubmit("all");
  $("stopProcessBtn").onclick = stopCurrentProcess;
  $("startQueueBtn").onclick = startQueueProcess;
  $("updateAiCountSelectedBtn").onclick = () => batchUpdateAiCount("selected");
  $("updateAiCountPendingBtn").onclick = () => batchUpdateAiCount("failed");
  $("applyRulesSelectedBtn").onclick = () => applyRules("selected");
  $("applyRulesAllBtn").onclick = () => applyRules("all");
  if ($("cancelLayoutJobBtn")) $("cancelLayoutJobBtn").onclick = cancelLayoutJob;
  $("deleteSelectedBtn").onclick = () => batchDelete("selected");
  $("permanentDeleteSelectedBtn").onclick = () => batchDelete("selected", true);
  $("deleteFailedBtn").onclick = () => batchDelete("failed");
  $("deleteAllBtn").onclick = () => batchDelete("all");
  $("logsRefreshBtn").onclick = loadLogs;
  $("saveConfigBtn").onclick = saveConfig;
  $("saveKnowledgeConfigBtn").onclick = saveConfig;
  $("saveRulesConfigBtn").onclick = () => $("ruleTypeSelect").value === "layout_rules" ? saveLayoutConfig() : saveConfig();
  $("saveWorkflowBtn").onclick = saveConfig;
  $("saveAiConfigBtn").onclick = saveConfig;
  $("savePresetBtn").onclick = saveCurrentPreset;
  if ($("runBookIdFetchBtn")) $("runBookIdFetchBtn").onclick = runBookIdFetchNow;
  $("applyPresetBtn").onclick = applySelectedPreset;
  $("deletePresetBtn").onclick = deleteSelectedPreset;
  $("testAiBtn").onclick = testAi;
  $("libraryTypeSelect").onchange = () => renderLibraryManager(0);
  $("librarySearchInput").oninput = () => renderLibraryManager(Number($("libraryItemSelect").value || 0));
  $("addLibraryItemBtn").onclick = addLibraryItem;
  $("duplicateLibraryItemBtn").onclick = duplicateLibraryItem;
  $("saveLibraryItemBtn").onclick = () => saveLibraryItem(false);
  $("deleteLibraryItemBtn").onclick = deleteLibraryItem;
  $("optimizeLibraryItemBtn").onclick = optimizeLibraryItem;
  $("openingAnalyzeBtn").onclick = analyzeOpeningPhrase;
  $("openingSaveAnalyzedBtn").onclick = saveAnalyzedOpeningPhrase;
  $("openingClearAnalyzeBtn").onclick = clearOpeningAnalyzer;
  $("normalizeOpeningBtn").onclick = normalizeOpeningLibrary;
  $("ruleTypeSelect").onchange = () => renderRuleEditor(0);
  $("saveRuleEditorBtn").onclick = () => $("ruleTypeSelect").value === "layout_rules" ? saveLayoutConfig() : saveRuleEditor(false);
  $("previewRuleBtn").onclick = previewRuleResult;
  $("ruleAiSuggestBtn").onclick = suggestCurrentRuleWithAi;
  $("ruleAiApplyBtn").onclick = applyRuleSuggestions;
  $("saveWebSubmitConfigBtn").onclick = () => saveWebSubmitConfig(false);
  $("webEnvCheckBtn").onclick = checkWebEnvironment;
  $("testVisibleWebBtn").onclick = testVisibleWebFlow;
  $("syncWebProfilesBtn").onclick = () => syncWebSubmit("configs");
  $("syncWebStylesBtn").onclick = () => syncWebSubmit("styles");
  $("previewWebSelectedBtn").onclick = () => previewWebSubmit("selected");
  $("previewWebAllBtn").onclick = () => previewWebSubmit("all");
  $("clearWebPreviewBtn").onclick = clearWebPreview;
  $("submitWebSelectedBtn").onclick = () => submitWebSubmit("selected");
  $("submitWebAllBtn").onclick = () => submitWebSubmit("all");
  $("retryWebFailedBtn").onclick = () => submitWebSubmit("failed");
  if ($("createAccountBtn")) $("createAccountBtn").onclick = createAccount;
  if ($("refreshAccountsBtn")) $("refreshAccountsBtn").onclick = loadAccounts;
  if ($("clearAdminSwitchBtn")) $("clearAdminSwitchBtn").onclick = clearAdminSwitch;
  $("platformSelect").onchange = updatePlatformHint;
  state.taskViewDate = localDateString();
  renderTaskViewLabel();
  document.addEventListener("visibilitychange", handlePageVisibilityChange);
  startRealtimeRefresh();
  void restoreLatestProcessJob();
  await loadConfig();
  sharedConfigSnapshot = JSON.stringify({ sensitive: state.config?.sensitive, knowledge: state.config?.knowledge });
  startSharedConfigSync();
  void loadTasks({ force: true });
  scheduleTasksRefresh();
});
