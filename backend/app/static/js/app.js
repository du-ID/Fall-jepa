(function () {
  "use strict";

  var FJ_LABELS = window.FJ_LABELS || {};
  var FJ_UTILS = window.FJ_UTILS || {};

  var API = "/api/v1";
  var SESSION_KEY = "fj.session";
  var THEME_KEY = "fj.theme";

  var state = {
    access: null,
    refresh: null,
    user: null,
    clientType: "",
    page: "overview",
    devices: [],
    events: [],
    alarms: [],
    alarmRules: [],
    models: [],
    modelDevices: [],
    modelHistoryId: null,
    modelDetailId: null,
    modelReloadTimer: null,
    appReleases: [],
    appStats: null,
    appTrend: null,
    appReloadTimer: null,
    bindings: [],
    applications: [],
    residents: [],
    users: [],
    organizations: [],
    rooms: [],
    feed: [],
    notifications: [],
    notificationPrefs: null,
    pushStats: null,
    unread: 0,
    live: null,
    liveHistory: {},
    replay: null,
    afterClose: null,
    ws: null,
    wsRetry: null,
    reloadTimer: null
  };

  var ROLE_LABEL = FJ_LABELS.ROLE_LABEL;
  var LEVEL_LABEL = FJ_LABELS.LEVEL_LABEL;
  var LEVEL_CLASS = FJ_LABELS.LEVEL_CLASS;
  var ALARM_STATUS_LABEL = FJ_LABELS.ALARM_STATUS_LABEL;
  var ALARM_STATUS_CLASS = FJ_LABELS.ALARM_STATUS_CLASS;
  var ALARM_ACTION_LABEL = FJ_LABELS.ALARM_ACTION_LABEL;
  var ESCALATE_ROLE_LABEL = FJ_LABELS.ESCALATE_ROLE_LABEL;
  var EVENT_RESULTS = FJ_LABELS.EVENT_RESULTS;
  var ALARM_ACTORS = FJ_LABELS.ALARM_ACTORS;
  var COMMAND_ROLES = FJ_LABELS.COMMAND_ROLES;
  var AUDIT_ROLES = FJ_LABELS.AUDIT_ROLES;
  var FAMILY_ADMIN_ROLES = FJ_LABELS.FAMILY_ADMIN_ROLES;
  var USER_ADMIN_ROLES = FJ_LABELS.USER_ADMIN_ROLES;
  var ORG_MANAGER_ROLES = FJ_LABELS.ORG_MANAGER_ROLES;
  var PUSH_ADMIN_ROLES = FJ_LABELS.PUSH_ADMIN_ROLES;
  var STATUS_LABEL = FJ_LABELS.STATUS_LABEL;
  // 与历史实现保持一致：先取开户申请状态表，后续再被发布状态表覆盖
  var APP_STATUS_LABEL = FJ_LABELS.APP_APPLICATION_STATUS_LABEL;
  var APP_STATUS_CLASS = FJ_LABELS.APP_APPLICATION_STATUS_CLASS;
  var VIDEO_STATUS_LABEL = FJ_LABELS.VIDEO_STATUS_LABEL;
  var LIVE_STATUS_LABEL = FJ_LABELS.LIVE_STATUS_LABEL;
  var LIVE_STATUS_CLASS = FJ_LABELS.LIVE_STATUS_CLASS;
  var LIVE_VIEW_ROLES = FJ_LABELS.LIVE_VIEW_ROLES;
  // 画质预设必须与后端 live_session.RESOLUTIONS / FPS_PRESETS / QUALITY_PRESETS 一致
  var LIVE_RESOLUTIONS = FJ_LABELS.LIVE_RESOLUTIONS;
  var LIVE_FPS = FJ_LABELS.LIVE_FPS;
  var LIVE_QUALITY = FJ_LABELS.LIVE_QUALITY;

  var DEVICE_TYPE_LABEL = FJ_LABELS.DEVICE_TYPE_LABEL;
  var MODEL_LIFECYCLE_LABEL = FJ_LABELS.MODEL_LIFECYCLE_LABEL;
  var MODEL_LIFECYCLE_CLASS = FJ_LABELS.MODEL_LIFECYCLE_CLASS;
  var DEPLOY_STATUS_CLASS = FJ_LABELS.DEPLOY_STATUS_CLASS;
  var DEPLOY_KIND_LABEL = FJ_LABELS.DEPLOY_KIND_LABEL;
  var NOTIFY_TYPE_LABEL = FJ_LABELS.NOTIFY_TYPE_LABEL;
  var NOTIFY_TYPES = FJ_LABELS.NOTIFY_TYPES;
  var NOTIFY_LEVELS = FJ_LABELS.NOTIFY_LEVELS;
  var DELIVERY_LABEL = FJ_LABELS.DELIVERY_LABEL;
  var DELIVERY_CLASS = FJ_LABELS.DELIVERY_CLASS;
  var APP_PLATFORM_LABEL = FJ_LABELS.APP_PLATFORM_LABEL;
  var PAGE_META = FJ_LABELS.PAGE_META;

  var $ = FJ_UTILS.$;
  var $all = FJ_UTILS.$all;
  var esc = FJ_UTILS.esc;
  // 表单 value 不能用 esc：esc 会把空串渲染成占位符「—」
  var escAttr = FJ_UTILS.escAttr;
  var shortId = FJ_UTILS.shortId;

  var fmtMs = FJ_UTILS.fmtMs;
  var fmtDuration = FJ_UTILS.fmtDuration;

  function eventResultLabel(code) {
    var hit = EVENT_RESULTS.filter(function (item) { return item[0] === code; })[0];
    return hit ? hit[1] : code;
  }

  var fmtIso = FJ_UTILS.fmtIso;

  var ago = FJ_UTILS.ago;

  function levelBadge(level) {
    if (!level) return '<span class="badge gray">未知</span>';
    return '<span class="badge ' + (LEVEL_CLASS[level] || "gray") + '">' + esc(LEVEL_LABEL[level] || level) + "</span>";
  }

  function statusBadge(status) {
    if (!status) return '<span class="badge gray">未知</span>';
    return '<span class="badge ' + (ALARM_STATUS_CLASS[status] || "gray") + '">' + esc(ALARM_STATUS_LABEL[status] || status) + "</span>";
  }

  // 控制台形态：窄屏或触控主指针视为移动端；仅用于展示与审计，不参与权限判断
  function clientType() {
    if (!state.clientType) {
      var mobile = window.matchMedia
        ? window.matchMedia("(max-width: 720px), (pointer: coarse)").matches
        : window.innerWidth <= 720;
      state.clientType = mobile ? "console-mobile" : "console-pc";
    }
    return state.clientType;
  }

  function deviceStatusBadge(status) {
    var cls = status === "ONLINE" ? "ok" : status === "OFFLINE" ? "gray" : "warn";
    var label = status === "ONLINE" ? "在线" : status === "OFFLINE" ? "离线" : (status || "未知");
    return '<span class="badge ' + cls + '">' + esc(label) + "</span>";
  }


  function deviceTypeBadge(d) {
    var label = DEVICE_TYPE_LABEL[d.device_type] || d.device_type || "未上报";
    var platform = d.platform ? ' <span class="muted mono">' + esc(d.platform) + "</span>" : "";
    return '<span class="nowrap">' + esc(label) + platform + "</span>";
  }

  function can(actions) { return !!state.user && actions.indexOf(state.user.role) !== -1; }

  var toast = FJ_UTILS.toast;

  function showBanner(text) {
    var el = $("#banner");
    el.textContent = text;
    el.classList.remove("hidden");
  }
  function hideBanner() { $("#banner").classList.add("hidden"); }

  /* ---------------- 会话与请求 ---------------- */

  function saveSession() {
    sessionStorage.setItem(SESSION_KEY, JSON.stringify({
      access: state.access, refresh: state.refresh, user: state.user
    }));
  }
  function clearSession() {
    state.access = null;
    state.refresh = null;
    state.user = null;
    sessionStorage.removeItem(SESSION_KEY);
  }

  /* ---------------- 主题切换 ---------------- */

  function applyTheme(theme) {
    document.documentElement.setAttribute("data-theme", theme);
    try { localStorage.setItem(THEME_KEY, theme); } catch (e) {}
    var label = theme === "light" ? "深色模式" : "浅色模式";
    $all("[data-action='toggle-theme']").forEach(function (btn) {
      btn.textContent = label;
    });
  }

  function initTheme() {
    var saved = "light";
    try { saved = localStorage.getItem(THEME_KEY) || "light"; } catch (e) {}
    applyTheme(saved === "dark" ? "dark" : "light");
  }

  function toggleTheme() {
    var current = document.documentElement.getAttribute("data-theme");
    applyTheme(current === "light" ? "dark" : "light");
  }

  function refreshToken() {
    if (!state.refresh) return Promise.resolve(false);
    return fetch(API + "/auth/refresh", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ refresh_token: state.refresh })
    }).then(function (res) {
      return res.json().then(function (body) {
        if (res.ok && body.success) {
          state.access = body.data.access_token;
          state.refresh = body.data.refresh_token;
          state.user = body.data.user;
          saveSession();
          return true;
        }
        return false;
      });
    }).catch(function () { return false; });
  }

  function api(path, options) {
    options = options || {};
    var opts = { method: options.method || "GET", headers: {} };
    if (options.headers) {
      Object.keys(options.headers).forEach(function (k) { opts.headers[k] = options.headers[k]; });
    }
    if (state.access) opts.headers.Authorization = "Bearer " + state.access;
    opts.headers["X-Client-Type"] = clientType();
    if (options.body !== undefined && options.body !== null) {
      opts.headers["Content-Type"] = "application/json";
      opts.body = JSON.stringify(options.body);
    }
    return fetch(API + path, opts).then(function (res) {
      if (res.status === 401 && state.refresh && !options._retried) {
        return refreshToken().then(function (ok) {
          if (!ok) throw new Error("登录状态已失效，请重新登录");
          var retry = {};
          Object.keys(options).forEach(function (k) { retry[k] = options[k]; });
          retry._retried = true;
          return api(path, retry);
        });
      }
      return res.text().then(function (text) {
        var body = {};
        try { body = text ? JSON.parse(text) : {}; } catch (e) { body = {}; }
        if (!res.ok || body.success === false) {
          var err = body.error || { code: "HTTP_" + res.status, message: text || res.statusText };
          var e = new Error(err.message || "请求失败");
          e.code = err.code;
          e.status = res.status;
          throw e;
        }
        return body.data;
      });
    });
  }

  /* ---------------- 登录 / 登出 ---------------- */

  function showLogin() {
    $("#login-view").classList.remove("hidden");
    $("#app-view").classList.add("hidden");
    if (state.ws) { try { state.ws.close(); } catch (e) {} state.ws = null; }
    if (state.wsRetry) { clearTimeout(state.wsRetry); state.wsRetry = null; }
    setWsStatus(false);
  }

  function showApp() {
    $("#login-view").classList.add("hidden");
    $("#app-view").classList.remove("hidden");
    var name = state.user.display_name || "用户";
    $("#user-name").textContent = name;
    $("#user-role").textContent = ROLE_LABEL[state.user.role] || state.user.role;
    $("#user-avatar").textContent = name.slice(0, 1).toUpperCase();
    if (can(AUDIT_ROLES)) $("#nav-audit").classList.remove("hidden");
    else $("#nav-audit").classList.add("hidden");
    if (can(FAMILY_ADMIN_ROLES)) $("#nav-family").classList.remove("hidden");
    else $("#nav-family").classList.add("hidden");
    if (can(USER_ADMIN_ROLES)) $("#nav-users").classList.remove("hidden");
    else $("#nav-users").classList.add("hidden");
    if (can(ORG_MANAGER_ROLES)) $("#nav-orgs").classList.remove("hidden");
    else $("#nav-orgs").classList.add("hidden");
    if (can(ORG_MANAGER_ROLES)) $("#nav-rules").classList.remove("hidden");
    else $("#nav-rules").classList.add("hidden");
    if (can(ORG_MANAGER_ROLES)) $("#nav-apps").classList.remove("hidden");
    else $("#nav-apps").classList.add("hidden");
    if (isSystemAdmin()) $("#org-panel").classList.remove("hidden");
    else $("#org-panel").classList.add("hidden");
    // 设备台账不对家属开放
    if (isFamily()) {
      $("#nav-devices").classList.add("hidden");
      $("#panel-risk").classList.add("hidden");
      $("#nav-models").classList.add("hidden");
    } else {
      $("#nav-devices").classList.remove("hidden");
      $("#panel-risk").classList.remove("hidden");
      $("#nav-models").classList.remove("hidden");
    }
    loadUnread();
  }

  function login(username, password) {
    var errEl = $("#login-error");
    errEl.classList.add("hidden");
    var btn = $("#login-submit");
    btn.disabled = true;
    btn.textContent = "登录中…";
    api("/auth/login", { method: "POST", body: { username: username, password: password } })
      .then(function (data) {
        state.access = data.access_token;
        state.refresh = data.refresh_token;
        state.user = data.user;
        saveSession();
        showApp();
        switchPage("overview");
        connectWs();
        toast("登录成功", (data.user.display_name || username) + " · " + (ROLE_LABEL[data.user.role] || data.user.role), "ok");
      })
      .catch(function (err) {
        errEl.textContent = err.message + (err.code ? "（" + err.code + "）" : "");
        errEl.classList.remove("hidden");
      })
      .then(function () {
        btn.disabled = false;
        btn.textContent = "登录";
      });
  }

  function logout() {
    api("/auth/logout", { method: "POST" }).catch(function () {});
    clearSession();
    closeModal();
    showLogin();
    $("#login-form").reset();
  }

  /* ---------------- 数据加载 ---------------- */

  function loadDevices() {
    var filter = $("#device-status-filter").value;
    var createBtn = $("#device-create-btn");
    if (createBtn) createBtn.classList.toggle("hidden", !can(ORG_MANAGER_ROLES));
    return api("/devices?page_size=200").then(function (data) {
      state.devices = data.items || [];
      var rows = state.devices;
      $("#devices-count").textContent = "共 " + data.total + " 台";
      if (filter) rows = rows.filter(function (d) { return d.device_status === filter; });
      renderDevices(rows);
      renderStats();
      renderRiskList();
    }).catch(handleDataError);
  }

  function loadEvents() {
    var level = $("#event-level-filter").value;
    var path = "/events?page_size=50" + (level ? "&risk_level=" + encodeURIComponent(level) : "");
    return api(path).then(function (data) {
      state.events = data.items || [];
      $("#events-count").textContent = "共 " + data.total + " 条";
      renderEvents(state.events);
      renderStats();
    }).catch(handleDataError);
  }

  function loadAlarms() {
    var status = $("#alarm-status-filter").value;
    var path = "/alarms?page_size=50" + (status ? "&alarm_status=" + encodeURIComponent(status) : "");
    return api(path).then(function (data) {
      state.alarms = data.items || [];
      $("#alarms-count").textContent = "共 " + data.total + " 条";
      renderAlarms(state.alarms);
      renderOverviewAlarms();
      renderStats();
    }).catch(handleDataError);
  }

  function loadAudit() {
    if (!can(AUDIT_ROLES)) return Promise.resolve();
    var params = ["page_size=100"];
    var result = $("#audit-result-filter").value;
    var action = $("#audit-action-filter").value.trim();
    if (result) params.push("result=" + encodeURIComponent(result));
    if (action) params.push("action=" + encodeURIComponent(action));
    return api("/audit-logs?" + params.join("&")).then(function (data) {
      $("#audit-count").textContent = "共 " + data.total + " 条";
      renderAudit(data.items || []);
    }).catch(handleDataError);
  }

  function handleDataError(err) {
    if (err.status === 403 && isFamily()) {
      showBanner("家属账号只能查看已绑定住户的事件与告警，设备台账与审计不在授权范围。");
      return;
    }
    if (err.status === 401) {
      clearSession();
      showLogin();
      return;
    }
    toast("加载失败", err.message + (err.code ? "（" + err.code + "）" : ""), "bad");
  }

  function reloadPage() {
    hideBanner();
    if (state.page === "overview") {
      if (isFamily()) return Promise.all([loadBindings(), loadEvents(), loadAlarms()]);
      return Promise.all([loadDevices(), loadEvents(), loadAlarms()]);
    }
    if (state.page === "devices") return loadDevices();
    if (state.page === "events") return loadEvents();
    if (state.page === "alarms") return loadAlarms();
    if (state.page === "rules") return loadAlarmRules();
    if (state.page === "models") return loadModels();
    if (state.page === "apps") return loadApps();
    if (state.page === "family") return loadFamilyAccounts();
    if (state.page === "users") return loadUsers();
    if (state.page === "orgs") return loadOrganizations().then(loadRooms);
    if (state.page === "audit") return loadAudit();
    return Promise.resolve();
  }

  /* ---------------- 家属开户 ---------------- */

  function isFamily() { return !!state.user && state.user.role === "FAMILY"; }

  function loadBindings() {
    if (!isFamily()) return Promise.resolve();
    return api("/family/me/bindings").then(function (data) {
      state.bindings = data.items || [];
      if (!state.bindings.length) {
        showBanner("当前账号尚未绑定住户：请联系机构管理员生成邀请码，或提交开户申请等待审批。");
      } else {
        showBanner("已绑定住户：" + state.bindings.map(function (b) { return shortId(b.resident_id); }).join("、") + "，仅展示这些住户的事件与告警。");
      }
      renderStats();
    }).catch(handleDataError);
  }

  function loadFamilyAccounts() {
    if (!can(FAMILY_ADMIN_ROLES)) return Promise.resolve();
    var params = ["page_size=100"];
    var keywordInput = $("#family-keyword");
    var keyword = keywordInput ? keywordInput.value.trim() : "";
    if (keyword) params.push("keyword=" + encodeURIComponent(keyword));
    return loadResidentOptions()
      .then(function () {
        return api("/family/accounts?" + params.join("&"));
      })
      .then(function (data) {
        state.familyAccounts = data.items || [];
        renderFamilyAccounts();
        return loadFamilyApplications();
      })
      .catch(handleDataError);
  }

  function renderFamilyAccounts() {
    var host = $("#family-accounts-table");
    if (!host) return;
    var rows = state.familyAccounts || [];
    if (!rows.length) {
      host.innerHTML =
        '<div class="muted" style="padding:28px 12px;text-align:center;line-height:1.8">' +
        "还没有家属账号<br>在左侧选择住户并创建账号，家属即可在 App 登录查看该住户的事件与告警。" +
        "</div>";
      return;
    }
    var html =
      "<table><thead><tr><th>账号</th><th>称呼</th><th>绑定住户</th><th>状态</th><th>创建时间</th><th>操作</th></tr></thead><tbody>";
    rows.forEach(function (row) {
      var bindings = row.bindings || [];
      var residentCell = bindings.length
        ? bindings.map(function (binding) {
            var label = esc(binding.resident_name || shortId(binding.resident_id));
            var relation = binding.relation ? " · " + esc(binding.relation) : "";
            var revoked = binding.status === "REVOKED" ? "（已解绑）" : "";
            return '<span class="badge gray">' + label + relation + revoked + "</span>";
          }).join(" ")
        : '<span class="muted">未绑定</span>';
      var ops = bindings
        .filter(function (binding) { return binding.status === "ACTIVE"; })
        .map(function (binding) {
          return '<button class="btn sm danger" data-action="family-account-revoke" data-id="' +
            esc(binding.relationship_id) + '">解绑</button>';
        }).join(" ");
      ops += ' <button class="btn sm" data-action="family-account-reset" data-id="' +
        esc(row.user_id) + '">重置密码</button>';
      html +=
        "<tr><td>" + esc(row.username) + "</td><td>" + esc(row.display_name || "—") +
        "</td><td>" + residentCell +
        '</td><td><span class="badge ' + (row.is_active ? "ok" : "gray") + '">' +
        (row.is_active ? "启用" : "停用") +
        "</span></td><td>" + fmtMs(row.created_at) + "</td><td>" + ops + "</td></tr>";
    });
    host.innerHTML = html + "</tbody></table>";
  }

  function submitFamilyAccount() {
    var residentId = val("#family-resident");
    var username = val("#family-username");
    var passwordInput = $("#family-password");
    var password = passwordInput ? passwordInput.value : "";
    var displayName = val("#family-display");
    var relation = val("#family-relation") || "FAMILY";

    if (!residentId) { toast("缺少住户", "请先选择要绑定的住户", "bad"); return; }
    if (!username) { toast("缺少账号", "请输入家属登录账号", "bad"); return; }
    if (password.length < 8) { toast("密码过短", "至少 8 位，且需同时包含字母和数字", "bad"); return; }

    var btn = $('[data-action="family-account-create"]');
    if (btn) { btn.disabled = true; btn.textContent = "创建中…"; }

    api("/family/accounts", {
      method: "POST",
      body: {
        resident_id: residentId,
        username: username,
        password: password,
        display_name: displayName || null,
        relation: relation
      }
    }).then(function (data) {
      var created = data.user || {};
      toast("家属账号已创建", (created.username || username) + " 已绑定该住户", "ok");
      $("#family-username").value = "";
      if (passwordInput) passwordInput.value = "";
      $("#family-display").value = "";
      loadFamilyAccounts();
    }).catch(function (err) {
      toast("创建失败", err.message + (err.code ? "（" + err.code + "）" : ""), "bad");
    }).then(function () {
      if (btn) { btn.disabled = false; btn.textContent = "创建家属账号"; }
    });
  }

  function revokeFamilyBinding(relationshipId) {
    if (!relationshipId) return;
    if (!window.confirm("解绑后该家属会立即失去对应住户的数据范围，确定继续？")) return;
    api("/family/relationships/" + encodeURIComponent(relationshipId) + "/revoke", {
      method: "POST",
      body: { reason: "管理员在控制台解绑" }
    }).then(function () {
      toast("已解绑", "该家属已失去对应的数据范围", "warn");
      loadFamilyAccounts();
    }).catch(function (err) {
      toast("解绑失败", err.message + (err.code ? "（" + err.code + "）" : ""), "bad");
    });
  }

  function resetFamilyPassword(userId) {
    if (!userId) return;
    var next = window.prompt("请输入新的初始密码（至少 8 位，含字母和数字）：", "");
    if (next === null) return;
    api("/users/" + encodeURIComponent(userId) + "/reset-password", {
      method: "POST",
      body: { new_password: next }
    }).then(function () {
      toast("密码已重置", "该家属的登录会话已失效，请告知新密码", "ok");
    }).catch(function (err) {
      toast("重置失败", err.message + (err.code ? "（" + err.code + "）" : ""), "bad");
    });
  }

  function loadFamilyApplications() {
    if (!can(FAMILY_ADMIN_ROLES)) return Promise.resolve();
    return loadResidentOptions().then(function () {
      var status = $("#app-status-filter").value;
      var path = "/family-applications?page_size=50" + (status ? "&status=" + encodeURIComponent(status) : "");
      return api(path).then(function (data) {
        state.applications = data.items || [];
        renderApplications(state.applications);
      });
    }).catch(handleDataError);
  }

  // 优先取住户档案；接口不可用时回退到事件里出现过的住户 ID
  function loadResidentOptions() {
    return api("/residents?page_size=200").then(function (data) {
      state.residents = data.items || [];
    }).catch(function () {
      var ready = state.events.length ? Promise.resolve() : loadEvents();
      return ready.then(function () {
        var seen = {};
        state.events.forEach(function (e) { if (e.resident_id) seen[e.resident_id] = true; });
        state.residents = Object.keys(seen).map(function (id) { return { resident_id: id, name: "" }; });
      });
    }).then(populateResidentOptions);
  }

  function populateResidentOptions() {
    var hosts = [$("#family-resident"), $("#invite-resident")].filter(Boolean);
    if (!hosts.length) return;
    var search = $("#resident-search");
    var keyword = (search ? search.value : "").trim().toLowerCase();
    var rows = state.residents || [];
    var matched = rows.filter(function (r) {
      if (!keyword) return true;
      return [r.name, r.room_id, r.resident_id].some(function (value) {
        return value && String(value).toLowerCase().indexOf(keyword) >= 0;
      });
    });
    var placeholder = matched.length
      ? "请选择住户（" + matched.length + "）"
      : (rows.length ? "无匹配住户" : "暂无住户档案");
    var options = '<option value="">' + placeholder + "</option>" +
      matched.map(function (r) {
        var extra = [r.room_id ? "房间 " + r.room_id : "", r.status === "INACTIVE" ? "已停用" : ""].filter(Boolean).join(" · ");
        return '<option value="' + esc(r.resident_id) + '">' + esc(r.name || r.resident_id) +
          (extra ? "（" + esc(extra) + "）" : "") + "</option>";
      }).join("");
    hosts.forEach(function (host) { host.innerHTML = options; });
  }

  /* ---------------- 用户管理 ---------------- */

  function userRoleOptions(current) {
    var roles = ["ORGANIZATION_ADMIN", "CARE_STAFF", "VIEWER"];
    if (state.user.role === "SYSTEM_ADMIN") roles.push("SYSTEM_ADMIN");
    if (current && roles.indexOf(current) === -1) roles.unshift(current);
    return roles.map(function (role) {
      return '<option value="' + role + '"' + (role === current ? " selected" : "") + ">" +
        esc(ROLE_LABEL[role] || role) + "</option>";
    }).join("");
  }

  function loadUsers() {
    if (!can(USER_ADMIN_ROLES)) return Promise.resolve();
    var params = ["page_size=100"];
    var keyword = $("#user-keyword").value.trim();
    var role = $("#user-role-filter").value;
    var status = $("#user-status-filter").value;
    if (keyword) params.push("keyword=" + encodeURIComponent(keyword));
    if (role) params.push("role=" + role);
    if (status) params.push("is_active=" + status);
    return api("/users?" + params.join("&")).then(function (data) {
      state.users = data.items || [];
      $("#users-count").textContent = "共 " + data.total + " 个账号";
      renderUsers(state.users);
    }).catch(handleDataError);
  }

  function renderUsers(rows) {
    var host = $("#users-table");
    if (!host) return;
    if (!rows.length) {
      host.innerHTML = '<div class="empty">暂无账号</div>';
      return;
    }
    var isAdmin = state.user.role === "SYSTEM_ADMIN";
    var html = "<table><thead><tr><th>账号</th><th>姓名</th><th>角色</th>" +
      (isAdmin ? "<th>组织</th>" : "") + "<th>状态</th><th>创建时间</th><th>操作</th></tr></thead><tbody>";
    rows.forEach(function (u) {
      var self = state.user && u.user_id === state.user.user_id;
      var ops = self
        ? '<span class="muted" style="font-size:12px">当前账号</span>'
        : '<button class="btn sm" data-action="user-edit" data-id="' + u.user_id + '">编辑</button> ' +
          '<button class="btn sm ' + (u.is_active ? "danger" : "") + '" data-action="user-toggle" data-id="' + u.user_id +
          '" data-active="' + (u.is_active ? "1" : "0") + '">' + (u.is_active ? "停用" : "启用") + "</button>";
      html += "<tr>" +
        '<td class="mono">' + esc(u.username) + "</td>" +
        "<td>" + esc(u.display_name) + "</td>" +
        '<td><span class="badge info">' + esc(ROLE_LABEL[u.role] || u.role) + "</span></td>" +
        (isAdmin ? '<td class="mono">' + esc(shortId(u.organization_id)) + "</td>" : "") +
        '<td><span class="badge ' + (u.is_active ? "ok" : "gray") + '">' + (u.is_active ? "启用" : "停用") + "</span></td>" +
        '<td class="nowrap">' + fmtMs(u.created_at) + "</td>" +
        "<td>" + ops + "</td></tr>";
    });
    host.innerHTML = html + "</tbody></table>";
  }

  function openUserCreate() {
    openModal(modalHead("新建账号") +
      '<div class="field"><label for="user-new-username">账号</label><input id="user-new-username" placeholder="登录用户名" /></div>' +
      '<div class="field"><label for="user-new-name">姓名</label><input id="user-new-name" placeholder="展示名称，留空则同账号" /></div>' +
      '<div class="field"><label for="user-new-role">角色</label><select id="user-new-role">' + userRoleOptions("CARE_STAFF") + "</select></div>" +
      '<div class="field"><label for="user-new-password">初始密码</label><input id="user-new-password" type="password" placeholder="至少 8 位，含字母和数字" /></div>' +
      '<button class="btn primary block" data-action="user-create-submit">创建</button>');
  }

  function submitUserCreate() {
    var body = {
      username: $("#user-new-username").value.trim(),
      password: $("#user-new-password").value,
      role: $("#user-new-role").value
    };
    var name = $("#user-new-name").value.trim();
    if (name) body.display_name = name;
    if (!body.username || !body.password) {
      toast("信息不完整", "账号与初始密码不能为空", "bad");
      return;
    }
    api("/users", { method: "POST", body: body }).then(function (u) {
      closeModal();
      toast("账号已创建", u.username + " · " + (ROLE_LABEL[u.role] || u.role), "ok");
      loadUsers();
    }).catch(function (err) {
      toast("创建失败", err.message + (err.code ? "（" + err.code + "）" : ""), "bad");
    });
  }

  function openUserEdit(userId) {
    var target = (state.users || []).filter(function (u) { return u.user_id === userId; })[0];
    if (!target) return;
    openModal(modalHead("编辑账号 · " + target.username) +
      '<div class="field"><label for="user-edit-role">角色</label><select id="user-edit-role">' +
      userRoleOptions(target.role) + "</select></div>" +
      '<button class="btn primary block" data-action="user-edit-submit" data-id="' +
      target.user_id + '">保存</button>');
  }

  function submitUserEdit(userId) {
    api("/users/" + userId, { method: "PATCH", body: { role: $("#user-edit-role").value } }).then(function (u) {
      closeModal();
      toast("已更新", u.username + " · " + (ROLE_LABEL[u.role] || u.role), "ok");
      loadUsers();
    }).catch(function (err) {
      toast("更新失败", err.message + (err.code ? "（" + err.code + "）" : ""), "bad");
    });
  }

  function toggleUser(userId, active) {
    api("/users/" + userId, { method: "PATCH", body: { is_active: !active } }).then(function (u) {
      toast(active ? "已停用" : "已启用", u.username, "ok");
      loadUsers();
    }).catch(function (err) {
      toast("操作失败", err.message + (err.code ? "（" + err.code + "）" : ""), "bad");
    });
  }

  /* ---------------- 组织与房间 ---------------- */

  function isSystemAdmin() { return !!state.user && state.user.role === "SYSTEM_ADMIN"; }

  function statusBadgePlain(status) {
    return '<span class="badge ' + (status === "ACTIVE" ? "ok" : "gray") + '">' +
      esc(STATUS_LABEL[status] || status) + "</span>";
  }

  function loadOrganizations() {
    if (!isSystemAdmin()) return Promise.resolve();
    var params = ["page_size=100"];
    var keyword = $("#org-keyword").value.trim();
    if (keyword) params.push("keyword=" + encodeURIComponent(keyword));
    return api("/organizations?" + params.join("&")).then(function (data) {
      state.organizations = data.items || [];
      $("#orgs-count").textContent = "共 " + data.total + " 个机构";
      renderOrganizations(state.organizations);
      renderOrgFilter();
    }).catch(handleDataError);
  }

  function renderOrganizations(rows) {
    var host = $("#orgs-table");
    if (!rows.length) {
      host.innerHTML = '<div class="empty">暂无机构</div>';
      return;
    }
    var html = "<table><thead><tr><th>编码</th><th>名称</th><th>状态</th><th>创建时间</th><th>操作</th></tr></thead><tbody>";
    rows.forEach(function (o) {
      html += "<tr>" +
        '<td class="mono">' + esc(o.code) + "</td>" +
        "<td>" + esc(o.name) + "</td>" +
        "<td>" + statusBadgePlain(o.status) + "</td>" +
        '<td class="nowrap">' + fmtMs(o.created_at) + "</td>" +
        '<td><button class="btn sm" data-action="org-edit" data-id="' + o.organization_id + '">编辑</button></td>' +
        "</tr>";
    });
    host.innerHTML = html + "</tbody></table>";
  }

  function orgOptions(selected) {
    return state.organizations.map(function (o) {
      return '<option value="' + o.organization_id + '"' +
        (o.organization_id === selected ? " selected" : "") + ">" + esc(o.code + " · " + o.name) + "</option>";
    }).join("");
  }

  function renderOrgFilter() {
    var filter = $("#room-org-filter");
    if (!isSystemAdmin()) return;
    filter.classList.remove("hidden");
    var current = filter.value;
    filter.innerHTML = '<option value="">全部机构</option>' + orgOptions(current);
  }

  function loadRooms() {
    if (!can(ORG_MANAGER_ROLES)) return Promise.resolve();
    var params = ["page_size=100"];
    var keyword = $("#room-keyword").value.trim();
    var status = $("#room-status-filter").value;
    var orgId = isSystemAdmin() ? $("#room-org-filter").value : "";
    if (keyword) params.push("keyword=" + encodeURIComponent(keyword));
    if (status) params.push("status=" + status);
    if (orgId) params.push("organization_id=" + orgId);
    return api("/rooms?" + params.join("&")).then(function (data) {
      state.rooms = data.items || [];
      $("#rooms-count").textContent = "共 " + data.total + " 个房间";
      renderRooms(state.rooms);
    }).catch(handleDataError);
  }

  function renderRooms(rows) {
    var host = $("#rooms-table");
    if (!rows.length) {
      host.innerHTML = '<div class="empty">暂无房间</div>';
      return;
    }
    var withOrg = isSystemAdmin();
    var html = "<table><thead><tr><th>房间</th><th>楼层</th>" + (withOrg ? "<th>机构</th>" : "") +
      "<th>状态</th><th>更新时间</th><th>操作</th></tr></thead><tbody>";
    rows.forEach(function (r) {
      var ops = '<button class="btn sm" data-action="room-edit" data-id="' + r.room_id + '">编辑</button> ' +
        '<button class="btn sm ' + (r.status === "ACTIVE" ? "danger" : "") + '" data-action="room-toggle" data-id="' +
        r.room_id + '" data-status="' + r.status + '">' + (r.status === "ACTIVE" ? "停用" : "启用") + "</button>";
      html += "<tr>" +
        '<td class="mono">' + esc(r.name) + "</td>" +
        "<td>" + esc(r.floor_no === null || r.floor_no === undefined ? "—" : r.floor_no) + "</td>" +
        (withOrg ? "<td>" + esc(r.organization_name || shortId(r.organization_id)) + "</td>" : "") +
        "<td>" + statusBadgePlain(r.status) + "</td>" +
        '<td class="nowrap">' + fmtMs(r.updated_at) + "</td>" +
        "<td>" + ops + "</td></tr>";
    });
    host.innerHTML = html + "</tbody></table>";
  }

  function openOrgCreate() {
    openModal(modalHead("新建机构") +
      '<div class="field"><label for="org-new-code">机构编码</label><input id="org-new-code" placeholder="如 DEMO，保存时统一转大写" /></div>' +
      '<div class="field"><label for="org-new-name">机构名称</label><input id="org-new-name" placeholder="如 演示养老机构" /></div>' +
      '<button class="btn primary block" data-action="org-create-submit">创建</button>');
  }

  function submitOrgCreate() {
    var body = { code: $("#org-new-code").value.trim(), name: $("#org-new-name").value.trim() };
    if (!body.code || !body.name) {
      toast("信息不完整", "机构编码与名称不能为空", "bad");
      return;
    }
    api("/organizations", { method: "POST", body: body }).then(function (o) {
      closeModal();
      toast("机构已创建", o.code + " · " + o.name, "ok");
      loadOrganizations();
    }).catch(function (err) {
      toast("创建失败", err.message + (err.code ? "（" + err.code + "）" : ""), "bad");
    });
  }

  function openOrgEdit(orgId) {
    var target = (state.organizations || []).filter(function (o) { return o.organization_id === orgId; })[0];
    if (!target) return;
    openModal(modalHead("编辑机构 · " + target.code) +
      '<div class="field"><label for="org-edit-name">机构名称</label><input id="org-edit-name" value="' + esc(target.name) + '" /></div>' +
      '<div class="field"><label for="org-edit-status">状态</label><select id="org-edit-status">' +
      '<option value="ACTIVE"' + (target.status === "ACTIVE" ? " selected" : "") + ">启用</option>" +
      '<option value="INACTIVE"' + (target.status === "INACTIVE" ? " selected" : "") + ">停用</option>" +
      "</select></div>" +
      '<button class="btn primary block" data-action="org-edit-submit" data-id="' + target.organization_id + '">保存</button>');
  }

  function submitOrgEdit(orgId) {
    var body = { name: $("#org-edit-name").value.trim(), status: $("#org-edit-status").value };
    if (!body.name) {
      toast("信息不完整", "机构名称不能为空", "bad");
      return;
    }
    api("/organizations/" + orgId, { method: "PATCH", body: body }).then(function (o) {
      closeModal();
      toast("已更新", o.code + " · " + (STATUS_LABEL[o.status] || o.status), "ok");
      loadOrganizations();
    }).catch(function (err) {
      toast("更新失败", err.message + (err.code ? "（" + err.code + "）" : ""), "bad");
    });
  }

  function openRoomCreate() {
    var orgField = isSystemAdmin()
      ? '<div class="field"><label for="room-new-org">机构</label><select id="room-new-org">' +
        orgOptions("") + "</select></div>"
      : "";
    openModal(modalHead("新建房间") + orgField +
      '<div class="field"><label for="room-new-name">房间名</label><input id="room-new-name" placeholder="如 303" /></div>' +
      '<div class="field"><label for="room-new-floor">楼层</label><input id="room-new-floor" type="number" min="-5" max="200" placeholder="可留空" /></div>' +
      '<button class="btn primary block" data-action="room-create-submit">创建</button>');
  }

  function submitRoomCreate() {
    var body = { name: $("#room-new-name").value.trim() };
    var orgSelect = $("#room-new-org");
    var floor = $("#room-new-floor").value.trim();
    if (orgSelect) body.organization_id = orgSelect.value;
    if (floor !== "") body.floor_no = parseInt(floor, 10);
    if (!body.name) {
      toast("信息不完整", "房间名不能为空", "bad");
      return;
    }
    if (orgSelect && !body.organization_id) {
      toast("缺少机构", "系统管理员需先选择所属机构", "bad");
      return;
    }
    api("/rooms", { method: "POST", body: body }).then(function (r) {
      closeModal();
      toast("房间已创建", r.name, "ok");
      loadRooms();
    }).catch(function (err) {
      toast("创建失败", err.message + (err.code ? "（" + err.code + "）" : ""), "bad");
    });
  }

  function openRoomEdit(roomId) {
    var target = (state.rooms || []).filter(function (r) { return r.room_id === roomId; })[0];
    if (!target) return;
    var floor = target.floor_no === null || target.floor_no === undefined ? "" : target.floor_no;
    openModal(modalHead("编辑房间 · " + target.name) +
      '<div class="field"><label for="room-edit-name">房间名</label><input id="room-edit-name" value="' + esc(target.name) + '" /></div>' +
      '<div class="field"><label for="room-edit-floor">楼层</label><input id="room-edit-floor" type="number" min="-5" max="200" value="' + esc(floor) + '" placeholder="可留空" /></div>' +
      '<div class="field"><label for="room-edit-status">状态</label><select id="room-edit-status">' +
      '<option value="ACTIVE"' + (target.status === "ACTIVE" ? " selected" : "") + ">启用</option>" +
      '<option value="INACTIVE"' + (target.status === "INACTIVE" ? " selected" : "") + ">停用</option>" +
      "</select></div>" +
      '<button class="btn primary block" data-action="room-edit-submit" data-id="' + target.room_id + '">保存</button>');
  }

  function submitRoomEdit(roomId) {
    var floor = $("#room-edit-floor").value.trim();
    var body = {
      name: $("#room-edit-name").value.trim(),
      floor_no: floor === "" ? null : parseInt(floor, 10),
      status: $("#room-edit-status").value
    };
    if (!body.name) {
      toast("信息不完整", "房间名不能为空", "bad");
      return;
    }
    api("/rooms/" + roomId, { method: "PATCH", body: body }).then(function (r) {
      closeModal();
      toast("已更新", r.name + " · " + (STATUS_LABEL[r.status] || r.status), "ok");
      loadRooms();
    }).catch(function (err) {
      toast("更新失败", err.message + (err.code ? "（" + err.code + "）" : ""), "bad");
    });
  }

  function toggleRoom(roomId, current) {
    var next = current === "ACTIVE" ? "INACTIVE" : "ACTIVE";
    api("/rooms/" + roomId, { method: "PATCH", body: { status: next } }).then(function (r) {
      toast(next === "ACTIVE" ? "已启用" : "已停用", r.name, "ok");
      loadRooms();
    }).catch(function (err) {
      toast("操作失败", err.message + (err.code ? "（" + err.code + "）" : ""), "bad");
    });
  }

  /* ---------------- 设备登记与绑定 ---------------- */

  var escInput = FJ_UTILS.escInput;

  function loadDeviceRooms() {
    return api("/rooms?page_size=200").then(function (data) {
      state.deviceRooms = data.items || [];
    });
  }

  function loadOrganizationOptions() {
    return api("/organizations?page_size=100").then(function (data) {
      state.organizations = data.items || [];
    });
  }

  function deviceRoomOptions(orgId, selected) {
    var rows = (state.deviceRooms || []).filter(function (r) {
      return orgId && r.organization_id === orgId;
    });
    var options = '<option value="">不绑定房间</option>';
    rows.forEach(function (r) {
      options += '<option value="' + r.room_id + '"' +
        (r.room_id === selected ? " selected" : "") + ">" + esc(r.name) + "</option>";
    });
    return options;
  }

  function openDeviceCreate() {
    if (!can(ORG_MANAGER_ROLES)) {
      toast("无权操作", "仅管理员可登记设备", "bad");
      return;
    }
    var orgReady = isSystemAdmin() ? loadOrganizationOptions() : Promise.resolve();
    Promise.all([loadDeviceRooms(), orgReady]).then(function () {
      var orgId = isSystemAdmin() ? "" : (state.user.organization_id || "");
      var orgField = isSystemAdmin()
        ? '<div class="field"><label for="device-new-org">机构</label><select id="device-new-org">' +
          '<option value="">请选择机构</option>' + orgOptions("") + "</select></div>"
        : "";
      openModal(modalHead("登记设备") +
        '<div class="field"><label for="device-new-id">设备号</label><input id="device-new-id" placeholder="UUID，如 3f2b8c1e-..." /></div>' +
        '<div class="field"><label for="device-new-name">名称</label><input id="device-new-name" placeholder="如 301 房摄像头" /></div>' +
        orgField +
        '<div class="field"><label for="device-new-room">绑定房间</label><select id="device-new-room">' +
        deviceRoomOptions(orgId, "") + "</select></div>" +
        '<button class="btn primary block" data-action="device-create-submit">登记</button>');
    }).catch(function (err) {
      toast("加载失败", err.message, "bad");
    });
  }

  function submitDeviceCreate() {
    var body = {
      device_id: $("#device-new-id").value.trim(),
      name: $("#device-new-name").value.trim(),
      room_id: $("#device-new-room").value || null
    };
    var orgSelect = $("#device-new-org");
    if (orgSelect) body.organization_id = orgSelect.value || null;
    if (!body.device_id) {
      toast("信息不完整", "设备号不能为空", "bad");
      return;
    }
    if (orgSelect && !body.organization_id) {
      toast("缺少机构", "系统管理员需先选择所属机构", "bad");
      return;
    }
    api("/devices", { method: "POST", body: body }).then(function (d) {
      closeModal();
      toast("设备已登记", d.name || d.device_id, "ok");
      loadDevices();
    }).catch(function (err) {
      toast("登记失败", err.message + (err.code ? "（" + err.code + "）" : ""), "bad");
    });
  }

  function deviceDetailItem(label, value) {
    return '<div class="detail-item"><span>' + esc(label) + "</span><b>" + value + "</b></div>";
  }

  /* ---------- 风险曲线与运行状态 ---------- */

  function sparkEmpty(text) {
    return '<div class="spark-empty">' + esc(text) + "</div>";
  }

  // 单张 SVG 叠加多条折线：items 按时间升序，series 为 [字段, 颜色] 列表
  function sparkMulti(items, series, maxValue) {
    if (!items || items.length < 2) return "";
    var width = 100, height = 32, graphH = 28;
    var lines = series.map(function (s) {
      var pts = [];
      for (var i = 0; i < items.length; i++) {
        var v = Number(items[i][s[0]]);
        if (!isFinite(v)) continue;
        var ratio = Math.max(0, Math.min(1, v / (maxValue || 1)));
        pts.push(
          (i / (items.length - 1) * width).toFixed(2) + "," +
          (height - ratio * graphH).toFixed(2)
        );
      }
      if (pts.length < 2) return "";
      return '<polyline points="' + pts.join(" ") + '" fill="none" stroke="' + s[1] +
        '" stroke-width="1.2" vector-effect="non-scaling-stroke" ' +
        'stroke-linejoin="round" stroke-linecap="round"/>';
    }).join("");
    if (!lines) return "";
    return '<svg class="spark" viewBox="0 0 100 32" preserveAspectRatio="none">' + lines + "</svg>";
  }

  function riskCurveMarkup(items, spanLabel) {
    items = items || [];
    if (items.length < 2) return sparkEmpty("暂无足够采样，设备持续上报后会生成曲线");
    var peak = 0, last = 0;
    for (var i = 0; i < items.length; i++) {
      var v = Number(items[i].risk) || 0;
      if (v > peak) peak = v;
      last = v;
    }
    return '<div class="spark-legend">' +
      '<span><i style="background:var(--accent)"></i>风险值</span>' +
      "<span>峰值 " + peak.toFixed(2) + "</span>" +
      "<span>最新 " + last.toFixed(2) + "</span>" +
      "<span>" + esc(spanLabel) + "</span>" +
      "</div>" + sparkMulti(items, [["risk", "var(--accent)"]], 1);
  }

  function runtimeItem(label, text, pct, warnAt) {
    var bar = pct == null || !isFinite(pct) ? "" :
      '<div class="runtime-bar' + (warnAt != null && pct >= warnAt ? " warn" : "") +
      '"><i style="width:' + Math.max(0, Math.min(100, pct)).toFixed(0) + '%"></i></div>';
    return '<div class="runtime-item"><span>' + esc(label) + "</span><b>" + esc(text) + "</b>" + bar + "</div>";
  }

  function runtimeGrid(d) {
    var queue = d.queue_depth;
    return '<div class="runtime-grid">' +
      runtimeItem("CPU", d.cpu_percent == null ? "未上报" : Number(d.cpu_percent).toFixed(1) + "%", d.cpu_percent, 85) +
      runtimeItem("GPU", d.gpu_percent == null ? "未上报" : Number(d.gpu_percent).toFixed(1) + "%", d.gpu_percent, 85) +
      runtimeItem("内存", d.memory_percent == null ? "未上报" : Number(d.memory_percent).toFixed(1) + "%", d.memory_percent, 85) +
      runtimeItem("磁盘可用", d.disk_free_mb == null ? "未上报" : fmtBytes(d.disk_free_mb * 1024), null) +
      runtimeItem("队列深度", queue == null ? "未上报" : String(queue), queue == null ? null : queue * 20, 60) +
      runtimeItem("帧率", d.fps == null ? "未上报" : Number(d.fps).toFixed(1) + " fps", null) +
      "</div>" + (d.runtime_at ? '<div class="spark-sum">遥测时间 ' + esc(fmtMs(d.runtime_at)) + "</div>" : "");
  }

  function loadDeviceRiskHistory(deviceId) {
    var host = $("#device-risk-chart");
    if (!host) return;
    api("/devices/" + encodeURIComponent(deviceId) + "/risk-history?minutes=60&bucket_seconds=60")
      .then(function (res) {
        host.innerHTML = riskCurveMarkup(res.items, "近 60 分钟 · " + res.bucket_seconds + "s 聚合");
      })
      .catch(function (err) {
        host.innerHTML = sparkEmpty("风险历史加载失败：" + err.message);
      });
  }

  function loadDeviceRuntimeHistory(deviceId) {
    var host = $("#device-runtime-chart");
    if (!host) return;
    api("/devices/" + encodeURIComponent(deviceId) + "/status-history?minutes=60&bucket_seconds=60")
      .then(function (res) {
        var items = res.items || [];
        if (items.length < 2) {
          host.innerHTML = sparkEmpty("暂无运行状态趋势");
          return;
        }
        host.innerHTML = '<div class="spark-legend">' +
          '<span><i style="background:var(--accent)"></i>CPU%</span>' +
          '<span><i style="background:var(--violet)"></i>GPU%</span>' +
          '<span><i style="background:var(--ok)"></i>内存%</span></div>' +
          sparkMulti(items, [
            ["cpu_percent", "var(--accent)"],
            ["gpu_percent", "var(--violet)"],
            ["memory_percent", "var(--ok)"]
          ], 100);
      })
      .catch(function (err) {
        host.innerHTML = sparkEmpty("运行状态加载失败：" + err.message);
      });
  }

  function openDeviceDetail(deviceId) {
    var canEdit = can(ORG_MANAGER_ROLES);
    var canLive = can(LIVE_VIEW_ROLES);
    // 房间与机构候选项仅编辑态需要，只读角色无权访问这些管理接口
    var roomsReady = canEdit ? loadDeviceRooms() : Promise.resolve();
    var orgReady = canEdit && isSystemAdmin() ? loadOrganizationOptions() : Promise.resolve();
    Promise.all([
      api("/devices/" + encodeURIComponent(deviceId)),
      roomsReady,
      orgReady
    ]).then(function (res) {
      var d = res[0];
      var orgId = d.organization_id || (state.user.organization_id || "");
      var orgLabel = d.organization_name || d.organization_id || "—";
      if (isSystemAdmin()) {
        var org = (state.organizations || []).filter(function (o) {
          return o.organization_id === d.organization_id;
        })[0];
        if (org) orgLabel = org.code + " · " + org.name;
      }
      var risk = typeof d.risk === "number" ? d.risk.toFixed(2) : "—";
      var meta =
        deviceDetailItem("设备号", '<span class="mono">' + esc(d.device_id) + "</span>") +
        deviceDetailItem("状态", deviceStatusBadge(d.device_status)) +
        deviceDetailItem("最新风险", risk + " " + levelBadge(d.risk_level)) +
        deviceDetailItem("房间", esc(d.room_name || (d.room_id ? shortId(d.room_id) : "—"))) +
        deviceDetailItem("所属机构", esc(orgLabel)) +
        deviceDetailItem("接入类型", deviceTypeBadge(d)) +
        deviceDetailItem("型号", esc(d.model_version || "—")) +
        deviceDetailItem("Agent 版本", esc(d.agent_version || "—")) +
        deviceDetailItem("上报帧率", d.fps == null ? "—" : esc(d.fps + " fps")) +
        deviceDetailItem("最后心跳", esc(d.last_seen_at
          ? new Date(d.last_seen_at).toLocaleString("zh-CN", { hour12: false }) : "—"));

      var form = "";
      if (canEdit) {
        var orgField = isSystemAdmin()
          ? '<div class="field"><label for="device-detail-org">机构</label><select id="device-detail-org">' +
            orgOptions(d.organization_id) + "</select></div>"
          : "";
        form = '<div class="detail-divider"></div>' +
          '<div class="field"><label for="device-detail-name">名称</label><input id="device-detail-name" value="' +
          escInput(d.name || "") + '" placeholder="如 301 房摄像头" /></div>' +
          orgField +
          '<div class="field"><label for="device-detail-room">绑定房间</label><select id="device-detail-room">' +
          deviceRoomOptions(orgId, d.room_id) + "</select></div>";
      }

      var liveHistory = canLive
        ? '<div class="detail-divider"></div>' +
          '<div class="panel-title" style="font-size:13px">最近预览</div>' +
          '<div class="history" id="device-live-history"><div class="empty">加载中…</div></div>'
        : "";

      var historyBlock =
        '<div class="detail-divider"></div>' +
        '<div class="panel-title" style="font-size:13px">风险历史（近 60 分钟）</div>' +
        '<div id="device-risk-chart">' + sparkEmpty("加载中…") + "</div>" +
        '<div class="panel-title" style="font-size:13px;margin-top:14px">运行状态</div>' +
        runtimeGrid(d) +
        '<div id="device-runtime-chart" style="margin-top:10px">' + sparkEmpty("加载中…") + "</div>";

      openModal(modalHead("设备详情 · " + (d.name || shortId(d.device_id))) +
        '<div class="detail-grid">' + meta + "</div>" + historyBlock + form + liveHistory +
        '<div class="modal-actions">' +
        '<button class="btn" data-action="close-modal">关闭</button>' +
        (canEdit
          ? '<button class="btn primary" data-action="device-detail-save" data-id="' + esc(deviceId) + '">保存</button>'
          : "") +
        "</div>");

      var orgSelect = $("#device-detail-org");
      if (orgSelect) {
        // 切换机构后房间候选需重新收敛，避免提交跨机构的房间
        orgSelect.addEventListener("change", function () {
          $("#device-detail-room").innerHTML = deviceRoomOptions(orgSelect.value, "");
        });
      }
      if (canLive) loadDeviceLiveHistory(deviceId);
      loadDeviceRiskHistory(deviceId);
      loadDeviceRuntimeHistory(deviceId);
    }).catch(function (err) {
      toast("加载失败", err.message + (err.code ? "（" + err.code + "）" : ""), "bad");
    });
  }

  function liveRecordingName(info) {
    var sid = String((info && info.session_id) || "recording");
    return "falljepa-live-" + sid.slice(0, 8) + ".mjpg";
  }

  function loadDeviceLiveHistory(deviceId) {
    var host = $("#device-live-history");
    if (!host) return;
    api("/devices/" + encodeURIComponent(deviceId) + "/live-sessions?limit=5").then(function (res) {
      var rows = res.items || [];
      state.liveHistory = {};
      if (!rows.length) {
        host.innerHTML = '<div class="empty">暂无预览记录</div>';
        return;
      }
      host.innerHTML = rows.map(function (s) {
        var rec = "";
        if (s.recording_status === "READY" && s.recording_url) {
          state.liveHistory[s.session_id] = s;
          rec = '<button class="btn sm" data-action="live-replay" data-id="' + esc(s.session_id) + '">回放</button>' +
            '<a href="' + esc(s.recording_url) + '" download="' + esc(liveRecordingName(s)) + '">下载</a>';
        } else if (s.recording_status === "FAILED") {
          rec = '<span class="muted">录像失败</span>';
        } else if (s.status === "ACTIVE" || s.status === "REQUESTED" || s.status === "CONNECTING") {
          rec = '<span class="live-rec"><i></i>录像中</span>';
        }
        return '<div class="history-row"><b>' + esc(fmtIso(s.created_at)) + "</b>" +
          '<span class="grow">' + esc(LIVE_STATUS_LABEL[s.status] || s.status) + " · " +
          esc(s.width + "×" + s.height) + " · " + (s.viewer_count || 0) + " 人观看</span>" +
          rec + "</div>";
      }).join("");
    }).catch(function (err) {
      host.innerHTML = '<div class="empty">加载失败：' + esc(err.message) + "</div>";
    });
  }

  function submitDeviceDetail(deviceId) {
    var body = {
      name: $("#device-detail-name").value.trim(),
      room_id: $("#device-detail-room").value || null
    };
    var orgSelect = $("#device-detail-org");
    if (orgSelect) body.organization_id = orgSelect.value;
    if (!body.name) {
      toast("信息不完整", "设备名称不能为空", "bad");
      return;
    }
    api("/devices/" + encodeURIComponent(deviceId), { method: "PATCH", body: body }).then(function (d) {
      closeModal();
      toast("已更新", d.name || d.device_id, "ok");
      loadDevices();
    }).catch(function (err) {
      toast("更新失败", err.message + (err.code ? "（" + err.code + "）" : ""), "bad");
    });
  }

  function openDeviceDelete(deviceId) {
    if (!can(ORG_MANAGER_ROLES)) return;
    var target = (state.devices || []).filter(function (d) { return d.device_id === deviceId; })[0];
    openModal(modalHead("删除设备 · " + ((target && target.name) || shortId(deviceId))) +
      '<div class="empty">删除后设备将从列表隐藏，历史事件、告警与命令记录仍保留可追溯。' +
      "设备号 <b class=\"mono\">" + esc(deviceId) + "</b> 不可再次登记。</div>" +
      '<div class="modal-actions">' +
      '<button class="btn" data-action="close-modal">取消</button>' +
      '<button class="btn danger" data-action="device-delete-confirm" data-id="' + esc(deviceId) + '">确认删除</button>' +
      "</div>");
  }

  function submitDeviceDelete(deviceId) {
    api("/devices/" + encodeURIComponent(deviceId), { method: "DELETE" }).then(function () {
      closeModal();
      toast("已删除", "设备已停用并从列表隐藏", "ok");
      loadDevices();
    }).catch(function (err) {
      toast("删除失败", err.message + (err.code ? "（" + err.code + "）" : ""), "bad");
    });
  }

  function renderApplications(rows) {
    var host = $("#applications-table");
    if (!host) return;
    if (!rows.length) {
      host.innerHTML = '<div class="empty">暂无开户申请</div>';
      return;
    }
    var html = '<table><thead><tr>' +
      "<th>申请人</th><th>手机号</th><th>账号</th><th>住户</th><th>状态</th><th>提交时间</th><th>操作</th>" +
      "</tr></thead><tbody>";
    rows.forEach(function (a) {
      var ops = "";
      if (a.status === "PENDING") {
        ops = '<button class="btn sm" data-action="app-approve" data-id="' + a.application_id + '">通过</button> ' +
          '<button class="btn sm danger" data-action="app-reject" data-id="' + a.application_id + '">驳回</button>';
      } else if (a.status === "REJECTED" && a.reject_reason) {
        ops = '<span class="muted" style="font-size:12px">' + esc(a.reject_reason) + "</span>";
      }
      html += "<tr>" +
        "<td>" + esc(a.applicant_name) + "</td>" +
        "<td>" + esc(a.phone) + "</td>" +
        "<td>" + esc(a.username) + "</td>" +
        "<td>" + esc(shortId(a.resident_id)) + "</td>" +
        '<td><span class="badge ' + (APP_STATUS_CLASS[a.status] || "gray") + '">' +
        esc(APP_STATUS_LABEL[a.status] || a.status) + "</span></td>" +
        "<td>" + fmtMs(a.created_at) + "</td>" +
        "<td>" + ops + "</td></tr>";
    });
    host.innerHTML = html + "</tbody></table>";
  }

  function submitInvite() {
    var resident = $("#invite-resident").value.trim();
    var days = parseInt($("#invite-days").value, 10) || 7;
    if (!resident) {
      toast("缺少住户", "请从下拉中选择住户档案", "bad");
      return;
    }
    api("/family/invitations", { method: "POST", body: { resident_id: resident, expires_in_days: days } })
      .then(function (d) {
        $("#invite-result").innerHTML =
          '<div class="code-box">' + esc(d.code) + "</div>" +
          '<div class="muted" style="font-size:12px;margin-top:8px;text-align:center">住户 ' +
          esc(shortId(d.resident_id)) + " · 有效期至 " + fmtMs(d.expires_at) + "</div>";
        toast("邀请码已生成", "明文仅本次显示，请立即发送给家属", "ok");
      })
      .catch(function (err) {
        toast("生成失败", err.message + (err.code ? "（" + err.code + "）" : ""), "bad");
      });
  }

  function formField(id, label, placeholder, type) {
    return '<div class="field"><label for="' + id + '">' + esc(label) + "</label>" +
      '<input id="' + id + '" type="' + (type || "text") + '" placeholder="' + esc(placeholder || "") + '" /></div>';
  }

  function openFamilyFlow(mode) {
    var body;
    if (mode === "invite") {
      body = '<p class="login-hint" style="margin:0 0 16px">凭机构管理员发放的一次性邀请码注册，注册成功即自动绑定对应住户。</p>' +
        formField("invite-code", "邀请码", "8 位邀请码") +
        formField("invite-username", "账号", "登录用户名") +
        formField("invite-password", "密码", "至少 8 位，含字母和数字", "password") +
        formField("invite-name", "称呼", "可选，例如 张女士") +
        '<button class="btn primary block" data-action="family-submit" data-mode="invite">注册并登录</button>';
    } else if (mode === "apply") {
      body = '<p class="login-hint" style="margin:0 0 16px">没有邀请码时可先提交申请，机构管理员审批后会发放一次性激活码。</p>' +
        formField("apply-resident", "住户 ID", "请向机构确认住户 UUID") +
        formField("apply-name", "申请人姓名", "例如 李叔叔") +
        formField("apply-phone", "手机号", "用于机构联系与去重") +
        formField("apply-username", "期望账号", "登录用户名") +
        formField("apply-note", "备注", "可选，例如与住户的关系") +
        '<button class="btn primary block" data-action="family-submit" data-mode="apply">提交申请</button>';
    } else {
      body = '<p class="login-hint" style="margin:0 0 16px">申请已通过后，用激活码设置密码完成建号。</p>' +
        formField("activate-username", "账号", "申请时填写的账号") +
        formField("activate-code", "激活码", "机构管理员提供的 8 位码") +
        formField("activate-password", "设置密码", "至少 8 位，含字母和数字", "password") +
        '<button class="btn primary block" data-action="family-submit" data-mode="activate">激活并登录</button>';
    }
    var titles = { invite: "邀请码注册", apply: "提交开户申请", activate: "激活账号" };
    openModal(modalHead(titles[mode] || "家属开户") + body);
  }

  function val(sel) {
    var el = $(sel);
    return el ? el.value.trim() : "";
  }

  function submitFamilyFlow(mode) {
    var btn = $('[data-action="family-submit"]');
    if (btn) { btn.disabled = true; btn.textContent = "提交中…"; }
    var promise;
    if (mode === "invite") {
      promise = api("/auth/register-by-invite", {
        method: "POST",
        body: {
          code: val("#invite-code"),
          username: val("#invite-username"),
          password: $("#invite-password").value,
          display_name: val("#invite-name") || null
        }
      });
    } else if (mode === "apply") {
      promise = api("/family-applications", {
        method: "POST",
        body: {
          resident_id: val("#apply-resident"),
          applicant_name: val("#apply-name"),
          phone: val("#apply-phone"),
          username: val("#apply-username"),
          note: val("#apply-note") || null
        }
      });
    } else {
      promise = api("/auth/activate", {
        method: "POST",
        body: {
          username: val("#activate-username"),
          activation_code: val("#activate-code"),
          password: $("#activate-password").value
        }
      });
    }

    promise.then(function (data) {
      if (mode === "apply") {
        openModal(modalHead("申请已提交") +
          '<p class="muted" style="font-size:13px">申请编号</p>' +
          '<div class="code-box" style="font-size:13px;letter-spacing:0">' + esc(data.application_id) + "</div>" +
          '<p class="muted" style="font-size:13px;line-height:1.8;margin-top:12px">请等待机构管理员审批。审批通过后会得到一个一次性激活码，再回到登录页用「激活账号」完成建号。</p>' +
          '<button class="btn primary block" data-action="close-modal">知道了</button>');
        toast("申请已提交", "等待机构管理员审批", "ok");
        return;
      }
      state.access = data.access_token;
      state.refresh = data.refresh_token;
      state.user = data.user;
      saveSession();
      closeModal();
      showApp();
      switchPage("overview");
      connectWs();
      toast("开户成功", (data.user.display_name || "") + " · 家属", "ok");
    }).catch(function (err) {
      if (btn) { btn.disabled = false; btn.textContent = "重试"; }
      toast(mode === "apply" ? "提交失败" : "开户失败",
        err.message + (err.code ? "（" + err.code + "）" : ""), "bad");
    });
  }

  function approveApplication(id) {
    api("/family-applications/" + id + "/approve", { method: "POST", body: {} })
      .then(function (d) {
        openModal(modalHead("审批通过") +
          '<p class="muted" style="font-size:13px">账号 <b>' + esc(d.username) + "</b> 的激活码，仅本次显示：</p>" +
          '<div class="code-box">' + esc(d.activation_code) + "</div>" +
          '<p class="muted" style="font-size:12px;margin-top:12px">有效期至 ' + fmtMs(d.expires_at) +
          "。请把账号与激活码告知家属，由其用「激活账号」入口设置密码后登录。</p>" +
          '<button class="btn primary block" data-action="close-modal">完成</button>');
        loadFamilyApplications();
      })
      .catch(function (err) {
        toast("审批失败", err.message + (err.code ? "（" + err.code + "）" : ""), "bad");
      });
  }

  function rejectApplication(id) {
    openModal(modalHead("驳回申请") +
      formField("reject-reason", "驳回原因", "例如：住户信息不匹配") +
      '<button class="btn danger block" data-action="reject-submit" data-id="' + id + '">确认驳回</button>');
  }

  function submitReject(id) {
    var reason = val("#reject-reason") || "未说明原因";
    api("/family-applications/" + id + "/reject", { method: "POST", body: { reason: reason } })
      .then(function () {
        closeModal();
        toast("已驳回", "申请状态更新为 REJECTED", "ok");
        loadFamilyApplications();
      })
      .catch(function (err) {
        toast("驳回失败", err.message + (err.code ? "（" + err.code + "）" : ""), "bad");
      });
  }

  /* ---------------- 渲染：总览 ---------------- */

  function renderStats() {
    if (isFamily()) {
      var myAlarms = state.alarms.filter(function (a) { return a.alarm_status !== "RESOLVED"; }).length;
      var startOfDayF = new Date();
      startOfDayF.setHours(0, 0, 0, 0);
      var myEvents = state.events.filter(function (e) { return e.created_at >= startOfDayF.getTime(); }).length;
      var resolvedF = state.alarms.filter(function (a) { return a.alarm_status === "RESOLVED"; }).length;
      $("#stats").innerHTML =
        statCard("绑定住户", state.bindings.length, "照护关系生效中", "ok") +
        statCard("待处置告警", myAlarms, "绑定住户范围内", myAlarms > 0 ? "danger" : "") +
        statCard("今日事件", myEvents, "本地时间 0 点起", "warn") +
        statCard("已关闭告警", resolvedF, "历史处置完成", "ok");
      var fbadge = $("#alarm-badge");
      if (myAlarms > 0) { fbadge.textContent = myAlarms; fbadge.classList.remove("hidden"); }
      else { fbadge.classList.add("hidden"); }
      return;
    }

    var devices = state.devices;
    var online = devices.filter(function (d) { return d.device_status === "ONLINE"; }).length;
    var pending = state.alarms.filter(function (a) { return a.alarm_status !== "RESOLVED"; }).length;
    var startOfDay = new Date();
    startOfDay.setHours(0, 0, 0, 0);
    var todayEvents = state.events.filter(function (e) { return e.created_at >= startOfDay.getTime(); }).length;
    var highRisk = devices.filter(function (d) {
      return d.risk_level === "CRITICAL" || (typeof d.risk === "number" && d.risk >= 0.8);
    }).length;

    $("#stats").innerHTML =
      statCard("设备总数 / 在线", devices.length, online + " 台在线", "ok") +
      statCard("待处置告警", pending, "NEW 至 IN_PROGRESS", pending > 0 ? "danger" : "") +
      statCard("今日事件", todayEvents, "本地时间 0 点起", "warn") +
      statCard("高风险设备", highRisk, "risk ≥ 0.8 或 CRITICAL", highRisk > 0 ? "danger" : "ok");

    var badge = $("#alarm-badge");
    if (pending > 0) {
      badge.textContent = pending;
      badge.classList.remove("hidden");
    } else {
      badge.classList.add("hidden");
    }
  }

  function statCard(label, value, foot, tone) {
    return '<div class="stat ' + (tone || "") + '">' +
      '<div class="stat-label">' + esc(label) + "</div>" +
      '<div class="stat-value">' + esc(value) + "</div>" +
      '<div class="stat-foot">' + esc(foot) + "</div></div>";
  }

  function renderRiskList() {
    var rows = state.devices.slice().sort(function (a, b) {
      return (b.risk === null || b.risk === undefined ? -1 : b.risk) - (a.risk === null || a.risk === undefined ? -1 : a.risk);
    });
    var host = $("#risk-list");
    if (!rows.length) {
      host.innerHTML = '<div class="empty">暂无设备上报，等待 Edge 接入…</div>';
      return;
    }
    host.innerHTML = rows.map(function (d) {
      var risk = typeof d.risk === "number" ? d.risk : null;
      var pct = risk === null ? 0 : Math.round(risk * 100);
      var cls = d.risk_level === "CRITICAL" ? "bar critical" : "bar";
      return '<div class="risk-row">' +
        '<div class="risk-name"><b>' + esc(d.name || shortId(d.device_id)) + "</b>" +
        "<span>" + esc(d.room_id ? "房间 " + shortId(d.room_id) : shortId(d.device_id)) + " · " + ago(d.last_seen_at) + "</span></div>" +
        levelBadge(d.risk_level) +
        '<div class="' + cls + '"><i style="width:' + pct + '%"></i></div>' +
        '<div class="risk-score">' + (risk === null ? "—" : risk.toFixed(2)) + "</div>" +
        "</div>";
    }).join("");
    $("#risk-updated").textContent = "更新于 " + new Date().toLocaleTimeString("zh-CN", { hour12: false });
  }

  function renderOverviewAlarms() {
    var rows = state.alarms.filter(function (a) { return a.alarm_status !== "RESOLVED"; }).slice(0, 5);
    var host = $("#overview-alarms");
    if (!rows.length) {
      host.innerHTML = '<div class="empty">当前没有待处置告警</div>';
      return;
    }
    host.innerHTML = alarmTable(rows, true);
  }

  /* ---------------- 渲染：列表 ---------------- */

  function renderDevices(rows) {
    var host = $("#devices-table");
    if (!rows.length) {
      host.innerHTML = '<div class="empty">暂无设备</div>';
      return;
    }
    var canCmd = can(COMMAND_ROLES);
    var canEdit = can(ORG_MANAGER_ROLES);
    var canLive = can(LIVE_VIEW_ROLES);
    var html = '<table><thead><tr>' +
      "<th>设备</th><th>类型</th><th>房间</th><th>状态</th><th>风险</th><th>等级</th><th>最后心跳</th><th>型号 / 版本</th><th>操作</th>" +
      "</tr></thead><tbody>";
    rows.forEach(function (d) {
      var risk = typeof d.risk === "number" ? d.risk.toFixed(2) : "—";
      var ops = '<button class="btn sm" data-action="device-detail" data-id="' + esc(d.device_id) + '">详情</button>';
      if (canLive) {
        ops += '<button class="btn sm primary" data-action="device-live" data-id="' + esc(d.device_id) + '"' +
          (d.device_status === "OFFLINE" ? " disabled title=\"设备离线\"" : "") + ">实时预览</button>";
      }
      ops += '<button class="btn sm" data-action="command-history" data-id="' + esc(d.device_id) + '">命令记录</button>';
      if (canEdit) {
        ops += '<button class="btn sm danger" data-action="device-delete" data-id="' + esc(d.device_id) + '">删除</button>';
      }
      if (canCmd) {
        ops += '<button class="btn sm" data-action="command" data-id="' + esc(d.device_id) + '"' +
          (d.device_status === "OFFLINE" ? " disabled title=\"设备离线\"" : "") + ">下发命令</button>";
      }
      html += "<tr>" +
        "<td><b>" + esc(d.name || shortId(d.device_id)) + '</b><div class="mono">' + esc(d.device_id) + "</div></td>" +
        "<td>" + deviceTypeBadge(d) + "</td>" +
        '<td class="mono">' + esc(d.room_name || (d.room_id ? shortId(d.room_id) : "—")) + "</td>" +
        "<td>" + deviceStatusBadge(d.device_status) + "</td>" +
        '<td class="nowrap">' + risk + "</td>" +
        "<td>" + levelBadge(d.risk_level) + "</td>" +
        '<td class="nowrap muted">' + esc(ago(d.last_seen_at)) + "</td>" +
        '<td class="mono">' + esc(d.model_version || "—") + " / " + esc(d.agent_version || "—") + "</td>" +
        '<td><div class="op-cell">' + ops + "</div></td>" +
        "</tr>";
    });
    host.innerHTML = html + "</tbody></table>";
  }

  function renderEvents(rows) {
    var host = $("#events-table");
    if (!rows.length) {
      host.innerHTML = '<div class="empty">暂无事件</div>';
      return;
    }
    var html = '<table><thead><tr>' +
      "<th>发生时间</th><th>房间</th><th>设备</th><th>风险</th><th>等级</th><th>模型版本</th><th>操作</th>" +
      "</tr></thead><tbody>";
    rows.forEach(function (e) {
      html += "<tr>" +
        '<td class="nowrap">' + fmtMs(e.created_at) + "</td>" +
        '<td class="mono">' + esc(e.room_name || (e.room_id ? shortId(e.room_id) : "—")) + "</td>" +
        '<td class="mono">' + esc(shortId(e.device_id)) + "</td>" +
        '<td class="nowrap">' + (typeof e.risk === "number" ? e.risk.toFixed(2) : "—") + "</td>" +
        "<td>" + levelBadge(e.risk_level) + "</td>" +
        '<td class="mono">' + esc(e.model_version || "—") + "</td>" +
        '<td><button class="btn sm" data-action="event-detail" data-id="' + esc(e.event_id) + '">详情</button></td>' +
        "</tr>";
    });
    host.innerHTML = html + "</tbody></table>";
  }

  function alarmTable(rows, compact) {
    var canAct = can(ALARM_ACTORS);
    var html = '<table><thead><tr>' +
      "<th>创建时间</th><th>房间</th><th>等级</th><th>状态</th><th>处理人</th><th>操作</th>" +
      "</tr></thead><tbody>";
    rows.forEach(function (a) {
      var ops = '<button class="btn sm" data-action="alarm-detail" data-id="' + esc(a.alarm_id) + '">详情</button>';
      // 他人接手的告警只读，管理员保留干预能力
      var isHandler = !a.assignee_user_id
        || a.assignee_user_id === (state.user && state.user.user_id)
        || can(ORG_MANAGER_ROLES);
      if (canAct && isHandler) {
        if (a.alarm_status === "NEW") {
          ops += '<button class="btn sm primary" data-action="alarm" data-op="assign" data-id="' + esc(a.alarm_id) + '">抢单</button>';
        } else if (a.alarm_status === "ASSIGNED") {
          ops += '<button class="btn sm" data-action="alarm" data-op="acknowledge" data-id="' + esc(a.alarm_id) + '">确认收到</button>';
        } else if (a.alarm_status === "ACKNOWLEDGED") {
          ops += '<button class="btn sm" data-action="alarm" data-op="in_progress" data-id="' + esc(a.alarm_id) + '">到场处理</button>';
        } else if (a.alarm_status === "IN_PROGRESS") {
          ops += '<button class="btn sm primary" data-action="resolve-open" data-id="' + esc(a.alarm_id) + '">关闭告警</button>';
        }
      }
      html += "<tr>" +
        '<td class="nowrap">' + fmtMs(a.created_at) + "</td>" +
        '<td class="mono">' + esc(a.room_name || (a.room_id ? shortId(a.room_id) : "—")) + "</td>" +
        "<td>" + levelBadge(a.risk_level) + "</td>" +
        "<td>" + statusBadge(a.alarm_status) +
        (a.escalation_level > 0 ? ' <span class="badge warn">已升级</span>' : "") + "</td>" +
        '<td class="mono">' + esc(a.assignee_user_id ? shortId(a.assignee_user_id) : "—") + "</td>" +
        '<td><div class="op-cell">' + ops + "</div></td>" +
        "</tr>";
    });
    return html + "</tbody></table>";
  }

  function renderAlarms(rows) {
    var host = $("#alarms-table");
    if (!rows.length) {
      host.innerHTML = '<div class="empty">暂无告警</div>';
      return;
    }
    host.innerHTML = alarmTable(rows, false);
  }

  /* ---------------- 告警规则 ---------------- */

  var fmtSec = FJ_UTILS.fmtSec;

  function loadAlarmRules() {
    var status = $("#rule-status-filter").value;
    var path = "/alarm-rules?page_size=200" + (status ? "&status=" + encodeURIComponent(status) : "");
    var preload = isSystemAdmin() ? loadOrganizations() : Promise.resolve();
    return preload.then(function () {
      return api(path);
    }).then(function (data) {
      state.alarmRules = data.items || [];
      $("#rules-count").textContent = "共 " + data.total + " 条";
      renderAlarmRules(state.alarmRules);
    }).catch(handleDataError);
  }

  function renderAlarmRules(rows) {
    var host = $("#rules-table");
    if (!rows.length) {
      host.innerHTML = '<div class="empty">暂无告警规则</div>';
      return;
    }
    var showOrg = isSystemAdmin();
    var html = "<table><thead><tr>" + (showOrg ? "<th>机构</th>" : "") +
      "<th>规则名称</th><th>触发等级</th><th>最小风险</th><th>重复冷却</th><th>升级策略</th><th>状态</th><th>操作</th>" +
      "</tr></thead><tbody>";
    rows.forEach(function (r) {
      var escalate = (r.escalate_after_seconds === null || r.escalate_after_seconds === undefined)
        ? '<span class="muted">不升级</span>'
        : esc(fmtSec(r.escalate_after_seconds)) + " → " +
          esc(ESCALATE_ROLE_LABEL[r.escalate_to_role] || r.escalate_to_role);
      html += "<tr>" +
        (showOrg ? "<td>" + esc(r.organization_name || shortId(r.organization_id)) + "</td>" : "") +
        "<td><b>" + esc(r.name) + "</b></td>" +
        "<td>" + levelBadge(r.risk_level) + "</td>" +
        '<td class="mono">' + Number(r.min_risk).toFixed(2) + "</td>" +
        '<td class="nowrap">' + (r.cooldown_seconds > 0 ? esc(fmtSec(r.cooldown_seconds)) : "不限") + "</td>" +
        "<td>" + escalate + "</td>" +
        "<td>" + (r.status === "ACTIVE"
          ? '<span class="badge ok">启用</span>'
          : '<span class="badge gray">停用</span>') + "</td>" +
        '<td><div class="op-cell">' +
        '<button class="btn sm" data-action="rule-edit" data-id="' + esc(r.rule_id) + '">编辑</button>' +
        '<button class="btn sm" data-action="rule-toggle" data-id="' + esc(r.rule_id) + '" data-status="' + esc(r.status) + '">' +
        (r.status === "ACTIVE" ? "停用" : "启用") + "</button>" +
        "</div></td></tr>";
    });
    host.innerHTML = html + "</tbody></table>";
  }

  function ruleOrgField() {
    if (!isSystemAdmin()) return "";
    return '<div class="field"><label for="rule-org">机构</label><select id="rule-org">' +
      orgOptions("") + "</select></div>";
  }

  function ruleFormFields(rule) {
    var r = rule || {};
    var level = r.risk_level || "CRITICAL";
    var role = r.escalate_to_role || "ORGANIZATION_ADMIN";
    var minRisk = r.min_risk === undefined || r.min_risk === null ? "0" : r.min_risk;
    var cooldown = r.cooldown_seconds === undefined || r.cooldown_seconds === null ? "300" : r.cooldown_seconds;
    var escalate = r.escalate_after_seconds === null || r.escalate_after_seconds === undefined
      ? (rule ? "" : "120")
      : r.escalate_after_seconds;
    var statusField = rule
      ? '<div class="field"><label for="rule-status">状态</label><select id="rule-status">' +
        '<option value="ACTIVE"' + (r.status === "ACTIVE" ? " selected" : "") + ">启用</option>" +
        '<option value="INACTIVE"' + (r.status === "INACTIVE" ? " selected" : "") + ">停用</option>" +
        "</select></div>"
      : "";
    var nameValue = r.name ? esc(r.name) : "";
    var escalateValue = escalate === "" ? "" : esc(escalate);
    return '<div class="field"><label for="rule-name">规则名称</label>' +
      '<input id="rule-name" maxlength="64" value="' + nameValue + '" placeholder="如 夜间危急跌倒规则" /></div>' +
      '<div class="field"><label for="rule-level">触发等级下限</label><select id="rule-level">' +
      '<option value="CRITICAL"' + (level === "CRITICAL" ? " selected" : "") + ">CRITICAL（危急）</option>" +
      '<option value="WARNING"' + (level === "WARNING" ? " selected" : "") + ">WARNING（预警及以上）</option>" +
      "</select></div>" +
      '<div class="field"><label for="rule-min-risk">最小风险值（0-1）</label>' +
      '<input id="rule-min-risk" type="number" min="0" max="1" step="0.05" value="' + esc(minRisk) + '" /></div>' +
      '<div class="field"><label for="rule-cooldown">重复冷却（秒，0 表示不抑制）</label>' +
      '<input id="rule-cooldown" type="number" min="0" max="86400" value="' + esc(cooldown) + '" /></div>' +
      '<div class="field"><label for="rule-escalate">未确认升级时限（秒，留空表示不升级）</label>' +
      '<input id="rule-escalate" type="number" min="0" max="86400" value="' + escalateValue + '" placeholder="如 120" /></div>' +
      '<div class="field"><label for="rule-role">升级到</label><select id="rule-role">' +
      '<option value="ORGANIZATION_ADMIN"' + (role === "ORGANIZATION_ADMIN" ? " selected" : "") + ">机构管理员</option>" +
      '<option value="SYSTEM_ADMIN"' + (role === "SYSTEM_ADMIN" ? " selected" : "") + ">系统管理员</option>" +
      "</select></div>" + statusField;
  }

  function readRuleForm() {
    var body = {
      name: $("#rule-name").value.trim(),
      risk_level: $("#rule-level").value,
      min_risk: parseFloat($("#rule-min-risk").value),
      cooldown_seconds: parseInt($("#rule-cooldown").value, 10),
      escalate_to_role: $("#rule-role").value
    };
    var escalate = $("#rule-escalate").value.trim();
    body.escalate_after_seconds = escalate === "" ? null : parseInt(escalate, 10);
    var status = $("#rule-status");
    if (status) body.status = status.value;
    var org = $("#rule-org");
    if (org) body.organization_id = org.value;
    return body;
  }

  function openRuleCreate() {
    var preload = isSystemAdmin() ? loadOrganizations() : Promise.resolve();
    preload.then(function () {
      openModal(modalHead("新建告警规则") + ruleOrgField() + ruleFormFields(null) +
        '<button class="btn primary block" data-action="rule-create-submit">创建</button>');
    });
  }

  function submitRuleCreate() {
    var body = readRuleForm();
    if (!body.name) {
      toast("信息不完整", "规则名称不能为空", "bad");
      return;
    }
    if (!isFinite(body.min_risk) || !isFinite(body.cooldown_seconds)) {
      toast("信息不完整", "风险值与冷却时间需为数字", "bad");
      return;
    }
    if (body.escalate_after_seconds !== null && !isFinite(body.escalate_after_seconds)) {
      toast("信息不完整", "升级时限需为数字或留空", "bad");
      return;
    }
    if (!isSystemAdmin()) delete body.organization_id;
    if (body.organization_id === "") {
      toast("缺少机构", "系统管理员需先选择所属机构", "bad");
      return;
    }
    api("/alarm-rules", { method: "POST", body: body }).then(function (r) {
      closeModal();
      toast("规则已创建", r.name, "ok");
      loadAlarmRules();
    }).catch(function (err) {
      toast("创建失败", err.message + (err.code ? "（" + err.code + "）" : ""), "bad");
    });
  }

  function openRuleEdit(ruleId) {
    var target = (state.alarmRules || []).filter(function (r) { return r.rule_id === ruleId; })[0];
    if (!target) return;
    openModal(modalHead("编辑规则 · " + target.name) + ruleFormFields(target) +
      '<button class="btn primary block" data-action="rule-edit-submit" data-id="' + esc(target.rule_id) + '">保存</button>');
  }

  function submitRuleEdit(ruleId) {
    var body = readRuleForm();
    if (!body.name) {
      toast("信息不完整", "规则名称不能为空", "bad");
      return;
    }
    if (!isFinite(body.min_risk) || !isFinite(body.cooldown_seconds)) {
      toast("信息不完整", "风险值与冷却时间需为数字", "bad");
      return;
    }
    if (body.escalate_after_seconds !== null && !isFinite(body.escalate_after_seconds)) {
      toast("信息不完整", "升级时限需为数字或留空", "bad");
      return;
    }
    delete body.organization_id;
    api("/alarm-rules/" + ruleId, { method: "PATCH", body: body }).then(function (r) {
      closeModal();
      toast("规则已更新", r.name, "ok");
      loadAlarmRules();
    }).catch(function (err) {
      toast("更新失败", err.message + (err.code ? "（" + err.code + "）" : ""), "bad");
    });
  }

  function toggleAlarmRule(ruleId, current) {
    var next = current === "ACTIVE" ? "INACTIVE" : "ACTIVE";
    api("/alarm-rules/" + ruleId, { method: "PATCH", body: { status: next } }).then(function () {
      toast(
        next === "ACTIVE" ? "规则已启用" : "规则已停用",
        next === "ACTIVE" ? "恢复参与新告警匹配" : "不再参与新告警匹配",
        "ok"
      );
      loadAlarmRules();
    }).catch(function (err) {
      toast("操作失败", err.message + (err.code ? "（" + err.code + "）" : ""), "bad");
    });
  }

  /* ---------------- 模型与 OTA ---------------- */

  var fmtBytes = FJ_UTILS.fmtBytes;

  // metrics 是后端自由 map，平铺成键值对并按 3 位小数展示
  function metricsText(metrics) {
    if (!metrics || typeof metrics !== "object") return "—";
    var parts = Object.keys(metrics).map(function (k) {
      var v = metrics[k];
      if (typeof v === "number" && isFinite(v)) return k + " " + v.toFixed(3);
      return k + " " + v;
    });
    return parts.length ? parts.join(" · ") : "—";
  }

  function modelById(modelId) {
    return (state.models || []).filter(function (m) { return m.model_id === modelId; })[0];
  }

  function lifecycleBadge(lifecycle) {
    return '<span class="badge ' + (MODEL_LIFECYCLE_CLASS[lifecycle] || "gray") + '">' +
      esc(MODEL_LIFECYCLE_LABEL[lifecycle] || lifecycle) + "</span>";
  }

  function deployStatusBadge(status) {
    return '<span class="badge ' + (DEPLOY_STATUS_CLASS[status] || "gray") + '">' + esc(status) + "</span>";
  }

  function loadModels() {
    var lifecycle = $("#model-lifecycle-filter").value;
    var path = "/models?page=1&page_size=100" + (lifecycle ? "&lifecycle=" + encodeURIComponent(lifecycle) : "");
    var createBtn = $("#model-create-btn");
    if (createBtn) createBtn.classList.toggle("hidden", !isSystemAdmin());
    return api(path).then(function (data) {
      state.models = data.items || [];
      $("#models-count").textContent = "共 " + data.total + " 个";
      renderModels(state.models);
    }).catch(handleDataError);
  }

  function renderModels(rows) {
    var host = $("#models-table");
    if (!rows.length) {
      host.innerHTML = '<div class="empty">暂无已注册模型</div>';
      return;
    }
    var admin = isSystemAdmin();
    var html = "<table><thead><tr>" +
      "<th>版本</th><th>生命周期</th><th>大小</th><th>最低 Edge 版本</th><th>数据集版本</th><th>指标</th><th>创建时间</th><th>操作</th>" +
      "</tr></thead><tbody>";
    rows.forEach(function (m) {
      var ops = "";
      if (admin) {
        ops += '<button class="btn sm primary" data-action="model-deploy" data-id="' + esc(m.model_id) + '">发布</button>' +
          '<button class="btn sm" data-action="model-rollback" data-id="' + esc(m.model_id) + '">回滚</button>';
      }
      ops += '<button class="btn sm" data-action="model-history" data-id="' + esc(m.model_id) + '">记录</button>';
      html += "<tr>" +
        '<td class="mono"><b>' + esc(m.model_version) + "</b></td>" +
        "<td>" + lifecycleBadge(m.lifecycle) + "</td>" +
        '<td class="nowrap">' + esc(fmtBytes(m.size_bytes)) + "</td>" +
        '<td class="mono nowrap">' + esc(m.min_edge_version) + "</td>" +
        '<td class="mono">' + esc(m.dataset_version) + "</td>" +
        '<td class="mono">' + esc(metricsText(m.metrics)) + "</td>" +
        '<td class="nowrap">' + fmtMs(m.created_at) + "</td>" +
        '<td><div class="op-cell">' + ops + "</div></td>" +
        "</tr>";
    });
    host.innerHTML = html + "</tbody></table>";
  }

  function loadModelDevices() {
    return api("/devices?page_size=200").then(function (data) {
      state.modelDevices = data.items || [];
      return state.modelDevices;
    });
  }

  function modelDevicePicker(selectedIds) {
    var rows = state.modelDevices || [];
    if (!rows.length) return '<div class="empty">暂无可用设备</div>';
    var picked = {};
    (selectedIds || []).forEach(function (id) { picked[id] = true; });
    var items = rows.map(function (d) {
      var label = (d.name || shortId(d.device_id)) + " · " + shortId(d.device_id);
      return '<label><input type="checkbox" class="model-device-cb" value="' + esc(d.device_id) + '"' +
        (picked[d.device_id] ? " checked" : "") + " />" +
        '<span class="nowrap">' + esc(label) + "</span>" +
        deviceStatusBadge(d.device_status) +
        '<span class="mono">' + esc(d.model_version || "—") + "</span></label>";
    }).join("");
    return '<div class="pick-tools">' +
      '<button class="btn sm" data-action="model-pick" data-mode="all">全选</button>' +
      '<button class="btn sm" data-action="model-pick" data-mode="online">仅在线</button>' +
      '<button class="btn sm" data-action="model-pick" data-mode="none">清空</button>' +
      '<span class="muted" style="font-size:12px" id="model-pick-count">已选 ' + (selectedIds || []).length + " 台</span>" +
      "</div>" + items;
  }

  function pickModelDeviceIds() {
    return $all("#model-device-picker .model-device-cb").filter(function (cb) { return cb.checked; })
      .map(function (cb) { return cb.value; });
  }

  function updateModelPickCount() {
    var el = $("#model-pick-count");
    if (el) el.textContent = "已选 " + pickModelDeviceIds().length + " 台";
  }

  function pickModelDevices(mode) {
    $all("#model-device-picker .model-device-cb").forEach(function (cb) {
      if (mode === "all") {
        cb.checked = true;
      } else if (mode === "none") {
        cb.checked = false;
      } else if (mode === "online") {
        var hit = (state.modelDevices || []).filter(function (d) { return d.device_id === cb.value; })[0];
        cb.checked = !!hit && hit.device_status === "ONLINE";
      }
    });
    updateModelPickCount();
  }

  function openModelCreate() {
    openModal(modalHead("登记模型") +
      '<div class="field"><label for="model-version">模型版本（x.y.z）</label>' +
      '<input id="model-version" maxlength="32" placeholder="如 1.2.3" /></div>' +
      '<div class="field"><label for="model-artifact">制品地址</label>' +
      '<input id="model-artifact" maxlength="512" placeholder="https://example.com/model.onnx" /></div>' +
      '<div class="field"><label for="model-sha256">SHA256（64 位小写 hex）</label>' +
      '<input id="model-sha256" maxlength="64" class="mono" placeholder="64 位十六进制" /></div>' +
      '<div class="field"><label for="model-size">文件大小（字节）</label>' +
      '<input id="model-size" type="number" min="1" placeholder="如 5242880" /></div>' +
      '<div class="field"><label for="model-min-edge">最低 Edge 版本（可选，x.y.z）</label>' +
      '<input id="model-min-edge" maxlength="32" placeholder="如 1.0.0" /></div>' +
      '<div class="field"><label for="model-dataset">数据集版本（可选）</label>' +
      '<input id="model-dataset" maxlength="64" placeholder="如 ds-2026-11" /></div>' +
      '<div class="field"><label for="model-metrics">指标（可选，JSON 对象）</label>' +
      '<textarea id="model-metrics" placeholder="{&quot;accuracy&quot;: 0.94, &quot;f1&quot;: 0.91}"></textarea></div>' +
      '<button class="btn primary block" data-action="model-create-submit">登记</button>');
  }

  function submitModelCreate() {
    var version = $("#model-version").value.trim();
    var artifact = $("#model-artifact").value.trim();
    var sha = $("#model-sha256").value.trim().toLowerCase();
    var size = parseInt($("#model-size").value, 10);
    var minEdge = $("#model-min-edge").value.trim();
    var dataset = $("#model-dataset").value.trim();
    if (!/^\d+\.\d+\.\d+$/.test(version)) {
      toast("版本格式不正确", "请使用 x.y.z 形式，如 1.2.3", "bad");
      return;
    }
    if (!artifact) {
      toast("信息不完整", "制品地址不能为空", "bad");
      return;
    }
    if (!/^[a-f0-9]{64}$/.test(sha)) {
      toast("SHA256 不正确", "需为 64 位小写十六进制", "bad");
      return;
    }
    if (!isFinite(size) || size <= 0) {
      toast("文件大小不正确", "请填写大于 0 的字节数", "bad");
      return;
    }
    if (minEdge && !/^\d+\.\d+\.\d+$/.test(minEdge)) {
      toast("Edge 版本不正确", "请使用 x.y.z 形式或留空", "bad");
      return;
    }
    var body = { model_version: version, artifact_url: artifact, sha256: sha, size_bytes: size };
    if (minEdge) body.min_edge_version = minEdge;
    if (dataset) body.dataset_version = dataset;
    var rawMetrics = $("#model-metrics").value.trim();
    if (rawMetrics) {
      var parsed;
      try {
        parsed = JSON.parse(rawMetrics);
      } catch (e) {
        toast("指标 JSON 无法解析", "请检查括号与引号", "bad");
        return;
      }
      if (!parsed || typeof parsed !== "object" || Object.prototype.toString.call(parsed) === "[object Array]") {
        toast("指标格式不正确", "需为 JSON 对象，如 {\"accuracy\": 0.94}", "bad");
        return;
      }
      body.metrics = parsed;
    }
    api("/models", { method: "POST", body: body }).then(function (m) {
      closeModal();
      toast("模型已登记", "v" + m.model_version + " · 待发布", "ok");
      loadModels();
    }).catch(function (err) {
      toast("登记失败", err.message + (err.code ? "（" + err.code + "）" : ""), "bad");
    });
  }

  function openModelDeploy(modelId) {
    var model = modelById(modelId);
    if (!model) return;
    openModal(modalHead("发布模型 · v" + model.model_version) + '<div class="empty">加载设备中…</div>');
    loadModelDevices().then(function (rows) {
      var defaults = rows.filter(function (d) { return d.device_status === "ONLINE"; })
        .map(function (d) { return d.device_id; });
      openModal(modalHead("发布模型 · v" + model.model_version) +
        '<div class="field"><label>目标设备（默认勾选在线设备）</label>' +
        '<div class="device-picker" id="model-device-picker">' + modelDevicePicker(defaults) + "</div></div>" +
        '<div class="field"><label for="model-canary">灰度比例（1-100，100 为全量）</label>' +
        '<input id="model-canary" type="number" min="1" max="100" value="100" /></div>' +
        '<button class="btn primary block" data-action="model-deploy-submit" data-id="' + esc(modelId) + '">发布</button>');
    }).catch(handleDataError);
  }

  function submitModelDeploy(modelId) {
    var deviceIds = pickModelDeviceIds();
    if (!deviceIds.length) {
      toast("未选择设备", "至少选择一台目标设备", "bad");
      return;
    }
    var canary = parseInt($("#model-canary").value, 10);
    if (!isFinite(canary) || canary < 1 || canary > 100) {
      toast("灰度比例非法", "请输入 1-100 之间的整数", "bad");
      return;
    }
    api("/models/" + modelId + "/deploy", {
      method: "POST",
      body: { device_ids: deviceIds, canary_percent: canary }
    }).then(function (d) {
      toast("发布已创建", "目标 " + d.target_device_count + " 台 · 灰度 " + d.canary_percent + "%", "ok");
      loadModels();
      openDeploymentDetail(d.deployment_id);
    }).catch(function (err) {
      toast("发布失败", err.message + (err.code ? "（" + err.code + "）" : ""), "bad");
    });
  }

  function openModelRollback(modelId) {
    var model = modelById(modelId);
    if (!model) return;
    openModal(modalHead("回滚模型 · v" + model.model_version) + '<div class="empty">加载设备中…</div>');
    loadModelDevices().then(function (rows) {
      var defaults = rows.filter(function (d) {
        return d.device_status === "ONLINE" && d.model_version === model.model_version;
      }).map(function (d) { return d.device_id; });
      openModal(modalHead("回滚模型 · v" + model.model_version) +
        '<div class="muted" style="font-size:12px;margin-bottom:12px">将回滚到上一个 PRODUCTION / DEPRECATED 历史版本，仅系统管理员可执行。</div>' +
        '<div class="field"><label>目标设备</label>' +
        '<div class="device-picker" id="model-device-picker">' + modelDevicePicker(defaults) + "</div></div>" +
        '<div class="field"><label for="model-rollback-reason">原因（可选）</label>' +
        '<input id="model-rollback-reason" maxlength="256" placeholder="如 新版本误报率偏高" /></div>' +
        '<button class="btn primary block" data-action="model-rollback-submit" data-id="' + esc(modelId) + '">回滚</button>');
    }).catch(handleDataError);
  }

  function submitModelRollback(modelId) {
    var deviceIds = pickModelDeviceIds();
    if (!deviceIds.length) {
      toast("未选择设备", "至少选择一台目标设备", "bad");
      return;
    }
    var reason = $("#model-rollback-reason").value.trim();
    var body = { device_ids: deviceIds };
    if (reason) body.reason = reason;
    api("/models/" + modelId + "/rollback", { method: "POST", body: body }).then(function (d) {
      closeModal();
      toast("回滚已创建", "v" + d.model_version + " · 目标 " + d.target_device_count + " 台", "ok");
      loadModels();
    }).catch(function (err) {
      toast("回滚失败", err.message + (err.code ? "（" + err.code + "）" : ""), "bad");
    });
  }

  function openModelDeployments(modelId) {
    var model = modelById(modelId);
    state.modelHistoryId = modelId;
    state.modelDetailId = null;
    openModal(modalHead("发布记录 · v" + (model ? model.model_version : shortId(modelId))) +
      '<div id="model-deployments-body"><div class="empty">加载中…</div></div>', true);
    loadModelDeployments(modelId);
  }

  function loadModelDeployments(modelId) {
    var host = $("#model-deployments-body");
    return api("/models/" + modelId + "/deployments?limit=20").then(function (data) {
      if (!host) return;
      var rows = data.items || [];
      if (!rows.length) {
        host.innerHTML = '<div class="empty">暂无发布记录</div>';
        return;
      }
      var html = "<table><thead><tr>" +
        "<th>版本</th><th>类型</th><th>状态</th><th>成功 / 失败 / 总数</th><th>灰度</th><th>创建时间</th><th>操作</th>" +
        "</tr></thead><tbody>";
      rows.forEach(function (d) {
        html += "<tr>" +
          '<td class="mono">' + esc(d.model_version) + "</td>" +
          "<td>" + esc(DEPLOY_KIND_LABEL[d.kind] || d.kind) + "</td>" +
          "<td>" + deployStatusBadge(d.status) + "</td>" +
          '<td class="mono nowrap">' + Number(d.succeeded_device_count || 0) + " / " +
          Number(d.failed_device_count || 0) + " / " + Number(d.target_device_count || 0) + "</td>" +
          '<td class="mono">' + esc(d.canary_percent) + "%</td>" +
          '<td class="nowrap">' + fmtMs(d.created_at) + "</td>" +
          '<td><button class="btn sm" data-action="model-history-detail" data-id="' + esc(d.deployment_id) + '">详情</button></td>' +
          "</tr>";
      });
      host.innerHTML = html + "</tbody></table>";
    }).catch(function (err) {
      if (host) host.innerHTML = '<div class="empty">' + esc(err.message) + "</div>";
    });
  }

  function openDeploymentDetail(deploymentId) {
    state.modelDetailId = deploymentId;
    openModal(modalHead("部署详情") + '<div id="deployment-detail-body"><div class="empty">加载中…</div></div>', true);
    loadDeploymentDetail(deploymentId);
  }

  function loadDeploymentDetail(deploymentId) {
    var host = $("#deployment-detail-body");
    return api("/deployments/" + deploymentId).then(function (d) {
      if (!host) return;
      var html = '<dl class="kv">' +
        '<dt>版本</dt><dd class="mono">' + esc(d.model_version) + "</dd>" +
        "<dt>类型 / 状态</dt><dd>" + esc(DEPLOY_KIND_LABEL[d.kind] || d.kind) + " · " + deployStatusBadge(d.status) + "</dd>" +
        "<dt>设备进度</dt><dd>成功 " + Number(d.succeeded_device_count || 0) +
        " / 失败 " + Number(d.failed_device_count || 0) +
        " / 总数 " + Number(d.target_device_count || 0) + "</dd>" +
        "<dt>灰度比例</dt><dd>" + esc(d.canary_percent) + "%</dd>" +
        "<dt>创建时间</dt><dd>" + fmtMs(d.created_at) + "</dd>" +
        "<dt>超时时间</dt><dd>" + fmtMs(d.timeout_at) + "</dd>" +
        (d.reason ? "<dt>原因</dt><dd>" + esc(d.reason) + "</dd>" : "") +
        "</dl>";
      var targets = d.targets || [];
      if (!targets.length) {
        html += '<div class="empty">暂无设备明细</div>';
      } else {
        html += '<div class="table-wrap" style="margin-top:14px"><table><thead><tr>' +
          "<th>设备</th><th>状态</th><th>升级前版本</th><th>错误信息</th><th>更新时间</th>" +
          "</tr></thead><tbody>" +
          targets.map(function (t) {
            var err = t.error_code ? (t.error_code + (t.message ? " · " + t.message : "")) : "—";
            return "<tr>" +
              "<td>" + esc(t.device_name || shortId(t.device_id)) + '<div class="mono">' + esc(t.device_id) + "</div></td>" +
              "<td>" + deployStatusBadge(t.status) + "</td>" +
              '<td class="mono">' + esc(t.from_version) + "</td>" +
              '<td class="mono">' + esc(err) + "</td>" +
              '<td class="nowrap">' + fmtMs(t.updated_at) + "</td>" +
              "</tr>";
          }).join("") + "</tbody></table></div>";
      }
      host.innerHTML = html;
    }).catch(function (err) {
      if (host) host.innerHTML = '<div class="empty">' + esc(err.message) + "</div>";
    });
  }

  function renderAudit(rows) {
    var host = $("#audit-table");
    if (!rows.length) {
      host.innerHTML = '<div class="empty">暂无审计记录</div>';
      return;
    }
    var html = '<table><thead><tr>' +
      "<th>时间</th><th>动作</th><th>结果</th><th>角色</th><th>操作者</th><th>资源</th><th>IP</th><th>客户端</th><th>Trace</th>" +
      "</tr></thead><tbody>";
    rows.forEach(function (r) {
      var result = r.result === "DENIED"
        ? '<span class="badge bad">DENIED</span>'
        : '<span class="badge ok">SUCCESS</span>';
      var detail = r.detail && r.detail.code ? '<div class="mono">' + esc(r.detail.code) + "</div>" : "";
      html += "<tr>" +
        '<td class="nowrap">' + fmtMs(r.occurred_at) + "</td>" +
        "<td>" + esc(r.action) + detail + "</td>" +
        "<td>" + result + "</td>" +
        '<td class="nowrap">' + esc(r.actor_role || "—") + "</td>" +
        '<td class="mono">' + esc(shortId(r.actor_user_id)) + "</td>" +
        '<td class="mono">' + esc(r.resource_type || "—") + " " + esc(shortId(r.resource_id)) + "</td>" +
        '<td class="mono">' + esc(r.client_ip || "—") + "</td>" +
        '<td class="mono nowrap">' + esc(r.client_type || "—") + "</td>" +
        '<td class="mono">' + esc(shortId(r.trace_id)) + "</td>" +
        "</tr>";
    });
    host.innerHTML = html + "</tbody></table>";
  }

  /* ---------------- 实时推送 ---------------- */

  function setWsStatus(on) {
    var dot = $("#ws-dot");
    dot.classList.remove("on", "off");
    dot.classList.add(on ? "on" : "off");
    $("#ws-text").textContent = on ? "实时已连接" : "实时未连接";
  }

  function connectWs() {
    if (!state.access) return;
    if (state.ws) { try { state.ws.close(); } catch (e) {} }
    var scheme = location.protocol === "https:" ? "wss://" : "ws://";
    var url = scheme + location.host + API + "/ws/stream?token=" + encodeURIComponent(state.access);
    var ws = new WebSocket(url);
    state.ws = ws;
    ws.onopen = function () { setWsStatus(true); };
    ws.onmessage = function (event) {
      var msg;
      try { msg = JSON.parse(event.data); } catch (e) { return; }
      handlePush(msg);
    };
    ws.onclose = function (evt) {
      setWsStatus(false);
      state.ws = null;
      if (!state.access) return;
      if (evt.code === 4401 || evt.code === 4403) {
        refreshToken().then(function (ok) {
          if (ok) connectWs();
          else { clearSession(); showLogin(); }
        });
        return;
      }
      if (state.wsRetry) clearTimeout(state.wsRetry);
      state.wsRetry = setTimeout(connectWs, 3000);
    };
    ws.onerror = function () { /* onclose 统一处理 */ };
  }

  function handlePush(msg) {
    var type = msg.type || "UNKNOWN";
    var data = msg.data || {};
    var label = {
      ALARM_CREATED: "新告警",
      ALARM_UPDATED: "告警更新",
      ALARM_ESCALATED: "告警超时升级",
      COMMAND_CREATED: "命令已下发",
      COMMAND_UPDATED: "命令状态更新",
      DEPLOYMENT_UPDATED: "部署状态更新",
      APP_RELEASE_UPDATED: "App 版本更新"
    }[type] || type;

    var title = label;
    var meta = "";
    if (data.alarm_id) meta = "告警 " + shortId(data.alarm_id) + (data.alarm_status ? " · " + data.alarm_status : "");
    else if (data.device_id) meta = "设备 " + shortId(data.device_id) + (data.status ? " · " + data.status : "");
    else if (data.deployment_id) meta = "部署 " + shortId(data.deployment_id) + (data.status ? " · " + data.status : "");

    state.feed.unshift({ type: type, label: label, meta: meta, at: Date.now() });
    if (state.feed.length > 30) state.feed.pop();
    renderFeed();

    if (type === "ALARM_CREATED" || type === "ALARM_UPDATED" || type === "ALARM_ESCALATED") {
      toast(label, meta || "告警状态变化", type === "ALARM_CREATED" ? "bad" : "warn");
      loadUnread();
      scheduleReload();
    }
    if (type === "COMMAND_UPDATED") scheduleReload();
    if (type === "COMMAND_CREATED" && state.page === "devices") scheduleReload();
    if (type === "DEPLOYMENT_UPDATED" && state.page === "models") {
      toast(label, meta || "部署状态已更新", "warn");
      scheduleModelsReload();
    }
    if (type === "APP_RELEASE_UPDATED") {
      if (data.version) meta = data.platform + " " + data.version + (data.status ? " · " + data.status : "");
      if (state.page === "apps") {
        toast(label, meta || "App 版本状态已更新", "warn");
        scheduleAppsReload();
      }
    }
  }

  function renderFeed() {
    var host = $("#feed");
    if (!state.feed.length) {
      host.innerHTML = '<div class="empty">暂无实时消息，等待设备上报…</div>';
      return;
    }
    host.innerHTML = state.feed.map(function (f) {
      var cls = f.type.indexOf("ALARM") === 0 ? "alarm" : f.type.indexOf("COMMAND") === 0 ? "command" : "";
      return '<div class="feed-item ' + cls + '"><div class="fi-dot"></div><div class="fi-main">' +
        '<div class="fi-title">' + esc(f.label) + "</div>" +
        '<div class="fi-meta">' + esc(f.meta || "—") + " · " + new Date(f.at).toLocaleTimeString("zh-CN", { hour12: false }) + "</div>" +
        "</div></div>";
    }).join("");
  }

  /* ---------------- 通知中心 ---------------- */


  function loadUnread() {
    if (!state.access) return;
    api("/notifications/unread-count").then(function (data) {
      state.unread = data.unread || 0;
      var badge = $("#notify-badge");
      if (!badge) return;
      badge.textContent = state.unread > 99 ? "99+" : String(state.unread);
      badge.classList.toggle("hidden", !state.unread);
    }).catch(function () {});
  }

  function openNotificationCenter() {
    var jobs = [api("/notifications?page_size=30"), api("/notification-preferences")];
    if (can(PUSH_ADMIN_ROLES)) jobs.push(api("/push/stats"));
    Promise.all(jobs).then(function (results) {
      var data = results[0];
      state.notifications = data.items || [];
      state.unread = data.unread || 0;
      state.notificationPrefs = results[1];
      state.pushStats = results[2] || null;
      renderNotificationCenter();
      loadUnread();
    }).catch(function (err) { toast("加载失败", err.message, "bad"); });
  }

  function notifyHealthLine() {
    var stats = state.pushStats;
    if (!stats) return "";
    var deliveries = stats.deliveries || {};
    var tokens = stats.tokens || {};
    var rate = Math.round((deliveries.failure_rate || 0) * 1000) / 10;
    var delivered = (deliveries.by_status || {}).DELIVERED || 0;
    return '<div class="notify-health">推送健康度：投递 ' + (deliveries.total || 0) +
      " 次 · 送达 " + delivered + " · 失败率 " + rate + "%" +
      (deliveries.retrying ? " · 重试中 " + deliveries.retrying : "") +
      " · 在线设备 " + (tokens.active || 0) + " 台 / " + (tokens.active_users || 0) + " 人</div>";
  }

  function notifyPrefsBlock() {
    var pref = state.notificationPrefs || {};
    var mutedTypes = pref.muted_types || [];
    var mutedLevels = pref.muted_levels || [];
    function hourValue(hour) {
      return hour === null || hour === undefined ? "" : String(hour);
    }
    return '<div class="notify-prefs">' +
      '<div class="notify-prefs-title">推送偏好（静音只拦推送，站内通知仍会保留）</div>' +
      '<div class="notify-prefs-row">' +
      NOTIFY_TYPES.map(function (t) {
        return '<label><input type="checkbox" data-pref-type="' + t[0] + '"' +
          (mutedTypes.indexOf(t[0]) !== -1 ? " checked" : "") + "> " + t[1] + "</label>";
      }).join("") +
      "</div>" +
      '<div class="notify-prefs-row">' +
      NOTIFY_LEVELS.map(function (lv) {
        return '<label><input type="checkbox" data-pref-level="' + lv[0] + '"' +
          (mutedLevels.indexOf(lv[0]) !== -1 ? " checked" : "") + "> 静音" + lv[1] + "</label>";
      }).join("") +
      '<label>免打扰 <input class="notify-hour" id="quiet-start" type="number" min="0" max="23" value="' +
      hourValue(pref.quiet_start_hour) + '"> 至 <input class="notify-hour" id="quiet-end" type="number" min="0" max="23" value="' +
      hourValue(pref.quiet_end_hour) + '"> 点</label>' +
      '<button class="btn sm" data-action="notify-save-prefs">保存偏好</button></div></div>';
  }

  function renderNotificationCenter() {
    var rows = state.notifications || [];
    var list = rows.length ? rows.map(function (n) {
      var level = n.severity || "WARNING";
      var canResend = can(PUSH_ADMIN_ROLES) && (n.delivery_status === "FAILED" || n.delivery_status === "SKIPPED");
      return '<div class="notify-item' + (n.read ? "" : " unread") + '">' +
        '<div class="notify-top">' +
        '<span class="badge ' + (LEVEL_CLASS[level] || "gray") + '">' + esc(LEVEL_LABEL[level] || level) + "</span>" +
        '<span class="notify-title">' + esc(n.title) + "</span>" +
        '<span class="notify-time">' + fmtMs(n.created_at) + "</span></div>" +
        '<div class="notify-body">' + esc(n.body || "—") + "</div>" +
        '<div class="notify-meta">' +
        "<span>" + esc(NOTIFY_TYPE_LABEL[n.type] || n.type) + "</span>" +
        '<span class="badge ' + (DELIVERY_CLASS[n.delivery_status] || "gray") + '">推送：' +
        esc(DELIVERY_LABEL[n.delivery_status] || n.delivery_status) + "</span>" +
        (n.attempts ? "<span>尝试 " + n.attempts + " 次</span>" : "") +
        (n.error ? "<span>" + esc(n.error) + "</span>" : "") +
        '<button class="link-btn" data-action="notify-open" data-id="' + esc(n.notification_id) + '">' +
        (n.read ? "查看详情" : "标记已读") + "</button>" +
        (canResend ? '<button class="link-btn" data-action="notify-resend" data-id="' +
          esc(n.notification_id) + '">重发</button>' : "") +
        "</div></div>";
    }).join("") : '<div class="empty">暂无通知</div>';

    openModal(
      modalHead("通知中心") +
      notifyHealthLine() +
      '<div class="notify-tools"><span class="muted" style="font-size:12px">未读 ' + (state.unread || 0) + " 条</span>" +
      '<button class="btn sm" data-action="notify-read-all" style="margin-left:auto">全部标记已读</button></div>' +
      notifyPrefsBlock() +
      '<div class="notify-list">' + list + "</div>",
      true
    );
  }

  function openNotification(notificationId) {
    api("/notifications/" + encodeURIComponent(notificationId) + "/click", { method: "POST" })
      .then(function (item) {
        var target = (state.notifications || []).filter(function (n) { return n.notification_id === item.notification_id; })[0];
        if (target) { target.read = true; target.delivery_status = item.delivery_status; }
        loadUnread();
        if (item.alarm_id) {
          closeModal();
          openAlarmDetail(item.alarm_id);
          return;
        }
        renderNotificationCenter();
      })
      .catch(function (err) { toast("操作失败", err.message, "bad"); });
  }

  function markAllNotificationsRead() {
    api("/notifications/read-all", { method: "POST" }).then(function (data) {
      (state.notifications || []).forEach(function (n) { n.read = true; });
      state.unread = 0;
      loadUnread();
      renderNotificationCenter();
      toast("已全部标记已读", "共更新 " + (data.updated || 0) + " 条", "ok");
    }).catch(function (err) { toast("操作失败", err.message, "bad"); });
  }

  function saveNotificationPrefs() {
    var mutedTypes = [];
    var mutedLevels = [];
    Array.prototype.forEach.call(document.querySelectorAll("[data-pref-type]"), function (el) {
      if (el.checked) mutedTypes.push(el.getAttribute("data-pref-type"));
    });
    Array.prototype.forEach.call(document.querySelectorAll("[data-pref-level]"), function (el) {
      if (el.checked) mutedLevels.push(el.getAttribute("data-pref-level"));
    });
    var startEl = $("#quiet-start");
    var endEl = $("#quiet-end");
    var start = startEl && startEl.value !== "" ? parseInt(startEl.value, 10) : null;
    var end = endEl && endEl.value !== "" ? parseInt(endEl.value, 10) : null;
    if ((start === null) !== (end === null)) {
      toast("保存失败", "免打扰起止需同时填写或同时留空", "bad");
      return;
    }
    if (start !== null && (isNaN(start) || isNaN(end) || start < 0 || start > 23 || end < 0 || end > 23)) {
      toast("保存失败", "免打扰小时需在 0~23 之间", "bad");
      return;
    }
    api("/notification-preferences", {
      method: "PUT",
      body: {
        muted_types: mutedTypes,
        muted_levels: mutedLevels,
        quiet_start_hour: start,
        quiet_end_hour: end
      }
    }).then(function (data) {
      state.notificationPrefs = data;
      renderNotificationCenter();
      toast("已保存", "推送偏好已更新，下一轮派发生效", "ok");
    }).catch(function (err) { toast("保存失败", err.message, "bad"); });
  }

  function resendNotification(notificationId) {
    api("/notifications/" + encodeURIComponent(notificationId) + "/resend", { method: "POST" })
      .then(function () {
        toast("已重新入队", "下一轮派发会按当前设备重新推送", "ok");
        openNotificationCenter();
      })
      .catch(function (err) { toast("重发失败", err.message, "bad"); });
  }

  function scheduleReload() {
    if (state.reloadTimer) clearTimeout(state.reloadTimer);
    state.reloadTimer = setTimeout(function () {
      if ($(".modal-overlay")) return;
      if (isFamily()) {
        if (state.page === "overview") { loadAlarms(); loadEvents(); }
        else if (state.page === "alarms") loadAlarms();
        else if (state.page === "events") loadEvents();
        return;
      }
      if (state.page === "overview") {
        loadDevices(); loadAlarms(); loadEvents();
      } else if (state.page === "alarms" || state.page === "devices") {
        loadAlarms(); loadDevices();
      } else if (state.page === "events") {
        loadEvents();
      } else if (state.page === "audit") {
        loadAudit();
      }
    }, 700);
  }

  // 模型页收到 DEPLOYMENT_UPDATED 时防抖刷新列表与已打开的弹窗
  function scheduleModelsReload() {
    if (state.modelReloadTimer) clearTimeout(state.modelReloadTimer);
    state.modelReloadTimer = setTimeout(function () {
      if (state.page !== "models") return;
      loadModels();
      if ($("#model-deployments-body") && state.modelHistoryId) loadModelDeployments(state.modelHistoryId);
      if ($("#deployment-detail-body") && state.modelDetailId) loadDeploymentDetail(state.modelDetailId);
    }, 700);
  }

  /* ---------------- 移动端 App 管理 ---------------- */

  // 移动端 App 发布状态：与历史实现一致，覆盖上面同名的开户申请状态表
  APP_STATUS_LABEL = FJ_LABELS.APP_STATUS_LABEL;
  APP_STATUS_CLASS = FJ_LABELS.APP_STATUS_CLASS;

  function appReleaseById(id) {
    return (state.appReleases || []).filter(function (r) { return r.app_release_id === id; })[0];
  }

  function scheduleAppsReload() {
    if (state.appReloadTimer) clearTimeout(state.appReloadTimer);
    state.appReloadTimer = setTimeout(function () {
      if (state.page !== "apps") return;
      loadApps();
    }, 700);
  }

  function loadApps() {
    var platform = $("#app-platform-filter").value;
    var channel = $("#app-channel-filter").value;
    var status = $("#app-status-filter").value;
    var createBtn = $("#app-create-btn");
    if (createBtn) createBtn.classList.toggle("hidden", !isSystemAdmin());
    var path = "/app-releases?page=1&page_size=100" +
      (platform ? "&platform=" + encodeURIComponent(platform) : "") +
      (channel ? "&channel=" + encodeURIComponent(channel) : "") +
      (status ? "&status=" + encodeURIComponent(status) : "");
    var trendPath = "/app-installs/trend?days=7" +
      (platform ? "&platform=" + encodeURIComponent(platform) : "");
    return Promise.all([api(path), api("/app-installs/stats"), api(trendPath)]).then(function (results) {
      state.appReleases = results[0].items || [];
      state.appStats = results[1];
      state.appTrend = results[2];
      $("#apps-count").textContent = "共 " + results[0].total + " 个版本";
      renderApps();
      renderAppStats();
      renderAppTrend();
    }).catch(handleDataError);
  }

  function renderApps() {
    var host = $("#apps-table");
    var rows = state.appReleases || [];
    if (!rows.length) {
      host.innerHTML = '<div class="empty">暂无已登记的 App 版本</div>';
      return;
    }
    var admin = isSystemAdmin();
    var latestKey = {};
    ((state.appStats && state.appStats.latest) || []).forEach(function (r) {
      latestKey[r.platform + "|" + r.channel] = r.version + "|" + r.build_number;
    });
    var html = "<table><thead><tr>" +
      "<th>平台</th><th>版本</th><th>渠道</th><th>状态</th><th>灰度</th><th>强制更新</th>" +
      "<th>最低支持</th><th>最低系统</th><th>大小</th><th>发布时间</th><th>操作</th>" +
      "</tr></thead><tbody>";
    rows.forEach(function (r) {
      var ops = "";
      if (admin) {
        ops += r.status === "PUBLISHED"
          ? '<button class="btn sm" data-action="app-remind" data-id="' + esc(r.app_release_id) + '">提醒更新</button>' +
            '<button class="btn sm" data-action="app-withdraw" data-id="' + esc(r.app_release_id) + '">下线</button>'
          : '<button class="btn sm primary" data-action="app-publish" data-id="' + esc(r.app_release_id) + '">发布</button>';
      }
      ops += '<button class="btn sm" data-action="app-version-installs" data-platform="' +
        esc(r.platform) + '" data-channel="' + esc(r.channel) + '" data-version="' + esc(r.version) + '">设备明细</button>';
      var isCurrent = latestKey[r.platform + "|" + r.channel] === r.version + "|" + r.build_number;
      html += "<tr>" +
        "<td>" + esc(APP_PLATFORM_LABEL[r.platform] || r.platform) + "</td>" +
        '<td class="mono"><b>' + esc(r.version) + "</b> (" + r.build_number + ")" +
        (isCurrent ? ' <span class="badge ok">当前</span>' : "") +
        (r.release_notes ? '<div class="muted" style="font-size:11px;max-width:260px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap">' + esc(r.release_notes) + "</div>" : "") +
        "</td>" +
        "<td>" + esc(r.channel) + "</td>" +
        '<td><span class="badge ' + (APP_STATUS_CLASS[r.status] || "gray") + '">' + esc(APP_STATUS_LABEL[r.status] || r.status) + "</span></td>" +
        "<td>" + r.rollout_percent + "%</td>" +
        "<td>" + (r.force_update ? '<span class="badge bad">强制</span>' : '<span class="muted">否</span>') + "</td>" +
        '<td class="mono">' + esc(r.min_supported_version || "—") + "</td>" +
        '<td class="mono">' + esc(r.min_os_version || "—") + "</td>" +
        '<td class="nowrap">' + esc(fmtBytes(r.size_bytes)) + "</td>" +
        '<td class="nowrap">' + (r.published_at ? fmtMs(r.published_at) : "—") + "</td>" +
        '<td><div class="op-cell">' + ops + "</div></td>" +
        "</tr>";
    });
    host.innerHTML = html + "</tbody></table>";
  }

  function renderAppStats() {
    var stats = state.appStats;
    if (!stats) {
      $("#app-stats").innerHTML = "";
      $("#app-installs-table").innerHTML = '<div class="empty">暂无安装数据</div>';
      return;
    }
    var total = stats.total_installs || 0;
    var outdated = stats.outdated_installs || 0;
    var coverage = total ? Math.round(((total - outdated) / total) * 100) : 0;
    $("#app-stats").innerHTML =
      statCard("安装设备", total, "近 7 天活跃 " + (stats.active_7d || 0), "") +
      statCard("最新版覆盖", coverage + "%", outdated + " 台待更新", coverage >= 80 ? "ok" : "warn") +
      statCard("Android", (stats.by_platform || {}).ANDROID || 0, "已上报安装", "") +
      statCard("iOS", (stats.by_platform || {}).IOS || 0, "已上报安装", "") +
      statCard("HarmonyOS", (stats.by_platform || {}).HARMONYOS || 0, "已上报安装", "");
    $("#app-install-summary").textContent = "共 " + total + " 台 · 待更新 " + outdated + " 台";

    var host = $("#app-installs-table");
    var rows = stats.versions || [];
    if (!rows.length) {
      host.innerHTML = '<div class="empty">暂无移动端上报安装版本</div>';
      return;
    }
    var latestMap = {};
    (stats.latest || []).forEach(function (r) { latestMap[r.platform + "|" + r.channel] = r; });
    var html = "<table><thead><tr><th>平台</th><th>版本</th><th>渠道</th><th>安装数</th><th>占比</th><th>状态</th><th>当前发布版本</th></tr></thead><tbody>";
    rows.forEach(function (v) {
      var latest = latestMap[v.platform + "|" + v.channel];
      html += "<tr>" +
        "<td>" + esc(APP_PLATFORM_LABEL[v.platform] || v.platform) + "</td>" +
        '<td class="mono"><b>' + esc(v.version) + "</b> (" + v.build_number + ")</td>" +
        "<td>" + esc(v.channel) + "</td>" +
        "<td>" + v.installs + "</td>" +
        "<td>" + Math.round((v.share || 0) * 100) + "%</td>" +
        "<td>" + (v.is_latest ? '<span class="badge ok">最新</span>' : '<span class="badge warn">待更新</span>') + "</td>" +
        '<td class="mono">' + esc(latest ? latest.version + " (" + latest.build_number + ")" : "—") + "</td>" +
        "</tr>";
    });
    host.innerHTML = html + "</tbody></table>";
  }

  function renderAppTrend() {
    var data = state.appTrend;
    var host = $("#app-trend");
    if (!host) return;
    if (!data || !(data.days || []).length) {
      host.innerHTML = '<div class="empty">暂无上报数据</div>';
      $("#app-trend-summary").textContent = "";
      return;
    }
    var max = 1;
    data.days.forEach(function (d) { max = Math.max(max, d.devices || 0); });
    $("#app-trend-summary").textContent =
      "近 " + data.days.length + " 天累计 " + (data.total_devices || 0) + " 台次";
    host.innerHTML = data.days.map(function (d) {
      var width = d.devices ? Math.max(2, Math.round((d.devices / max) * 100)) : 0;
      var top = (d.versions || []).slice(0, 3).map(function (v) {
        return v.version + "×" + v.devices;
      }).join(" · ");
      return '<div class="trend-row">' +
        '<span class="mono">' + esc(String(d.date).slice(5)) + "</span>" +
        '<div class="trend-track"><div class="trend-bar" style="width:' + width + '%"></div></div>' +
        '<span class="mono">' + (d.devices || 0) + " 台</span>" +
        '<span class="trend-meta">' + esc(top || "—") + "</span></div>";
    }).join("");
  }

  function openAppVersionInstalls(platform, channel, version) {
    var title = "安装明细 · " + (APP_PLATFORM_LABEL[platform] || platform) + " " + version;
    openModal(modalHead(title) + '<div class="empty">加载中…</div>');
    api("/app-installs?page_size=100&platform=" + encodeURIComponent(platform) +
      "&channel=" + encodeURIComponent(channel) + "&version=" + encodeURIComponent(version))
      .then(function (data) {
        var rows = data.items || [];
        var body = rows.length
          ? "<table><thead><tr><th>账号</th><th>版本</th><th>系统</th><th>设备</th><th>最后上报</th></tr></thead><tbody>" +
            rows.map(function (it) {
              return "<tr><td>" + esc(it.display_name || it.username || "—") + "</td>" +
                '<td class="mono">' + esc(it.app_version) + " (" + it.build_number + ")</td>" +
                "<td>" + esc(it.os_version) + "</td>" +
                "<td>" + esc(it.device_model) + "</td>" +
                '<td class="nowrap">' + fmtMs(it.last_seen_at) + "</td></tr>";
            }).join("") + "</tbody></table>"
          : '<div class="empty">该版本暂无上报安装</div>';
        openModal(
          modalHead(title) +
          '<div class="muted" style="font-size:12px;margin-bottom:12px">共 ' + data.total + " 台，按最后上报时间排序</div>" +
          body,
          true
        );
      }).catch(handleDataError);
  }

  function remindApp(id) {
    api("/app-releases/" + encodeURIComponent(id) + "/remind", { method: "POST" }).then(function (data) {
      toast(
        "已提醒更新",
        "待更新 " + data.target_users + " 人 · 本次新增通知 " + data.notified_users + " 条",
        "ok"
      );
      loadApps();
    }).catch(function (err) {
      toast("提醒失败", err.message + (err.code ? "（" + err.code + "）" : ""), "bad");
    });
  }

  function openAppCreate() {
    openModal(modalHead("登记 App 版本") +
      '<div class="field"><label for="app-platform">平台</label>' +
      '<select id="app-platform"><option value="ANDROID">Android</option><option value="IOS">iOS</option><option value="HARMONYOS">HarmonyOS</option></select></div>' +
      '<div class="field"><label for="app-channel">渠道</label>' +
      '<select id="app-channel"><option value="STABLE">正式（STABLE）</option><option value="BETA">内测（BETA）</option></select></div>' +
      '<div class="field"><label for="app-version">版本号（x.y.z）</label>' +
      '<input id="app-version" maxlength="32" placeholder="如 1.2.0" /></div>' +
      '<div class="field"><label for="app-build">构建号（正整数，同版本递增）</label>' +
      '<input id="app-build" type="number" min="1" value="1" /></div>' +
      '<div class="field"><label for="app-artifact">安装包地址</label>' +
      '<input id="app-artifact" maxlength="512" placeholder="https://example.com/app-release.apk" /></div>' +
      '<div class="field"><label for="app-sha256">SHA256（64 位小写 hex）</label>' +
      '<input id="app-sha256" maxlength="64" class="mono" placeholder="64 位十六进制" /></div>' +
      '<div class="field"><label for="app-size">安装包大小（字节）</label>' +
      '<input id="app-size" type="number" min="1" placeholder="如 18874368" /></div>' +
      '<div class="field"><label for="app-notes">更新说明（可选）</label>' +
      '<textarea id="app-notes" maxlength="1024" placeholder="本次更新内容"></textarea></div>' +
      '<div class="field"><label for="app-min-version">最低支持版本（可选，低于此版本强制升级）</label>' +
      '<input id="app-min-version" maxlength="32" placeholder="如 1.0.0" /></div>' +
      '<div class="field"><label for="app-min-os">最低系统版本（可选）</label>' +
      '<input id="app-min-os" maxlength="32" placeholder="如 8.0" /></div>' +
      '<div class="field"><label><input type="checkbox" id="app-force" /> 登记即标记强制更新（发布时可覆盖）</label></div>' +
      '<button class="btn primary block" data-action="app-create-submit">登记</button>');
  }

  function submitAppCreate() {
    var version = $("#app-version").value.trim();
    var artifact = $("#app-artifact").value.trim();
    var sha = $("#app-sha256").value.trim().toLowerCase();
    var size = parseInt($("#app-size").value, 10);
    var build = parseInt($("#app-build").value, 10);
    var minVersion = $("#app-min-version").value.trim();
    if (!/^\d+\.\d+\.\d+$/.test(version)) {
      toast("版本格式不正确", "请使用 x.y.z 形式，如 1.2.0", "bad");
      return;
    }
    if (!isFinite(build) || build < 1) {
      toast("构建号不正确", "请填写大于 0 的整数", "bad");
      return;
    }
    if (!artifact) {
      toast("信息不完整", "安装包地址不能为空", "bad");
      return;
    }
    if (!/^[a-f0-9]{64}$/.test(sha)) {
      toast("SHA256 不正确", "需为 64 位小写十六进制", "bad");
      return;
    }
    if (!isFinite(size) || size <= 0) {
      toast("安装包大小不正确", "请填写大于 0 的字节数", "bad");
      return;
    }
    if (minVersion && !/^\d+\.\d+\.\d+$/.test(minVersion)) {
      toast("最低支持版本不正确", "请使用 x.y.z 形式或留空", "bad");
      return;
    }
    api("/app-releases", {
      method: "POST",
      body: {
        platform: $("#app-platform").value,
        channel: $("#app-channel").value,
        version: version,
        build_number: build,
        artifact_url: artifact,
        sha256: sha,
        size_bytes: size,
        release_notes: $("#app-notes").value.trim() || null,
        force_update: $("#app-force").checked,
        min_supported_version: minVersion || null,
        min_os_version: $("#app-min-os").value.trim() || null
      }
    }).then(function (r) {
      closeModal();
      toast("版本已登记", APP_PLATFORM_LABEL[r.platform] + " " + r.version + " · 待发布", "ok");
      loadApps();
    }).catch(function (err) {
      toast("登记失败", err.message + (err.code ? "（" + err.code + "）" : ""), "bad");
    });
  }

  function openAppPublish(id) {
    var r = appReleaseById(id);
    if (!r) return;
    openModal(modalHead("发布版本 · " + (APP_PLATFORM_LABEL[r.platform] || r.platform) + " " + r.version) +
      '<div class="muted" style="font-size:12px;margin-bottom:12px">发布后同平台同渠道的旧版本会自动下线，客户端下一次检查即拿到该版本；强制更新会忽略灰度全量下发。</div>' +
      '<div class="field"><label for="app-publish-rollout">灰度比例（1-100，100 为全量）</label>' +
      '<input id="app-publish-rollout" type="number" min="1" max="100" value="' + (r.rollout_percent || 100) + '" /></div>' +
      '<div class="field"><label><input type="checkbox" id="app-publish-force"' + (r.force_update ? " checked" : "") + ' /> 强制更新（客户端必须升级）</label></div>' +
      '<div class="field"><label for="app-publish-min">最低支持版本（可选，低于此版本强制升级）</label>' +
      '<input id="app-publish-min" maxlength="32" class="mono" value="' + escAttr(r.min_supported_version) + '" placeholder="如 1.0.0" /></div>' +
      '<button class="btn primary block" data-action="app-publish-submit" data-id="' + esc(id) + '">确认发布</button>');
  }

  function submitAppPublish(id) {
    var rollout = parseInt($("#app-publish-rollout").value, 10);
    if (!isFinite(rollout) || rollout < 1 || rollout > 100) {
      toast("灰度比例非法", "请输入 1-100 之间的整数", "bad");
      return;
    }
    var minVersion = $("#app-publish-min").value.trim();
    if (minVersion && !/^\d+\.\d+\.\d+$/.test(minVersion)) {
      toast("最低支持版本不正确", "请使用 x.y.z 形式或留空", "bad");
      return;
    }
    api("/app-releases/" + encodeURIComponent(id) + "/publish", {
      method: "POST",
      body: {
        rollout_percent: rollout,
        force_update: $("#app-publish-force").checked,
        min_supported_version: minVersion || null
      }
    }).then(function (r) {
      closeModal();
      toast(
        "版本已发布",
        APP_PLATFORM_LABEL[r.platform] + " " + r.version + " · 灰度 " + r.rollout_percent + "%" +
          (r.notified_users ? " · 已通知 " + r.notified_users + " 位待更新用户" : ""),
        "ok"
      );
      loadApps();
    }).catch(function (err) {
      toast("发布失败", err.message + (err.code ? "（" + err.code + "）" : ""), "bad");
    });
  }

  function withdrawApp(id) {
    var r = appReleaseById(id);
    if (!r) return;
    if (!window.confirm("下线 " + (APP_PLATFORM_LABEL[r.platform] || r.platform) + " " + r.version + "？下线后客户端不再收到该版本更新。")) return;
    api("/app-releases/" + encodeURIComponent(id) + "/withdraw", { method: "POST" }).then(function () {
      toast("已下线", r.version + " 不再对外提供更新", "warn");
      loadApps();
    }).catch(function (err) {
      toast("下线失败", err.message + (err.code ? "（" + err.code + "）" : ""), "bad");
    });
  }

  /* ---------------- 页面切换 ---------------- */


  function switchPage(page) {
    if (page === "audit" && !can(AUDIT_ROLES)) return;
    if (page === "family" && !can(FAMILY_ADMIN_ROLES)) return;
    if (page === "users" && !can(USER_ADMIN_ROLES)) return;
    if (page === "orgs" && !can(ORG_MANAGER_ROLES)) return;
    if (page === "rules" && !can(ORG_MANAGER_ROLES)) return;
    if (page === "apps" && !can(ORG_MANAGER_ROLES)) return;
    if (page === "models" && isFamily()) return;
    if (page === "devices" && isFamily()) return;
    state.page = page;
    $all("main > section[id^='page-']").forEach(function (el) { el.classList.add("hidden"); });
    var section = $("#page-" + page);
    if (section) section.classList.remove("hidden");
    $all("#nav .nav-item").forEach(function (btn) {
      btn.classList.toggle("active", btn.getAttribute("data-page") === page);
    });
    var meta = PAGE_META[page] || ["", ""];
    $("#page-title").textContent = meta[0];
    $("#page-sub").textContent = meta[1];
    hideBanner();
    reloadPage();
  }

  /* ---------------- 弹层 ---------------- */

  function openModal(html, wide) {
    stopReplay();
    $("#modal-root").innerHTML =
      '<div class="modal-overlay" data-action="close-modal">' +
      '<div class="modal ' + (wide ? "wide" : "") + '" data-stop="1">' + html + "</div></div>";
    var overlay = $(".modal-overlay");
    overlay.addEventListener("click", function (e) {
      if (e.target === overlay) closeModal();
    });
  }
  function closeModal() {
    // 关闭弹窗时停止回放、结束实时会话并释放轮询定时器
    stopReplay();
    stopLivePreview(true);
    var afterClose = state.afterClose;
    state.afterClose = null;
    $("#modal-root").innerHTML = "";
    if (afterClose) afterClose();
  }

  function modalHead(title) {
    return '<div class="modal-head"><div class="modal-title">' + esc(title) + "</div>" +
      '<button class="modal-close" data-action="close-modal">×</button></div>';
  }

  function openAlarmDetail(alarmId) {
    openModal(modalHead("告警详情") + '<div class="empty">加载中…</div>', true);
    api("/alarms/" + alarmId).then(function (a) {
      var timeline = (a.actions || []).map(function (act) {
        var detail = act.detail || "";
        if (act.action === "RESOLVED" && detail) detail = eventResultLabel(detail);
        return '<div class="tl-item"><div class="tl-title">' + esc(ALARM_ACTION_LABEL[act.action] || act.action) + "</div>" +
          '<div class="tl-meta">' + fmtMs(act.occurred_at) +
          (act.actor_user_id ? " · 操作者 " + shortId(act.actor_user_id) : "") +
          (detail ? " · " + esc(detail) : "") + "</div></div>";
      }).join("");
      var body = modalHead("告警详情") +
        '<dl class="kv">' +
        "<dt>告警 ID</dt><dd class=\"mono\">" + esc(a.alarm_id) + "</dd>" +
        "<dt>事件 ID</dt><dd class=\"mono\">" + esc(a.event_id) + "</dd>" +
        "<dt>设备</dt><dd class=\"mono\">" + esc(a.device_id) + "</dd>" +
        '<dt>房间</dt><dd class="mono">' + esc(a.room_name || a.room_id || "—") + "</dd>" +
        "<dt>风险</dt><dd>" + (typeof a.risk === "number" ? a.risk.toFixed(2) : "—") + " " + levelBadge(a.risk_level) + "</dd>" +
        "<dt>状态</dt><dd>" + statusBadge(a.alarm_status) + "</dd>" +
        "<dt>升级状态</dt><dd>" +
        (a.escalation_level > 0
          ? '<span class="badge warn">已升级</span> · ' + fmtMs(a.escalated_at)
          : '<span class="muted">未升级</span>') + "</dd>" +
        "<dt>处理人</dt><dd class=\"mono\">" + esc(a.assignee_user_id || "—") + "</dd>" +
        "<dt>创建</dt><dd>" + fmtMs(a.created_at) + "</dd>" +
        "<dt>关闭</dt><dd>" + fmtMs(a.resolved_at) + "</dd>" +
        "<dt>响应耗时</dt><dd>" + fmtDuration(a.response_ms) + "</dd>" +
        "<dt>处理耗时</dt><dd>" + fmtDuration(a.handle_ms) + "</dd>" +
        "<dt>处置结论</dt><dd>" + esc(a.result || "—") + "</dd>" +
        "<dt>备注</dt><dd>" + esc(a.notes || "—") + "</dd>" +
        "</dl><div class=\"timeline\">" + timeline + "</div>";
      openModal(body, true);
    }).catch(function (err) {
      openModal(modalHead("告警详情") + '<div class="empty">' + esc(err.message) + "</div>");
    });
  }

  function openEventDetail(eventId) {
    openModal(modalHead("事件详情") + '<div class="empty">加载中…</div>', true);
    api("/events/" + eventId).then(function (e) {
      var video = e.video;
      var videoText = video ? (VIDEO_STATUS_LABEL[video.status] || video.status) : "暂无录像";
      if (video && video.size_bytes) {
        videoText += "（" + (video.size_bytes / 1024 / 1024).toFixed(2) + " MB）";
      }
      var playBtn = video && video.status === "UPLOADED"
        ? ' <button class="btn" data-action="event-playback" data-id="' + esc(e.event_id) + '">播放</button>'
        : "";
      var body = modalHead("事件详情") +
        '<dl class="kv">' +
        "<dt>事件 ID</dt><dd class=\"mono\">" + esc(e.event_id) + "</dd>" +
        "<dt>设备</dt><dd class=\"mono\">" + esc(e.device_id) + "</dd>" +
        '<dt>房间</dt><dd class="mono">' + esc(e.room_name || e.room_id || "—") + "</dd>" +
        "<dt>风险</dt><dd>" + (typeof e.risk === "number" ? e.risk.toFixed(2) : "—") + " " + levelBadge(e.risk_level) + "</dd>" +
        "<dt>模型版本</dt><dd class=\"mono\">" + esc(e.model_version || "—") + "</dd>" +
        "<dt>发生时间</dt><dd>" + fmtMs(e.created_at) + "</dd>" +
        "<dt>入库时间</dt><dd>" + fmtMs(e.received_at) + "</dd>" +
        "<dt>录像</dt><dd>" + esc(videoText) + playBtn + "</dd>" +
        "</dl>" +
        '<div class="detail-divider"></div>' +
        '<div class="panel-title" style="font-size:13px">风险曲线（事件前后 5 分钟）</div>' +
        riskCurveMarkup(e.risk_curve, "10s 峰值抽样");
      openModal(body, true);
    }).catch(function (err) {
      openModal(modalHead("事件详情") + '<div class="empty">' + esc(err.message) + "</div>");
    });
  }

  function openPlayback(eventId) {
    api("/events/" + eventId + "/playback-url", { method: "POST" }).then(function (r) {
      window.open(r.url, "_blank");
    }).catch(function (err) {
      toast("无法播放", err.message + (err.code ? "（" + err.code + "）" : ""), "bad");
    });
  }

  /* ---------------- 实时视频预览 ---------------- */

  function liveStatusBadge(status) {
    return '<span class="badge ' + (LIVE_STATUS_CLASS[status] || "gray") + '">' +
      esc(LIVE_STATUS_LABEL[status] || status) + "</span>";
  }

  function showLiveHint(text) {
    var hint = $("#live-hint");
    if (hint) {
      hint.textContent = text;
      hint.classList.remove("hidden");
    }
  }

  function detachLiveImage() {
    var img = $("#live-frame img");
    if (img) img.remove();
    if (state.live) state.live.imgAttached = false;
  }

  function renderLiveMeta() {
    var live = state.live;
    if (!live) return;
    var statusEl = $("#live-status");
    if (statusEl) statusEl.innerHTML = liveStatusBadge(live.status);
    var countEl = $("#live-countdown");
    if (countEl) {
      var left = Math.max(0, Math.floor((live.expiresAt - Date.now()) / 1000));
      countEl.textContent = left > 0 ? left + " 秒" : "已到期";
    }
    var viewersEl = $("#live-viewers");
    if (viewersEl) viewersEl.textContent = "观看 " + (live.viewers || 0) + " 人";
    var qualityEl = $("#live-quality");
    if (qualityEl) qualityEl.textContent = liveQualityText(live);
    renderLiveRecording();
  }

  function liveQualityLabel(quality) {
    var hit = LIVE_QUALITY.filter(function (q) { return q[0] === quality; })[0];
    return hit ? hit[1] : String(quality);
  }

  function liveQualityText(live) {
    if (!live || !live.height) return "—";
    return live.width + "×" + live.height + " · " + live.fps + " fps · 画质" + live.qualityLabel;
  }

  function liveSize(bytes) {
    if (!bytes) return "0 KB";
    if (bytes >= 1048576) return (bytes / 1048576).toFixed(1) + " MB";
    return Math.max(1, Math.round(bytes / 1024)) + " KB";
  }

  function renderLiveRecording() {
    var live = state.live;
    var el = $("#live-record");
    if (!live || !el) return;
    if (live.recordingStatus === "READY" && live.recordingUrl) {
      el.innerHTML = "<span>录像已留存 " + liveSize(live.recordingSize) +
        " · " + fmtDuration(live.recordingDuration) + "</span>" +
        '<button class="btn sm" data-action="replay-live">回放</button>' +
        '<a href="' + esc(live.recordingUrl) + '" download="' +
        esc(liveRecordingName({ session_id: live.sessionId })) + '">下载录像</a>';
      return;
    }
    if (live.recordingStatus === "FAILED") {
      el.innerHTML = "<span>本次录像留存失败</span>";
      return;
    }
    if (live.status === "ACTIVE" || live.status === "CONNECTING") {
      el.innerHTML = '<span class="live-rec"><i></i>录像留存中（Edge 本地录制）</span>';
      return;
    }
    el.innerHTML = "";
  }

  function attachLiveImage() {
    var live = state.live;
    if (!live || live.imgAttached) return;
    var frame = $("#live-frame");
    if (!frame) return;
    live.imgAttached = true;
    var img = document.createElement("img");
    img.alt = "实时画面";
    img.onerror = function () {
      if (!state.live) return;
      state.live.imgAttached = false;
      img.remove();
      showLiveHint("Edge 画面连接失败：请确认模拟器已启动，且预览令牌未过期。");
    };
    img.src = live.previewUrl;
    frame.appendChild(img);
    var hint = $("#live-hint");
    if (hint) hint.classList.add("hidden");
  }

  function pollLiveSession() {
    var live = state.live;
    if (!live) return;
    api("/live-sessions/" + encodeURIComponent(live.sessionId)).then(function (s) {
      if (!state.live || state.live.sessionId !== s.session_id) return;
      state.live.status = s.status;
      state.live.expiresAt = s.expires_at;
      state.live.viewers = s.viewer_count || 0;
      state.live.width = s.width;
      state.live.height = s.height;
      state.live.fps = s.fps;
      state.live.quality = s.jpeg_quality;
      state.live.qualityLabel = liveQualityLabel(s.jpeg_quality);
      state.live.recordingStatus = s.recording_status;
      state.live.recordingUrl = s.recording_url;
      state.live.recordingSize = s.recording_size_bytes;
      state.live.recordingDuration = s.recording_duration_ms;
      renderLiveMeta();
      if (s.status === "ACTIVE") {
        attachLiveImage();
        return;
      }
      if (s.status === "TIMEOUT" || s.status === "ENDED" || s.status === "FAILED") {
        detachLiveImage();
        showLiveHint(s.status === "TIMEOUT"
          ? "会话已超时，画面已断开。关闭后可重新申请。"
          : "会话已结束，画面已断开。");
        clearInterval(state.live.poll);
        clearInterval(state.live.tick);
        state.live.poll = null;
        state.live.tick = null;
      }
    }).catch(function (err) {
      if (!state.live) return;
      showLiveHint("会话状态获取失败：" + err.message);
    });
  }

  function openLiveSetup(deviceId) {
    var target = (state.devices || []).filter(function (d) { return d.device_id === deviceId; })[0];
    var title = "实时预览设置 · " + ((target && target.name) || shortId(deviceId));
    var resolutions = LIVE_RESOLUTIONS.map(function (r, idx) {
      return '<option value="' + r[0] + '"' + (idx === 1 ? " selected" : "") + ">" + r[1] + "</option>";
    }).join("");
    var fpsOptions = LIVE_FPS.map(function (f) {
      return '<option value="' + f + '"' + (f === 8 ? " selected" : "") + ">" + f + " fps</option>";
    }).join("");
    var qualityOptions = LIVE_QUALITY.map(function (q) {
      return '<option value="' + q[0] + '"' + (q[0] === 70 ? " selected" : "") + ">" +
        q[1] + "（JPEG Q" + q[0] + "）</option>";
    }).join("");
    openModal(modalHead(title) +
      '<div class="form-row"><label>分辨率</label><select id="live-setup-resolution">' + resolutions + "</select></div>" +
      '<div class="form-row"><label>帧率</label><select id="live-setup-fps">' + fpsOptions + "</select></div>" +
      '<div class="form-row"><label>画质 / 码率</label><select id="live-setup-quality">' + qualityOptions + "</select></div>" +
      '<div class="live-tip muted">同一设备的观看者共享一个会话与一路流，参数以首位观看者为准；供流期间 Edge 会同步留存录像。</div>' +
      '<div class="modal-actions">' +
      '<button class="btn" data-action="close-modal">取消</button>' +
      '<button class="btn primary" data-action="live-start" data-id="' + esc(deviceId) + '">开始预览</button></div>');
  }

  function startLivePreview(deviceId) {
    var resolutionEl = $("#live-setup-resolution");
    var fpsEl = $("#live-setup-fps");
    var qualityEl = $("#live-setup-quality");
    var size = ((resolutionEl && resolutionEl.value) || "854x480").split("x");
    var body = {
      width: parseInt(size[0], 10),
      height: parseInt(size[1], 10),
      fps: parseInt((fpsEl && fpsEl.value) || "8", 10),
      quality: parseInt((qualityEl && qualityEl.value) || "70", 10)
    };
    var target = (state.devices || []).filter(function (d) { return d.device_id === deviceId; })[0];
    var title = "实时预览 · " + ((target && target.name) || shortId(deviceId));
    openModal(modalHead(title) + '<div class="empty">正在申请预览会话…</div>', true);
    api("/devices/" + encodeURIComponent(deviceId) + "/live-sessions", { method: "POST", body: body })
      .then(function (s) { renderLivePreview(title, s); })
      .catch(function (err) {
        openModal(modalHead(title) + '<div class="empty">' +
          esc(err.message + (err.code ? "（" + err.code + "）" : "")) + "</div>");
      });
  }

  function renderLivePreview(title, s) {
    state.live = {
      sessionId: s.session_id,
      deviceId: s.device_id,
      previewUrl: s.preview_url,
      status: s.status,
      expiresAt: s.expires_at,
      viewers: s.viewer_count || 0,
      width: s.width,
      height: s.height,
      fps: s.fps,
      quality: s.jpeg_quality,
      qualityLabel: liveQualityLabel(s.jpeg_quality),
      recordingStatus: s.recording_status,
      recordingUrl: s.recording_url,
      recordingSize: s.recording_size_bytes,
      recordingDuration: s.recording_duration_ms,
      imgAttached: false,
      poll: null,
      tick: null
    };
    openModal(modalHead(title) +
      '<div class="live-meta"><span id="live-status">' + liveStatusBadge(s.status) + "</span>" +
      '<span class="live-tags"><span id="live-viewers">观看 ' + (s.viewer_count || 0) + " 人</span>" +
      '<span id="live-quality">' + esc(liveQualityText(state.live)) + "</span></span>" +
      '<span class="muted">剩余 <b id="live-countdown">—</b></span></div>' +
      '<div class="live-frame" id="live-frame">' +
      '<div class="live-hint" id="live-hint">' +
      (s.status === "ACTIVE" ? "正在连接 Edge 画面…" : "等待设备接入…（Edge 需轮询并确认会话）") +
      "</div></div>" +
      '<div class="live-sub" id="live-record"></div>' +
      '<div class="live-tip muted">云端只签发短期令牌，画面由 Edge 直供客户端；同一设备多人共享一路流，关闭弹窗即退出观看。</div>' +
      '<div class="modal-actions">' +
      '<button class="btn" data-action="close-modal">关闭</button>' +
      '<button class="btn danger" data-action="live-end">结束预览</button></div>', true);
    renderLiveMeta();
    state.live.tick = setInterval(renderLiveMeta, 1000);
    state.live.poll = setInterval(pollLiveSession, 1500);
    if (s.status === "ACTIVE") attachLiveImage();
  }

  function stopLivePreview(endSession) {
    var live = state.live;
    if (!live) return;
    state.live = null;
    if (live.tick) clearInterval(live.tick);
    if (live.poll) clearInterval(live.poll);
    var img = $("#live-frame img");
    if (img) {
      img.src = "";
      img.remove();
    }
    var finished = live.status === "ENDED" || live.status === "TIMEOUT" || live.status === "FAILED";
    if (endSession && !finished) {
      // 只退出当前观看者；最后一人离开时云端才结束会话，多人观看互不影响
      api("/live-sessions/" + encodeURIComponent(live.sessionId) + "/leave", { method: "POST" })
        .catch(function () {});
    }
  }

  /* ---------------- 录像回放 ---------------- */

  // Edge 录像为顺序拼接的 JPEG 帧（MJPEG），浏览器无法直接播放，
  // 这里整体拉取后按 SOI/EOI 拆帧，用 canvas 按会话帧率逐帧播放。
  function parseMjpegFrames(buffer) {
    var bytes = new Uint8Array(buffer);
    var frames = [];
    var start = -1;
    for (var i = 0; i + 1 < bytes.length; i++) {
      if (bytes[i] !== 0xff) continue;
      if (bytes[i + 1] === 0xd8) start = i;
      else if (bytes[i + 1] === 0xd9 && start >= 0) {
        frames.push([start, i + 2]);
        start = -1;
      }
    }
    return frames;
  }

  function replayClock(seconds) {
    var total = Math.max(0, Math.floor(seconds || 0));
    var m = Math.floor(total / 60);
    var s = total % 60;
    return (m < 10 ? "0" : "") + m + ":" + (s < 10 ? "0" : "") + s;
  }

  function setReplayText(text) {
    var el = $("#replay-progress");
    if (el) el.textContent = text;
  }

  function replayFail(message) {
    setReplayText("加载失败");
    var hint = $("#replay-hint");
    if (hint) hint.textContent = message;
  }

  function openLiveReplay(info) {
    var url = info && (info.recording_url || info.recordingUrl);
    if (!url) return;
    // 从实时预览弹窗进入时先退出观看，避免轮询与共享流残留
    stopLivePreview(true);
    var fps = info.fps || 8;
    var deviceId = info.device_id || info.deviceId || null;
    var title = "录像回放 · " + (info.created_at ? fmtIso(info.created_at) : "预览留存");
    // 关闭回放后回到设备详情，便于继续查看其它记录
    state.afterClose = deviceId ? function () { openDeviceDetail(deviceId); } : null;
    openModal(modalHead(title) +
      '<div class="live-meta"><span class="muted">' +
      esc((info.width || "—") + "×" + (info.height || "—") + " · " + fps + " fps") +
      '</span><span class="muted" id="replay-progress">正在读取录像…</span></div>' +
      '<div class="replay-loading"><i id="replay-bar"></i></div>' +
      '<div class="live-frame" id="replay-stage"><div class="live-hint" id="replay-hint">正在读取录像…</div></div>' +
      '<div class="replay-controls">' +
      '<button class="btn sm" id="replay-toggle" data-action="replay-toggle" disabled>播放</button>' +
      '<input type="range" id="replay-seek" min="0" max="0" value="0" step="1" disabled />' +
      '<span class="mono" id="replay-time">00:00 / 00:00</span>' +
      '<select id="replay-speed" aria-label="播放速度">' +
      '<option value="0.5">0.5×</option><option value="1" selected>1×</option>' +
      '<option value="2">2×</option></select>' +
      "</div>" +
      '<div class="modal-actions"><button class="btn" data-action="close-modal">关闭</button>' +
      '<a class="btn" href="' + esc(url) + '" download="' + esc(liveRecordingName(info)) +
      '">下载录像</a></div>', true);

    var canvas = document.createElement("canvas");
    state.replay = {
      url: url,
      fps: fps,
      buffer: null,
      frames: [],
      idx: 0,
      drawn: -1,
      playing: false,
      speed: 1,
      raf: null,
      last: 0,
      acc: 0,
      decoding: false,
      xhr: null,
      canvas: canvas,
      ctx: canvas.getContext("2d")
    };
    var seek = $("#replay-seek");
    var speed = $("#replay-speed");
    seek.addEventListener("input", function () {
      var r = state.replay;
      if (!r || !r.frames.length) return;
      r.idx = Math.max(0, Math.min(r.frames.length - 1, parseInt(seek.value, 10) || 0));
      r.acc = 0;
      drawReplayFrame(r.idx);
      syncReplayUi();
    });
    speed.addEventListener("change", function () {
      if (state.replay) state.replay.speed = parseFloat(speed.value) || 1;
    });
    loadReplayRecording(state.replay);
  }

  function loadReplayRecording(r) {
    var xhr = new XMLHttpRequest();
    r.xhr = xhr;
    xhr.open("GET", r.url);
    xhr.responseType = "arraybuffer";
    xhr.onprogress = function (e) {
      if (!e.lengthComputable) return;
      var pct = Math.min(100, Math.round((e.loaded / e.total) * 100));
      setReplayText("正在读取录像 " + pct + "%");
      var bar = $("#replay-bar");
      if (bar) bar.style.width = pct + "%";
    };
    xhr.onerror = function () {
      replayFail("录像读取失败：请确认 Edge 模拟器在线，且预览令牌未过期。");
    };
    xhr.onload = function () {
      if (state.replay !== r) return;
      if (xhr.status !== 200) {
        replayFail("录像读取失败（HTTP " + xhr.status + "）");
        return;
      }
      r.buffer = xhr.response;
      r.frames = parseMjpegFrames(r.buffer);
      if (!r.frames.length) {
        replayFail("录像中没有可播放的画面帧。");
        return;
      }
      var bar = $("#replay-bar");
      if (bar) bar.style.width = "100%";
      setReplayText(r.frames.length + " 帧 · 已就绪");
      var hint = $("#replay-hint");
      if (hint) hint.remove();
      var stage = $("#replay-stage");
      if (stage) stage.appendChild(r.canvas);
      var seek = $("#replay-seek");
      if (seek) {
        seek.max = String(r.frames.length - 1);
        seek.value = "0";
        seek.disabled = false;
      }
      var toggle = $("#replay-toggle");
      if (toggle) toggle.disabled = false;
      drawReplayFrame(0);
      startReplay();
    };
    xhr.send();
  }

  function drawReplayFrame(index) {
    var r = state.replay;
    if (!r || r.decoding || !r.frames.length) return;
    var pos = Math.max(0, Math.min(r.frames.length - 1, index));
    var seg = r.frames[pos];
    var bytes = new Uint8Array(r.buffer, seg[0], seg[1] - seg[0]);
    r.decoding = true;
    createImageBitmap(new Blob([bytes], { type: "image/jpeg" })).then(function (bmp) {
      if (state.replay !== r) {
        bmp.close();
        return;
      }
      if (r.canvas.width !== bmp.width) r.canvas.width = bmp.width;
      if (r.canvas.height !== bmp.height) r.canvas.height = bmp.height;
      r.ctx.drawImage(bmp, 0, 0);
      bmp.close();
      r.drawn = pos;
      syncReplayUi();
    }).catch(function () {}).then(function () {
      r.decoding = false;
    });
  }

  function syncReplayUi() {
    var r = state.replay;
    if (!r) return;
    var seek = $("#replay-seek");
    if (seek) seek.value = String(r.idx);
    var time = $("#replay-time");
    if (time) {
      var fps = Math.max(1, r.fps);
      time.textContent = replayClock(r.idx / fps) + " / " + replayClock(r.frames.length / fps);
    }
  }

  function replayLoop(now) {
    var r = state.replay;
    if (!r || !r.playing) return;
    if (!r.last) r.last = now;
    var dt = Math.min(0.5, (now - r.last) / 1000);
    r.last = now;
    r.acc += dt * r.speed;
    var frameDur = 1 / Math.max(1, r.fps);
    while (r.acc >= frameDur) {
      r.acc -= frameDur;
      if (r.idx >= r.frames.length - 1) {
        r.idx = r.frames.length - 1;
        drawReplayFrame(r.idx);
        replayPause();
        return;
      }
      r.idx += 1;
    }
    if (r.drawn !== r.idx) drawReplayFrame(r.idx);
    syncReplayUi();
    r.raf = requestAnimationFrame(replayLoop);
  }

  function startReplay() {
    var r = state.replay;
    if (!r || r.playing || !r.frames.length) return;
    if (r.idx >= r.frames.length - 1) r.idx = 0;
    r.playing = true;
    r.last = 0;
    r.acc = 0;
    var btn = $("#replay-toggle");
    if (btn) btn.textContent = "暂停";
    r.raf = requestAnimationFrame(replayLoop);
  }

  function replayPause() {
    var r = state.replay;
    if (!r) return;
    r.playing = false;
    if (r.raf) cancelAnimationFrame(r.raf);
    r.raf = null;
    var btn = $("#replay-toggle");
    if (btn) btn.textContent = "播放";
  }

  function toggleReplay() {
    var r = state.replay;
    if (!r) return;
    if (r.playing) replayPause();
    else startReplay();
  }

  function stopReplay() {
    var r = state.replay;
    if (!r) return;
    state.replay = null;
    if (r.raf) cancelAnimationFrame(r.raf);
    if (r.xhr) {
      try { r.xhr.abort(); } catch (e) { /* 已结束 */ }
    }
    if (r.canvas && r.canvas.parentNode) r.canvas.parentNode.removeChild(r.canvas);
    r.frames = [];
    r.buffer = null;
  }

  function openResolve(alarmId) {
    var options = EVENT_RESULTS.map(function (r) {
      return '<option value="' + r[0] + '">' + r[1] + "（" + r[0] + "）</option>";
    }).join("");
    openModal(modalHead("关闭告警") +
      '<div class="form-row"><label>处置结论</label><select id="resolve-result">' + options + "</select></div>" +
      '<div class="form-row"><label>备注（可选）</label><textarea id="resolve-notes" placeholder="现场情况、处理方式…"></textarea></div>' +
      '<div class="modal-actions">' +
      '<button class="btn" data-action="close-modal">取消</button>' +
      '<button class="btn primary" data-action="resolve-submit" data-id="' + esc(alarmId) + '">确认关闭</button>' +
      "</div>");
  }

  function submitResolve(alarmId) {
    var result = $("#resolve-result").value;
    var notes = $("#resolve-notes").value.trim();
    api("/alarms/" + alarmId + "/resolve", { method: "POST", body: { result: result, notes: notes || null } })
      .then(function (a) {
        closeModal();
        toast("告警已关闭", "结论：" + (a.result || result), "ok");
        loadAlarms(); loadDevices();
      })
      .catch(function (err) { toast("关闭失败", err.message, "bad"); });
  }

  function renderCommandParams(type) {
    var area = $("#command-params-area");
    if (!area) return;
    if (type === "UPDATE_CONFIG") {
      area.innerHTML =
        '<div class="form-row"><label>预警风险阈值（0-1）</label>' +
        '<input id="cmd-risk-warning" type="number" min="0" max="1" step="0.05" value="0.45"></div>' +
        '<div class="form-row"><label>危急风险阈值（0-1）</label>' +
        '<input id="cmd-risk-critical" type="number" min="0" max="1" step="0.05" value="0.85"></div>' +
        '<div class="form-row"><label>抽帧间隔（毫秒）</label>' +
        '<input id="cmd-frame-interval" type="number" min="1" step="10" value="200"></div>';
      return;
    }
    area.innerHTML = '<div class="muted" style="font-size:12px;margin-bottom:14px">' +
      esc(type) + " 命令无需参数，下发后设备会直接执行。</div>";
  }

  function readCommandParams(type) {
    if (type !== "UPDATE_CONFIG") return null;
    var warningRaw = $("#cmd-risk-warning").value.trim();
    var criticalRaw = $("#cmd-risk-critical").value.trim();
    var intervalRaw = $("#cmd-frame-interval").value.trim();
    if (!warningRaw || !criticalRaw || !intervalRaw) {
      toast("参数不合法", "请填写全部配置项", "bad");
      return undefined;
    }
    var warning = Number(warningRaw);
    var critical = Number(criticalRaw);
    var interval = Number(intervalRaw);
    if (!isFinite(warning) || warning < 0 || warning > 1) {
      toast("参数不合法", "预警风险阈值需在 0-1 之间", "bad");
      return undefined;
    }
    if (!isFinite(critical) || critical < 0 || critical > 1) {
      toast("参数不合法", "危急风险阈值需在 0-1 之间", "bad");
      return undefined;
    }
    if (warning >= critical) {
      toast("参数不合法", "预警阈值需小于危急阈值", "bad");
      return undefined;
    }
    if (!Number.isInteger(interval) || interval < 1) {
      toast("参数不合法", "抽帧间隔需为正整数（毫秒）", "bad");
      return undefined;
    }
    return {
      risk_warning_threshold: warning,
      risk_critical_threshold: critical,
      frame_interval_ms: interval
    };
  }

  function openCommand(deviceId) {
    var device = state.devices.filter(function (d) { return d.device_id === deviceId; })[0] || {};
    var options = [
      ["PING", "PING · 连通性检测"],
      ["RESTART_INFERENCE", "RESTART_INFERENCE · 重启推理"],
      ["UPDATE_CONFIG", "UPDATE_CONFIG · 更新配置"]
    ].map(function (c) { return '<option value="' + c[0] + '">' + c[1] + "</option>"; }).join("");
    openModal(modalHead("下发设备命令") +
      '<dl class="kv"><dt>设备</dt><dd>' + esc(device.name || shortId(deviceId)) + "（" + esc(shortId(deviceId)) + "）</dd></dl>" +
      '<div class="form-row" style="margin-top:14px"><label>命令类型</label><select id="command-type">' + options + "</select></div>" +
      '<div id="command-params-area"></div>' +
      '<div id="command-status"></div>' +
      '<div class="modal-actions">' +
      '<button class="btn" data-action="close-modal">取消</button>' +
      '<button class="btn primary" data-action="command-submit" data-id="' + esc(deviceId) + '">下发</button>' +
      "</div>");
    renderCommandParams("PING");
    $("#command-type").addEventListener("change", function () { renderCommandParams(this.value); });
  }

  function submitCommand(deviceId) {
    var type = $("#command-type").value;
    var params = readCommandParams(type);
    if (params === undefined) return;
    var statusEl = $("#command-status");
    statusEl.innerHTML = '<div class="empty">下发中…</div>';
    api("/devices/" + deviceId + "/commands", { method: "POST", body: { command_type: type, parameters: params } })
      .then(function (task) {
        statusEl.innerHTML = '<div class="banner" style="margin:14px 0 0">已受理 · 命令 ' + esc(shortId(task.command_id)) +
          " · 当前状态 " + esc(task.status) + "</div>";
        pollCommand(task.command_id, 0);
      })
      .catch(function (err) {
        statusEl.innerHTML = '<div class="banner" style="margin:14px 0 0">' + esc(err.message) +
          (err.code === "DEVICE_OFFLINE" ? "（设备离线）" : "") + "</div>";
      });
  }

  function pollCommand(commandId, round) {
    if (round > 12) return;
    setTimeout(function () {
      api("/commands/" + commandId).then(function (c) {
        var el = $("#command-status");
        if (!el) return;
        el.innerHTML = '<div class="banner" style="margin:14px 0 0">命令 ' + esc(shortId(c.command_id)) +
          " · 状态 <b>" + esc(c.status) + "</b>" + (c.result ? " · 回执 " + esc(c.result) : "") + "</div>";
        if (c.status === "PENDING" || c.status === "SENT") pollCommand(commandId, round + 1);
        else if (c.status === "SUCCESS") toast("命令执行成功", "设备已回执 SUCCESS", "ok");
        else if (c.status === "FAILED" || c.status === "TIMEOUT") toast("命令未成功", "状态 " + c.status, "warn");
      }).catch(function () { /* 轮询失败保持现状 */ });
    }, 1500);
  }

  function openCommandHistory(deviceId) {
    openModal(modalHead("命令记录") + '<div class="empty">加载中…</div>', true);
    api("/devices/" + deviceId + "/commands").then(function (data) {
      var rows = data.items || [];
      var content;
      if (!rows.length) {
        content = '<div class="empty">该设备暂无命令记录</div>';
      } else {
        content = '<div class="table-wrap"><table><thead><tr><th>下发时间</th><th>类型</th><th>状态</th><th>结果</th><th>回执时间</th></tr></thead><tbody>' +
          rows.map(function (c) {
            return "<tr><td class=\"nowrap\">" + fmtMs(c.issued_at) + "</td>" +
              '<td class="mono">' + esc(c.command_type) + "</td>" +
              "<td>" + commandBadge(c.status) + "</td>" +
              '<td class="mono">' + esc(c.result || "—") + "</td>" +
              '<td class="nowrap">' + fmtMs(c.finished_at) + "</td></tr>";
          }).join("") + "</tbody></table></div>";
      }
      openModal(modalHead("命令记录 · " + shortId(deviceId)) + content, true);
    }).catch(function (err) {
      openModal(modalHead("命令记录") + '<div class="empty">' + esc(err.message) + "</div>");
    });
  }

  function commandBadge(status) {
    var map = { PENDING: "gray", SENT: "info", SUCCESS: "ok", FAILED: "bad", TIMEOUT: "warn", ROLLED_BACK: "violet" };
    return '<span class="badge ' + (map[status] || "gray") + '">' + esc(status) + "</span>";
  }

  /* ---------------- 事件绑定 ---------------- */

  document.addEventListener("click", function (e) {
    var target = e.target.closest("[data-action]");
    if (!target) return;
    // 弹层内部的普通点击（如拖动回放进度条）不应冒泡成遮罩层的关闭动作
    if (target.classList.contains("modal-overlay") && e.target.closest(".modal")) return;
    var action = target.getAttribute("data-action");

    if (action === "close-modal") { closeModal(); return; }
    if (action === "toggle-theme") { toggleTheme(); return; }
    if (action === "nav") {
      switchPage(target.getAttribute("data-page"));
      return;
    }
    if (action === "logout") { logout(); return; }
    if (action === "refresh") { reloadPage(); toast("已刷新", "数据已重新加载", "ok"); return; }
    if (action === "clear-feed") { state.feed = []; renderFeed(); return; }
    if (action === "open-notifications") { openNotificationCenter(); return; }
    if (action === "notify-open") { openNotification(target.getAttribute("data-id")); return; }
    if (action === "notify-read-all") { markAllNotificationsRead(); return; }
    if (action === "notify-save-prefs") { saveNotificationPrefs(); return; }
    if (action === "notify-resend") { resendNotification(target.getAttribute("data-id")); return; }
    if (action === "reload-devices") { loadDevices(); return; }
    if (action === "device-create") { openDeviceCreate(); return; }
    if (action === "device-live") { openLiveSetup(target.getAttribute("data-id")); return; }
    if (action === "live-start") { startLivePreview(target.getAttribute("data-id")); return; }
    if (action === "live-replay") {
      openLiveReplay(state.liveHistory[target.getAttribute("data-id")]);
      return;
    }
    if (action === "replay-live") {
      var lv = state.live;
      if (!lv || !lv.recordingUrl) return;
      openLiveReplay({
        recording_url: lv.recordingUrl,
        fps: lv.fps,
        width: lv.width,
        height: lv.height,
        device_id: lv.deviceId,
        session_id: lv.sessionId
      });
      return;
    }
    if (action === "replay-toggle") { toggleReplay(); return; }
    if (action === "live-end") {
      stopLivePreview(true);
      closeModal();
      toast("预览已结束", "实时视频会话已关闭", "ok");
      return;
    }
    if (action === "device-create-submit") { submitDeviceCreate(); return; }
    if (action === "device-detail") { openDeviceDetail(target.getAttribute("data-id")); return; }
    if (action === "device-detail-save") { submitDeviceDetail(target.getAttribute("data-id")); return; }
    if (action === "device-delete") { openDeviceDelete(target.getAttribute("data-id")); return; }
    if (action === "device-delete-confirm") { submitDeviceDelete(target.getAttribute("data-id")); return; }
    if (action === "reload-events") { loadEvents(); return; }
    if (action === "reload-alarms") { loadAlarms(); return; }
    if (action === "reload-rules") { loadAlarmRules(); return; }
    if (action === "rule-create") { openRuleCreate(); return; }
    if (action === "rule-create-submit") { submitRuleCreate(); return; }
    if (action === "rule-edit") { openRuleEdit(target.getAttribute("data-id")); return; }
    if (action === "rule-edit-submit") { submitRuleEdit(target.getAttribute("data-id")); return; }
    if (action === "rule-toggle") {
      toggleAlarmRule(target.getAttribute("data-id"), target.getAttribute("data-status"));
      return;
    }
    if (action === "reload-audit") { loadAudit(); return; }
    if (action === "reload-models") { loadModels(); return; }
    if (action === "model-create") { openModelCreate(); return; }
    if (action === "model-create-submit") { submitModelCreate(); return; }
    if (action === "model-deploy") { openModelDeploy(target.getAttribute("data-id")); return; }
    if (action === "model-deploy-submit") { submitModelDeploy(target.getAttribute("data-id")); return; }
    if (action === "model-rollback") { openModelRollback(target.getAttribute("data-id")); return; }
    if (action === "model-rollback-submit") { submitModelRollback(target.getAttribute("data-id")); return; }
    if (action === "model-history") { openModelDeployments(target.getAttribute("data-id")); return; }
    if (action === "model-history-detail") { openDeploymentDetail(target.getAttribute("data-id")); return; }
    if (action === "model-pick") { pickModelDevices(target.getAttribute("data-mode")); return; }
    if (action === "reload-apps") { loadApps(); return; }
    if (action === "app-create") { openAppCreate(); return; }
    if (action === "app-create-submit") { submitAppCreate(); return; }
    if (action === "app-publish") { openAppPublish(target.getAttribute("data-id")); return; }
    if (action === "app-publish-submit") { submitAppPublish(target.getAttribute("data-id")); return; }
    if (action === "app-withdraw") { withdrawApp(target.getAttribute("data-id")); return; }
    if (action === "app-remind") { remindApp(target.getAttribute("data-id")); return; }
    if (action === "app-version-installs") {
      openAppVersionInstalls(
        target.getAttribute("data-platform"),
        target.getAttribute("data-channel"),
        target.getAttribute("data-version")
      );
      return;
    }
    if (action === "event-detail") { openEventDetail(target.getAttribute("data-id")); return; }
    if (action === "event-playback") { openPlayback(target.getAttribute("data-id")); return; }
    if (action === "alarm-detail") { openAlarmDetail(target.getAttribute("data-id")); return; }
    if (action === "resolve-open") { openResolve(target.getAttribute("data-id")); return; }
    if (action === "resolve-submit") { submitResolve(target.getAttribute("data-id")); return; }
    if (action === "command") { openCommand(target.getAttribute("data-id")); return; }
    if (action === "command-submit") { submitCommand(target.getAttribute("data-id")); return; }
    if (action === "command-history") { openCommandHistory(target.getAttribute("data-id")); return; }

    if (action === "family-account-create") { submitFamilyAccount(); return; }
    if (action === "reload-family-accounts") { loadFamilyAccounts(); return; }
    if (action === "family-account-revoke") { revokeFamilyBinding(target.getAttribute("data-id")); return; }
    if (action === "family-account-reset") { resetFamilyPassword(target.getAttribute("data-id")); return; }
    if (action === "family-open") { openFamilyFlow(target.getAttribute("data-mode")); return; }
    if (action === "family-submit") { submitFamilyFlow(target.getAttribute("data-mode")); return; }
    if (action === "invite-submit") { submitInvite(); return; }
    if (action === "reload-applications") { loadFamilyApplications(); return; }
    if (action === "reload-users") { loadUsers(); return; }
    if (action === "user-create") { openUserCreate(); return; }
    if (action === "user-create-submit") { submitUserCreate(); return; }
    if (action === "user-edit") { openUserEdit(target.getAttribute("data-id")); return; }
    if (action === "user-edit-submit") { submitUserEdit(target.getAttribute("data-id")); return; }
    if (action === "user-toggle") { toggleUser(target.getAttribute("data-id"), target.getAttribute("data-active") === "1"); return; }
    if (action === "reload-orgs") { loadOrganizations(); return; }
    if (action === "org-create") { openOrgCreate(); return; }
    if (action === "org-create-submit") { submitOrgCreate(); return; }
    if (action === "org-edit") { openOrgEdit(target.getAttribute("data-id")); return; }
    if (action === "org-edit-submit") { submitOrgEdit(target.getAttribute("data-id")); return; }
    if (action === "reload-rooms") { loadRooms(); return; }
    if (action === "room-create") { openRoomCreate(); return; }
    if (action === "room-create-submit") { submitRoomCreate(); return; }
    if (action === "room-edit") { openRoomEdit(target.getAttribute("data-id")); return; }
    if (action === "room-edit-submit") { submitRoomEdit(target.getAttribute("data-id")); return; }
    if (action === "room-toggle") {
      toggleRoom(target.getAttribute("data-id"), target.getAttribute("data-status"));
      return;
    }
    if (action === "app-approve") { approveApplication(target.getAttribute("data-id")); return; }
    if (action === "app-reject") { rejectApplication(target.getAttribute("data-id")); return; }
    if (action === "reject-submit") { submitReject(target.getAttribute("data-id")); return; }

    if (action === "alarm") {
      var op = target.getAttribute("data-op");
      var id = target.getAttribute("data-id");
      target.disabled = true;
      api("/alarms/" + id + "/" + op, { method: "POST", body: {} })
        .then(function (a) {
          var label = { assign: "抢单成功", acknowledge: "已确认收到", in_progress: "已开始现场处理" }[op] || "操作成功";
          toast(label, "当前状态 " + (ALARM_STATUS_LABEL[a.alarm_status] || a.alarm_status), "ok");
          loadAlarms(); loadDevices();
        })
        .catch(function (err) {
          toast("操作失败", err.message + (err.code ? "（" + err.code + "）" : ""), "bad");
          loadAlarms();
        });
      return;
    }
  });

  document.addEventListener("change", function (e) {
    if (e.target.classList && e.target.classList.contains("model-device-cb")) {
      updateModelPickCount();
      return;
    }
    if (e.target.id !== "device-new-org" && e.target.id !== "device-edit-org") return;
    var roomSelect = $(e.target.id === "device-new-org" ? "#device-new-room" : "#device-edit-room");
    if (roomSelect) roomSelect.innerHTML = deviceRoomOptions(e.target.value, "");
  });

  document.addEventListener("keydown", function (e) {
    if (e.key === "Escape") closeModal();
  });

  var residentSearch = $("#resident-search");
  if (residentSearch) residentSearch.addEventListener("input", populateResidentOptions);

  $("#login-form").addEventListener("submit", function (e) {
    e.preventDefault();
    login($("#username").value.trim(), $("#password").value);
  });

  $all(".chip").forEach(function (chip) {
    chip.addEventListener("click", function () {
      var name = chip.getAttribute("data-demo");
      $("#username").value = name;
      $("#password").value = name === "admin" ? "Admin@12345" : "Demo@12345";
      $("#username").focus();
    });
  });

  /* ---------------- 启动 ---------------- */

  function boot() {
    initTheme();
    var raw = sessionStorage.getItem(SESSION_KEY);
    if (raw) {
      try {
        var saved = JSON.parse(raw);
        state.access = saved.access;
        state.refresh = saved.refresh;
        state.user = saved.user;
      } catch (e) { clearSession(); }
    }
    if (state.access && state.user) {
      showApp();
      switchPage("overview");
      connectWs();
    } else {
      showLogin();
    }
    setInterval(function () {
      if (!state.access) return;
      if ($(".modal-overlay")) return;
      if (isFamily()) {
        if (state.page === "overview") { loadBindings(); loadAlarms(); }
        else if (state.page === "alarms") loadAlarms();
        else if (state.page === "events") loadEvents();
        return;
      }
      if (state.page === "overview" || state.page === "alarms" || state.page === "devices") {
        loadDevices(); loadAlarms();
      } else if (state.page === "events") {
        loadEvents();
      }
    }, 15000);
  }

  boot();
})();
