const assert = require("node:assert/strict");
const fs = require("node:fs");
const test = require("node:test");
const vm = require("node:vm");

const source = fs.readFileSync("gui/static/app.js", "utf8");
const writeButtons = ["btnSaveRepo", "btnSaveRepoSecondary", "btnDeployGame", "btnQuickDeploy"];

function response(body, status = 200, requestId = "") {
  return {
    ok: status >= 200 && status < 300, status,
    headers: { get: () => requestId },
    text: async () => JSON.stringify(body),
  };
}

function deferred() {
  let resolve, reject;
  const promise = new Promise((yes, no) => { resolve = yes; reject = no; });
  return { promise, resolve, reject };
}

// Keep the production startup, subscriptions, preview, and write handlers. Only
// unrelated rendering and secondary panels are replaced for deterministic I/O.
function page(serve = () => undefined, protocol = "http:") {
  const nodes = new Map(), calls = [], messages = [];
  function element(id) {
    if (!nodes.has(id)) {
      const listeners = new Map(), classes = new Set();
      nodes.set(id, {
        style: {}, value: "", dataset: {}, listeners,
        classList: {
          contains: name => classes.has(name),
          add: name => classes.add(name),
          remove: name => classes.delete(name),
          toggle: (name, on) => on ? classes.add(name) : classes.delete(name),
        },
        querySelector: selector => element(id + " " + selector),
        addEventListener(type, listener) {
          if (!listeners.has(type)) listeners.set(type, []);
          listeners.get(type).push(listener);
        },
        async dispatch(type) {
          if (this.disabled) return;
          for (const listener of listeners.get(type) || []) await listener({target: this});
        },
      });
    }
    return nodes.get(id);
  }
  const document = Object.assign(element("document"), {getElementById: element, querySelectorAll: () => []});
  async function fetch(url, opts) {
    const body = opts.body && JSON.parse(opts.body);
    calls.push({url, body, method: opts.method});
    const injected = await serve(url, body, opts);
    if (injected !== undefined) return injected;
    switch (url) {
      case "/api/schema": return response({build: {}, baseline_rows: 113, default_patch_count: 116});
      case "/api/state": return response({config: {value: 0}, config_dir: "patches"});
      case "/api/presets": return response({presets: []});
      case "/api/proxy/status": case "/api/equipment": return response({});
      case "/api/conquest-target": return response({target: 1000});
      case "/api/preview": return response({
        valid: true, row_count: body.config.value, files: {"bf1bot_patches.txt": String(body.config.value)},
      });
      default: throw new Error("unexpected request " + url);
    }
  }
  const context = vm.createContext({
    document, fetch, messages, AbortController, URLSearchParams, clearTimeout, setTimeout,
    window: {location: {protocol, origin: "http://127.0.0.1:41000"}, addEventListener() {}},
  });
  const run = code => vm.runInContext(code, context);
  run(source);
  run("const readPanelLogs = refreshAppLogs, readLaunchOptions = refreshLaunchOptions, renderPermissionMatrix = renderWeaponMatrix");
  run("renderPresets = renderAllControls = renderWeaponMatrix = renderNavBadges = () => {}");
  run("refreshAppLogs = refreshLaunchOptions = async () => {}; toast = msg => messages.push(msg)");
  return {
    run, element, calls, messages,
    start: () => document.dispatch("DOMContentLoaded"),
    click: id => element(id).dispatch("click"),
    count: url => calls.filter(call => call.url === url).length,
    assertWritesDisabled(value) {
      for (const id of writeButtons) assert.equal(element(id).disabled, value, id);
    },
  };
}

test("quick rules coordinate upstream switches, claims and gadgets without erasing independent bans", () => {
  const ui=page();
  ui.run(`const base={rules:{banned_gadgets:"U_Dynamite,U_TripWireGas"},mortar_enabled:true,
    modules:{mortar_nerf:{enabled:true,team_limit:4}},
    mod_config:{bots_switches:Object.fromEntries([...vehicleSwitches,"Mortars"].map(k=>[k,null]))},
    vehicle_claims:Object.fromEntries([...airClaims,"stationary_aa","light_tank"].map(k=>[k,100]))};
    const cfg=JSON.parse(JSON.stringify(base)), toggle=(id,b)=>setQuickRule(cfg,id,b,base);`);
  for (const id of ["trip","mortar","aa","air"]) {
    ui.run('toggle("' + id + '",true)');
    assert.equal(ui.run('quickActive(cfg,quickRules.'+id+')'),true);
  }
  assert.equal(ui.run("cfg.mortar_enabled || cfg.mod_config.bots_switches.Mortars"),false);
  ui.run('toggle("foot",true);toggle("foot",false)');
  assert.equal(ui.run("cfg.vehicle_claims.light_tank"),100);
  assert.equal(ui.run("cfg.vehicle_claims.stationary_aa+cfg.vehicle_claims.fighter"),0);
  ui.run('toggle("mortar",false);toggle("trip",false);toggle("aa",false);toggle("air",false)');
  assert.equal(ui.run("cfg.rules.banned_gadgets"),"U_Dynamite,U_TripWireGas");
  assert.equal(ui.run("cfg.mortar_enabled && cfg.mod_config.bots_switches.Aircraft && cfg.mod_config.bots_switches.Mortars"),true);
});

test("scanning an incomplete installation clears a lingering proxy overwrite choice", () => {
  const ui = page();
  const checkbox = ui.element("chkCopyProxyDll");
  checkbox.checked = true;
  checkbox.dataset.userChoice = "1";
  ui.run('app.proxyStatus = {dll: {exists: true, size: 12345}}');
  ui.run('app.inspectData = {proxy_install_hint: "请先运行一键安装.bat"}; renderProxyDeployOption()');
  assert.equal(checkbox.checked, false);
  assert.equal(checkbox.disabled, true);
  assert.equal(checkbox.dataset.userChoice, undefined);
  assert.match(ui.element("proxyDeployWarning").textContent, /一键安装/);
  ui.run('app.inspectData = {proxy_update_available: true}; renderProxyDeployOption()');
  assert.equal(checkbox.disabled, false);
  assert.equal(checkbox.checked, true);
  assert.equal(ui.element("proxyDeployWarning").classList.contains("hidden"), true);
});

test("custom Frosty options display the launch command and keep their selection when toggling elite AI", async () => {
  const key = "custom:真实 Default", missing = "custom:已移除";
  const thirdParty = ["Realism", "Sound", "UI", "Extra"];
  const active = {custom: true, ready: true, elite_ai_ready: true, profile: "真实 Default", mods_json_present: true,
    mods: [...thirdParty, "BF1 Bot Elite Deployment"], third_party_mods: thirdParty};
  const absent = {custom: true, ready: false, profile: "已移除", reason: "缺少 ModData/已移除 方案。请在 Frosty 中应用该方案。"};
  const options = {profile_key: key, profile: active, custom_profiles: [key, missing], profiles: {[key]: active, [missing]: absent},
    respawn_args: "-Server.SoldierRespawnTimeScale 2 -SyncedGame.ManDownTimeModifier 1",
    labels: {[key]: "自定义 Frosty 方案：真实 Default"}};
  const ui = page(url => url === "/api/launch-options" ? response(options) : undefined);
  const select = ui.element("selLaunchProfile"), hint = ui.element("frontlineHint");
  select.replaceChildren = function (...children) {
    this.options = children;
    this.value = children.find(option => option.selected)?.value || children[0]?.value;
  };
  ui.run(`
    document.createElement = () => ({});
    app.gameDir = "game";
    app.inspectData = {};
    app.config = {elite_kits: {enabled: false}};
    schedulePreview = () => {};
  `);
  await ui.run("readLaunchOptions()");
  assert.deepEqual(select.options.map(option => option.value), ["auto", "none", "frontline", "elite", "elite-frontline", key, missing]);
  assert.equal(select.value, key);
  assert.equal(select.options[5].textContent, options.labels[key]);
  assert.match(select.options[6].textContent, /已移除（方案缺失）$/);
  assert.ok(hint.textContent.includes('BF1OFFLINE.exe -dataPath "ModData/真实 Default" ' + options.respawn_args));
  assert.match(hint.textContent, /检测到 5 个模组，其中第三方 4 个（Realism、Sound、UI等）/);

  ui.run("setEliteEnabled(true)");
  assert.equal(select.value, key);
  assert.equal(ui.run("app.config.elite_kits.enabled"), true);
  ui.run("setEliteEnabled(false)");
  assert.equal(select.value, key);
  assert.equal(ui.run("app.config.elite_kits.enabled"), false);
  assert.equal(ui.count("/api/launch-options"), 1);

  Object.assign(active, {mods_json_present: false, elite_ai_ready: false, mods: [], third_party_mods: []});
  options.profiles.elite = {ready: true};
  await ui.run("readLaunchOptions()");
  assert.match(hint.textContent, /未检测到 Patch\/mods\.json，已按基础目录结构校验/);
  ui.run("setEliteEnabled(true)");
  assert.equal(ui.run("app.config.elite_kits.enabled"), false);
  assert.equal(select.value, key);

  delete options.custom_profiles;
  Object.assign(options, {profile_key: missing, profile: absent});
  await ui.run("readLaunchOptions()");
  assert.equal(select.value, missing);
  assert.equal(hint.textContent, absent.reason);
  ui.run("app.inspectData = null; setEliteEnabled(true)");
  assert.equal(ui.run("app.config.elite_kits.enabled"), false);
  assert.equal(select.value, missing);
  active.elite_ai_ready = true;
  Object.assign(options, {profile_key: key, profile: active});
  await ui.run("readLaunchOptions()");
  assert.match(ui.element("eliteAiCardHint").textContent, /所选自定义方案的人机精英兵资源已就绪/);
});

test("bootstrap recovers on the same page and binds each write button once", async () => {
  let offline = true;
  const ui = page(url => {
    if (url === "/api/state" && offline) throw new TypeError("Failed to fetch");
  });
  await ui.start();
  assert.equal(ui.count("/api/state"), 2);
  ui.assertWritesDisabled(true);
  assert.match(ui.element("bannerMessages").innerHTML, /参数控制台\.bat/);
  assert.equal(ui.element("btnRetryConnection").classList.contains("hidden"), false);
  offline = false;
  await Promise.all([ui.click("btnRetryConnection"), ui.click("btnRetryConnection")]);
  assert.equal(ui.count("/api/state"), 3);
  assert.equal(ui.element("globalBanner").classList.contains("hidden"), true);
  ui.assertWritesDisabled(false);
  for (const id of writeButtons) assert.equal(ui.element(id).listeners.get("click").length, 1);
});

test("the heavy MG shortcut respects the fixed weapon master switch", async () => {
  const ui = page();
  await ui.start();
  const mg = ui.element("btnToggleHeavyMg"), matrix = ui.element("weaponMatrix");
  matrix.querySelectorAll = () => [];
  ui.element("btnToggleBanMortar").setAttribute = () => {};
  ui.run(`
    app.config = {
      modules: {fixed_weapons: {enabled: false, allow_heavy_mg: true, use_frequency_pct: 150},
                mortar_nerf: {enabled: true, team_limit: 1, aim_accuracy_pct: 42},
                grenades: {}, support: {}, vehicle_crew: {}, autoboard: {}},
      spot: {}, mod_config: {bots_switches: {}}
    };
    renderAllModuleGrids = renderPermissionMatrix;
    schedulePreview = () => {};
    renderPermissionMatrix();
  `);
  assert.equal(mg.disabled, true);
  await ui.click("btnToggleHeavyMg");
  assert.equal(ui.run("app.config.modules.fixed_weapons.enabled"), false);
  assert.equal(ui.run("app.config.modules.fixed_weapons.allow_heavy_mg"), true);
  assert.match(matrix.innerHTML, /固定炮位<\/span>\s*<span class="matrix-state">禁止上座/);
  ui.run("app.config.modules.fixed_weapons.enabled = true; renderPermissionMatrix()");
  assert.equal(mg.disabled, false);
  await ui.click("btnToggleHeavyMg");
  assert.equal(ui.run("app.config.modules.fixed_weapons.enabled"), true);
  assert.equal(ui.run("app.config.modules.fixed_weapons.allow_heavy_mg"), false);
  assert.match(matrix.innerHTML, /定点重机枪 MG<\/span>\s*<span class="matrix-state">禁止上座/);
  assert.match(matrix.innerHTML, /固定炮位<\/span>\s*<span class="matrix-state">允许上座/);
  assert.match(matrix.innerHTML, /主动使用频率 150%/);
  assert.match(matrix.innerHTML, /瞄准精度 42%/);
  ui.run("app.config.modules.fixed_weapons.use_frequency_pct = 0; renderPermissionMatrix()");
  assert.equal(mg.disabled, true);
  assert.match(matrix.innerHTML, /固定炮位<\/span>\s*<span class="matrix-state">禁止上座/);
});

test("an edit invalidates all write buttons immediately and late previews cannot overwrite it", async () => {
  for (const lost of [false, true]) {
    const slow = deferred(), received = deferred();
    const ui = page((url, body) => {
      if (url === "/api/preview" && body.config.value === 1) {
        received.resolve();
        return slow.promise;
      }
    });
    await ui.start();
    const older = ui.run("app.config.value = 1; runPreview()");
    await received.promise;
    ui.run("app.config.value = 2; schedulePreview()");
    ui.assertWritesDisabled(true);
    assert.equal(ui.run("app.preview"), null);
    assert.equal(ui.element("btnCopyPreview").disabled, true);
    await ui.run("runPreview()");
    if (lost) slow.reject(new TypeError("Failed to fetch"));
    else slow.resolve(response({valid: false, errors: ["旧预览"], row_count: 1}));
    await older;
    ui.assertWritesDisabled(false);
    assert.equal(ui.element("codePreview").textContent, "2");
    assert.equal(ui.element("globalBanner").classList.contains("hidden"), true);
  }
});

test("losing a write acknowledgement preserves edits and reconnect only previews", async () => {
  const write = deferred(), received = deferred();
  let drops = 1;
  const ui = page((url, body) => {
    if (url === "/api/preview" && body.config.value === 3 && drops-- > 0) throw new TypeError("disconnected");
    if (url === "/api/save-repo") { received.resolve(); return write.promise; }
  });
  await ui.start();
  ui.run("app.config.value = 3; schedulePreview()");
  await ui.run("runPreview()");
  assert.equal(ui.count("/api/preview"), 3);
  ui.element("gameDirInput").value = "尚未扫描的路径";
  const saving = ui.click("btnSaveRepo");
  await received.promise;
  ui.assertWritesDisabled(true);
  await ui.click("btnSaveRepoSecondary");
  write.resolve({...response({}), text: async () => { throw new TypeError("response body disconnected"); }});
  await saving;
  ui.assertWritesDisabled(true);
  assert.match(ui.messages.at(-1), /核对结果/);
  assert.equal(ui.element("dirtyIndicator").classList.contains("hidden"), false);
  const before = ui.calls.length;
  await ui.click("btnRetryConnection");
  assert.deepEqual(ui.calls.slice(before).map(call => call.url), ["/api/preview"]);
  assert.equal(ui.count("/api/save-repo"), 1);
  assert.equal(ui.element("gameDirInput").value, "尚未扫描的路径");
  assert.equal(ui.run("app.config.value"), 3);
  assert.equal(ui.element("dirtyIndicator").classList.contains("hidden"), false);
  ui.assertWritesDisabled(false);
});

test("launch, import, rollback and other state-changing requests are attempted once", async () => {
  for (const [method, url] of [
    ["POST", "/api/game/launch"], ["POST", "/api/game-dir/import-mod"], ["POST", "/api/game-dir/rollback"],
    ["POST", "/api/game-dir/deploy"], ["POST", "/api/game-dir/inspect"], ["POST", "/api/game-dir/load"],
    ["POST", "/api/presets"], ["DELETE", "/api/presets/demo"], ["POST", "/api/launch-options"],
    ["POST", "/api/conquest-target"],
  ]) {
    const ui = page(() => { throw new TypeError("Failed to fetch"); });
    ui.run("app.preview = {valid: true}");
    await assert.rejects(ui.run("api(" + JSON.stringify(method) + ", " + JSON.stringify(url) + ")"), /核对结果/);
    assert.equal(ui.count(url), 1, url);
  }
});

test("late diagnostic responses and unavailable optional equipment do not replace a current preview", async () => {
  for (const lost of [false, true]) {
    const old = deferred(), received = deferred();
    const ui = page(url => {
      if (url === "/api/equipment") throw new TypeError("equipment unavailable");
      if (url.includes("/api/app-logs?") && url.includes("q=slow")) { received.resolve(); return old.promise; }
      if (url.includes("/api/app-logs?")) return response({session_id: "new-session"});
    });
    await ui.start();
    assert.equal(ui.count("/api/equipment"), 2);
    ui.assertWritesDisabled(false);
    ui.element("logFilterQuery").value = "slow";
    const previous = ui.run("readPanelLogs()");
    await received.promise;
    ui.element("logFilterQuery").value = "current";
    await ui.run("readPanelLogs()");
    await ui.run("runPreview()");
    if (lost) old.reject(new TypeError("disconnected"));
    else old.resolve(response({session_id: "old-session"}));
    await previous;
    assert.match(ui.element("appLogSessionMeta").textContent, /new-session/);
    assert.equal(ui.element("globalBanner").classList.contains("hidden"), true);
    ui.assertWritesDisabled(false);
  }
});

test("HTTP errors keep their trace and file mode gives launcher instructions without any request", async () => {
  const http = page(() => response({error: "指定目录无效", error_category: "validation_error"}, 400, "req_demo"));
  await assert.rejects(http.run('api("GET", "/api/state")'), /指定目录无效.*req_demo/);
  assert.equal(http.count("/api/state"), 1);
  const file = page(undefined, "file:");
  await file.start();
  assert.equal(file.calls.length, 0);
  assert.match(file.element("bannerMessages").innerHTML, /launch_gui\.bat/);
  assert.equal(file.element("btnRetryConnection").classList.contains("hidden"), true);
});

test("unresponsive reads and malformed previews cannot authorize a write", {timeout: 3000}, async () => {
  const hung = page((url, body, opts) => new Promise((resolve, reject) => {
    opts.signal.addEventListener("abort", () => reject(new Error("aborted")));
  }));
  hung.run("const defer = setTimeout; setTimeout = fn => defer(fn, 0)");
  await assert.rejects(hung.run('api("GET", "/api/schema")'), /超时/);
  assert.equal(hung.count("/api/schema"), 1);
  const malformed = page(url => {
    if (url === "/api/preview") return response({valid: "false"});
  });
  await malformed.start();
  malformed.assertWritesDisabled(true);
  assert.match(malformed.element("bannerMessages").innerHTML, /无效的预览/);
});
