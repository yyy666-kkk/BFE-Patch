"use strict";

const MODULE_GROUPS = {
  weapons: ["mortar_nerf", "grenades", "fixed_weapons", "aircraft_anti_aa", "dense_contact"],
  support_vehicles: ["support", "vehicle_crew", "autoboard", "driver_retry"],
  tactics: ["dynamic_deploy", "frontline_fix", "stuck_recovery", "vault_optimization"],
};

const MODULE_META = {
  dense_contact: {subtitle: "使用进点投掷冷却。", badge: "投掷武器"},
  driver_retry: {subtitle: "载具无法继续前进时，等待一段时间再尝试补位。", badge: "载具补位"},
  mortar_nerf: {
    subtitle: "调整人机迫击炮瞄准精度、每队席位、自动补弹和射击间隔。",
    badge: "武器限额",
  },
  grenades: {
    subtitle: "调整手雷最大投掷距离、接触反应速度、目标门槛与冷却（保留 14 m 下限防自雷）。",
    badge: "投掷武器",
  },
  fixed_weapons: {
    subtitle: "关闭后，人机不会接近或登上防空炮、野战炮、要塞炮塔、BL 9.2 攻城炮和定点重机枪。开启时可单独禁用重机枪。",
    badge: "定点武器",
  },
  aircraft_anti_aa: {
    subtitle: "让友军/敌军飞机非驾驶席炮手主动压制有人占用的防空炮。",
    badge: "对空/反AA",
  },
  support: {
    subtitle: "医疗兵与支援兵主动丢医疗包、弹药箱的血量/备弹门槛、半径与冷却。",
    badge: "支援道具",
  },
  vehicle_crew: {
    subtitle: "为玩家驾驶的载具补充乘员，最多检查 8 个座位。",
    badge: "载具补位",
  },
  autoboard: {
    subtitle: "让附近存活步兵人机主动上车补位（支持本地玩家驾驶载具）。",
    badge: "就近上车",
  },
  dynamic_deploy: {
    subtitle: "行动模式据点轮询与局部拥挤惩罚，缓解全员扎堆同一复活点。",
    badge: "行动部署",
  },
  frontline_fix: {
    subtitle: "让行动模式的进攻小队离开已占领目标，继续推进。",
    badge: "前线推进",
  },
  stuck_recovery: {
    subtitle: "加速低障碍/铁丝网卡死判定、缩短重寻路等待并优先侧向绕行。",
    badge: "绕障脱困",
  },
  vault_optimization: {
    subtitle: "减少 AI 在矮墙和沙袋前的停顿。",
    badge: "翻越优化",
  },
};

const PARAM_LABELS = {
  upstream_only: "仅运行原版模组",
  faction_weapons: "阵营武器池", team1_faction: "队伍 1 阵营",
  class_weight_assault: "突击兵权重", class_weight_medic: "医疗兵权重",
  class_weight_support: "支援兵权重", class_weight_scout: "侦察兵权重",
  prefer_antitank_gadgets: "突击兵优先反坦克装备", prefer_smoke_grenade: "优先烟雾手雷（%）",
  player_damage_dealt_percent: "玩家造成伤害（%）", player_damage_taken_percent: "玩家承受伤害（%）",
  ai_damage_percent: "人机互伤（%）", high_precision_timer: "1 毫秒计时精度",
  shotgun_reaction_ms: "霰弹枪首枪反应窗",
  smoke_sight: "烟雾遮挡人机视线",
  random_bot_names: "随机人机名",
  ban_assault: "禁用 AI 突击兵",
  ban_medic: "禁用 AI 医疗兵",
  ban_support: "禁用 AI 支援兵",
  ban_scout: "禁用 AI 侦察兵",
  respawn_cooldown_s: "名额冷却（秒）",
  classes: "可部署职业",
  player_enabled: "玩家精英兵",
  max_per_team: "每队人机精英兵名额",
  prefer_vcache_or_pcores: "CPU 亲和度模式",
  spread_infantry_path_work: "分摊步兵寻路",
  boost_priority: "进程优先级",
  disable_power_throttling: "关闭 Windows 进程节能节流",
  fixed_aa_pause_ticks: "定点防空炮每 32 tick 的停火时长",
  banned_weapons: "禁用 AI 武器",
  banned_gadgets: "自定义道具 ID（禁用 AI 道具）",
  soldier_damage_percent: "士兵承伤倍率（%）",
  prefer_ammo_crate: "支援兵优先携带并自动投放弹药箱",
  max_distance_m: "距离上限",
  contact_mode: "接触时长模式",
  min_targets: "最少敌方目标数",
  cooldown_ticks: "冷却时间",
  heal_health_threshold: "医疗触发血量上限",
  search_radius_m: "支援搜索半径",
  max_vertical_diff_m: "允许高度差",
  ammo_reserve_threshold: "弹药触发备弹上限",
  remove_heal_score_bias: "移除医疗 -40 评分偏置",
  max_seat_limit: "最大席位扫描上限",
  max_horizontal_m: "自动上车水平距离",
  max_altitude_m: "自动上车高度差",
  team_vehicle_cap: "队伍载具人数阈值",
  team_limit: "每队迫击炮上限",
  disable_auto_refill: "禁止自动补弹（空弹自动离座）",
  dismount_cooldown_ticks: "离座后再部署冷却",
  failed_deploy_cooldown_ticks: "部署失败重试冷却",
  poll_interval_ticks: "迫击炮状态轮询间隔",
  post_shot_ticks: "AI 迫击炮射后间隔（值越大开火越慢，60–127）",
  aim_accuracy_pct: "人机迫击炮瞄准精度（%）",
  no_discharge_retry_ticks: "未出弹重试间隔",
  aa_acquisition_range_m: "防空炮索敌距离",
  aa_priority_bonus: "防空炮优先加分",
  near_best_ratio: "近优据点轮询比例",
  crowding_weight: "局部拥挤惩罚权重",
  crowding_cap: "局部拥挤惩罚上限",
  allow_heavy_mg: "允许使用定点重机枪（Heavy MG）",
  use_frequency_pct: "人机使用定点武器的频率（%）",
  no_target_approach_m: "无目标主动接近半径",
  standby_hold_m: "待机维持半径",
  max_height_diff_m: "定点武器高度差上限",
  sample_seconds: "停滞采样窗口",
  min_progress_m: "最小有效位移",
  total_stall_seconds: "累计停滞触发时间",
  obstruction_retry_ticks: "障碍后重算延迟",
  vault_fail_repath_ticks: "翻越失败重寻路延迟",
  prefer_lateral_detour: "优先 ±90° / ±135° 侧向绕行",
  low_motion_trigger_seconds: "低位移触发低探测时长",
  low_probe_height_m: "动态低探测线高度",
  low_motion_step_m: "低位移采样阈值",
  candidate_min_height_m: "候选障碍高度下限",
  candidate_max_height_m: "候选障碍高度上限",
  success_cooldown_ticks: "成功翻越冷却",
  probe_retry_ticks: "探测重试冷却基数",
  enable_auto_spot: "启用原生主动标记（ActiveSpot）",
  spot_infantry_range_m: "步兵标记距离上限",
  spot_vehicle_range_m: "载具标记距离上限",
  spot_aa_range_m: "占用中防空炮标记距离上限",
  spot_bot_cooldown_ms: "单个人机标记冷却",
  spot_target_cooldown_ms: "同一目标重复标记冷却",
  spot_max_per_sec: "每秒原生标记调用上限",
  spot_min_interval_ms: "两次标记最小间隔（毫秒）",
  spot_fail_cooldown_ms: "引擎拒绝后的标记冷却（毫秒）",
  spot_mounted_interval_ms: "乘员射线标记最小间隔（毫秒）",
};

const MOD_SWITCH_LABELS = {
  ArmorResponse: "反装甲响应", Squad: "小队协作", AutoBoard: "自动登车",
  Navigate: "寻路（Navigate）",
  Combat: "射击战斗（Combat）",
  Support: "支援模块（Support）",
  Grenades: "手雷投掷（Grenades）",
  Vehicles: "地面载具（Vehicles）",
  VehicleDeploy: "载具部署（VehicleDeploy）",
  VehicleDrive: "载具驾驶（VehicleDrive）",
  Aircraft: "飞机空战（Aircraft）",
  AircraftCombat: "飞机交战（AircraftCombat）",
  Cavalry: "骑兵（Cavalry）",
  WaterTransport: "水上载具（WaterTransport）",
  Mortars: "迫击炮（Mortars）",
  Behemoths: "战争巨兽（Behemoths）",
  Traverse: "跨越障碍", SwimAssault: "泅渡进攻", MajorRoutes: "主路线导航",
  BayonetCharge: "刺刀冲锋（BayonetCharge）",
  DefenderCounterattack: "防守方主动反击（关掉后防守交回原生 AI）",
};

const MODE_LABELS = {
  Conquest0: "Conquest0 · 征服",
  Breakthrough0: "Breakthrough0 · 行动/突破",
  Rush0: "Rush0 · 突袭",
  Domination0: "Domination0 · 抢攻",
  TeamDeathMatch0: "TeamDeathMatch0 · 团队死斗",
  Frontlines0: "Frontlines0 · 前线",
  AirAssault0: "AirAssault0 · 空中突击",
};

const CAVE_COLORS = {
  vehicle_crew: "#d49b3b",
  autoboard: "#5397c9",
  support: "#4fa86a",
  dynamic_deploy: "#9b7bd8",
  fixed_weapons: "#db7b4b",
  mortar_nerf: "#d95a50",
  aircraft_anti_aa: "#49b3b8",
  frontline_fix: "#d6c04f",
  stuck_recovery: "#c96ea8",
  vault_optimization: "#5ec492",
};

const app = {
  searchQuery: "",
  schema: null,
  config: null,
  configDir: "",
  savedSignature: "",
  presets: [],
  preview: null,
  previewRequest: 0,
  initialized: false,
  disconnected: false,
  latestRequest: 0,
  pendingWrites: new Set(),
  proxyStatus: null,
  gameDir: "",
  inspectData: null,
  inspectRequest: 0,
  launchRequest: 0,
  launchOptions: null,
  eliteNotice: "",
  appLogs: null,
  logRequest: 0,
  activeTab: "home",
  activePreviewFile: "bf1bot_patches.txt",
  previewTimer: null,
  reportingClientError: false,
};

function deepClone(obj) {
  return JSON.parse(JSON.stringify(obj));
}

function escapeHtml(text) {
  return String(text ?? "")
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;");
}

function fmtBytes(n) {
  if (n == null) return "—";
  if (n < 1024) return `${n} B`;
  if (n < 1024 * 1024) return `${(n / 1024).toFixed(1)} KB`;
  return `${(n / (1024 * 1024)).toFixed(2)} MB`;
}

function fmtValueHint(key, val, spec) {
  if (val == null) return "保留原值";
  if (key.endsWith("_pct") || (spec.group && key in (app.schema?.vehicle_claims || {}))) return `${val}%`;
  if (key === "shotgun_reaction_ms") return val === 0 ? "原版" : `${val} ms`;
  if (key === "post_shot_ticks") return `${val} tick`;
  if (key === "fixed_aa_pause_ticks") return `${val} / 32 tick`;
  if (key.endsWith("_ticks")) {
    return `${val} tick (≈ ${(val / 60).toFixed(2)} s)`;
  }
  if (key.endsWith("_ms")) {
    return `${val} ms (${(val / 1000).toFixed(1)} s)`;
  }
  if (key.endsWith("_m") || key === "search_radius_m") {
    return `${val} m`;
  }
  if (key === "seconds" || key.endsWith("_seconds")) {
    return `${val} s`;
  }
  if (key === "heal_health_threshold") {
    return `< ${val}% HP`;
  }
  if (key === "ammo_reserve_threshold") {
    return `≤ ${val} 发`;
  }
  if (key === "team_limit") {
    return val === 0 ? "0 席（禁止部署）" : `${val} 席 / 队`;
  }
  if (key === "near_best_ratio") {
    return `${Math.round(val * 100)}%`;
  }
  if (key === "contact_mode") {
    return val === "fast" ? "0.8s / 0.4s" : "5.0s / 2.25s（原版）";
  }
  if (spec && spec.type === "float") {
    return String(val);
  }
  return String(val);
}

function floatStep(spec) {
  const span = (spec.max ?? 1) - (spec.min ?? 0);
  if (span <= 0.2) return 0.005;
  if (span <= 1.2) return 0.01;
  if (span <= 3) return 0.05;
  if (span <= 15) return 0.5;
  if (span <= 100) return 1;
  return 25;
}

const LAUNCHER_HELP = "请保持配置台启动窗口打开。窗口已关闭时，请双击补丁包内的「参数控制台.bat」，源码目录可运行 gui\\launch_gui.bat。";
const CONFIG_READS = new Set(["/api/preview", "/api/schema", "/api/state", "/api/presets", "/api/proxy/status", "/api/equipment"]);

class LocalConnectionError extends Error {}

async function fetchResponse(url, opts, readOnly) {
  // Bound startup and preview waits. Log analysis, exports and writes can take longer.
  const attempts = readOnly ? 2 : 1;
  for (let attempt = 1; attempt <= attempts; attempt++) {
    const controller = readOnly && CONFIG_READS.has(url) ? new AbortController() : null;
    const timer = controller && setTimeout(() => controller.abort(), 20000);
    try {
      const response = await fetch(url, { ...opts, signal: controller?.signal });
      return { response, text: await response.text() };
    } catch {
      if (controller?.signal.aborted) throw new Error("读取本机配置服务超时，请重试。");
      if (attempt === attempts) {
        throw new LocalConnectionError(readOnly ? "无法读取本机配置服务的数据。"
          : "未收到本次操作的结果，请恢复连接并核对结果后再操作。");
      }
    } finally {
      clearTimeout(timer);
    }
    await new Promise(resolve => setTimeout(resolve, 350));
  }
}

async function api(method, url, body = undefined) {
  const opts = { method, headers: {} };
  if (body !== undefined) {
    opts.headers["Content-Type"] = "application/json";
    opts.body = JSON.stringify(body);
  }
  // Directory inspection and loading also persist the selected directory on the server.
  const readOnly = method === "GET" || (method === "POST" && ["/api/preview", "/api/proxy/status", "/api/logs/verify"].includes(url));
  const writesConfig = url === "/api/save-repo" || url === "/api/game-dir/deploy";
  let writeKey;
  if (!readOnly) {
    writeKey = writesConfig ? "config" : JSON.stringify([method, url, opts.body]);
    if (app.disconnected) throw new Error("请先重试连接，再执行此操作。");
    if (writesConfig && !app.preview?.valid) throw new Error("请等待当前配置通过校验后再保存或部署。");
    if (app.pendingWrites.has(writeKey)) throw new Error("此操作正在处理，请稍候。");
    app.pendingWrites.add(writeKey);
    if (writesConfig) updateWriteButtons();
  }
  const request = ++app.latestRequest;
  try {
    const { response, text } = await fetchResponse(url, opts, readOnly);
    let data;
    try { data = JSON.parse(text); } catch { data = null; }
    const trace = data?.request_id || response.headers.get("X-Request-Id") || "";
    if (!response.ok || !data || typeof data !== "object") {
      const message = data?.error || data?.errors?.join("; ") || (response.ok
        ? `本机配置服务返回了无法读取的数据（HTTP ${response.status}）。${readOnly ? "" : "请核对结果后再操作。"}`
        : `请求失败（HTTP ${response.status}）`);
      const err = new Error(trace ? `${message} [追踪号 ${trace}]` : message);
      err.requestId = trace;
      err.errorCategory = data?.error_category || "";
      throw err;
    }
    return data;
  } catch (err) {
    // Let newer requests report connectivity. An older background read may still
    // be retrying after the user has successfully revalidated the configuration.
    if (err instanceof LocalConnectionError && url !== "/api/preview" && app.initialized &&
        request === app.latestRequest) showConnectionError();
    throw err;
  } finally {
    if (writeKey) app.pendingWrites.delete(writeKey);
    if (writesConfig) updateWriteButtons();
  }
}

async function reportClientError(payload) {
  if (app.reportingClientError) return;
  app.reportingClientError = true;
  try {
    await fetch("/api/logs/client-error", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        tab: app.activeTab,
        ...payload,
      }),
    });
  } catch (_) {
    // Ignore secondary reporting errors.
  } finally {
    app.reportingClientError = false;
  }
}

function toast(message, kind = "ok") {
  const stack = document.getElementById("toastStack");
  const el = document.createElement("div");
  el.className = `toast toast-${kind}`;
  el.textContent = message;
  stack.appendChild(el);
  setTimeout(() => {
    el.style.opacity = "0";
    el.style.transition = "opacity 0.25s ease";
    setTimeout(() => el.remove(), 260);
  }, 3400);
}

function showGlobalBanner(messages, retry = false) {
  const banner = document.getElementById("globalBanner");
  banner.classList.toggle("hidden", !messages.length);
  document.getElementById("bannerMessages").innerHTML = messages.map(m => `<div>${escapeHtml(m)}</div>`).join("");
  document.getElementById("btnRetryConnection").classList.toggle("hidden", !retry);
}

function showConnectionError() {
  app.disconnected = true;
  invalidatePreview(true);
  showGlobalBanner([`无法连接本机配置服务（${window.location.origin}）。${LAUNCHER_HELP}`,
    "请核对启动窗口显示的地址。在此页重试可保留已编辑的设置。"], true);
}

function updateDirtyIndicator() {
  const dirty = JSON.stringify(app.config) !== app.savedSignature;
  document.getElementById("dirtyIndicator").classList.toggle("hidden", !dirty);
}

function setConfigSource(source, gameDir = "") {
  const badge = document.getElementById("configSourceBadge");
  const label = source === "game" ? "游戏目录" : source === "baseline" ? "内置默认" : source === "package_defaults" ? "补丁包首次部署默认" : app.configDir + "/";
  badge.textContent = "配置来源 · " + label;
  badge.title = source === "game" ? gameDir : label;
}

function showReadWarning(message = "") {
  const warning = document.getElementById("configReadWarning");
  warning.textContent = message;
  warning.classList.toggle("hidden", !message);
}

function switchTab(tabId) {
  app.activeTab = tabId;
  if (tabId === "home" && app.config) renderHome();
  document.querySelectorAll(".nav-item").forEach((btn) => {
    btn.classList.toggle("active", btn.dataset.tab === tabId);
  });
  document.querySelectorAll(".tab-panel").forEach((panel) => {
    panel.classList.toggle("active", panel.id === `tab-${tabId}`);
  });
  buildSectionNav();
  if (app.searchQuery) applySearch(app.searchQuery);
  if (tabId === "applogs") {
    refreshAppLogs().catch(() => {});
  }
}


/* ---------- 页内快捷导航 / 折叠控制 / 全局搜索 ---------- */
function currentPanel() {
  return document.getElementById(`tab-${app.activeTab}`);
}

function setFolds(open) {
  const panel = currentPanel();
  if (!panel) return;
  panel.querySelectorAll("details.fold").forEach((d) => { d.open = open; });
}

function buildSectionNav() {
  const nav = document.getElementById("sectionNav");
  if (!nav) return;
  const panel = currentPanel();
  nav.replaceChildren();
  if (!panel || panel.id==="tab-home") { nav.classList.add("hidden"); return; }

  const chips = [];
  panel.querySelectorAll(":scope > details.fold:not([hidden]) > summary").forEach((sum) => {
    const label = (sum.textContent || "").trim();
    if (!label) return;
    const chip = document.createElement("button");
    chip.type = "button";
    chip.className = "chip";
    chip.textContent = label;
    chip.title = "跳转到：" + label;
    chip.addEventListener("click", () => {
      const det = sum.parentElement;
      if (det) det.open = true;
      (det || sum).scrollIntoView({ behavior: "smooth", block: "start" });
      chip.classList.add("chip-active");
      setTimeout(() => chip.classList.remove("chip-active"), 1200);
    });
    chips.push(chip);
  });

  if (!chips.length) { nav.classList.add("hidden"); return; }
  nav.classList.remove("hidden");

  const left = document.createElement("div");
  left.className = "section-nav-chips";
  chips.forEach((c) => left.appendChild(c));

  const right = document.createElement("div");
  right.className = "section-nav-actions";
  const btnOpen = document.createElement("button");
  btnOpen.type = "button";
  btnOpen.className = "btn btn-ghost btn-sm";
  btnOpen.textContent = "展开全部";
  btnOpen.addEventListener("click", () => setFolds(true));
  const btnClose = document.createElement("button");
  btnClose.type = "button";
  btnClose.className = "btn btn-ghost btn-sm";
  btnClose.textContent = "收起全部";
  btnClose.addEventListener("click", () => setFolds(false));
  right.append(btnOpen, btnClose);

  nav.append(left, right);
}

function clearSearch() {
  const input = document.getElementById("settingsSearch");
  if (input) input.value = "";
  app.searchQuery = "";
  document.querySelectorAll(".search-hidden").forEach((el) => el.classList.remove("search-hidden"));
  document.querySelectorAll(".nav-item.search-dim").forEach((el) => el.classList.remove("search-dim"));
  document.querySelectorAll(".tab-panel").forEach((p) => { p.dataset.searchHits = "0"; });
  const summary = document.getElementById("searchSummary");
  if (summary) summary.classList.add("hidden");
}

function applySearch(rawQuery) {
  const q = String(rawQuery || "").trim().toLowerCase();
  app.searchQuery = q;
  const summary = document.getElementById("searchSummary");
  if (!q) { clearSearch(); return; }

  let total = 0;
  document.querySelectorAll(".tab-panel").forEach((panel) => {
    let hits = 0;
    panel.querySelectorAll("details.fold").forEach((det) => {
      const hit = (det.textContent || "").toLowerCase().includes(q);
      det.classList.toggle("search-hidden", !hit);
      if (hit) { det.open = true; hits += 1; }
    });
    panel.querySelectorAll(":scope > .card, :scope > .section-block, :scope > .panel-header, :scope > form.card").forEach((el) => {
      if (el.querySelector("details.fold")) return;
      const hit = (el.textContent || "").toLowerCase().includes(q);
      el.classList.toggle("search-hidden", !hit);
      if (hit) hits += 1;
    });
    panel.dataset.searchHits = String(hits);
    total += hits;
  });

  document.querySelectorAll(".nav-item").forEach((btn) => {
    const panel = document.getElementById(`tab-${btn.dataset.tab}`);
    const hits = panel ? Number(panel.dataset.searchHits || 0) : 0;
    btn.classList.toggle("search-dim", hits === 0);
  });

  if (summary) {
    summary.classList.remove("hidden");
    summary.textContent = total
      ? `找到 ${total} 处匹配；左侧变灰的页签没有匹配。切换页签可查看该页的结果。`
      : "没有找到匹配的设置项，换个关键词试试。";
  }
}

function schedulePreview() {
  const request = invalidatePreview(app.disconnected);
  updateDirtyIndicator();
  renderWeaponMatrix();
  renderNavBadges();
  app.previewTimer = setTimeout(() => runPreview(request), 120);
}

function invalidatePreview(unavailable) {
  clearTimeout(app.previewTimer);
  app.preview = null;
  if (!unavailable) showGlobalBanner([]);
  renderTopStatus(unavailable);
  renderCaveAndDiff();
  renderCodePreview();
  return ++app.previewRequest;
}

async function runPreview(request = invalidatePreview(app.disconnected)) {
  try {
    const data = await api("POST", "/api/preview", { config: app.config });
    if (request !== app.previewRequest) return;
    if (typeof data.valid !== "boolean" || (!data.valid && !Array.isArray(data.errors))) {
      throw new Error("本机配置服务返回了无效的预览结果，请核对启动窗口的地址后重试。");
    }
    app.disconnected = false;
    app.preview = data;
    renderTopStatus();
    renderCaveAndDiff();
    renderCodePreview();
    showGlobalBanner(data.valid ? [] : data.errors);
  } catch (err) {
    if (request !== app.previewRequest) return;
    if (err instanceof LocalConnectionError) {
      showConnectionError();
    } else {
      invalidatePreview(true);
      showGlobalBanner([err.message], true);
    }
  }
}

/* ---------- Rendering: Top Status & Nav Badges ---------- */
function updateWriteButtons() {
  const disabled = !app.preview?.valid || app.pendingWrites.has("config");
  for (const id of ["btnSaveRepo", "btnSaveRepoSecondary", "btnDeployGame", "btnQuickDeploy"]) {
    document.getElementById(id).disabled = disabled;
  }
}

function renderTopStatus(unavailable = false) {
  const p = app.preview;
  const pillVal = document.getElementById("pillValidation");
  const pillCount = document.getElementById("pillPatchCount");
  const pillCave = document.getElementById("pillCaveUsage");
  updateWriteButtons();
  document.getElementById("btnCopyPreview").disabled = !p?.files;
  if (!p?.cave_map) {
    pillCave.textContent = "— B";
    document.getElementById("sidebarCaveText").textContent = "—";
    document.getElementById("sidebarCaveFill").style.width = "0";
  }
  if (!p?.diff) document.getElementById("navBadgeDiff").textContent = "—";
  if (!p) {
    pillVal.textContent = unavailable ? "无法校验" : "校验中…";
    pillVal.className = unavailable ? "pill pill-danger" : "pill pill-neutral";
    pillCount.textContent = "— 条";
    document.getElementById("previewPatchCounts").textContent = "";
    return;
  }
  if (p.valid) {
    pillVal.textContent = "校验通过";
    pillVal.className = "pill pill-ok";
  } else {
    pillVal.textContent = `校验失败 (${p.errors.length})`;
    pillVal.className = "pill pill-danger";
  }

  pillCount.textContent = `当前 ${p.row_count} 条`;
  pillCount.title = `基线 ${app.schema.baseline_rows} 条 · 默认部署 ${app.schema.default_patch_count} 条`;
  document.getElementById("previewPatchCounts").textContent = pillCount.textContent + " · " + pillCount.title;
  if (p.cave_map) {
    const used = p.cave_map.used_bytes;
    const total = p.cave_map.size;
    const pct = ((used / total) * 100).toFixed(1);
    pillCave.textContent = `${used} / ${total} B`;
    document.getElementById("sidebarCaveText").textContent = `${pct}%`;
    document.getElementById("sidebarCaveFill").style.width = `${Math.min(100, (used / total) * 100)}%`;
  }
  if (p.diff) {
    const totalDiff = p.diff.changed.length + p.diff.removed.length + p.diff.added.length;
    const base = app.schema.default_config;
    const config = p.config;
    const iniChanged = config && (Object.keys(base.rules).some(k => config.rules[k] !== base.rules[k])
      || ["elite_kits", "tweak_operations", "aircraft", "operations", "performance", "respawn", "vehicle_claims"].some(group =>
        Object.keys(base[group] || {}).some(key => config[group]?.[key] !== base[group][key]))
      || Object.keys(base.spot).some(k => config.spot[k] !== base.spot[k])
      || config.mortar_enabled !== base.mortar_enabled || (config.map_list || {}).mode !== (base.map_list || {}).mode
      || config.bot_names!=null || ["bots","AimErrorPercent","MaxVehicleCrewPerTeam","UnlockAll"].some(k=>config.mod_config[k]!==base.mod_config[k])
      || Object.values(config.mod_config.bots_switches).some(value => value !== null));
    document.getElementById("navBadgeDiff").textContent = totalDiff ? `${totalDiff} 行改动` : iniChanged ? "配置已改" : "补丁行相同";
  }
}

function renderNavBadges() {
  if (!app.config) return;
  const m = app.config.modules;
  const countOn = (ids) => ids.filter((id) => m[id] && m[id].enabled).length;
  document.getElementById("navBadgeWeapons").textContent =
    `${countOn(MODULE_GROUPS.weapons)}/${MODULE_GROUPS.weapons.length}`;
  document.getElementById("navBadgeSupport").textContent =
    `${countOn(MODULE_GROUPS.support_vehicles)}/${MODULE_GROUPS.support_vehicles.length}`;
  document.getElementById("navBadgeTactics").textContent =
    `${countOn(MODULE_GROUPS.tactics)}/${MODULE_GROUPS.tactics.length}`;
  const spotOn = app.config.spot.enable_auto_spot;
  const badgeSpot = document.getElementById("navBadgeSpot");
  badgeSpot.textContent = spotOn ? "ON" : "OFF";
}

/* ---------- Rendering: Weapon Capability Matrix ---------- */
const weaponGroups = {
  "突击兵": {
    MP18: "MP 18", BerettaM1918: "Automatico M1918", Hellriegel1915: "地狱猛士 1915",
    Ribeyrolles: "利贝罗勒 1918", MaximSMG: "SMG 08/18", ChauchatSMG: "RSC 冲锋枪",
    Mauser1917Trench: "M1917 战壕卡宾枪", M1919Thompson: "歼灭者",
    RemingtonM10: "Model 10-A", BrowningA5: "12g 自动霰弹枪", Winchester1897: "M97 战壕枪",
    RemingtonModel1900: "Model 1900", SjogrenShotgun: "舍格伦惯性霰弹枪"
  },
  "医疗兵": {
    CeiRigottiM1895: "塞伊-里戈蒂", MauserSL1916: "Selbstlader M1916", Mondragon: "蒙德拉贡",
    WinchesterM1907: "M1907 SL", RemingtonModel8: "自动装填 8", Luger1906: "Selbstlader 1906",
    RSC1917: "RSC 1917", FedorovAvtomat: "费德洛夫自动步枪", GeneralLiuRifle: "刘将军步枪",
    FarquharHill: "法夸尔-希尔", BSAHowellM1916: "豪厄尔自动步枪", FedorovDegtyarev: "费德洛夫-捷格加廖夫"
  },
  "支援兵": {
    LewisMG: "刘易斯机枪", MadsenMG: "麦德森机枪", HotchkissM1909: "贝内特-梅西耶 M1909",
    Bergmann1915MG: "MG15 n.A.", BARM1918: "BAR M1918", HuotAutoRifle: "休奥特自动步枪",
    Chauchat: "绍沙轻机枪", ParabellumLMG: "Parabellum MG14/17", PerinoM1908: "佩里诺 1908",
    BrowningM1917: "M1917 机枪", MG0818: "轻型 MG 08/18", WinchesterBurtonLMG: "伯顿 LMR",
    BARM1918A2A2: "BAR M1918A2"
  },
  "侦察兵": {
    LeeEnfieldSMLE: "SMLE Mk III", Gewehr98: "Gewehr 98", SteyrManM1895: "Gewehr M.95",
    WinchesterM1895: "俄国 1895", SpringfieldM1903: "M1903", MartiniHenry: "马提尼-亨利",
    Lebel1886: "勒贝尔 1886", MosinNagant1891: "莫辛-纳甘 M91", VetterliVitaliM1870: "维特利-维塔利",
    CarcanoCarbineM1891: "卡尔卡诺 M91", Type38Arisaka: "三八式步枪", Enfield1917: "M1917 恩菲尔德",
    RossMkIII: "罗斯 Mk III", MosinNagantM38: "莫辛-纳甘 M38"
  },
  "副武器": {
    ColtM1911: "M1911", LugerP08: "鲁格 P08", MauserC96: "毛瑟 C96", Kolibri: "蜂鸟手枪",
    FN1903: "Mle 1903", Beretta1915: "Modello 1915", Bodeo1889: "博代奥 1889", BorchardtC93: "博查特 C93",
    Bulldog: "斗牛犬左轮", ColtPocket1903: "无击锤袖珍手枪", FrommerStop: "弗罗默 Stop",
    GasserM1870: "加塞尔 M1870", LancasterHowdah: "豪达手枪", MarsAutoPistol: "火星自动手枪",
    Mauser1914: "毛瑟 1914", SmithWesson: "三号左轮", SteyrM1912: "雷佩蒂尔 M1912",
    WebFosAutoRev: "自动左轮", Webley_MK6: "韦伯利 Mk VI", NagantM1895: "纳甘左轮",
    Obrez: "奥布雷兹", SingleActionArmyRevolver: "维和者"
  }
};

let weaponGroup = "突击兵";
// Kept in sync with engine.MAX_BANNED_WEAPONS and LOADOUT_MAX_WEAPONS in the proxy.
const MAX_BANNED_WEAPONS = 256;

/* Full Chinese equipment catalog shipped as gui/data/class_equipment.json and read
   through /api/equipment. It widens the curated lists below with every variant the
   game actually ships; the configuration keeps storing the same comma-separated
   resource ids, so nothing changes for the proxy. */
const EQUIPMENT_CLASS_LABELS = { assault: "突击兵", medic: "医疗兵", support: "支援兵", scout: "侦察兵" };

function equipmentItems(catalog, field, sharedField) {
  const out = [];
  const classes = (catalog && catalog.classes) || {};
  for (const [key, label] of Object.entries(EQUIPMENT_CLASS_LABELS)) {
    const cls = classes[key] || {};
    for (const item of Array.isArray(cls[field]) ? cls[field] : []) {
      if (item && item.id) out.push([label, item]);
    }
    if (sharedField==="sidearms") for (const item of cls.sidearms || []) out.push([label, item]);
  }
  const shared = (catalog && catalog.shared) || {};
  if (sharedField && Array.isArray(shared[sharedField])) {
    for (const item of shared[sharedField]) if (item && item.id) out.push([sharedField === "sidearms" ? "通用手枪" : "手雷", item]);
  }
  return out;
}

function equipmentName(item, prefix) {
  const faction={entente:"协约国",central:"同盟国",shared:"共用"}[item.faction];
  return prefix+" "+(item.name_cn || item.short || item.id)+(faction ? " · "+faction : "");
}

function weaponGroupPalette() {
  const palette = Object.assign({}, weaponGroups);
  const variants = {};
  for (const [group, item] of equipmentItems(app.equipment, "primary", "sidearms")) {
    variants[item.id] = equipmentName(item, group);
  }
  if (Object.keys(variants).length) palette["变体（精确）"] = variants;
  return palette;
}

function renderWeaponChoices() {
  const ids = app.config.rules.banned_weapons.split(",").map(id => id.trim()).filter(Boolean);
  const selected = new Set(ids.map(id => id.toLowerCase()));
  document.getElementById("weaponCount").textContent =
    "已禁用 " + ids.length + " / " + MAX_BANNED_WEAPONS;
  const palette = weaponGroupPalette();
  if (!palette[weaponGroup]) weaponGroup = Object.keys(palette)[0];
  const groups = document.getElementById("weaponGroups");
  groups.replaceChildren();
  for (const group of Object.keys(palette)) {
    const btn = document.createElement("button");
    btn.className = "btn btn-ghost";
    btn.textContent = group;
    btn.setAttribute("aria-pressed", String(group === weaponGroup));
    btn.onclick = () => { weaponGroup = group; renderWeaponChoices(); groups.querySelector('[aria-pressed="true"]').focus(); };
    groups.append(btn);
  }
  const list = document.getElementById("weaponChoices");
  list.replaceChildren();
  for (const [id, name] of Object.entries(palette[weaponGroup] || {})) {
    const label = document.createElement("label");
    const box = document.createElement("input");
    box.type = "checkbox";
    box.value = id;
    box.checked = selected.has(id.toLowerCase());
    box.disabled = !box.checked && ids.length >= MAX_BANNED_WEAPONS;
    box.onchange = () => {
      app.config.rules.banned_weapons = (box.checked ? [...ids, id] : ids.filter(x => x.toLowerCase() !== id.toLowerCase())).join(",");
      document.getElementById("rule-banned_weapons").value = app.config.rules.banned_weapons;
      renderWeaponChoices();
      list.querySelector('input[value="' + id + '"]').focus();
      schedulePreview();
    };
    label.append(box, name);
    list.append(label);
  }
}

/* Gadget model folders confirmed from the AI module's own slot classification:
   slot 2 keys off Syringe / AmmoBag / AmmoPouch / AmmoCrate / FlareGun and slot 5
   off Bandages / MedicBag / AmmoCrate / TripWire; the mortar asset path is
   Gameplay/Gadgets/Support/Mortar/U_Mortar_HE. Only verified names are listed. */
const gadgetFolderGroups = {
  "医疗兵": {
    Syringe: "注射器 Syringe",
    MedicBag: "医疗箱 MedicBag",
    Bandages: "绷带 Bandages",
  },
  "支援兵": {
    AmmoBag: "弹药包 AmmoBag",
    AmmoPouch: "弹药袋 AmmoPouch",
    AmmoCrate: "弹药箱 AmmoCrate",
    Mortar: "迫击炮 Mortar",
  },
  "侦察兵": {
    FlareGun: "信号枪 FlareGun",
    TripWire: "绊索 TripWire",
  },
};

let gadgetGroup = "常用（整类）";
const MAX_BANNED_GADGETS = 64;

/* Verified folder names stay in one tab because they ban a whole gadget family
   at once; the catalog then adds every concrete variant and grenade by name. */
function gadgetGroupPalette() {
  const verified = {};
  for (const group of Object.values(gadgetFolderGroups)) Object.assign(verified, group);
  const palette = { "常用（整类）": verified };
  for (const [label, item] of equipmentItems(app.equipment, "gadgets", "grenades")) {
    const bucket = palette[label] || (palette[label] = {});
    bucket[item.id] = item.name_cn || item.short || item.id;
  }
  return palette;
}

function renderGadgetChoices() {
  const holder = document.getElementById("gadgetChoices");
  if (!holder) return;
  const ids = String(app.config.rules.banned_gadgets || "").split(",").map((v) => v.trim()).filter(Boolean);
  const selected = new Set(ids.map((v) => v.toLowerCase()));
  const counter = document.getElementById("gadgetCount");
  if (counter) {
    counter.textContent = "已禁用 " + ids.length + " / " + MAX_BANNED_GADGETS;
    counter.className = "pill pill-mono " + (ids.length ? "pill-warn" : "pill-neutral");
  }
  const palette = gadgetGroupPalette();
  if (!palette[gadgetGroup]) gadgetGroup = Object.keys(palette)[0];
  const groups = document.getElementById("gadgetGroups");
  groups.replaceChildren();
  for (const group of Object.keys(palette)) {
    const btn = document.createElement("button");
    btn.className = "btn btn-ghost";
    btn.type = "button";
    btn.textContent = group;
    btn.setAttribute("aria-pressed", String(group === gadgetGroup));
    btn.onclick = () => { gadgetGroup = group; renderGadgetChoices(); };
    groups.append(btn);
  }
  holder.replaceChildren();
  for (const [id, name] of Object.entries(palette[gadgetGroup] || {})) {
    const label = document.createElement("label");
    const box = document.createElement("input");
    box.type = "checkbox";
    box.value = id;
    box.checked = selected.has(id.toLowerCase());
    box.disabled = !box.checked && ids.length >= MAX_BANNED_GADGETS;
    box.onchange = () => {
      app.config.rules.banned_gadgets = (box.checked ? [...ids, id] : ids.filter((x) => x.toLowerCase() !== id.toLowerCase())).join(",");
      const field = document.getElementById("rule-banned_gadgets");
      if (field) field.value = app.config.rules.banned_gadgets;
      renderGadgetChoices();
      schedulePreview();
    };
    label.append(box, name);
    holder.append(label);
  }
}

const poolKeys=["faction_weapons","team1_faction","class_weight_assault","class_weight_medic",
  "class_weight_support","class_weight_scout","prefer_antitank_gadgets","prefer_smoke_grenade"];
function renderInfantry() {
  document.getElementById("poolRules").replaceChildren(...poolKeys.map(key=>
    createParamControl(app.config.rules,key,app.schema.rules[key],false)));
  const infantry = document.getElementById("infantryLoadout");
  infantry.replaceChildren();
  for (const key of ["ban_assault", "ban_medic", "ban_support", "ban_scout", "banned_weapons", "banned_gadgets"]) {
    infantry.appendChild(createParamControl(app.config.rules, key, app.schema.rules[key], false));
  }
  renderWeaponChoices();
  renderGadgetChoices();
}

function renderWeaponMatrix() {
  if (!app.config) return;
  const m = app.config.modules;
  const spot = app.config.spot;
  const modSw = app.config.mod_config.bots_switches;

  const mortarBanned = m.mortar_nerf.enabled && (!app.config.mortar_enabled || m.mortar_nerf.team_limit === 0);
  const mortarLimited = m.mortar_nerf.enabled && m.mortar_nerf.team_limit > 0;
  const fixedAllowed = m.fixed_weapons.enabled && m.fixed_weapons.use_frequency_pct !== 0;
  const mgAllowed = fixedAllowed && m.fixed_weapons.allow_heavy_mg;
  const grenModOff = modSw.Grenades === false;

  const tiles = [
    {
      name: "迫击炮 Mortar",
      stateClass: mortarBanned ? "state-banned" : mortarLimited ? "state-limited" : "state-stock",
      stateText: mortarBanned ? "已禁止" : mortarLimited ? `限 ${m.mortar_nerf.team_limit} 席` : "原版 8 席",
      detail: m.mortar_nerf.enabled
        ? `瞄准精度 ${m.mortar_nerf.aim_accuracy_pct}% · ${m.mortar_nerf.disable_auto_refill ? "禁自动补弹" : "允许补弹"}`
        : "限制模块已关闭",
      targetCard: "card-mod-mortar_nerf",
      tab: "weapons",
    },
    {
      name: "手雷 Grenades",
      stateClass: grenModOff ? "state-banned" : m.grenades.enabled ? "state-active" : "state-stock",
      stateText: grenModOff ? "模组关闭" : m.grenades.enabled ? "已强化" : "原版",
      detail: m.grenades.enabled
        ? `14–${m.grenades.max_distance_m}m · ≥${m.grenades.min_targets}目标 · ${m.grenades.cooldown_ticks}t`
        : "原版 14–38m / ≥2目标",
      targetCard: "card-mod-grenades",
      tab: "weapons",
    },
    {
      name: "定点重机枪 MG",
      stateClass: mgAllowed ? "state-active" : "state-banned",
      stateText: mgAllowed ? "允许上座" : "禁止上座",
      detail: mgAllowed
        ? `接近 ${m.fixed_weapons.no_target_approach_m}m · 维持 ${m.fixed_weapons.standby_hold_m}m`
        : fixedAllowed ? "其他固定炮位允许上座" : "人机停止占用新炮位",
      targetCard: "card-mod-fixed_weapons",
      tab: "weapons",
    },
    {
      name: "固定炮位",
      stateClass: fixedAllowed ? "state-active" : "state-banned",
      stateText: fixedAllowed ? "允许上座" : "禁止上座",
      detail: fixedAllowed ? `主动使用频率 ${m.fixed_weapons.use_frequency_pct}%` : "人机停止占用新炮位",
      targetCard: "card-mod-fixed_weapons",
      tab: "weapons",
    },
    {
      name: "医疗 / 弹药包",
      stateClass: modSw.Support === false ? "state-banned" : m.support.enabled ? "state-active" : "state-stock",
      stateText: modSw.Support === false ? "模组关闭" : m.support.enabled ? "主动投放" : "原版",
      detail: m.support.enabled
        ? `<${m.support.heal_health_threshold}%血 · ≤${m.support.ammo_reserve_threshold}弹 · ${m.support.search_radius_m}m`
        : "原版 <85% / ≤15 / 9m",
      targetCard: "card-mod-support",
      tab: "support_vehicles",
    },
    {
      name: "载具与乘员补位",
      stateClass: modSw.Vehicles === false ? "state-banned" : m.vehicle_crew.enabled ? "state-active" : "state-stock",
      stateText: modSw.Vehicles === false ? "模组关闭" : m.vehicle_crew.enabled ? `至多 ${m.vehicle_crew.max_seat_limit} 席` : "原版",
      detail: m.autoboard.enabled
        ? `自动上车 ${m.autoboard.max_horizontal_m}m / 队上限 ${m.autoboard.team_vehicle_cap}`
        : "自动上车已关闭",
      targetCard: "card-mod-vehicle_crew",
      tab: "support_vehicles",
    },
    {
      name: "原生自动标记",
      stateClass: spot.enable_auto_spot ? "state-active" : "state-stock",
      stateText: spot.enable_auto_spot ? "已启用" : "已关闭",
      detail: `步${spot.spot_infantry_range_m} / 车${spot.spot_vehicle_range_m} / AA${spot.spot_aa_range_m}m`,
      targetCard: "spotConfigCard",
      tab: "spot_mod",
    },
  ];

  const container = document.getElementById("weaponMatrix");
  container.innerHTML = tiles
    .map(
      (t, idx) => `
      <div class="matrix-tile ${t.stateClass}" data-idx="${idx}">
        <div class="matrix-top">
          <span class="matrix-name">${escapeHtml(t.name)}</span>
          <span class="matrix-state">${escapeHtml(t.stateText)}</span>
        </div>
        <div class="matrix-detail">${escapeHtml(t.detail)}</div>
      </div>`
    )
    .join("");

  container.querySelectorAll(".matrix-tile").forEach((el) => {
    el.addEventListener("click", () => {
      const tile = tiles[Number(el.dataset.idx)];
      switchTab(tile.tab);
      const card = document.getElementById(tile.targetCard);
      if (card) {
        card.scrollIntoView({ behavior: "smooth", block: "nearest" });
      }
    });
  });

  // Update quick toggle button label
  const banBtn = document.getElementById("btnToggleBanMortar");
  banBtn.textContent = "AI 迫击炮部署开关：" + (mortarBanned ? "关" : "开");
  banBtn.setAttribute("aria-pressed", String(!mortarBanned));
  const mgBtn = document.getElementById("btnToggleHeavyMg");
  mgBtn.disabled = !fixedAllowed;
  mgBtn.textContent = mgBtn.disabled ? "定点武器已关闭" : mgAllowed ? "禁用定点重机枪" : "允许定点重机枪";
}

/* ---------- Rendering: Module Cards ---------- */
function renderModuleCard(modId) {
  const spec = app.schema.modules[modId];
  const cfg = app.config.modules[modId];
  const meta = MODULE_META[modId] || { subtitle: "", badge: "模块" };
  const enabled = Boolean(cfg.enabled);
  const paramEntries = Object.entries(spec.parameters || {});

  const card = document.createElement("div");
  card.className = `card ${enabled ? "" : "module-disabled"}`;
  card.id = `card-mod-${modId}`;

  const head = document.createElement("div");
  head.className = "card-head";
  head.innerHTML = `
    <div>
      <h3>
        <span>${escapeHtml(spec.title)}</span>
      </h3>
      <p class="muted">${escapeHtml(meta.subtitle)}</p>
    </div>
    <label class="switch" title="启用或关闭此模块">
      <input type="checkbox" aria-label="${escapeHtml(spec.title)}" ${enabled ? "checked" : ""}>
      <span class="switch-slider"></span>
    </label>
  `;
  const toggleInput = head.querySelector("input[type=checkbox]");
  toggleInput.addEventListener("change", () => {
    cfg.enabled = toggleInput.checked;
    renderAllModuleGrids();
    schedulePreview();
  });
  card.appendChild(head);

  // Special status callouts
  if (modId === "mortar_nerf" && enabled && cfg.team_limit === 0) {
    const callout = document.createElement("div");
    callout.className = "module-callout callout-danger";
    callout.textContent = "当前每队上限为 0：人机将完全禁止通过部署路径架设迫击炮。";
    card.appendChild(callout);
  }
  if (paramEntries.length > 0) {
    const list = document.createElement("div");
    list.className = "param-list";
    for (const [key, pSpec] of paramEntries) {
      list.appendChild(createParamControl(cfg, key, pSpec, !enabled));
    }
    const details = document.createElement("details");
    details.className = "module-params";
    const summary = document.createElement("summary");
    summary.textContent = "调整参数 · " + paramEntries.length + " 项";
    details.append(summary, list);
    card.append(details);
  }

  return card;
}

function createParamControl(targetObj, key, spec, disabled) {
  const row = document.createElement("div");
  const label = spec.label || PARAM_LABELS[key] || key;

  if (spec.type === "elite_classes") {
    row.className = "param-row";
    const group = document.createElement("fieldset");
    group.className = "elite-classes";
    const title = document.createElement("legend");
    title.textContent = label;
    group.appendChild(title);
    const controls = Object.entries(spec.choices).map(([id, name]) => {
      const option = document.createElement("label");
      const box = document.createElement("input");
      box.type = "checkbox";
      box.value = id;
      box.checked = targetObj[key].split(",").includes(id);
      option.append(box, " " + name + " ");
      group.appendChild(option);
      return box;
    });
    group.addEventListener("change", () => {
      targetObj[key] = controls.filter(box => box.checked).map(box => box.value).join(",");
      schedulePreview();
    });
    const help = document.createElement("div");
    help.className = "param-desc";
    help.textContent = spec.description;
    row.append(group, help);
    return row;
  }

  if (spec.type === "weapon_ids" || spec.type === "gadget_ids") {
    row.className = "param-row";
    const caption = document.createElement("label");
    caption.className = "param-label";
    caption.textContent = label;
    const input = document.createElement("input");
    input.type = "text";
    input.id = "rule-" + key;
    caption.htmlFor = input.id;
    input.value = targetObj[key];
    input.disabled = disabled;
    const gadgets = spec.type === "gadget_ids";
    input.placeholder = gadgets ? "FlareGun, Mortar" : "RemingtonM10, ColtM1911";
    input.addEventListener("input", () => {
      targetObj[key] = input.value;
      if (gadgets) renderGadgetChoices();
      else renderWeaponChoices();
      schedulePreview();
    });
    const help = document.createElement("div");
    help.className = "param-desc";
    help.textContent = spec.description;
    row.append(caption, input, help);
    return row;
  }

  if (spec.type === "bool") {
    row.className = "param-row param-inline";
    row.innerHTML = `
      <div>
        <div class="param-label">${escapeHtml(label)}</div>
        <div class="param-desc">${escapeHtml(spec.description || "")}</div>
      </div>
      <label class="switch">
        <input type="checkbox" ${targetObj[key] ? "checked" : ""} ${disabled ? "disabled" : ""}>
        <span class="switch-slider"></span>
      </label>
    `;
    const cb = row.querySelector("input");
    cb.setAttribute("aria-label", label);
    cb.addEventListener("change", () => {
      targetObj[key] = cb.checked;
      schedulePreview();
    });
    return row;
  }

  row.className = "param-row";
  const head = document.createElement("div");
  head.className = "param-head";
  const lblEl = document.createElement("span");
  lblEl.className = "param-label";
  lblEl.textContent = label;
  const hintEl = document.createElement("span");
  hintEl.className = "param-hint";
  hintEl.textContent = fmtValueHint(key, targetObj[key], spec);
  head.append(lblEl, hintEl);
  row.appendChild(head);

  if (spec.type === "enum") {
    const seg = document.createElement("div");
    seg.className = "segmented";
    for (const choice of spec.choices) {
      const btn = document.createElement("button");
      btn.type = "button";
      btn.disabled = disabled;
      btn.className = `seg-btn ${targetObj[key] === choice ? "active" : ""}`;
      if (key === "max_distance_m") {
        btn.textContent = `${choice} m`;
      } else if (key === "contact_mode") {
        btn.textContent = choice === "fast" ? "快速 (0.8 / 0.4s)" : "原版 (5.0 / 2.25s)";
      } else if (key === "prefer_vcache_or_pcores") {
        btn.textContent = {auto: "自动", soft: "软优选", force: "强制优选", all: "全部核心（旧版）", off: "关闭"}[choice];
      } else if (key === "faction_weapons" || key === "team1_faction") {
        btn.textContent = {off:"关闭", loose:"宽松", strict:"严格", entente:"协约国", central:"同盟国"}[choice];
      } else {
        btn.textContent = String(choice);
      }
      btn.addEventListener("click", () => {
        targetObj[key] = choice;
        seg.querySelectorAll(".seg-btn").forEach((b) => b.classList.remove("active"));
        btn.classList.add("active");
        hintEl.textContent = fmtValueHint(key, choice, spec);
        schedulePreview();
      });
      seg.appendChild(btn);
    }
    row.appendChild(seg);
  } else {
    // int or float slider + number input
    const isInt = spec.type === "int";
    const respawnInput = targetObj === app.config?.respawn;
    const secondsInput = respawnInput && key === "seconds";
    const step = isInt ? (spec.max - spec.min >= 1000 ? 10 : 1) : floatStep(spec);
    const wrap = document.createElement("div");
    wrap.className = "slider-control";

    const slider = document.createElement("input");
    slider.type = "range";
    slider.min = String(spec.min);
    slider.max = String(spec.max);
    slider.step = String(step);
    slider.value = String(targetObj[key]);
    slider.disabled = disabled;
    slider.setAttribute("aria-label", label);

    const num = document.createElement("input");
    num.type = "number";
    num.className = "num-input";
    num.min = String(spec.min);
    num.max = String(spec.max);
    num.step = secondsInput ? "any" : String(isInt ? 1 : step);
    num.value = String(targetObj[key]);
    num.disabled = disabled;
    num.setAttribute("aria-label", label);

    const applyNum = (raw) => {
      const parsed = isInt ? parseInt(raw, 10) : parseFloat(raw);
      if (Number.isNaN(parsed)) return;
      const clamped = Math.min(spec.max, Math.max(spec.min, parsed));
      const finalVal = secondsInput ? clamped : isInt ? Math.round(clamped) : Math.round(clamped * 1000) / 1000;
      targetObj[key] = finalVal;
      slider.value = String(finalVal);
      num.value = String(finalVal);
      hintEl.textContent = fmtValueHint(key, finalVal, spec);
      if (key === "aim_accuracy_pct" || key === "use_frequency_pct") renderWeaponMatrix();
      if (key === "team_limit") {
        // Re-render card callout when toggling mortar limit to/from 0
        renderAllModuleGrids();
      }
      schedulePreview();
    };

    slider.addEventListener("input", () => applyNum(slider.value));
    if (respawnInput || key === "respawn_cooldown_s" || key === "shotgun_reaction_ms") num.addEventListener("input", () => {
      if (num.value !== "" && num.validity.valid) {
        targetObj[key] = num.valueAsNumber;
        slider.value = num.value;
        hintEl.textContent = fmtValueHint(key, targetObj[key], spec);
        schedulePreview();
      }
    });
    num.addEventListener("change", () => applyNum(num.value));
    if (!respawnInput && key !== "respawn_cooldown_s") wrap.appendChild(slider);
    wrap.appendChild(num);
    row.appendChild(wrap);
  }

  if (spec.description) {
    const desc = document.createElement("div");
    desc.className = "param-desc";
    desc.textContent = spec.description;
    row.appendChild(desc);
  }
  return row;
}

function renderAllModuleGrids() {
  const renderGroup = (containerId, modIds) => {
    const el = document.getElementById(containerId);
    const expanded = new Set([...el.querySelectorAll("details[open]")].map(d => d.parentNode.id));
    el.innerHTML = "";
    for (const id of modIds) {
      if (app.schema.modules[id]) {
        const card = renderModuleCard(id);
        if (expanded.has(card.id)) card.querySelector("details").open = true;
        el.appendChild(card);
      }
    }
  };
  renderGroup("weaponsModuleGrid", MODULE_GROUPS.weapons);
  renderGroup("supportVehiclesGrid", MODULE_GROUPS.support_vehicles);
  document.getElementById("aircraftSettings").replaceChildren(...Object.entries(app.schema.aircraft).map(([key, spec]) =>
    createParamControl(app.config.aircraft, key, spec, false)));
  renderVehicleClaims();
  renderGroup("tacticsGrid", MODULE_GROUPS.tactics);
}

function renderVehicleClaims() {
  const container = document.getElementById("vehicleClaimSettings");
  if (!container || !app.schema.vehicle_claims) return;
  const open = new Set(Array.from(container.querySelectorAll("details[open]"), el => el.dataset.group));
  const groups = new Map();
  for (const [key, spec] of Object.entries(app.schema.vehicle_claims)) {
    if (!groups.has(spec.group)) {
      const fold = document.createElement("details");
      fold.className = "fold";
      fold.dataset.group = spec.group;
      fold.open = open.has(spec.group);
      const heading = document.createElement("summary");
      heading.textContent = spec.group;
      fold.append(heading);
      groups.set(spec.group, fold);
    }
    groups.get(spec.group).append(createParamControl(app.config.vehicle_claims, key, spec, false));
  }
  container.replaceChildren(...groups.values());
}

function renderRespawnSettings() {
  const container = document.getElementById("respawnSettings");
  if (!container || !app.schema.respawn) return;
  const settings = app.config.respawn;
  const master = createParamControl(settings, "enabled", app.schema.respawn.enabled, false);
  const controls = ["seconds", "apply_to_bots"].map(key =>
    createParamControl(settings, key, app.schema.respawn[key], !settings.enabled));
  const toggle = master.querySelector("input");
  toggle.addEventListener("change", () => {
    for (const row of controls) {
      for (const input of row.querySelectorAll("input")) input.disabled = !toggle.checked;
    }
  });
  const extra = createParamControl(settings, "bot_extra_seconds", app.schema.respawn.bot_extra_seconds, false);
  container.replaceChildren(master, ...controls, extra);
}

/* ---------- Rendering: Weapon Extensions ---------- */
function renderWeaponExtensions() {
  const grid = document.getElementById("weaponExtensionsGrid");
  const list = app.schema.weapon_extensions || [];
  grid.innerHTML = "";
  for (const ext of list) {
    const available = ext.status === "available";
    const card = document.createElement("div");
    card.className = `ext-card ${available ? "ext-available" : ""}`;
    if (available) {
      const checked = Boolean(app.config.weapon_extensions[ext.id]);
      card.innerHTML = `
        <div class="ext-head">
          <strong>${escapeHtml(ext.title)}</strong>
          <label class="switch">
            <input type="checkbox" ${checked ? "checked" : ""}>
            <span class="switch-slider"></span>
          </label>
        </div>
        <p class="ext-desc">${escapeHtml(ext.description)}</p>
        <div class="module-meta"><span>${ext.patch_count} 条补丁 · ${ext.default ? "默认启用" : "默认关闭"}</span></div>
      `;
      const cb = card.querySelector("input");
      cb.setAttribute("aria-label", ext.title);
      cb.addEventListener("change", () => {
        if (cb.checked) app.config.weapon_extensions[ext.id] = true;
        else delete app.config.weapon_extensions[ext.id];
        schedulePreview();
      });
    } else {
      card.innerHTML = `
        <div class="ext-head">
          <strong>${escapeHtml(ext.title)}</strong>
          <span class="pill pill-info">预留扩展槽</span>
        </div>
        <p class="ext-desc">${escapeHtml(ext.description)}</p>
      `;
    }
    grid.appendChild(card);
  }
}

/* ---------- Rendering: AutoSpot + Proxy Status + Mod Config ---------- */
const COMBAT_SIGHT_KEYS = ["shotgun_reaction_ms", "smoke_sight"];

function renderCombatSight() {
  const controls = document.getElementById("combatSightControls");
  controls.replaceChildren(...COMBAT_SIGHT_KEYS.map((key) =>
    createParamControl(app.config.rules, key, app.schema.rules[key], false)));
  document.getElementById("combatSightRecommended").onclick = () => {
    Object.assign(app.config.rules, { shotgun_reaction_ms: 400, smoke_sight: true });
    renderCombatSight();
    document.getElementById("combatSightRecommended").focus();
    schedulePreview();
    toast("已选中 400 ms 和烟雾遮挡，点「一键部署」生效");
  };
}

function renderExperiment() {
  const eliteCard = document.getElementById("chkEliteAiCard");
  const relief = document.getElementById("chkDefenderRelief");
  if (!eliteCard || !relief) return;
  eliteCard.checked = Boolean(app.config.elite_kits.enabled);
  document.getElementById("chkEliteAI").checked = eliteCard.checked;
  relief.checked = Boolean(app.config.tweak_operations && app.config.tweak_operations.defender_reinforcements);
  eliteCard.onchange = () => setEliteEnabled(eliteCard.checked);
  relief.onchange = () => {
    app.config.tweak_operations.defender_reinforcements = relief.checked;
    schedulePreview();
    toast(relief.checked ? "已开启防守方增援（实验，需要重新部署）" : "已关闭防守方增援（重新部署生效）", relief.checked ? "warn" : "ok");
  };
  refreshEliteAiHint();
}

const ELITE_RESOURCE_GUIDE = "人机精英兵是可选进阶功能。请先在 Frosty 中应用对应方案，生成 ModData 后重新扫描。不需要人机精英兵时请保持取消勾选。";

function refreshEliteAiHint() {
  const hint = document.getElementById("eliteAiCardHint");
  if (!hint) return;
  const profiles = app.launchOptions?.profiles;
  const selected = app.launchOptions?.profile;
  const ready = selected?.custom ? selected.ready && selected.elite_ai_ready
    : profiles?.elite?.ready || profiles?.auto?.elite_ai_ready || profiles?.["elite-frontline"]?.ready;
  hint.textContent = ready && !app.eliteNotice
    ? (selected?.custom ? "所选自定义方案的人机精英兵资源已就绪。"
      : "PostSpawn 人机资源已就绪。部署后可在「启动选项」选择对应方案。")
    : ELITE_RESOURCE_GUIDE;
  hint.className = app.eliteNotice || (app.inspectData && profiles && !ready)
    ? "module-callout callout-warn" : "muted";
}

function renderSpotAndModTab() {
  renderRespawnSettings();
  renderCombatSight();
  renderExperiment();
  // 1. AutoSpot card
  const spotCard = document.getElementById("spotConfigCard");
  spotCard.innerHTML = "";
  const spotEnabled = Boolean(app.config.spot.enable_auto_spot);
  const head = document.createElement("div");
  head.className = "card-head";
  head.innerHTML = `
    <div>
      <h3>启用自动标记</h3>
      <p class="muted">在场景和小地图上标出 AI 发现的敌人。</p>
    </div>
    <label class="switch">
      <input type="checkbox" ${spotEnabled ? "checked" : ""}>
      <span class="switch-slider"></span>
    </label>
  `;
  head.querySelector("input").addEventListener("change", (e) => {
    app.config.spot.enable_auto_spot = e.target.checked;
    renderSpotAndModTab();
    schedulePreview();
  });
  spotCard.appendChild(head);

  const spotList = document.createElement("div");
  spotList.className = "param-list";
  for (const [key, spec] of Object.entries(app.schema.spot)) {
    if (key === "enable_auto_spot") continue;
    spotList.appendChild(createParamControl(app.config.spot, key, spec, !spotEnabled));
  }
  spotCard.appendChild(spotList);

  // 2. Proxy status card
  renderProxyStatusCard();

  const rulesCard = document.getElementById("rulesCard");
  rulesCard.innerHTML = `<div class="card-head"><div><h3>离线对局设置</h3><p class="muted">部署到游戏目录后，重启离线游戏生效。这些设置需要配套的代理 DLL。</p></div></div>`;
  const rulesList = document.createElement("div");
  rulesList.className = "param-list";
  for (const [key, spec] of Object.entries(app.schema.rules)) {
    if (COMBAT_SIGHT_KEYS.includes(key) || poolKeys.includes(key) || key.startsWith("ban_") || key === "banned_weapons" || key === "banned_gadgets") continue;
    rulesList.appendChild(createParamControl(app.config.rules, key, spec, false));
  }
  rulesCard.appendChild(rulesList);

  const eliteCard = document.getElementById("eliteCard");
  eliteCard.innerHTML = `
    <p class="muted">使用玩家菜单时，启动选项选「按已部署的人机和玩家开关匹配」。游戏内表现仍待实测。</p>
    <details class="fold"><summary>准备 Frosty 资源</summary>
      <p>运行包内「准备精英兵资源.bat」导出资源，保留原有模组，在 Frosty Mod Manager 中应用所需组合。</p>
      <ul><li>人机使用 <code>BF1-Bot-Elite-Deploy.fbmod</code>。自动匹配可用 <code>BF1Bot-Elite-AI</code>，PostSpawn 专用方案名为 <code>BF1Bot-Elite-AI-PostSpawn</code>。</li>
      <li>玩家使用 <code>BF1-Player-Elite-Menu.fbmod</code>，方案名为 <code>BF1Bot-Elite-Player</code>。</li>
      <li>同时启用时，把同一版本导出的两个包加入 <code>BF1Bot-Elite-Both</code>。</li></ul>
      <p>每队名额为 0 或职业全未勾选时，自动匹配会跳过人机资源。通用旧人机资源需 1.1.0 以上，玩家菜单需 1.2.0 以上。3.6.14 的专用 PostSpawn 方案按实际已应用的资源识别。</p>
    </details>`;
  const eliteList = document.createElement("div");
  eliteList.className = "param-list";
  for (const [key, spec] of Object.entries(app.schema.elite_kits)) {
    if (key === "enabled") continue;
    eliteList.appendChild(createParamControl(app.config.elite_kits, key,
      key === "player_enabled" ? {...spec, label: "玩家部署菜单（实验）"} : spec, false));
  }
  eliteCard.appendChild(eliteList);

  const performance = document.getElementById("performanceSettings");
  performance.replaceChildren(...Object.entries(app.schema.performance).map(([key, spec]) =>
    createParamControl(app.config.performance, key, spec, false)));

  const hint=document.createElement("p");
  hint.className="muted";
  const t=app.inspectData?.patch_log?.topology;
  hint.textContent=t ? `上次启动：L3 缓存 ${t.l3_top} / ${t.l3_next} MB，${t.tiers} 个能效层级；`+
    (t.applied==="1" ? `${t.requested} 已选择 ${t.cores} 个物理核心 / ${t.threads} 个逻辑处理器。` : "未改变核心选择。") :
    "读取游戏目录后，这里会显示代理最近一次启动识别的 CPU 拓扑。";
  performance.append(hint);
  renderOperationsCard();

  // 3. Mod config card
  const modCard = document.getElementById("modConfigCard");
  modCard.innerHTML = `
    <div class="card-head">
      <div>
        <h3>原模组配置（[Bots] / MapList.txt）</h3>
        <p class="muted">「初始人机数量」写 <code>config.txt</code> 的 <code>[Bots] Count</code>，需在部署页勾选“同步更新 config.txt”才会写入。「对局模式」写游戏目录的 <code>MapList.txt</code>：选好模式即随部署写入，只替换每行第二段，地图路径与重复次数不变。</p>
      </div>
    </div>
  `;
  const list = document.createElement("div");
  list.className = "param-list";

  // bots count
  const botsRow = document.createElement("div");
  botsRow.className = "param-row";
  botsRow.innerHTML = `
    <div class="param-head">
      <span class="param-label">初始人机数量（[Bots] Count）</span>
      <span class="param-hint" id="modBotsHint">${app.config.mod_config.bots == null ? "保留原值" : `${app.config.mod_config.bots} 人机`}</span>
    </div>
    <div class="dir-bar">
      <input type="number" id="modBotsInput" min="0" max="255" placeholder="留空 = 保留文件现有值" value="${app.config.mod_config.bots ?? ""}">
      <button type="button" class="btn btn-ghost btn-sm" id="btnClearModBots">保留原值</button>
    </div>
  `;
  const botsInput = botsRow.querySelector("#modBotsInput");
  const botsHint = botsRow.querySelector("#modBotsHint");
  botsInput.addEventListener("change", () => {
    const raw = botsInput.value.trim();
    if (raw === "") {
      app.config.mod_config.bots = null;
    } else {
      const n = Math.max(0, Math.min(255, parseInt(raw, 10) || 0));
      app.config.mod_config.bots = n;
      botsInput.value = String(n);
    }
    botsHint.textContent = app.config.mod_config.bots == null ? "保留原值" : `${app.config.mod_config.bots} 人机`;
    schedulePreview();
  });
  botsRow.querySelector("#btnClearModBots").addEventListener("click", () => {
    app.config.mod_config.bots = null;
    botsInput.value = "";
    botsHint.textContent = "保留原值";
    schedulePreview();
  });
  list.appendChild(botsRow);

  for (const [key,label] of [["MaxVehicleCrewPerTeam","每队载具乘员上限"],["UnlockAll","玩家装备全解锁"]]) {
    const row=document.createElement("label");
    row.className="param-row param-inline";
    row.textContent=label+" ";
    const v=app.config.mod_config[key];
    const field=document.createElement(key==="UnlockAll" ? "select" : "input");
    if (key==="UnlockAll") {
      for (const [value,name] of [["","保留原值"],["1","开启"],["0","关闭"]]) field.add(new Option(name,value));
    } else { field.type="number"; field.min=0; field.max=255; field.placeholder="留空保留"; }
    field.value=v==null ? "" : String(Number(v));
    field.onchange=()=>{app.config.mod_config[key]=field.value==="" ? null :
      key==="UnlockAll" ? field.value==="1" : Number(field.value); stageGameplay(); schedulePreview();};
    row.append(field); list.append(row);
  }

  // mode selector
  const modeRow = document.createElement("div");
  modeRow.className = "param-row";
  const modeChoices = app.schema.map_list.mode.choices || [];
  modeRow.innerHTML = `
    <div class="param-head">
      <span class="param-label">对局模式（MapList.txt）</span>
      <span class="param-hint">${escapeHtml(app.config.map_list.mode || "不改动")}</span>
    </div>
    <select id="modModeSelect">
      <option value="">（保留 MapList.txt 现有值）</option>
      ${modeChoices
        .map(
          (m) =>
            `<option value="${escapeHtml(m)}" ${app.config.map_list.mode === m ? "selected" : ""}>${escapeHtml(MODE_LABELS[m] || m)}</option>`
        )
        .join("")}
    </select>
  `;
  modeRow.querySelector("#modModeSelect").addEventListener("change", (e) => {
    app.config.map_list.mode = e.target.value || null;
    modeRow.querySelector(".param-hint").textContent = app.config.map_list.mode || "不改动";
    schedulePreview();
  });
  list.appendChild(modeRow);

  // [Bots] tri-state switches, folded so the card stays scannable
  const switchBox = document.createElement("details");
  switchBox.className = "fold";
  switchBox.innerHTML = '<summary>原生 [Bots] 子开关（' +
    Object.keys(app.schema.mod_config.bots_switches).length + ' 项，默认全部「保留」）</summary>';
  const switchList = document.createElement("div");
  switchList.className = "param-list";
  switchBox.appendChild(switchList);
  for (const swName of Object.keys(app.schema.mod_config.bots_switches)) {
    const swRow = document.createElement("div");
    swRow.className = "param-row param-inline";
    const curVal = app.config.mod_config.bots_switches[swName];
    swRow.innerHTML = `
      <div>
        <div class="param-label">${escapeHtml(MOD_SWITCH_LABELS[swName] || swName)}</div>
        <div class="param-desc">[Bots] ${escapeHtml(swName)} 原生配置开关</div>
      </div>
      <div class="segmented">
        <button type="button" class="seg-btn ${curVal === null ? "active" : ""}" data-v="null">保留</button>
        <button type="button" class="seg-btn ${curVal === true ? "active-ok" : ""}" data-v="true">开启</button>
        <button type="button" class="seg-btn ${curVal === false ? "active-danger" : ""}" data-v="false">关闭</button>
      </div>
    `;
    swRow.querySelectorAll(".seg-btn").forEach((btn) => {
      btn.addEventListener("click", () => {
        const raw = btn.dataset.v;
        app.config.mod_config.bots_switches[swName] = raw === "null" ? null : raw === "true";
        renderSpotAndModTab();
        schedulePreview();
      });
    });
    switchList.appendChild(swRow);
  }

  list.appendChild(switchBox);
  modCard.appendChild(list);
}

/* ---------- Rendering: Operations tickets (config.txt / [Operations]) ---------- */
const OPERATION_LABELS = {
  InitialTickets: "初始兵力（每批次）",
  Battalion2Tickets: "第 2 批次兵力",
  Battalion3Tickets: "第 3 批次兵力",
  Battalion4Tickets: "第 4 批次兵力",
  SectorMinimumTickets: "进入新区最少补票",
  RetreatKillTickets: "撤退击杀返票",
};

function renderOperationsCard() {
  const card = document.getElementById("operationsCard");
  if (!card) return;
  card.replaceChildren();
  const head = document.createElement("div");
  head.className = "card-head";
  head.innerHTML = `
    <div>
      <h3>行动模式兵力</h3>
      <p class="muted">写入原模组 <code>config.txt</code> 的 <code>[Operations]</code>。填 <code>-1</code> 表示沿用原版数值；部署后重启离线游戏生效。</p>
    </div>
    <button id="btnResetOperations" class="btn btn-ghost btn-sm" type="button">全部还原</button>
  `;
  card.appendChild(head);

  const list = document.createElement("div");
  list.className = "param-list";
  const values = app.config.operations;
  for (const [key, spec] of Object.entries(app.schema.operations)) {
    const row = document.createElement("div");
    row.className = "param-row";
    const rowHead = document.createElement("div");
    rowHead.className = "param-head";
    const label = document.createElement("span");
    label.className = "param-label";
    label.textContent = OPERATION_LABELS[key] || key;
    const hint = document.createElement("span");
    hint.className = "param-hint";
    rowHead.append(label, hint);
    row.appendChild(rowHead);

    const stock = Number.isFinite(spec.stock) ? spec.stock : spec.default;
    const bar = document.createElement("div");
    bar.className = "dir-bar";
    const input = document.createElement("input");
    input.type = "number";
    input.id = "op-" + key;
    input.min = String(stock);
    input.max = String(spec.max);
    input.step = "1";
    input.value = String(values[key]);
    const reset = document.createElement("button");
    reset.type = "button";
    reset.className = "btn btn-ghost btn-sm";
    reset.textContent = "原版";
    const paint = () => {
      const isStock = values[key] === stock;
      hint.textContent = isStock ? "原版数值" : `自定义 ${values[key]}`;
    };
    const apply = () => {
      const raw = input.value.trim();
      let value = stock;
      if (raw !== "") {
        const parsed = Number.parseInt(raw, 10);
        if (Number.isFinite(parsed)) {
          // The native reader only accepts the stock sentinel or the shown range.
          value = parsed === stock ? stock : Math.max(spec.min, Math.min(spec.max, parsed));
        }
      }
      values[key] = value;
      input.value = String(value);
      paint();
      schedulePreview();
    };
    input.addEventListener("change", apply);
    reset.addEventListener("click", () => {
      values[key] = stock;
      input.value = String(stock);
      paint();
      schedulePreview();
    });
    bar.append(input, reset);
    row.appendChild(bar);
    paint();
    list.appendChild(row);
  }
  card.appendChild(list);

  card.querySelector("#btnResetOperations").addEventListener("click", () => {
    for (const [key, spec] of Object.entries(app.schema.operations)) {
      app.config.operations[key] = spec.default;
    }
    renderOperationsCard();
    schedulePreview();
    toast("行动模式兵力已全部还原为原版数值");
  });
}

function renderProxyStatusCard() {
  const card = document.getElementById("proxyStatusCard");
  const st = app.proxyStatus;
  const compileCmd = "powershell -ExecutionPolicy Bypass -File .\\proxy\\build.ps1";
  if (!st) {
    card.innerHTML = `<div class="card-head"><h3>代理 DLL 编译状态</h3></div><p class="muted">检查中…</p>`;
    return;
  }
  const hasDll = st.dll && st.dll.exists;
  const needsBuild = st.needs_recompile;
  const badgeClass = !hasDll ? "pill-warn" : needsBuild ? "pill-warn" : "pill-ok";
  const badgeText = !hasDll ? "尚未本地编译" : needsBuild ? "源码已更新，需重编译" : "最新可用";

  card.innerHTML = `
    <div class="card-head">
      <div>
        <h3>代理 DLL 状态</h3>
        <p class="muted">自定义自动标记距离与冷却由新版 <code>proxy.c</code> 读取；若仅使用默认 175/425/500m 与 6/7.5s 冷却，原 v3.3 代理仍可直接工作。</p>
      </div>
      <span class="pill ${badgeClass}">${badgeText}</span>
    </div>
    <div class="module-callout ${needsBuild ? "callout-warn" : "callout-ok"}">
      ${hasDll ? `部署来源 <code>${escapeHtml(st.dll.path)}</code>（${fmtBytes(st.dll.size)}）。` : "仓库按规则不包含编译后的 dinput8.dll。"}
      ${st.gcc_available ? `已检测到 gcc：${escapeHtml(st.gcc_path)}` : "当前环境未检测到 MSYS2 gcc，请在安装 MSYS2 ucrt64 的环境下运行下方命令编译。"}
    </div>
    <div class="cmd-copy-row">
      <div class="cmd-box">${escapeHtml(compileCmd)}</div>
      <button type="button" class="btn btn-ghost btn-sm" id="btnCopyBuildCmd">复制命令</button>
    </div>
  `;
  card.querySelector("#btnCopyBuildCmd").addEventListener("click", () => {
    navigator.clipboard.writeText(compileCmd).then(() => toast("已复制编译命令"));
  });

  renderProxyDeployOption();
}

function renderProxyDeployOption() {
  const dll = app.proxyStatus?.dll;
  const d = app.inspectData;
  const blocked = Boolean(d?.proxy_downgrade_blocked);
  const installHint = d?.proxy_install_hint;
  const chkProxy = document.getElementById("chkCopyProxyDll");
  const hintProxy = document.getElementById("copyProxyHint");
  const warning = document.getElementById("proxyDeployWarning");
  if (app.compat) {
    warning.classList.remove("hidden");
    const labels = {steam:"纯正版", msk:"纯 MSK", patch:(d?.native_name || "AI Patch") + " 文件匹配", unknown:"未通过检查"};
    warning.textContent = (labels[d?.installation] || "请扫描游戏目录") + "。" +
      (d?.layout_error || "仅部署补丁表、标记和微调文本。MSK 配置、名单、地图和 DLL 保持原样。");
    chkProxy.disabled = true;
    chkProxy.checked = false;
    hintProxy.textContent = "（只读）";
    return;
  }
  warning.classList.toggle("hidden", !blocked && !installHint);
  warning.textContent = blocked
    ? `游戏目录已安装 v${d.installed_version}，高于此配置台 ${app.schema.release}。已禁止覆盖 dinput8.dll；请从新版补丁包打开「参数控制台.bat」。仍可只部署配置。`
    : installHint || "";
  chkProxy.disabled = blocked || Boolean(installHint) || !dll?.exists;
  if (chkProxy.disabled) {
    chkProxy.checked = false;
    if (blocked || installHint) delete chkProxy.dataset.userChoice;
  } else if (!chkProxy.dataset.userChoice) {
    chkProxy.checked = Boolean(d?.proxy_update_available);
  }
  hintProxy.textContent = blocked ? "（已禁止降级）" : installHint ? "（可单独部署配置）" : dll?.exists
    ? `（${fmtBytes(dll.size)}，旧代理可用此版本更新时默认同步）`
    : "（需先编译生成 proxy/dinput8.dll）";
}

/* ---------- Rendering: Presets ---------- */
const airClaims = ["fighter","attack_plane","bomber","heavy_bomber","coastal_airship"];
const vehicleSwitches = ["Vehicles","VehicleDeploy","VehicleDrive","Aircraft","AircraftCombat","Cavalry","Behemoths","WaterTransport","AutoBoard"];
const quickRules = {
  trip: {label:"禁绊雷", ids:["U_TripWireBomb","U_TripWireGas","U_TripWireBurn"]},
  mortar: {label:"禁迫击炮", ids:["Mortar"], switches:["Mortars"],
           set:{"mortar_enabled":false,"modules.mortar_nerf.enabled":true,"modules.mortar_nerf.team_limit":0}},
  aa: {label:"禁防空炮", claims:["stationary_aa"]},
  air: {label:"禁飞机", switches:["Aircraft","AircraftCombat"], claims:airClaims},
  foot: {label:"纯步兵", switches:vehicleSwitches, allClaims:true},
};
let quickOwner, quickPrevious = {}, chosenScenario = "";
function quickFields(config, rule) {
  const fields = {...rule.set};
  for (const key of rule.switches || []) fields["mod_config.bots_switches."+key]=false;
  for (const key of rule.allClaims ? Object.keys(config.vehicle_claims) : rule.claims || [])
    fields["vehicle_claims."+key]=0;
  return fields;
}
function quickTarget(config, path) {
  const parts=path.split("."), key=parts.pop();
  return [parts.reduce((obj,part)=>obj[part], config),key];
}
function quickActive(config, rule) {
  const ids=config.rules.banned_gadgets.toLowerCase().split(",").map(x=>x.trim());
  return (rule.ids || []).every(id=>ids.includes(id.toLowerCase())) &&
    Object.entries(quickFields(config,rule)).every(([path,value])=>{
      const [obj,key]=quickTarget(config,path); return obj[key]===value;
    });
}
function setQuickRule(config,id,on,base) {
  if (quickOwner!==config) { quickOwner=config; quickPrevious={}; }
  const rule=quickRules[id], previous=quickPrevious[id] || {};
  for (const [path,value] of Object.entries(quickFields(config,rule))) {
    const [obj,key]=quickTarget(config,path), [defaults,k]=quickTarget(base,path);
    if (on) { previous[path]=obj[key]; obj[key]=value; }
    else obj[key]=previous[path] ?? defaults[k] ?? true; // write an explicit upstream value to lift a ban
  }
  let ids=config.rules.banned_gadgets.split(",").map(s=>s.trim()).filter(Boolean);
  for (const item of rule.ids || []) {
    const has=ids.some(s=>s.toLowerCase()===item.toLowerCase());
    if (on) { previous[item]=has; if (!has) ids.push(item); }
    else if (!previous[item]) ids=ids.filter(s=>s.toLowerCase()!==item.toLowerCase());
  }
  config.rules.banned_gadgets=ids.join(",");
  config.rules.upstream_only=false;
  if (on) quickPrevious[id]=previous; else delete quickPrevious[id];
}
function stageGameplay() {
  document.getElementById("chkWriteModConfig").checked=!app.compat;
  chosenScenario="";
}
function editNames(text) {
  const seen=new Set(), names=[];
  for (const line of text.split(/\r\n|\n|\r/)) {
    const name=line.trim(), key=name.toLowerCase();
    if (name && !seen.has(key)) { names.push(name); seen.add(key); }
  }
  app.config.bot_names=names;
  document.getElementById("nameCount").textContent=names.length ? `去重后 ${names.length} 个名字` : "使用自动组合呼号";
  schedulePreview();
}
function renderHome() {
  const home=document.getElementById("homeScenarios");
  if (!home || !app.config?.vehicle_claims) return;
  home.replaceChildren();
  for (const p of app.presets.filter(p=>p.builtin)) {
    const button=document.createElement("button");
    button.type="button"; button.className="btn btn-secondary scenario-button";
    button.setAttribute("aria-pressed", String(chosenScenario===p.id));
    const title=document.createElement("strong"), desc=document.createElement("small");
    title.textContent=p.name; desc.textContent=p.description;
    button.append(title,desc); button.onclick=()=>applyPresetById(p.id); home.append(button);
  }
  const wrap=document.getElementById("quickRules"); wrap.replaceChildren();
  const foot=quickActive(app.config, quickRules.foot);
  for (const [id,rule] of Object.entries(quickRules)) {
    const label=document.createElement("label"), input=document.createElement("input");
    input.type="checkbox"; input.checked=quickActive(app.config,rule);
    input.disabled=foot && (id==="aa" || id==="air");
    input.onchange=()=>{
      setQuickRule(app.config,id,input.checked,app.schema.default_config);
      stageGameplay(); renderAllControls(); schedulePreview();
    };
    label.append(input,document.createTextNode(rule.label)); wrap.append(label);
  }
  document.getElementById("quickRulesHint").textContent=app.config.rules.upstream_only ?
    "当前只加载原版模组。选择其他场景或服规可重新启用补丁。" :
    foot ? "纯步兵已禁用载具和固定炮位。" : "只调整所选服规，保留其他禁用清单。";
  const mod=app.config.mod_config, aim=document.getElementById("homeAim"), value=document.getElementById("homeAimValue");
  aim.value=mod.AimErrorPercent ?? 100;
  value.textContent=mod.AimErrorPercent===null ? "保留原值" : aim.value+"%";
  aim.oninput=()=>{ mod.AimErrorPercent=Number(aim.value); value.textContent=aim.value+"%";
    app.config.rules.upstream_only=false; stageGameplay(); schedulePreview(); };
  const enabled=document.getElementById("homeNamesEnabled");
  enabled.checked=app.config.rules.random_bot_names;
  enabled.onchange=()=>{app.config.rules.random_bot_names=enabled.checked; renderAllControls(); schedulePreview();};
  const box=document.getElementById("homeNames");
  box.value=(app.config.bot_names || []).join("\n");
  box.oninput=()=>editNames(box.value);
  box.onblur=()=>{box.value=(app.config.bot_names || []).join("\n");};
  document.getElementById("nameCount").textContent=app.config.bot_names?.length ?
    `${app.config.bot_names.length} 个名字` : "未指定名单时使用自动组合呼号";
  const use=text=>{app.config.rules.random_bot_names=true; editNames(text); renderAllControls();};
  document.getElementById("useBuiltinNames").onclick=async()=>{
    try { use((await api("GET","/api/names")).names.join("\n")); } catch(err) { toast(err.message,"danger"); }
  };
  document.getElementById("importNames").onchange=async e=>{
    const file=e.target.files[0]; if (!file) return;
    if (/^config\.txt(?:\.|$)/i.test(file.name)) {
      e.target.value=""; toast("不能把原模组配置或其备份用作人机名单。","danger"); return;
    }
    try {
      const bytes=await file.arrayBuffer(); let text;
      try { text=new TextDecoder("utf-8",{fatal:true}).decode(bytes); }
      catch { text=new TextDecoder("gbk",{fatal:true}).decode(bytes); }
      use(text);
    } catch { toast("无法读取名单，请使用 UTF-8 或 GBK 文本。","danger"); }
    e.target.value="";
  };
}

function renderPresets() {
  // Quick dropdown
  const sel = document.getElementById("quickPresetSelect");
  const prevVal = sel.value;
  sel.innerHTML = app.presets
    .map((p) => `<option value="${escapeHtml(p.id)}">${p.builtin ? "[内置] " : "[自定义] "}${escapeHtml(p.name)}</option>`)
    .join("");
  if (app.presets.some((p) => p.id === prevVal)) sel.value = prevVal;

  // Full grid
  const grid = document.getElementById("presetGrid");
  grid.innerHTML = "";
  for (const preset of app.presets) {
    const card = document.createElement("div");
    card.className = "preset-card";
    card.innerHTML = `
      <div>
        <h4>
          <span>${escapeHtml(preset.name)}</span>
          <span class="pill ${preset.builtin ? "pill-info" : "pill-warn"}">${preset.builtin ? "内置" : "自定义"}</span>
        </h4>
        <p>${escapeHtml(preset.description || "无描述")}</p>
      </div>
      <div class="preset-actions">
        <button type="button" class="btn btn-secondary btn-sm btn-load">加载此预设</button>
        ${preset.builtin ? "" : `<button type="button" class="btn btn-danger btn-sm btn-del">删除</button>`}
      </div>
    `;
    card.querySelector(".btn-load").addEventListener("click", () => applyPresetById(preset.id));
    const delBtn = card.querySelector(".btn-del");
    if (delBtn) {
      delBtn.addEventListener("click", async () => {
        try {
          await api("DELETE", `/api/presets/${encodeURIComponent(preset.id)}`);
          toast(`已删除预设「${preset.name}」`, "warn");
          await refreshPresets();
        } catch (err) {
          toast(err.message, "danger");
        }
      });
    }
    grid.appendChild(card);
  }
}

function applyPresetById(id) {
  const preset = app.presets.find((p) => p.id === id);
  if (!preset) return;
  const names=app.config.bot_names;
  app.config = deepClone(preset.config);
  if (app.config.bot_names==null) app.config.bot_names=names;
  if (preset.builtin) { stageGameplay(); chosenScenario=id; }
  renderAllControls();
  schedulePreview();
  toast(`已套用预设「${preset.name}」`);
}

/* ---------- Rendering: Cave Map, Diff & Preview ---------- */
function renderCaveAndDiff() {
  const p = app.preview;
  const bar = document.getElementById("caveBar");
  const legend = document.getElementById("caveLegend");
  const summary = document.getElementById("caveSummaryLine");
  const diffPills = document.getElementById("diffSummaryPills");
  const diffDetail = document.getElementById("diffDetail");

  if (!p || !p.cave_map) {
    bar.innerHTML = "";
    legend.innerHTML = "";
    summary.textContent = p && !p.valid ? "当前配置校验未通过，无法生成内存分布。" : "暂无数据";
    diffPills.innerHTML = "";
    diffDetail.innerHTML = "";
    return;
  }

  const cm = p.cave_map;
  const maxGap = cm.free_gaps.reduce((acc, g) => Math.max(acc, g.size), 0);
  summary.textContent = `总容量 ${cm.size} B · 已占用 ${cm.used_bytes} B · 空闲 ${cm.free_bytes} B · 最大连续空闲块 ${maxGap} B`;

  const allSegs = [
    ...cm.allocations.map((a) => ({ ...a, free: false })),
    ...cm.free_gaps.map((g) => ({ ...g, free: true, module: "free" })),
  ].sort((a, b) => parseInt(a.start_rva, 16) - parseInt(b.start_rva, 16));

  bar.innerHTML = allSegs
    .map((s) => {
      const pct = (s.size / cm.size) * 100;
      const color = s.free ? "" : CAVE_COLORS[s.module] || "#6f8299";
      const title = s.free
        ? `空闲区 ${s.start_rva}–${s.end_rva} (${s.size} B)`
        : `${app.schema.modules[s.module]?.title || s.module}: ${s.start_rva}–${s.end_rva} (${s.size} B)`;
      return `<div class="cave-seg ${s.free ? "cave-seg-free" : ""}" style="width:${pct.toFixed(4)}%;${color ? `background:${color}` : ""}" title="${escapeHtml(title)}"></div>`;
    })
    .join("");

  const modTotals = new Map();
  for (const a of cm.allocations) {
    modTotals.set(a.module, (modTotals.get(a.module) || 0) + a.size);
  }
  legend.innerHTML =
    Array.from(modTotals.entries())
      .map(
        ([mod, bytes]) => `
        <span class="legend-item">
          <span class="legend-swatch" style="background:${CAVE_COLORS[mod] || "#6f8299"}"></span>
          <span>${escapeHtml(app.schema.modules[mod]?.title || mod)} (${bytes} B)</span>
        </span>`
      )
      .join("") +
    `<span class="legend-item"><span class="legend-swatch cave-seg-free" style="border:1px solid #394657"></span><span>空闲 (${cm.free_bytes} B)</span></span>`;

  if (p.diff) {
    const d = p.diff;
    diffPills.innerHTML = `
      <span class="pill pill-mono">未变 ${d.unchanged}</span>
      ${d.changed.length ? `<span class="pill pill-warn pill-mono">修改 ${d.changed.length}</span>` : ""}
      ${d.removed.length ? `<span class="pill pill-danger pill-mono">禁用 ${d.removed.length}</span>` : ""}
      ${d.added.length ? `<span class="pill pill-ok pill-mono">新增 ${d.added.length}</span>` : ""}
      ${d.no_ops.length ? `<span class="pill pill-info pill-mono">原版等值 ${d.no_ops.length}</span>` : ""}
    `;
    const chips = [
      ...d.changed.map((r) => `<span class="rva-chip chip-changed">改 ${escapeHtml(r)}</span>`),
      ...d.removed.map((r) => `<span class="rva-chip chip-removed">关 ${escapeHtml(r)}</span>`),
      ...d.added.map((r) => `<span class="rva-chip chip-added">增 ${escapeHtml(r)}</span>`),
    ];
    const eliteChanges = Object.entries(p.config.elite_kits).filter(([key, value]) => value !== app.schema.default_config.elite_kits[key]);
    diffDetail.innerHTML = chips.length
      ? chips.join("")
      : `<span class="muted">当前补丁表与补丁基线 ${escapeHtml(app.schema.patch_baseline)} 的 ${app.schema.baseline_rows} 条记录逐字节一致。</span>`;
    for (const [key, value] of eliteChanges) {
      const chip = document.createElement("span");
      chip.className = "rva-chip";
      chip.textContent = `精英兵 · ${PARAM_LABELS[key] || "总开关"}：${typeof value === "boolean" ? (value ? "开" : "关") : (value === "" ? "无" : value)}`;
      diffDetail.appendChild(chip);
    }
  }
}

function renderCodePreview() {
  const el = document.getElementById("codePreview");
  if (!app.preview || !app.preview.files) {
    el.textContent = app.preview && !app.preview.valid
      ? `配置校验失败：\n${app.preview.errors.join("\n")}`
      : "暂无预览内容";
    return;
  }
  el.textContent = app.preview.files[app.activePreviewFile] ?? "";
}

/* ---------- Rendering: Game Directory Inspection & Backups ---------- */
function renderEliteProfile(profile) {
  const status = document.getElementById("eliteProfileStatus");
  status.className = "module-callout";
  if (app.eliteNotice) {
    status.classList.add("callout-warn");
    status.textContent = app.eliteNotice;
  } else if (!profile || (app.launchOptions && app.launchOptions.profile_key !== "auto")) {
    status.textContent = "";
    status.classList.add("hidden");
  } else if (profile.enabled == null) {
    status.classList.add("callout-warn");
    status.textContent = "无法检查游戏中的精英兵设置。" + (profile.error || "");
  } else if (!profile.enabled) {
    status.textContent = "按已部署的开关匹配时，将使用原游戏资源。";
  } else if (profile.ready) {
    status.classList.add("callout-ok");
    status.textContent = profile.profile ? "精英兵资源已就绪。启动游戏将使用 " + profile.profile + "。" : "精英兵资源已就绪。";
  } else {
    status.classList.add("callout-warn");
    status.textContent = "精英兵开关已保存，资源尚未就绪。" +
      (profile.error || "请运行补丁包中的「准备精英兵资源.bat」准备方案。") + " 完成后请重新扫描。";
  }
}

function renderGameInspection() {
  const d = app.inspectData;
  const grid = document.getElementById("gameFilesGrid");
  const statusPill = document.getElementById("inspectStatusPill");
  const logBox = document.getElementById("patchLogSummary");
  const backupsEl = document.getElementById("backupsList");
  const backupPill = document.getElementById("backupCountPill");
  const logSel = document.getElementById("runtimeLogSelect");

  renderEliteProfile(d?.elite_profile);
  renderProxyDeployOption();
  if (!d) {
    statusPill.textContent = "未扫描";
    statusPill.className = "pill pill-neutral";
    grid.textContent = "请扫描当前游戏目录。";
    backupsEl.textContent = "扫描后显示当前目录的备份。";
    backupPill.textContent = "—";
    logBox.classList.add("hidden");
    logSel.replaceChildren();
    return;
  }
  const hasExe = d.files["BF1OFFLINE.exe"]?.exists;
  const hasBot = d.files["bf1bot.dll"]?.exists;
  statusPill.textContent = hasExe && hasBot ? "已识别游戏目录" : "部分核心文件缺失";
  statusPill.className = `pill ${hasExe && hasBot ? "pill-ok" : "pill-warn"}`;

  grid.innerHTML = Object.entries(d.files)
    .map(([name, info]) => {
      return `
        <div class="file-status-item ${info.exists ? "exists" : "missing"}">
          <span class="file-status-name">${escapeHtml(name)}</span>
          <span class="file-status-meta">${info.exists ? (info.size != null ? fmtBytes(info.size) : "目录存在") : "未找到"}</span>
        </div>`;
    })
    .join("");

  if (d.patch_log) {
    const pl = d.patch_log;
    logBox.classList.remove("hidden");
    const wd = pl.watchdog ? `applied=${pl.watchdog.applied} / total=${pl.watchdog.total}` : "未记录";
    const sh = pl.spot_hooks
      ? `${pl.spot_hooks.status || "ok"}${pl.spot_hooks.watchdog ? ` (intact ${pl.spot_hooks.watchdog.intact}/${pl.spot_hooks.watchdog.total})` : ""}`
      : "未启用";
    const sc = pl.spot_config
      ? `步${pl.spot_config.inf}m / 车${pl.spot_config.veh}m / AA${pl.spot_config.aa}m · 冷却 ${pl.spot_config.bot_cd}/${pl.spot_config.target_cd}ms`
      : "本次日志未记录";
    const ss = pl.spot_stats
      ? `总计 ${pl.spot_stats.total}（步 ${pl.spot_stats.infantry} / 车 ${pl.spot_stats.vehicle} / AA ${pl.spot_stats.aa}）`
      : "暂无采样";
    const version = [
      pl.version && `版本 ${pl.version}`,
      pl.revision && `修订 ${pl.revision}`,
      pl.build != null && `build ${pl.build}`,
    ].filter(Boolean).join(" · ") || "版本未记录";
    logBox.innerHTML = `
      <div><strong>最新代理日志（PID ${escapeHtml(pl.pid ?? "?")} · ${escapeHtml(version)}）</strong></div>
      ${pl.git_commit ? `<div>代理 Git 提交 <code>${escapeHtml(pl.git_commit)}</code></div>` : ""}
      <div>Watchdog：<code>${escapeHtml(wd)}</code> · 还原告警：<code>${pl.reverted.length}</code></div>
      <div>标记钩子：<code>${escapeHtml(sh)}</code> · 引擎：<code>${escapeHtml(pl.spot_engine || "—")}</code></div>
      <div>生效参数：<code>${escapeHtml(sc)}</code></div>
      <div>最新标记统计：<code>${escapeHtml(ss)}</code></div>
    `;
    const arg = pl.elite_startup?.data_path_arg;
    if (arg != null) {
      const line = document.createElement("div");
      line.textContent = Number(arg) === 0
        ? "本次游戏启动未传入 Frosty 资源目录（data_path_arg=0）。"
        : `本次游戏启动已传入 Frosty 资源目录（data_path_arg=${arg}）。`;
      logBox.appendChild(line);
    }
    const missing = pl.elite_deployment?.companion_missing_mask;
    if (missing != null) {
      const line = document.createElement("div");
      const classes = Object.values(app.schema.elite_kits.classes.choices)
        .filter((_, i) => Number(missing) & (1 << i));
      line.textContent = `精英兵部署记录的缺少资源掩码 companion_missing_mask=${missing}` +
        (classes.length ? `（${classes.join("、")}）。` : "。");
      logBox.appendChild(line);
    }
  } else {
    logBox.classList.add("hidden");
  }

  backupPill.textContent = `${d.backups.length} 份`;
  if (!d.backups.length) {
    backupsEl.innerHTML = `<div class="empty-state">尚无历史备份，首次安全部署时将自动创建。</div>`;
  } else {
    backupsEl.innerHTML = "";
    for (const bk of d.backups) {
      const row = document.createElement("div");
      row.className = "backup-row";
      row.innerHTML = `
        <div>
          <div class="backup-id">${escapeHtml(bk.id)}</div>
          <div class="backup-files">备份文件：${escapeHtml(bk.files.join(", ") || "（新建前为空）")}</div>
        </div>
        <button type="button" class="btn btn-outline-warn btn-sm">回滚到此版本</button>
      `;
      row.querySelector("button").addEventListener("click", async () => {
        try {
          const res = await api("POST", "/api/game-dir/rollback", {
            game_dir: d.game_dir,
            backup_id: bk.id,
          });
          toast(`已回滚至备份 ${res.backup_id}`);
          if (JSON.stringify(app.config) === app.savedSignature) {
            const state = await api("GET", "/api/state");
            if (state.game_dir === d.game_dir && JSON.stringify(app.config) === app.savedSignature) {
              useLoadedConfig(state.config, state.config_source, d.game_dir);
              showReadWarning(state.load_error);
            }
          }
          await inspectGameDir(d.game_dir, { notify: false });
        } catch (err) {
          toast(err.message, "danger");
        }
      });
      backupsEl.appendChild(row);
    }
  }

  // Runtime logs dropdown
  if (d.runtime_logs && d.runtime_logs.length) {
    logSel.innerHTML = d.runtime_logs
      .map(
        (l) =>
          `<option value="${escapeHtml(l.path)}">${escapeHtml(l.name)} (${fmtBytes(l.size)})</option>`
      )
      .join("");
  } else {
    logSel.innerHTML = `<option value="">（未在 reports/ 下发现 runtime_*.log）</option>`;
  }
}

function renderLogVerification(res) {
  const box = document.getElementById("logVerifyResult");
  const grid = document.getElementById("logKpiGrid");
  const raw = document.getElementById("logRawReport");
  box.classList.remove("hidden");

  const m = res.metrics || {};
  const ev = m.events || {};
  const mv = m.movement || {};
  const ss = res.spot_stats;
  const kpis = [
    {
      label: "活动窗口",
      value: m.active_minutes != null ? `${m.active_minutes.toFixed(2)} min` : "—",
      sub: `人机数: ${(m.effective_bots || []).join(", ") || "未记录"}`,
    },
    {
      label: "手雷准备 / 投掷",
      value: `${ev.grenade_prepare?.count ?? 0} / ${ev.grenade_native_throw_input?.count ?? 0}`,
      sub: ev.grenade_prepare?.per_minute != null ? `${ev.grenade_prepare.per_minute.toFixed(1)}/min` : "—",
    },
    {
      label: "医疗 / 弹药投放",
      value: `${ev.heal?.count ?? 0} / ${ev.ammo?.count ?? 0}`,
      sub: `救人: ${ev.revive?.count ?? 0}`,
    },
    {
      label: "载具补位 / 自动上车",
      value: `${ev.vehicle_crew_plan?.count ?? 0} / ${m.autoboard_confirmed ?? 0}`,
      sub: `迫击炮部署: ${m.telemetry?.mortar_deploy_begin ?? 0}`,
    },
    {
      label: "卡死次数 / 中位耗时",
      value: `${mv.stalls ?? 0}`,
      sub: mv.stall_median_seconds != null ? `中位 ${mv.stall_median_seconds.toFixed(2)} s` : "无卡死记录",
    },
    {
      label: "翻越接受 / 绕路",
      value: mv.vault ? `${mv.vault.accepted ?? 0} / ${mv.vault.detours ?? 0}` : "—",
      sub: mv.vault
        ? `${mv.vault.vault_ratio != null ? `翻越占 ${(mv.vault.vault_ratio * 100).toFixed(1)}% · ` : ""}${mv.vault.candidate_to_accept?.median_seconds != null ? `候选→接受中位 ${(mv.vault.candidate_to_accept.median_seconds * 1000).toFixed(0)} ms` : `候选 ${mv.vault.candidates ?? 0}`}`
        : "无翻越统计",
    },
    {
      label: "原生标记（spot_stats）",
      value: ss ? `${ss.total}` : "—",
      sub: ss ? `步${ss.infantry} / 车${ss.vehicle} / AA${ss.aa}` : "同 PID 未见标记统计",
    },
  ];
  for (const [i, round] of (m.deployment?.air_assault || []).entries()) {
    kpis.push({
      label: `空中突击 · ${round.map} · 第 ${i + 1} 次加载`,
      value: round.peak_points == null ? "未记录载具部署点" : `载具部署点峰值 ${round.peak_points}`,
      sub: `${round.navigation_missing ? "空战导航不可用" : "已读取空战导航"} · 等待队伍出生点 ${round.wait_events} 次`,
    });
  }
  grid.innerHTML = kpis
    .map(
      (k) => `
      <div class="kpi-card">
        <div class="kpi-label">${escapeHtml(k.label)}</div>
        <div class="kpi-value">${escapeHtml(k.value)}</div>
        <div class="kpi-sub">${escapeHtml(k.sub)}</div>
      </div>`
    )
    .join("");
  raw.textContent = res.report || "";
}

function renderAllControls() {
  renderHome();
  renderInfantry();
  renderWeaponMatrix();
  renderAllModuleGrids();
  renderWeaponExtensions();
  renderSpotAndModTab();
  renderNavBadges();
}

/* ---------- App Diagnostics Log Viewer ---------- */
async function refreshAppLogs() {
  const request = ++app.logRequest;
  const params = new URLSearchParams();
  const level = document.getElementById("logFilterLevel")?.value || "ALL";
  const category = document.getElementById("logFilterCategory")?.value || "";
  const reqId = (document.getElementById("logFilterReqId")?.value || "").trim();
  const q = (document.getElementById("logFilterQuery")?.value || "").trim();
  params.set("level", level);
  params.set("limit", "150");
  if (category) params.set("error_category", category);
  if (reqId) params.set("request_id", reqId);
  if (q) params.set("q", q);

  try {
    const data = await api("GET", `/api/app-logs?${params.toString()}`);
    if (request !== app.logRequest) return;
    app.appLogs = data;
    renderAppLogs();
  } catch (err) {
    if (request === app.logRequest) document.getElementById("appLogSessionMeta").textContent = `日志读取失败。${err.message}`;
  }
}

function renderAppLogs() {
  const d = app.appLogs;
  if (!d) return;
  const counts = d.counts || {};
  const errCount = counts.ERROR || 0;
  const warnCount = counts.WARNING || 0;
  const badge = document.getElementById("navBadgeLogs");
  if (badge) {
    badge.textContent = errCount > 0 ? `${errCount} 错` : warnCount > 0 ? `${warnCount} 警` : `${counts.total || 0} 条`;
  }

  document.getElementById("appLogSessionMeta").textContent =
    `日志目录：${d.log_dir_name}/ · 当前会话：${d.session_id} · 共记录 ${counts.total || 0} 条事件`;

  document.getElementById("appLogCountPills").innerHTML = `
    <span class="pill pill-mono">总计 ${counts.total || 0}</span>
    <span class="pill pill-ok pill-mono">INFO ${counts.INFO || 0}</span>
    <span class="pill ${warnCount ? "pill-warn" : "pill-neutral"} pill-mono">WARN ${warnCount}</span>
    <span class="pill ${errCount ? "pill-danger" : "pill-neutral"} pill-mono">ERR ${errCount}</span>
  `;

  const filesEl = document.getElementById("appLogFilesGrid");
  if (!d.files || !d.files.length) {
    filesEl.innerHTML = `<div class="empty-state">尚未产生持久化日志文件。</div>`;
  } else {
    filesEl.innerHTML = d.files
      .map(
        (f) => `
        <div class="file-status-item exists">
          <span class="file-status-name">${escapeHtml(f.name)}</span>
          <span class="file-status-meta">${fmtBytes(f.size)}</span>
        </div>`
      )
      .join("");
  }

  const listEl = document.getElementById("appLogEventsList");
  if (!d.events || !d.events.length) {
    listEl.innerHTML = `<div class="empty-state">当前筛选条件下无匹配日志事件。</div>`;
    return;
  }

  const envelopeKeys = new Set(["timestamp", "level", "session_id", "request_id", "event_id", "component", "event", "message"]);
  listEl.innerHTML = "";
  for (const ev of d.events) {
    const item = document.createElement("div");
    item.className = `app-log-item lvl-${ev.level}`;
    const lvlPill = ev.level === "ERROR" ? "pill-danger" : ev.level === "WARNING" ? "pill-warn" : ev.level === "INFO" ? "pill-ok" : "pill-info";
    const metaParts = [];
    if (ev.stage) metaParts.push(`阶段: <code>${escapeHtml(ev.stage)}</code>`);
    if (ev.error_category) metaParts.push(`根因分类: <code>${escapeHtml(ev.error_category)}</code>`);
    if (ev.duration_ms != null) metaParts.push(`耗时: <code>${ev.duration_ms} ms</code>`);
    if (ev.root_cause) metaParts.push(`根因: <strong>${escapeHtml(ev.root_cause)}</strong>`);

    const extras = {};
    for (const [k, v] of Object.entries(ev)) {
      if (!envelopeKeys.has(k)) extras[k] = v;
    }
    const hasExtras = Object.keys(extras).length > 0;

    item.innerHTML = `
      <div class="app-log-row">
        <span class="app-log-time">${escapeHtml(ev.timestamp.replace("T", " ").replace("Z", " UTC"))}</span>
        <span class="pill ${lvlPill} pill-mono">${escapeHtml(ev.level)}</span>
        <span class="app-log-event">${escapeHtml(ev.component)}.${escapeHtml(ev.event)}</span>
        <span class="app-log-msg">${escapeHtml(ev.message)}</span>
        ${ev.request_id ? `<button type="button" class="req-chip" title="点击按此 request_id 追踪整条请求链路">${escapeHtml(ev.request_id)}</button>` : ""}
      </div>
      ${metaParts.length ? `<div class="app-log-meta">${metaParts.join(" · ")}</div>` : ""}
      ${hasExtras ? `<details class="app-log-details"><summary>展开结构化诊断详情</summary><pre class="app-log-json">${escapeHtml(JSON.stringify(extras, null, 2))}</pre></details>` : ""}
    `;
    const reqBtn = item.querySelector(".req-chip");
    if (reqBtn) {
      reqBtn.addEventListener("click", () => {
        document.getElementById("logFilterReqId").value = ev.request_id;
        refreshAppLogs();
      });
    }
    listEl.appendChild(item);
  }
}

/* ---------- Actions & API Flows ---------- */
async function refreshPresets() {
  const data = await api("GET", "/api/presets");
  app.presets = data.presets || [];
  renderPresets();
}

function showTarget(dir) {
  const hint = document.getElementById("targetHint");
  hint.textContent = dir || "未找到游戏目录";
  hint.title = hint.textContent;
}

function useLoadedConfig(config, source, dir) {
  app.config = config;
  app.savedSignature = JSON.stringify(config);
  setConfigSource(source, dir);
  showReadWarning();
  renderAllControls();
  schedulePreview();
}

async function readGameConfig(dir, keepEdits = false) {
  const input = document.getElementById("gameDirInput");
  const entered = input.value.trim();
  const res = await api("POST", "/api/game-dir/load", { game_dir: dir });
  if (input.value.trim() !== entered || (keepEdits && JSON.stringify(app.config) !== app.savedSignature)) return false;
  app.gameDir = res.game_dir;
  input.value = res.game_dir;
  useLoadedConfig(res.config, "game", res.game_dir);
  return true;
}

async function inspectGameDir(dir, { readExisting = false, notify = true } = {}) {
  if (!dir || !dir.trim()) {
    toast("请先输入游戏根目录路径", "warn");
    return;
  }
  const input = document.getElementById("gameDirInput");
  const entered = input.value.trim();
  const request = ++app.inspectRequest;
  try {
    const data = await api("POST", "/api/game-dir/inspect", { game_dir: dir.trim() });
    if (request !== app.inspectRequest || input.value.trim() !== entered) return;
    const changedDir = app.gameDir !== data.game_dir;
    app.gameDir = data.game_dir;
    input.value = data.game_dir;
    showTarget(data.game_dir);
    app.inspectData = data;
    if (app.config && app.schema) renderSpotAndModTab();
    if (changedDir) app.launchOptions = null;
    app.eliteNotice = "";
    renderGameInspection();
    refreshLaunchOptions();
    refreshVanillaStatus();
    if (readExisting && changedDir && data.files["bf1bot_patches.txt"]?.exists) {
      if (JSON.stringify(app.config) === app.savedSignature && await readGameConfig(data.game_dir, true)) {
        toast("已扫描游戏目录并载入已部署的配置");
      } else if (request === app.inspectRequest && input.value.trim() === data.game_dir) {
        toast("已扫描目录。页面保留了正在编辑的设置，可点「从游戏读取配置」载入已部署的版本。", "warn");
      }
    } else if (notify) {
      toast("游戏目录扫描完成");
    }
  } catch (err) {
    if (request !== app.inspectRequest || err instanceof LocalConnectionError) return;
    showReadWarning(err.message);
    toast(err.message, "danger");
  }
}

async function saveToRepo() {
  const signature = JSON.stringify(app.config);
  try {
    const res = await api("POST", "/api/save-repo", { config: app.config });
    app.savedSignature = signature;
    updateDirtyIndicator();
    setConfigSource("repo");
    showReadWarning();
    toast(`已保存到 ${app.configDir}/（共 ${res.row_count} 条补丁及配置）`);
  } catch (err) {
    toast(err.message, "danger");
  }
}

const LAUNCH_PROFILE_ORDER = ["auto", "none", "frontline", "elite", "elite-frontline"];

async function refreshLaunchOptions() {
  const sel = document.getElementById("selLaunchProfile");
  const pill = document.getElementById("frontlinePill");
  const hint = document.getElementById("frontlineHint");
  const eliteChk = document.getElementById("chkEliteAI");
  if (eliteChk && app.config && app.config.elite_kits) {
    eliteChk.checked = Boolean(app.config.elite_kits.enabled);
  }
  const inspected = app.inspectRequest;
  const request = ++app.launchRequest;
  try {
    const res = await api("GET", "/api/launch-options");
    if (request !== app.launchRequest || inspected !== app.inspectRequest) return;
    if (app.launchOptions?.profile_key !== res.profile_key || (res.profile?.custom && res.profile.elite_ai_ready)) {
      app.eliteNotice = "";
    }
    app.launchOptions = res;
    refreshEliteAiHint();
    renderEliteProfile(app.inspectData?.elite_profile);
    const labels = res.labels || {};
    const profiles = res.profiles || {};
    const current = res.profile_key || "auto";
    if (sel) {
      const custom = res.custom_profiles || Object.keys(labels).filter(key => key.startsWith("custom:"));
      const keys = LAUNCH_PROFILE_ORDER.concat(custom);
      if (current.startsWith("custom:") && !keys.includes(current)) keys.push(current);
      sel.replaceChildren(...keys.map((key) => {
        const opt = document.createElement("option");
        opt.value = key;
        opt.textContent = labels[key] || (key.startsWith("custom:") ? `自定义 Frosty 方案：${key.slice(7)}` : key);
        const st = profiles[key];
        if (st && !st.ready) opt.textContent += "（方案缺失）";
        if (key === current) opt.selected = true;
        return opt;
      }));
    }
    const st = res.profile || profiles[current];
    if (!app.gameDir) {
      pill.textContent = "方案：未扫描目录";
      hint.textContent = "扫描游戏目录后可检查所选方案。";
      return;
    }
    const ready = st ? st.ready : false;
    if (pill) {
      pill.textContent = ready ? "方案：已就绪" : "方案：缺失";
      pill.className = "pill pill-mono " + (ready ? "pill-ok" : "pill-warn");
    }
    if (hint) {
      if (st && !ready) {
        hint.textContent = st.reason;
      } else if (st?.profile) {
        const path = (current === "auto" && st.path) || `ModData/${st.profile}`;
        hint.textContent = `启动命令：BF1OFFLINE.exe -dataPath "${path}"${res.respawn_args ? " " + res.respawn_args : ""}。`;
        if (st.custom && st.mods_json_present === false) {
          hint.textContent += "未检测到 Patch/mods.json，已按基础目录结构校验。";
        } else if (st.mods) {
          const thirdParty = st.third_party_mods || [];
          const names = thirdParty.slice(0, 3).join("、");
          const extra = thirdParty.length > 3 ? "等" : "";
          hint.textContent += `检测到 ${st.mods.length} 个模组，其中第三方 ${thirdParty.length} 个${names ? `（${names}${extra}）` : ""}。`;
        }
      } else {
        hint.textContent = res.respawn_args ? `启动命令：BF1OFFLINE.exe ${res.respawn_args}。` : "使用原游戏资源。";
      }
    }
  } catch (err) {
    if (pill && request === app.launchRequest && inspected === app.inspectRequest) pill.textContent = "方案：未知";
  }
}

async function saveLaunchOptions() {
  const sel = document.getElementById("selLaunchProfile");
  if (!sel) return;
  app.launchRequest++;
  try {
    await api("POST", "/api/launch-options", { profile: sel.value });
    const opt = sel.options[sel.selectedIndex];
    toast("启动方案已保存：" + (opt ? opt.textContent : sel.value));
    await refreshLaunchOptions();
  } catch (err) {
    toast(err.message, "danger");
  }
}

function setEliteEnabled(on) {
  const main = document.getElementById("chkEliteAI");
  const card = document.getElementById("chkEliteAiCard");
  const sel = document.getElementById("selLaunchProfile");
  if (!app.config || !app.config.elite_kits) return;
  const profiles = app.launchOptions?.profiles;
  const cur = sel?.value;
  const custom = cur?.startsWith("custom:");
  const autoReady = profiles?.auto?.ready && profiles.auto.elite_ai_ready;
  const ready = custom ? profiles?.[cur]?.ready && profiles[cur].elite_ai_ready
    : cur === "frontline" || cur === "elite-frontline"
      ? profiles?.["elite-frontline"]?.ready : profiles?.elite?.ready || autoReady;
  if (on && (custom || app.inspectData) && !ready) {
    const enabled = Boolean(app.config.elite_kits.enabled);
    if (main) main.checked = enabled;
    if (card) card.checked = enabled;
    const missing = "所选方案的人机精英兵资源未就绪。请在 Frosty 中应用对应资源，或选择已就绪的方案。";
    app.eliteNotice = custom ? missing : ELITE_RESOURCE_GUIDE;
    refreshEliteAiHint();
    renderEliteProfile(app.inspectData?.elite_profile);
    toast(custom ? missing : "找不到人机精英兵启动方案。请先在 Frosty 中应用对应资源。", "warn");
    return;
  }
  app.eliteNotice = "";
  if (main) main.checked = on;
  if (card) card.checked = on;
  app.config.elite_kits.enabled = on;
  if (cur && !custom) {
    if (on && cur === "none") {
      sel.value = ((autoReady && !profiles?.elite?.ready) || app.config.elite_kits.player_enabled) ? "auto" : "elite";
    }
    if (on && cur === "frontline") { sel.value = "elite-frontline"; }
    if (!on && cur === "elite") { sel.value = "none"; }
    if (!on && cur === "elite-frontline") { sel.value = "frontline"; }
    if (cur !== sel.value) saveLaunchOptions();
  }
  refreshEliteAiHint();
  renderEliteProfile(app.inspectData?.elite_profile);
  schedulePreview();
  toast(on ? "已启用人机精英兵（记得重新部署一次）" : "已关闭人机精英兵（记得重新部署一次）", on ? "warn" : "ok");
}

function syncEliteToggle() {
  const chk = document.getElementById("chkEliteAI");
  if (!chk) return;
  setEliteEnabled(Boolean(chk.checked));
}

async function refreshVanillaStatus() {
  const pill = document.getElementById("vanillaPill");
  const inspected = app.inspectRequest;
  const dir = document.getElementById("gameDirInput").value.trim();
  if (!dir) { if (pill) pill.textContent = "纯净备份：未扫描目录"; return; }
  try {
    const res = await api("GET", "/api/game-dir/vanilla?game_dir=" + encodeURIComponent(dir));
    if (pill && inspected === app.inspectRequest) {
      const count = Object.keys(res.files || {}).length;
      pill.textContent = res.present ? "纯净备份：已保存 " + count + " 个文件" : "纯净备份：首次部署时创建";
    }
  } catch (err) {
    if (pill && inspected === app.inspectRequest) pill.textContent = "纯净备份：未知";
  }
}

async function importOfflineMod() {
  const zip = document.getElementById("modZipInput").value.trim();
  const dir = document.getElementById("gameDirInput").value.trim();
  const status = document.getElementById("importModStatus");
  if (!zip) { toast("请填写原版离线模组压缩包的完整路径", "warn"); return; }
  if (!dir) { toast("请先填写或扫描游戏根目录", "warn"); return; }
  if (status) status.textContent = "正在导入…";
  try {
    const res = await api("POST", "/api/game-dir/import-mod", { zip_path: zip, game_dir: dir });
    if (status) {
      status.textContent = "已导入 " + res.files.length + " 个文件" +
        (res.renamed ? "，原模组已安装为 bf1bot.dll" : "") +
        (res.preserved?.length ? "。已保留 " + res.preserved.join("、") : "") + "。纯净备份位于 " + res.vanilla_backup;
    }
    toast("原版模组导入完成，可以点「一键部署」写入补丁");
    await inspectGameDir(dir, { notify: false });
  } catch (err) {
    if (status) status.textContent = "导入失败：" + err.message;
    toast(err.message, "danger");
  }
}

async function deployToGame() {
  const dir = document.getElementById("gameDirInput").value.trim();
  if (!dir) {
    switchTab("deploy");
    document.getElementById("gameDirInput").focus();
    toast("请先填写目标游戏根目录后再部署", "warn");
    return;
  }
  const signature = JSON.stringify(app.config);
  try {
    if (app.compat) {
      const body = {game_dir:dir, config:JSON.parse(signature)};
      const preview = await api("POST", "/api/game-dir/local-preview", body);
      if (!preview.changed.length) {
        toast("三个文本的有效设置没有变化，未写入。MSK 设置不参与部署。");
        return;
      }
      if (JSON.stringify(app.config) !== signature || dir !== document.getElementById("gameDirInput").value.trim()) {
        throw new Error("参数或目录已改变，请重新预览。");
      }
      const detail = preview.keys.slice(0,30).join("\n") +
        (preview.keys.length > 30 ? "\n另有 " + (preview.keys.length - 30) + " 项" : "");
      if (!window.confirm("备份后部署到 " + dir + "？\n" + preview.changed.join("\n")
          + "\n补丁条目 " + preview.previous_rows + " → " + preview.row_count
          + "\n" + detail + "\nMSK 配置、名单、地图和 DLL 保持原样。")) return;
      const res = await api("POST", "/api/game-dir/deploy", {...body, token:preview.token});
      toast("已写入 " + res.written.join("、") + "，备份 " + res.backup_id + "。");
      await inspectGameDir(res.game_dir, {notify:false});
      return;
    }
    const proxy = document.getElementById("chkCopyProxyDll");
    const res = await api("POST", "/api/game-dir/deploy", {
      config: app.config,
      game_dir: dir,
      write_mod_config: document.getElementById("chkWriteModConfig").checked,
      copy_proxy_dll: proxy.dataset.userChoice ? proxy.checked : undefined,
    });
    app.savedSignature = signature;
    updateDirtyIndicator();
    setConfigSource("game", res.game_dir);
    showReadWarning();
    app.gameDir = res.game_dir;
    document.getElementById("gameDirInput").value = res.game_dir;
    renderEliteProfile(res.elite_profile);
    if (res.proxy_install_hint) {
      toast("配置已保存。请先在所选游戏目录完成一键安装，再启动补丁。", "warn");
    } else if ((!app.launchOptions || app.launchOptions.profile_key === "auto") && res.elite_profile && !res.elite_profile.ready) {
      toast("配置已部署，精英兵资源尚未就绪。请查看部署按钮下方的检查结果。", "warn");
    } else {
      toast(`配置已部署（备份 ${res.backup_id}）。`);
    }
    await inspectGameDir(res.game_dir, { notify: false });
  } catch (err) {
    toast(err.message, "danger");
  }
}

function bindEvents() {
  const searchInput = document.getElementById("settingsSearch");
  searchInput.addEventListener("input", ev => applySearch(ev.target.value));
  searchInput.addEventListener("keydown", ev => {
    if (ev.key === "Escape") { ev.preventDefault(); clearSearch(); }
  });
  document.getElementById("btnClearSearch").addEventListener("click", clearSearch);
  const conquestInput = document.getElementById("conquestTarget");
  const conquestStatus = document.getElementById("conquestStatus");
  const conquestForm = document.getElementById("conquestForm");
  const submitScore = conquestForm.querySelector("button");
  submitScore.disabled = true;
  api("GET", "/api/conquest-target").then(({target}) => {
    if (!conquestInput.value) conquestInput.value = target;
  }).catch(err => { conquestStatus.textContent = err.message; })
    .finally(() => { submitScore.disabled = false; });
  conquestForm.addEventListener("submit", async event => {
    event.preventDefault();
    submitScore.disabled = true;
    try {
      const {target} = await api("POST", "/api/conquest-target", {target: conquestInput.valueAsNumber});
      conquestStatus.textContent = `已保存 ${target} 分。下次在 Frosty 导出时使用。`;
    } catch (err) {
      conquestStatus.textContent = err.message;
    } finally {
      submitScore.disabled = false;
    }
  });
  // Sidebar navigation
  document.querySelectorAll(".nav-item").forEach((btn) => {
    btn.addEventListener("click", () => switchTab(btn.dataset.tab));
  });

  // Top bar actions
  document.getElementById("btnApplyPreset").addEventListener("click", () => {
    applyPresetById(document.getElementById("quickPresetSelect").value);
  });
  document.getElementById("btnResetDefault").addEventListener("click", () => {
    app.config = deepClone(app.schema.default_config);
    renderAllControls();
    buildSectionNav();
    schedulePreview();
    toast(`已恢复补丁基线 ${app.schema.patch_baseline} 的默认配置`);
  });
  document.getElementById("btnSaveRepo").addEventListener("click", saveToRepo);
  document.getElementById("btnSaveRepoSecondary").addEventListener("click", saveToRepo);
  document.getElementById("btnQuickDeploy").addEventListener("click", deployToGame);

  const launch = document.getElementById("btnLaunchGame");
  const launchOriginal = document.getElementById("btnLaunchOriginal");
  async function launchGame(originalResources) {
    if (!app.gameDir || document.getElementById("gameDirInput").value.trim() !== app.gameDir) {
      switchTab("deploy");
      document.getElementById("gameDirInput").focus();
      toast("请先扫描要启动的游戏目录", "warn");
      return;
    }
    launch.disabled = launchOriginal.disabled = true;
    try {
      if (app.compat) toast("观察本次启动日志，最多等待 20 秒。");
      const result = await api("POST", "/api/game/launch", {
        game_dir: app.gameDir, original_resources: originalResources,
      });
      const {profile} = result;
      if (app.compat) {
        toast("启动器 PID " + result.pid + "，游戏 PID " + (result.child ?? "未知") + "。" + result.progress);
        return;
      }
      if (!originalResources) {
        app.eliteNotice = "";
        renderEliteProfile(app.inspectData?.elite_profile);
      }
      toast(profile ? `已请求使用 ${profile} 启动离线游戏` : "已请求按原方式启动离线游戏");
    } catch (err) {
      toast(err.message, "danger");
      if (!originalResources && /启动方案不可用|ModData/i.test(err.message)) {
        app.eliteNotice = `${err.message} 可点「按原方式启动本次游戏」；以后不用精英兵时，请在「对局设置」关闭人机和玩家精英兵并重新部署，再把启动方案切回「原游戏资源」。`;
        switchTab("deploy");
        renderEliteProfile(app.inspectData?.elite_profile);
        document.getElementById("eliteProfileStatus").focus();
      }
    } finally {
      launch.disabled = launchOriginal.disabled = false;
    }
  }
  launch.addEventListener("click", () => launchGame(false));
  launchOriginal.addEventListener("click", () => launchGame(true));

  // Quick weapon toolbar buttons
  document.getElementById("btnToggleBanMortar").addEventListener("click", () => {
    const mortar = app.config.modules.mortar_nerf;
    const wasOff = mortar.enabled && (!app.config.mortar_enabled || mortar.team_limit === 0);
    mortar.enabled = true;
    app.config.mortar_enabled = wasOff;
    if (wasOff && mortar.team_limit === 0) mortar.team_limit = 1;
    renderAllModuleGrids();
    schedulePreview();
  });

  document.getElementById("btnToggleHeavyMg").addEventListener("click", () => {
    const fw = app.config.modules.fixed_weapons;
    fw.allow_heavy_mg = !fw.allow_heavy_mg;
    renderAllModuleGrids();
    schedulePreview();
    toast(fw.allow_heavy_mg ? "已允许人机使用定点重机枪" : "已禁用定点重机枪（保留 AA 与野战炮）");
  });

  // Save custom preset
  const form = document.getElementById("savePresetForm");
  document.getElementById("btnOpenSavePreset").addEventListener("click", () => {
    form.classList.toggle("hidden");
    if (!form.classList.contains("hidden")) {
      document.getElementById("presetNameInput").focus();
    }
  });
  document.getElementById("btnCancelSavePreset").addEventListener("click", () => {
    form.classList.add("hidden");
  });
  document.getElementById("btnConfirmSavePreset").addEventListener("click", async () => {
    const name = document.getElementById("presetNameInput").value.trim();
    const desc = document.getElementById("presetDescInput").value.trim();
    if (!name) {
      toast("请输入预设名称", "warn");
      return;
    }
    try {
      const saved = await api("POST", "/api/presets", { name, description: desc, config: app.config });
      document.getElementById("presetNameInput").value = "";
      document.getElementById("presetDescInput").value = "";
      form.classList.add("hidden");
      await refreshPresets();
      document.getElementById("quickPresetSelect").value = saved.id;
      toast(`已保存自定义预设「${saved.name}」`);
    } catch (err) {
      toast(err.message, "danger");
    }
  });

  // Preview file tabs
  document.querySelectorAll(".code-tab").forEach((btn) => {
    btn.addEventListener("click", () => {
      app.activePreviewFile = btn.dataset.file;
      document.querySelectorAll(".code-tab").forEach((b) => b.classList.remove("active"));
      btn.classList.add("active");
      renderCodePreview();
    });
  });
  document.getElementById("btnCopyPreview").addEventListener("click", () => {
    const text = document.getElementById("codePreview").textContent;
    navigator.clipboard.writeText(text).then(() => toast(`已复制 ${app.activePreviewFile}`));
  });

  // Game dir actions
  document.getElementById("gameDirInput").addEventListener("input", (event) => {
    app.inspectRequest++;
    if (app.inspectData && event.target.value.trim() !== app.inspectData.game_dir) {
      app.inspectData = null;
      app.launchOptions = null;
      app.eliteNotice = "";
      showReadWarning();
      renderGameInspection();
    }
  });
  document.getElementById("btnInspectDir").addEventListener("click", () => {
    inspectGameDir(document.getElementById("gameDirInput").value, { readExisting: true });
  });
  document.getElementById("btnLoadFromGame").addEventListener("click", async () => {
    const dir = document.getElementById("gameDirInput").value.trim();
    if (!dir) {
      toast("请先输入游戏根目录", "warn");
      return;
    }
    try {
      if (await readGameConfig(dir)) {
        toast("已从游戏目录载入当前配置");
        await inspectGameDir(app.gameDir, { notify: false });
      }
    } catch (err) {
      showReadWarning(err.message);
      toast(err.message, "danger");
    }
  });
  document.getElementById("btnDeployGame").addEventListener("click", deployToGame);
  document.getElementById("btnImportMod").addEventListener("click", importOfflineMod);
  const launchSel = document.getElementById("selLaunchProfile");
  if (launchSel) launchSel.addEventListener("change", saveLaunchOptions);
  const launchBtn = document.getElementById("btnSaveLaunchOptions");
  if (launchBtn) launchBtn.addEventListener("click", saveLaunchOptions);
  const eliteChk = document.getElementById("chkEliteAI");
  if (eliteChk) eliteChk.addEventListener("change", syncEliteToggle);
  document.getElementById("chkCopyProxyDll").addEventListener("change", event => {
    event.target.dataset.userChoice = "1";
  });

  // Runtime log verify
  document.getElementById("btnVerifyLog").addEventListener("click", async () => {
    const manual = document.getElementById("manualLogPathInput").value.trim();
    const selected = document.getElementById("runtimeLogSelect").value.trim();
    const gameDir = document.getElementById("gameDirInput").value.trim();
    const payload = {};
    if (manual || selected) payload.log_path = manual || selected;
    if (gameDir) payload.game_dir = gameDir;
    if (!payload.log_path && !payload.game_dir) {
      toast("请先扫描游戏目录或指定一份 runtime_*.log 路径", "warn");
      return;
    }
    try {
      const res = await api("POST", "/api/logs/verify", payload);
      renderLogVerification(res);
      toast(`已完成日志验收（PID ${res.pid ?? "?"}）`);
    } catch (err) {
      toast(err.message, "danger");
    }
  });

  // App diagnostics logs panel
  document.getElementById("btnRefreshAppLogs").addEventListener("click", refreshAppLogs);
  document.getElementById("btnApplyLogFilter").addEventListener("click", refreshAppLogs);
  document.getElementById("btnClearLogFilter").addEventListener("click", () => {
    document.getElementById("logFilterLevel").value = "ALL";
    document.getElementById("logFilterCategory").value = "";
    document.getElementById("logFilterReqId").value = "";
    document.getElementById("logFilterQuery").value = "";
    refreshAppLogs();
  });
  document.getElementById("logFilterLevel").addEventListener("change", refreshAppLogs);
  document.getElementById("logFilterCategory").addEventListener("change", refreshAppLogs);
  document.getElementById("btnCopyDiagReport").addEventListener("click", async () => {
    try {
      const rep = await api("GET", "/api/app-logs/export");
      await navigator.clipboard.writeText(rep.text || "");
      toast(`已复制脱敏诊断报告（含 ${rep.summary?.included ?? 0} 条事件）`);
    } catch (err) {
      toast(err.message, "danger");
    }
  });
  document.getElementById("btnDownloadDiagReport").addEventListener("click", async () => {
    try {
      const rep = await api("GET", "/api/app-logs/export");
      const blob = new Blob([rep.text || ""], { type: "text/plain;charset=utf-8" });
      const url = URL.createObjectURL(blob);
      const a = document.createElement("a");
      a.href = url;
      a.download = rep.filename || "bf1bot_gui_diagnostics.txt";
      document.body.appendChild(a);
      a.click();
      a.remove();
      URL.revokeObjectURL(url);
      toast(`已下载脱敏诊断报告 ${a.download}`);
    } catch (err) {
      toast(err.message, "danger");
    }
  });

  // Capture uncaught client errors into bf1bot_logs/
  window.addEventListener("error", (ev) => {
    reportClientError({
      kind: "window_error",
      message: ev.message || "Uncaught script error",
      source: ev.filename || "",
      line: ev.lineno || 0,
      col: ev.colno || 0,
      stack: ev.error?.stack ? String(ev.error.stack).slice(0, 2000) : "",
    });
  });
  window.addEventListener("unhandledrejection", (ev) => {
    const reason = ev.reason;
    reportClientError({
      kind: "unhandled_rejection",
      message: reason instanceof Error ? reason.message : String(reason || "Unhandled promise rejection"),
      stack: reason instanceof Error && reason.stack ? String(reason.stack).slice(0, 2000) : "",
    });
  });
}

async function init() {
  const retry = document.getElementById("btnRetryConnection");
  if (retry.disabled) return;
  retry.disabled = true;
  retry.textContent = "正在连接…";
  try {
    if (app.initialized) {
      await runPreview();
      return;
    }
    const [schema, state, presetsData, proxyStatus, equipment] = await Promise.all([
      api("GET", "/api/schema"),
      api("GET", "/api/state"),
      api("GET", "/api/presets"),
      api("POST", "/api/proxy/status"),
      api("GET", "/api/equipment").catch(() => null),
    ]);
    app.schema = schema;
    app.compat = Boolean(state.compat);
    if (app.compat) {
      document.querySelector(".brand-title").textContent = "BFE-Patch · 构建兼容检查";
      for (const id of ["btnSaveRepo", "btnSaveRepoSecondary", "btnImportMod"]) {
        document.getElementById(id).style.setProperty("display", "none", "important");
      }
      for (const id of ["btnQuickDeploy", "btnDeployGame"]) document.getElementById(id).textContent = "预览并部署文本";
      document.getElementById("chkWriteModConfig").disabled = true;
      document.getElementById("chkWriteModConfig").checked = false;
    }
    app.configDir = state.config_dir;
    document.getElementById("packageUpdates").hidden = app.configDir !== "files";
    app.config = state.config;
    if (equipment && typeof equipment === "object" && !equipment.error) app.equipment = equipment;
    app.savedSignature = JSON.stringify(state.config);
    app.presets = presetsData.presets || [];
    app.proxyStatus = proxyStatus;

    document.title = `BFE-Patch 配置台 · ${schema.release}`;
    document.getElementById("brandSub").textContent =
      `配置台 ${schema.release} · 修订 ${schema.build.revision}`;
    document.getElementById("appLogBuildMeta").textContent =
      `配置台 ${schema.release} · Git 提交 ${schema.build.git_commit || "未记录"} · 修订 ${schema.build.revision}\n` +
      `适配 ${schema.upstream_compatibility} · 补丁基线 ${schema.patch_baseline}（${schema.baseline_rows} 条） · 默认部署 ${schema.default_patch_count} 条 · 配置格式 ${schema.config_schema}`;
    const destination = app.configDir === "files" ? "补丁包" : "仓库";
    document.getElementById("btnSaveRepo").textContent = "保存到" + destination;
    document.getElementById("btnSaveRepoSecondary").textContent = `仅保存到${destination} ${app.configDir}/`;
    document.getElementById("extensionsPath").textContent = app.configDir + "/extensions/";
    setConfigSource(state.config_source, state.game_dir);

    if (state.load_error) {
      showReadWarning(state.load_error);
      toast(state.load_error, "warn");
    }
    if (state.game_dir) {
      app.gameDir = state.game_dir;
      document.getElementById("gameDirInput").value = state.game_dir;
    }

    showTarget(state.game_dir);
    renderPresets();
    renderAllControls();
    app.disconnected = false;
    app.initialized = true;
    bindEvents();
    refreshAppLogs().catch(() => {});
    if (state.game_dir) {
      inspectGameDir(state.game_dir, { notify: false });
    } else {
      refreshLaunchOptions();
    }
    await runPreview();
  } catch (err) {
    const hint = document.getElementById("targetHint");
    hint.title = hint.textContent = "配置台初始化失败";
    if (err instanceof LocalConnectionError) {
      showConnectionError();
    } else {
      invalidatePreview(true);
      showGlobalBanner([`初始化失败：${err.message}`], true);
    }
  } finally {
    retry.disabled = false;
    retry.textContent = "重试连接";
  }
}

document.addEventListener("DOMContentLoaded", () => {
  if (window.location.protocol === "file:") {
    document.getElementById("targetHint").textContent = "本地文件";
    document.getElementById("brandSub").textContent = "需要启动本机配置服务";
    invalidatePreview(true);
    showGlobalBanner([`配置台需要通过本机服务打开。${LAUNCHER_HELP}`]);
    return;
  }
  document.getElementById("btnRetryConnection").addEventListener("click", init);
  return init();
});
