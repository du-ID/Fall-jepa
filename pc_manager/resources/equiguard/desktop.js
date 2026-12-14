// Render the authorized Qt session inside the original 1024 × 576 reference canvas.
(() => {
  "use strict";
  const root = document.getElementById("fjn");
  const dom = window.EquiGuardDOM;
  const frame = document.getElementById("fjn-frame");
  const find = selector => root.querySelector(selector);
  const content = find("#fjn-content");
  const overlay = find("#fjn-modal-layer");
  const modal = find("#fjn-modal");
  const inbox = find("#fjn-notifications");
  const account = find("#fjn-account-menu");
  const navigation = [...root.querySelectorAll(".d-nav-item")];
  const views = Object.fromEntries(navigation.map(item => [item.dataset.view, item.getAttribute("aria-label")]));
  const resize = () => { root.style.transform = `scale(${frame.getBoundingClientRect().width / 1024})`; };
  new ResizeObserver(resize).observe(frame);
  resize();
  const initial = () => ({
    view: "overview", expanded: false, chosen: "", attention: false, page: 0,
    filters: {alerts: "all", history: "all", devices: "all"}, sorts: {}, queries: {},
    editor: null, modal: null, inboxFilter: "all", pinned: [],
    account: false, inbox: false, notice: "", theme: "light", todayOnly: false, enlarged: false
  });
  let state = initial();
  let data = null;
  let bridge;
  let restoreFocus;
  let requesting = false;
  const frames = new Map();
  const messages = new Map();
  const esc = value => String(value ?? "").replace(/[&<>"']/g, ch => (
    {"&":"&amp;", "<":"&lt;", ">":"&gt;", '"':"&quot;", "'":"&#39;"}[ch]
  ));
  const txt = (value, cls="") => `<span class="n-text ${cls}" data-tooltip="${esc(value)}">${esc(value)}</span>`;
  const ico = name => `<i class="d-icon" data-lucide="${name}" aria-hidden="true"></i>`;
  const attr = id => ` data-id="${esc(id)}"`;
  const idAttr = id => ` data-room="${esc(id)}"`;
  const button = (title, action, primary=false, extra="") =>
    `<button type="button" class="d-${primary ? "primary" : "secondary"}-button cursor-interaction" data-action="${action}" ${extra}>${title}</button>`;
  const link = (title, action, symbol="", extra="") =>
    `<button type="button" class="d-link cursor-interaction" data-action="${action}" ${extra}>${title ? `<span>${title}</span>` : ""}${symbol ? ico(symbol) : ""}</button>`;
  const go = (title, view, symbol="", room="") => link(title, "navigate", symbol, `data-view="${view}"${idAttr(room)}`);
  const tool = (name, title) => link(title, "tool", "arrow-up-right", attr(name));
  const score = item => item.score == null ? "—" : `${item.score}%`;
  const badge = record => `<span class="d-badge ${esc(record.status)}">${record.status === "high" ? ico("triangle-alert") :
    record.status === "offline" ? ico("wifi-off") : '<span class="d-dot"></span>'}${esc(record.label)}</span>`;
  const empty = (message, action="") => `<div class="d-empty">${esc(message)}${action}</div>`;
  const room = key => data.rooms.find(r => r.id === key);
  const alertById = key => data.alerts.find(item => item.alarm_id === key);
  const when = (value, dateOnly=false) => {
    if (!value) return "—";
    const date = new Date(value);
    if (!Number.isFinite(date.getTime())) return "—";
    const two = n => String(n).padStart(2, "0");
    const day = `${two(date.getMonth()+1)}-${two(date.getDate())}`;
    return dateOnly ? day : `${day} ${two(date.getHours())}:${two(date.getMinutes())}:${two(date.getSeconds())}`;
  };
  const progress = item => item.alarm_status === "NEW" ? "待接手" : item.disposition || "跟进中";
  const online = item => `<span class="p-online ${item.online ? "" : "offline"}"><span class="d-dot"></span>${item.online ? "在线" : item.status === "error" ? "故障" : "离线"}</span>`;
  const refreshIcons = () => dom.refreshIcons(root);
  const announce = message => { find("#fjn-live").textContent = message; };
  const widgets = window.EquiWidgets;
  const flash = widgets.toast;
  const searchTrigger = document.createElement("button");
  searchTrigger.type = "button";
  searchTrigger.className = "w-search-trigger cursor-interaction";
  searchTrigger.dataset.action = "search";
  searchTrigger.setAttribute("aria-label", "搜索工作台");
  searchTrigger.setAttribute("aria-keyshortcuts", "Control+k");
  searchTrigger.innerHTML = ico("search") + "<span>搜索</span><kbd>Ctrl K</kbd>";
  find(".d-top-actions").prepend(searchTrigger);
  function request(action, payload={}, done=null) {
    const session = data?.session;
    bridge.command(action, JSON.stringify({...payload, session}), response => {
      if (data?.session !== session) return;
      const result = JSON.parse(response);
      if (done) done(result);
      else if (!result.ok) flash(result.message, true);
    });
  }
  function panel(title, body, icon, footer="", cls="") {
    return `<section class="p-panel ${cls}"><header class="p-panel-head"><h2 class="p-panel-title">${ico(icon)}${title}</h2></header>
      ${body}${footer ? `<footer class="p-panel-foot">${footer}</footer>` : ""}</section>`;
  }
  const kv = rows => `<dl class="p-kvs">${rows.map(([key, value]) =>
    `<div class="p-kv"><dt>${key}</dt><dd>${value}</dd></div>`).join("")}</dl>`;
  const stat = (name, value, note) => `<div class="p-stat"><div class="p-stat-label">${name}</div>
    <div class="p-stat-value">${value}</div><div class="p-stat-note">${note}</div></div>`;
  const page = (heading, body, actions=go("返回总览", "overview", "arrow-left")) =>
    `<section class="d-wide-view" data-page="${state.view}"><div class="d-view-heading">
      <p class="d-view-caption">${heading}</p><div class="p-page-actions">${actions}</div></div>${body}</section>`;
  const saved = () => `<span class="n-saved" role="status">${ico("circle-check")}${esc(state.notice)}</span>`;
  const tabs = (key, items) => `<div class="p-tabs" role="group" data-key="filter-${key}" aria-label="筛选">
    <span class="w-marker" aria-hidden="true"></span>${items.map(([value, caption, count]) =>
    `<button type="button" class="p-tab cursor-interaction" data-action="filter-rows" data-filter="${value}" aria-pressed="${state.filters[key] === value}">${caption}<span class="p-tab-count">${count}</span></button>`).join("")}</div>`;
  function pager(count, size) {
    const pages = Math.max(1, Math.ceil(count / size));
    state.page = Math.max(0, Math.min(state.page, pages - 1));
    if (pages <= 1) return "";
    return `${link("", "previous", "chevron-left", 'aria-label="上一页"' + (state.page ? "" : " disabled"))}
      <span class="p-help">${state.page+1} / ${pages}</span>
      ${link("", "next", "chevron-right", 'aria-label="下一页"' + (state.page+1 < pages ? "" : " disabled"))}`;
  }
  function metrics() {
    const s = data.stats;
    const items = [
      ["活跃告警", s.active, "hot", s.pending ? `${s.pending} 待接手` : s.active ? "已接手" : "暂无待办"],
      ["在线设备", `${s.online}<em>/${s.total}</em>`, "online", `${s.offline} 离线`],
      ["今日预警", s.warning, "", "00:00 起"], ["今日高危", s.critical, "hot", "00:00 起"],
      ["监护对象", s.residents ?? "—", "", "当前范围"]
    ];
    const targets = ["alerts","devices","history","history","residents"];
    const symbols = ["bell-ring","radio-tower","triangle-alert","shield-alert","users"];
    return `<section class="d-metrics" aria-label="值班统计">${items.map(([title, value, cls, hint], index) =>
      `<button type="button" class="d-metric cursor-interaction" data-key="metric-${index}" data-action="metric" data-index="${index}"
        data-destination="${targets[index]}" data-tooltip="查看${title}" aria-label="${title}，${esc([s.active,s.online,s.warning,s.critical,s.residents][index])}，${hint}">
        <span class="d-metric-label">${title}${ico(symbols[index])}</span><span class="d-metric-body"><span class="d-metric-number ${cls}">${value}</span>
        <span class="d-metric-context ${index === 0 && s.pending ? "hot" : ""}">${hint}</span></span></button>`).join("")}</section>`;
  }
  function alertCards() {
    const [first, second] = data.alerts;
    const head = `<header class="d-section-head"><h2 class="d-section-title">待处置告警 <span class="d-count">${data.stats.active}</span></h2>${go("告警中心", "alerts")}</header>`;
    if (!first) return `<section class="d-section">${head}${empty("当前没有待处置告警", go("查看历史", "history", "history"))}</section>`;
    const pending = first.alarm_status === "NEW";
    const caption = pending ? "需要值班人员优先确认并跟进" : `${first.owner || "值班人员"}已接手，等待后续核验`;
    const claim = pending && data.profile.can_operate;
    return `<section class="d-section" aria-label="待处置告警">${head}<div class="d-alerts ${second ? "" : "single"}">
      <article class="d-priority ${esc(first.status)}"><div class="d-alert-top">
      ${badge({...first, label:first.label+"告警"})}<span class="d-assignment ${pending ? "" : "active"}">${ico(pending ? "clock-3" : "user-check")}${pending ? "未接手" : esc(progress(first))}</span></div>
      <div><div class="d-alert-person"><h3>${txt(first.name)}</h3>${txt(first.person)}</div>
      <p class="d-alert-caption" data-tooltip="${esc(caption)}">${esc(caption)}</p></div>
      <div class="d-alert-actions"><span class="d-time d-mono">${esc(first.time)}</span>
      ${button(ico(claim ? "user-check" : "clipboard-check") + (claim ? "接手告警" : "查看处置"), "alert", claim, attr(first.alarm_id))}</div></article>
      ${second ? `<article class="d-secondary-alert"><div><div class="d-secondary-title">${txt(second.name)}${txt(second.person, "d-secondary-name")}</div>
        <div class="d-secondary-meta"><span class="d-secondary-mark"></span><span>${esc(second.label)} · ${esc(progress(second))}</span>
        <span class="d-mono">${esc(second.time.slice(0,5))}</span></div></div>${link("查看处置", "alert", "", attr(second.alarm_id))}</article>` : ""}
      </div></section>`;
  }
  function roomTiles() {
    const rooms = data.rooms.filter(r => !state.attention || r.status !== "safe");
    const rank = r => state.pinned.includes(r.id) ? state.pinned.indexOf(r.id) : Infinity;
    rooms.sort((a,b) => rank(a) - rank(b));
    const tools = `<div class="d-room-tools">${go(data.profile.can_edit_rooms ? "编辑资料" : "住户资料", "residents", "square-pen")}
      <button class="d-room-filter cursor-interaction" data-action="filter" aria-pressed="${state.attention}">${ico("list-filter")}${state.attention ? "关注中" : "全部房间"}</button>
      <button class="d-link cursor-interaction" data-view="multi" aria-label="查看多画面">${ico("panels-top-left")}</button></div>`;
    const cards = rooms.slice(0,4).map(r => `<button class="d-room ${r.status} cursor-interaction" data-action="room"${idAttr(r.id)} aria-label="${esc([r.name,r.person,r.label,score(r)].join(" "))}">
      <span class="d-room-top"><span class="d-room-id">${ico(state.pinned.includes(r.id) ? "pin" : r.online ? "video" : "video-off")}${txt(r.name)}</span>${badge(r)}</span>
      <span class="d-room-middle"><span>${txt(r.person || "未绑定住户", "d-room-name")}<span class="d-room-signal" style="display:block">${r.score == null ? "无实时数据" : "风险评分"}</span></span>
      <span class="d-room-score d-mono">${r.score == null ? "—" : r.score+"<em>%</em>"}</span></span>
      ${r.score == null ? `<span class="d-offline-track" aria-hidden="true">${"<span></span>".repeat(14)}</span>` :
        `<span class="d-risk-track" aria-hidden="true"><span class="d-risk-fill" style="transform:scaleX(${r.score/100})"></span></span>`}</button>`).join("");
    const count = state.attention ? `${rooms.length} / ${data.rooms.length}` : rooms.length;
    return `<section class="d-section" aria-label="房间监护"><header class="d-section-head"><h2 class="d-section-title">房间监护 <span class="d-count">${count}</span></h2>${tools}</header>
      <div class="d-rooms">${cards || empty(state.attention ? "当前没有需要关注的房间" : "暂无可监看的通道", state.attention ? link("显示全部", "filter") : tool("diagnostics", "连接设备"))}</div></section>`;
  }
  function recent() {
    const events = data.events.slice(0,3);
    const cards = events.map(e => `<button class="d-event-item cursor-interaction" data-action="event"${attr(e.event_id)}>
      <span class="d-event-time d-mono" data-tooltip="${when(e.created_at)}">${esc(e.time.slice(0,5))}</span>
      <span class="d-event-main">${txt(e.name, "d-event-room")}<span class="d-event-note">${txt(e.person)}
        <span class="d-event-dot"></span><span class="d-event-status ${e.status}">${esc(e.label)}</span></span></span></button>`).join("");
    return `<section class="d-events" aria-label="最近事件"><div class="d-events-head"><h2 class="d-events-title">${ico("history")}最近事件
        <span style="color:var(--d-quiet);font-weight:400">${events.length ? when(events[0].created_at, true) : ""}</span></h2>${go("查看全部","history")}</div>
        ${events.length ? `<div class="d-event-items">${cards}</div>` : empty("暂无事件记录")}</section>`;
  }
  function overview() {
    return metrics() + `<div class="d-stage">${alertCards()}${roomTiles()}</div>` + (data.show_recent ? recent() : "");
  }

  function videoTile(r, multi=false) {
    const message = !r.online ? "设备离线" : !r.available ? "暂无可用画面" : data.demo && multi ? "演示视频" : "正在等待视频帧";
    return `<section class="p-video" data-key="stream-${esc(r.id)}"><header class="p-video-header"><span class="p-video-label">${ico("video")}<strong>${txt(r.name)}</strong>${txt(r.person)}</span>${badge(r)}
      ${!multi && r.available ? button(ico(state.enlarged ? "minimize-2" : "maximize-2"), "expand-video", false, state.enlarged ?
        'aria-label="还原画面" data-tooltip="还原画面 · Esc" aria-pressed="true"' : 'aria-label="放大画面" data-tooltip="放大画面" aria-pressed="false"') : ""}</header>
      <div class="p-video-body" data-camera="${esc(r.id)}">${ico(r.online ? "video-off" : "wifi-off")}<strong>${message}</strong>
      <p>${!r.online ? "当前无实时画面与评分" : multi && data.demo ? "打开单通道查看合成视频" : "等待通道授权或视频源"}</p>
      <img hidden alt="${esc(r.name)} 监控画面"></div>
      <footer class="p-video-footer"><span>${!r.online ? "等待设备恢复" : "风险评分 "+score(r)}</span>
      ${multi ? go("查看通道", "monitor", "arrow-right", r.id) : go("设备管理", "devices", "arrow-right", r.id)}</footer></section>`;
  }
  function monitor() {
    if (!data.rooms.length) return page("实时监控", empty("等待设备上报通道", tool("diagnostics","连接 Edge")));
    const selected = room(state.chosen) || data.rooms.find(r=>r.status === "high") || data.rooms[0];
    state.chosen = selected.id;
    if (state.locate) {
      state.page = Math.floor(data.rooms.indexOf(selected) / 4);
      state.locate = false;
    }
    const actions = pager(data.rooms.length, 4) + go("切换多画面", "multi", "panels-top-left");
    const switches = data.rooms.slice(state.page*4, state.page*4+4).map(r =>
      `<button type="button" class="cursor-interaction" data-action="select-room"${idAttr(r.id)} aria-pressed="${r.id === selected.id}">
        <span class="p-room-choice">${ico("video")}${txt(r.name)}</span><span class="p-room-choice-note">${txt(r.person)}${badge(r)}</span></button>`).join("");
    const alert = data.alerts.find(a => a.id === selected.id);
    const action = !selected.online ? go("查看离线设备","devices","arrow-right",selected.id) :
      alert ? button(ico("clipboard-list")+"查看告警","alert",false,attr(alert.alarm_id)) : go("查看住户信息","residents","arrow-right",selected.id);
    const details = `<aside class="p-panel p-monitor-details"><h2>${ico("activity")}当前监护状态</h2>
      <div><p class="p-help">风险评分</p><div class="p-monitor-score ${selected.status}">${selected.score == null ? "—" : selected.score+"<small>%</small>"}</div></div>
      ${kv([["监护对象",txt(selected.person || "未绑定")],["设备状态",online(selected)],["采样时间",when(selected.inferred_at)]])}
      <div class="p-monitor-bottom">${action}<p>${data.demo ? "本地合成演示视频" : "切换房间时释放原通道。"}</p></div></aside>`;
    if (!selected.available) state.enlarged = false;
    return page("选择监控房间，查看通道与当前状态。",
      `<div class="p-room-switch" aria-label="选择监控房间">${switches}</div><div class="p-monitor-layout ${state.enlarged ? "is-enlarged" : ""}">${videoTile(selected)}${details}</div>`, actions);
  }
  function multi() {
    const total = data.rooms.length;
    const n = data.rooms.filter(r=>r.online).length;
    const nav = pager(total,4) + go("单通道监控","monitor","monitor");
    const body = total ? `<div class="p-multi-grid">${data.rooms.slice(state.page*4,state.page*4+4).map(r=>videoTile(r,true)).join("")}</div>` :
      empty("暂无可用通道",tool("diagnostics","连接 Edge"));
    return page(`${total} 个监控通道 · ${n} 个在线 · ${total-n} 个离线`, body, nav);
  }
  function summary() {
    const s = data.stats;
    return `<div class="p-summary">${stat("活跃告警",s.active,"尚未关闭")}${stat("待接手",s.pending,"需要值班人员确认")}${stat("已分派 / 处理中",s.assigned,"等待核验与跟进")}</div>`;
  }
  const sortFields = {
    alerts: ["name","risk","created_at","disposition"],
    history: ["created_at","name","person","risk","disposition"],
    devices: ["name","person","online","inferred_at"]
  };
  const collator = new Intl.Collator("zh-CN", {numeric:true, sensitivity:"base"});
  function compareRows(a, b, field) {
    if (field === "risk") {
      const order = {high:3,warning:2,safe:1};
      return (order[a.status] || 0) - (order[b.status] || 0);
    }
    if (field === "created_at" || field === "inferred_at") return (a[field] || 0) - (b[field] || 0);
    if (field === "online") return Number(a.online) - Number(b.online);
    return collator.compare(a[field] || "", b[field] || "");
  }
  function prepareRows(items) {
    const query = (state.queries[state.view] || "").trim().toLowerCase();
    const terms = query.split(/\s+/).filter(Boolean);
    const sort = state.sorts[state.view] || [];
    const rows = items.filter(item => {
      if (!terms.length) return true;
      const line = [item.name,item.person,item.owner,item.event_id,item.alarm_id,item.device_id,item.label,item.disposition]
        .join(" ").toLowerCase();
      return terms.every(term => line.includes(term));
    });
    if (sort.length) rows.sort((a,b) => {
      for (const rule of sort) {
        const diff = compareRows(a,b,rule.field);
        if (diff) return diff * rule.direction;
      }
      return 0;
    });
    return rows;
  }
  function changeSort(field) {
    const [primary, secondary] = state.sorts[state.view] || [];
    if (primary?.field !== field) {
      state.sorts[state.view] = [{field, direction:1}, primary].filter(Boolean);
    } else {
      state.sorts[state.view] = primary.direction === 1 ? [{field, direction:-1}, secondary].filter(Boolean) : [];
    }
    render();
    const heading = content.querySelector(".w-sort[aria-pressed=true]");
    announce(heading ? heading.getAttribute("aria-label") : "已恢复原始顺序");
  }
  function table(title, columns, controls, rows, foot) {
    const sorted = state.sorts[state.view] || [];
    const fields = sortFields[state.view];
    const headings = columns.map((caption,i) => {
      const field = fields[i];
      if (!field) return `<th scope="col">${caption}</th>`;
      const position = sorted.findIndex(rule=>rule.field===field);
      const ascending = sorted[position]?.direction === 1;
      const direction = position < 0 ? "" : ascending ? "升序" : "降序";
      const indicator = position === 1 ? '<sup>2</sup>' : "";
      const status = position === 0 ? (ascending ? "ascending" : "descending") : "none";
      const hint = direction ? `${position===1?"次要排序":"主要排序"} · ${direction}` : "点击排序";
      return `<th scope="col" aria-sort="${status}"><button type="button" class="w-sort cursor-interaction" data-id="${field}" data-action="sort" aria-pressed="${position===0}"
        aria-label="${caption}，${hint}" data-tooltip="${hint}" data-rank="${position}">${caption}${ico(position < 0 ? "chevrons-up-down" : ascending ? "arrow-up" : "arrow-down")}${indicator}</button></th>`;
    }).join("");
    const query = state.queries[state.view] || "";
    const search = `<label class="w-table-query">${ico("search")}<input id="query-${state.view}" type="search" autocomplete="off" spellcheck="false"
      value="${esc(query)}" placeholder="房间、姓名或编号" aria-label="搜索${title}" aria-keyshortcuts="Control+f">${query ? "" : "<kbd>Ctrl F</kbd>"}</label>`;
    return `<section class="p-panel p-grow" data-key="list-${state.view}"><header class="p-panel-head">${controls}${search}<span class="p-help" role="status">${rows.length} 条</span></header>
      <div class="p-table-wrap"><table class="p-table" aria-label="${title}"><thead><tr>${headings}</tr></thead>
      <tbody>${rows.join("") || `<tr><td class="p-empty-row" colspan="${columns.length}">${query ? '没有匹配的记录　'+link("清空搜索","clear-query","x") : "当前筛选范围暂无记录"}</td></tr>`}</tbody></table></div>
      <footer class="p-panel-foot">${foot}</footer></section>`;
  }
  function alerts() {
    const s = data.stats;
    const filter = state.filters.alerts;
    const selected = data.alerts.filter(a=>filter === "all" || (filter === "pending") === (a.alarm_status === "NEW"));
    const controls = tabs("alerts",[["all","全部",s.active],["pending","待接手",s.pending],["assigned","跟进中",s.assigned]]);
    const rows = prepareRows(selected).map(a => {
      const claim = data.profile.can_operate && a.alarm_status === "NEW";
      return `<tr data-key="${esc(a.alarm_id)}"><td><strong>${txt(a.name)}</strong><small>${txt(a.person)}</small></td><td>${badge(a)}</td>
        <td class="d-mono" data-tooltip="${when(a.created_at)}">${esc(a.time)}</td><td>${esc(progress(a))}<small>${txt(a.owner)}</small></td>
        <td>${button(claim ? "接手告警" : "查看处置","alert",claim,attr(a.alarm_id))}</td></tr>`;
    });
    return page("集中查看当前告警，按处置进度跟进。",summary()+table("活跃告警列表",["房间 / 住户","等级","发生时间","处置状态","操作"],controls,rows,
      `<span>当前 ${rows.length} 条 · 共 ${s.active} 条活跃告警</span>${tool("alarms","全部处置记录")}`),tool("board","处置看板")+go("查看事件历史","history","history"));
  }
  function history() {
    const now = new Date().toDateString();
    const events = state.todayOnly ? data.events.filter(e=>new Date(e.created_at).toDateString() === now) : data.events;
    const selected = events.filter(e=>state.filters.history === "all" || e.status === state.filters.history);
    const controls = tabs("history",[["all","全部",events.length],["high","高危",events.filter(e=>e.status==="high").length],["warning","预警",events.filter(e=>e.status==="warning").length]])+
      button("今日","today",false,`aria-pressed="${state.todayOnly}"`);
    const rows = prepareRows(selected).map(e => `<tr data-key="${esc(e.event_id)}"><td class="d-mono p-no-wrap" data-tooltip="${when(e.created_at)}">${esc(e.time)}</td>
      <td><strong>${txt(e.name)}</strong></td><td>${txt(e.person)}</td><td>${badge(e)}</td><td>${txt(e.disposition || "历史记录")}</td>
      <td>${link("详情","event","chevron-right",attr(e.event_id))}</td></tr>`);
    return page("查看事件记录与关联告警，保留历史处置线索。",table("事件历史列表",["发生时间","房间","监护对象","等级","关联状态","操作"],controls,rows,
      `<span>显示 ${rows.length} 条 · 共 ${data.events.length} 条</span>${tool("history","搜索与复核")}`),tool("activity","交接记录")+go("当前告警","alerts","bell-ring"));
  }
  function devices() {
    const s = data.stats;
    const offline = data.rooms.find(r=>!r.online);
    const summaries = `<div class="p-summary">${stat("已接入设备",s.total,"当前账号范围")}${stat("在线设备",s.online,"已同步设备状态")}
      ${stat("离线设备",s.offline,offline ? txt(offline.name+" 需要检查") : "当前范围")}</div>`;
    const filtered = data.rooms.filter(r=>state.filters.devices === "all" || (state.filters.devices === "online") === r.online);
    const onlineCount = data.rooms.filter(r=>r.online).length;
    const controls = tabs("devices",[["all","全部通道",data.rooms.length],["online","在线",onlineCount],["offline","离线",data.rooms.length-onlineCount]]);
    const rows = prepareRows(filtered).map(r=>`<tr data-key="${esc(r.id)}"><td><strong>${txt(r.name)}</strong></td><td>${txt(r.person)}</td><td>${online(r)}</td>
      <td class="d-mono">${r.online && r.inferred_at ? when(r.inferred_at).slice(-8) : "—"}</td>
      <td>${go(r.online ? "打开监控" : "查看状态","monitor","arrow-right",r.id)}</td></tr>`);
    return page("查看通道连接状态，定位需要检查的设备。",summaries+table("设备列表",["所属房间","监护对象","设备状态","最近采样","操作"],controls,rows,
      `<span>显示 ${rows.length} 个通道</span>${tool("devices","设备详情与命令")}`),
      (data.enrollment ? tool("enrollment","跨端接入") : "") + go("设置与诊断","settings","sliders-horizontal"));
  }
  function residents() {
    const nav = pager(data.rooms.length,4)+tool("people","人员列表")+go("全部房间画面","multi","panels-top-left");
    const cards = data.rooms.slice(state.page*4,state.page*4+4).map(r =>
      `<article class="p-panel p-person"><div class="p-person-top"><span class="p-person-avatar">${esc(Array.from(r.person)[0] || "人")}</span>
        <div><h2>${txt(r.person || "未绑定住户")}</h2><p class="p-person-room">${txt(r.name)}</p></div>${badge(r)}</div>
        <div class="p-person-detail"><span>当前风险评分</span><strong>${score(r)}</strong></div>
        <div class="p-person-detail"><span>责任护理员</span>${txt(r.caregiver || "未设置")}</div>
        <div class="p-person-actions">${data.profile.can_edit_rooms ? link("编辑资料","edit-room","square-pen",idAttr(r.id)) : link("查看资料","room","",idAttr(r.id))}
          ${go("查看监控","monitor","arrow-right",r.id)}</div></article>`).join("");
    return page(state.notice ? saved() : `${data.rooms.length} 个房间 · 住户与护理资料`,
      cards ? `<div class="p-people-grid">${cards}</div>` : empty("尚无关联房间",go("设备管理","devices")),nav);
  }
  function models() {
    const current = data.models.find(item=>item.stage === "PRODUCTION") || data.models[0] || {};
    const fields = [["模型版本",txt(current.model_version || "待接入")],["数据集版本",txt(current.dataset_version || "未提供")],
      ["部署设备",esc(current.deployed_devices ?? "未提供")],["版本状态",esc(current.stage || "待接入")]];
    const details = `<div class="p-model-hero"><span class="p-model-icon">${ico("cpu")}</span><div><h2>Fall-JEPA</h2><p>跌倒预警 · 模型配置</p></div></div>
      <div class="p-model-fields">${kv(fields)}</div>`;
    const metrics = current.metrics;
    const evaluation = metrics && Object.values(metrics).some(v=>v != null) ?
      `<div class="p-panel-body">${kv([["F1",esc(metrics.f1 ?? "—")],["召回率",esc(metrics.recall ?? "—")],["平均提前量（ms）",esc(metrics.lead_time_ms ?? "—")],["每小时误报",esc(metrics.false_alarms_per_hour ?? "—")]])}</div>` :
      `<div class="p-empty">${ico("chart-no-axes-combined")}<h3>暂无模型评估记录</h3><p>由模型服务提供评估结果和部署信息。</p>${go("查看当前监控","monitor","arrow-right")}</div>`;
    return page("统一查看模型配置、版本信息与评估记录。",`<div class="p-two-col">${panel("模型信息",details,"cpu",tool("models","版本管理与部署"))}${panel("评估与发布",evaluation,"clipboard-check","评估指标以授权模型服务为准。")}</div>`);
  }
  const seconds = ms => Number.isFinite(ms) ? `${(ms/1000).toFixed(2)} 秒` : "暂无数据";
  function stats() {
    const s = data.stats;
    const bars = [["待接手",s.pending,"pending"],["已分派 / 处理中",s.assigned,""]].map(([label,value,cls]) =>
      `<div><div class="p-bar-label"><span>${label}</span><strong>${value} 条</strong></div><div class="p-bar-track ${cls}"><span style="width:${s.active ? value*100/s.active : 0}%"></span></div></div>`).join("");
    const metrics = kv([["今日预警",s.warning],["今日高危",s.critical],["平均提前预警",seconds(s.lead_time_ms)],["平均处置时长",seconds(s.resolve_time_ms)]]);
    return page("处置进度随告警状态同步更新。",summary()+`<div class="p-two-col">${panel("当前处置进度",`<div class="p-bars">${bars}</div>`,"chart-no-axes-column",tool("analytics","分析与导出"))}
      ${panel("当日指标",`<div class="p-panel-body">${metrics}</div>`,"calendar-days","统计起点：本地时间 00:00")}</div>`,
      tool("reports","报告中心")+go("进入告警中心","alerts","arrow-right"));
  }
  function settings() {
    const info = kv([["运行环境",esc(data.modeName)],["连接状态",txt(data.status)],["软件版本",data.version],["最近同步",when(data.connection.last_sync_at)],["设备在线",`${data.stats.online} / ${data.stats.total}`]]);
    const row = (label,tip,action) => `<div class="p-setting"><div><strong>${label}</strong><p>${tip}</p></div>${action}</div>`;
    const lines = row("账户资料",txt(data.profile.name),button("编辑账户","edit-account"))+
      row("侧边导航",state.expanded ? "图标与文字" : "仅图标",button(state.expanded ? "收起侧栏" : "展开侧栏","sidebar"))+
      row("减少动效",data.systemReduced ? "跟随系统 · 已减少" : "保存在当前账户下",
        `<button type="button" role="switch" class="w-motion-switch cursor-interaction" aria-label="减少动效" aria-checked="${!!data.reduceMotion}" data-action="motion" ${data.systemReduced ? "disabled" : ""}>
          <span>${data.reduceMotion ? "已开启" : "已关闭"}</span><span class="a-switch" aria-hidden="true"></span></button>`)+
      row("连接诊断",txt(data.rooms.filter(r=>!r.online).map(r=>r.name).join("、") || "查看推送和设备连接"),button("运行检查","diagnose"))+
      row("演示模式",data.demo ? "本地演示数据" : "使用实际连接",button(data.demo ? "返回真实联通" : "打开演示","demo"));
    return page(state.notice ? saved() : "管理界面偏好，查看环境信息与诊断结果。",
      `<div class="p-two-col">${panel("运行环境",`<div class="p-panel-body">${info}</div>`,"server",link("切换连接","connection-login","plug")+go("设备列表","devices","arrow-right"))}
        ${panel("界面与诊断",`<div class="p-settings-lines">${lines}</div>`,"sliders-horizontal",tool("diagnostics","连接 Edge 与更多设置"))}</div>`,
      (data.enrollment ? tool("enrollment","跨端接入") : "") + tool("help","帮助中心"));
  }

  function editorPage() {
    const edit = state.editor;
    const isRoom = edit.kind === "room";
    const item = room(edit.id);
    const field = (key, title, max, help, required=false) => {
      const id = "fjn-field-" + key;
      const value = esc(edit.draft[key]);
      const error = edit.errors[key];
      const attrs = `id="${id}" name="${key}" maxlength="${max}" aria-describedby="${id}-help" aria-invalid="${!!error}" ${required ? "required" : ""} autocomplete="off"`;
      return `<div class="n-field"><label for="${id}">${title}${required ? '<span class="n-required">*</span>' : '<span class="p-help">选填</span>'}
         <span class="w-count" aria-hidden="true"><span class="w-remaining"></span><svg width="15" height="15" viewBox="0 0 20 20"><circle cx="10" cy="10" r="8" /><circle pathLength="100" cx="10" cy="10" r="8"/></svg></span></label>
        ${key === "note" ? `<textarea ${attrs} placeholder="添加简短备注">${value}</textarea>` : `<input type="text" ${attrs} value="${value}" placeholder="${title}">`}
        <div class="w-field-foot"><p id="${id}-help" class="${error ? "n-field-error" : "n-field-help"}" data-help="${esc(help)}" ${error ? 'role="alert"' : ""}>${esc(error || help)}</p>
          ${link("还原","restore-field","rotate-ccw",attr(key)+' hidden aria-label="还原'+title+'"')}</div></div>`;
    };
    const fields = isRoom ? field("name","房间名称",24,"最多 24 个字，房间名称不能重复",true)+
      field("person","住户姓名",16,"最多 16 个字，可使用日常称呼",true)+field("caregiver","责任护理员",16,"最多 16 个字，未设置时可留空")+
      field("note","备注",80,"最多 80 个字，可选") : field("name","账户显示名称",16,"最多 16 个字，用于账户、通知和告警处置记录",true);
    const heading = isRoom ? "房间与住户资料" : "账户资料";
    const preview = isRoom ? "" : `<div class="n-account-preview"><span class="d-avatar">${esc(Array.from(data.profile.name)[0])}</span>
      <div><strong>${txt(data.profile.name)}</strong><small>${esc(data.profile.role_name)}</small></div></div>`;
    const form = `<form class="n-editor ${isRoom ? "" : "n-account-form"}" data-editor="${edit.kind}" novalidate>
      <header class="n-editor-head"><h2>${ico(isRoom ? "square-pen" : "user-round-pen")}${heading}</h2>${item ? badge(item) : "<span>本机显示资料</span>"}</header>
      ${preview}<div class="n-editor-fields">${fields}</div><footer class="n-editor-footer"><p class="w-dirty" role="status">已保存到当前工作站</p>
      <div class="n-editor-buttons">${button("取消","cancel-edit")}${button(ico("check")+"保存修改","save-edit",true, requesting ? "disabled" : "")}</div></footer></form>`;
    return page(isRoom ? "修改房间名称、住户姓名和责任护理员。" : "修改当前账户在界面中显示的姓名。",form,
      button(ico("arrow-left")+(isRoom ? "返回住户列表" : "返回设置"),"cancel-edit"));
  }
  function openEditor(kind, id) {
    const r = room(id);
    if (kind === "room" && (!r || !data.profile.can_edit_rooms)) return;
    closePanels();
    requesting = false;
    state.view = kind === "room" ? "residents" : "settings";
    state.editor = {kind, id, errors:{}, draft:kind === "room" ?
      {name:r.name, person:r.person, caregiver:r.caregiver, note:r.note} : {name:data.profile.name}};
    state.editor.original = {...state.editor.draft};
    state.notice = "";
    render();
    content.querySelector("input").focus();
  }
  function saveEditor() {
    if (requesting || !state.editor) return;
    const edit = state.editor;
    const form = content.querySelector("form");
    edit.draft = Object.fromEntries(new FormData(form));
    if (widgets.validateEditor(form, edit, data.rooms) === false) return;
    requesting = true;
    widgets.saving(form, true);
    request("save", {kind:edit.kind,id:edit.id,fields:edit.draft}, result => {
      if (edit !== state.editor) return;
      requesting = false;
      widgets.saving(form, false);
      if (result.ok) {
        if (Object.entries(edit.draft).some(([key,value]) => form.elements.namedItem(key).value !== value)) {
          edit.original = {...edit.draft};
          widgets.updateEditor(form, edit);
          flash("上次修改已保存，仍有新内容待保存。");
          return;
        }
        state.editor = null;
        state.notice = result.message;
        if (result.snapshot) data = result.snapshot;
        render();
        announce(state.notice);
      } else {
        edit.errors = result.errors || {};
        widgets.showErrors(form, edit.errors);
        widgets.updateEditor(form,edit);
        if (!Object.keys(edit.errors).length) flash(result.message,true);
      }
    });
  }
  function renderHeader() {
    const p = data.profile;
    const s = data.stats;
    const high = data.alerts.filter(a=>a.status === "high" && a.alarm_status === "NEW").length;
    find("#fjn-title").textContent = state.editor ? (state.editor.kind === "room" ? "编辑资料" : "编辑账户") : views[state.view];
    const note = find("#fjn-head-note");
    dom.commit(note, state.view === "overview" && high ? `<strong>${high} 条高危告警</strong> 待接手` :
      state.view === "overview" && s.active ? "告警跟进中" : esc(data.status));
    note.dataset.tooltip = data.status;
    const env = find(".d-environment");
    dom.commit(env, `<span class="d-dot"></span>${esc(data.environment)}${data.demo ? '<span class="d-demo">DEMO</span>' : ""}`);
    env.classList.toggle("issue",data.issue);
    env.dataset.tooltip = data.status;
    const sync = data.busy ? "正在同步" : data.issue ? "同步异常" : "最近同步";
    dom.commit(find(".d-footer-left"), `<button type="button" data-action="refresh" aria-label="刷新工作台" data-tooltip="刷新工作台" class="w-sync cursor-interaction" aria-busy="${data.busy}" ${data.busy ? "disabled" : ""}>${ico("refresh-cw")}<span>${sync}</span></button><span class="d-mono">${when(data.connection.last_sync_at)}</span>`);
    find(".d-footer-version").textContent = "守衡 · EquiGuard "+data.version;
    const reset = find('[data-action="reset"]');
    if (!reset.hasAttribute("data-armed")) reset.textContent = "重置演示";
    reset.hidden = !data.demo;
    reset.disabled = data.busy;
    widgets.count(find(".d-nav-count"),s.active);
    root.classList.toggle("d-collapsed", !state.expanded);
    const toggle = find(".d-desktop-toggle");
    toggle.setAttribute("aria-expanded", String(state.expanded));
    toggle.setAttribute("aria-label", state.expanded ? "收起侧边栏" : "展开侧边栏");
    toggle.dataset.tooltip = toggle.getAttribute("aria-label");
    dom.commit(toggle, ico(state.expanded ? "panel-left-close" : "panel-left-open"));
    navigation.forEach(node => {
      if (state.view === node.dataset.view) node.setAttribute("aria-current","page");
      else node.removeAttribute("aria-current");
      node.setAttribute("aria-controls","fjn-content");
      if (state.expanded) delete node.dataset.tooltip;
      else node.dataset.tooltip = views[node.dataset.view];
      node.dataset.tooltipPlacement = "right";
    });
    find(".d-account-name").textContent = p.name;
    find(".d-account-name").dataset.tooltip = p.name;
    find(".a-menu-info strong").textContent = p.name;
    find(".a-menu-info strong").dataset.tooltip = p.name;
    find(".d-account-role").textContent = p.role_name;
    find(".a-menu-info small").textContent = p.role_name;
    find(".a-menu-meta .d-demo").textContent = data.modeName;
    find(".d-account").setAttribute("aria-label","账户菜单："+p.name);
    root.querySelectorAll(".d-avatar").forEach(node => { node.textContent = Array.from(p.name)[0] || "人"; });
    applyTheme();
  }
  function applyTheme() {
    const dark = state.theme === "dark";
    root.dataset.theme = state.theme;
    const control = find('[data-action="theme"]');
    control.dataset.tooltip = dark ? "切换到浅色模式" : "切换到深色模式";
    control.setAttribute("aria-pressed", String(dark));
    dom.commit(control, '<span class="w-day-night" aria-hidden="true">'+ico("sun")+ico("moon")+'</span><span class="a-theme-label">深色模式</span><span class="a-switch" aria-hidden="true"></span>');
  }
  function drawers() {
    account.hidden = !state.account;
    find(".d-account").setAttribute("aria-expanded",String(state.account));
    const notifications = data.notifications;
    const count = notifications.filter(item=>!item.read).length;
    widgets.count(find("#fjn-unread"),count);
    find('[data-action="notifications"]').setAttribute("aria-label",`值班通知，${count} 条未读`);
    find('[data-action="notifications"]').setAttribute("aria-expanded",String(state.inbox));
    inbox.hidden = !state.inbox;
    if (!state.inbox) return;
    const unreadOnly = state.inboxFilter === "unread";
    const rows = notifications.filter(n=>!unreadOnly || !n.read).map(n=>`<div class="w-notice" data-key="${esc(n.alarm_id)}">
      <button class="d-notification cursor-interaction ${n.read ? "read" : ""}" data-action="read"${attr(n.alarm_id)} aria-pressed="${n.read}" aria-label="${esc(n.name)}，${n.read ? "标为未读" : "标为已读"}">
        <span class="d-dot"></span><span><span class="d-notification-title" data-tooltip="${esc(n.name+" · "+n.person)}">${esc(n.name)} · ${esc(n.person)} · ${esc(n.label)}</span>
        <small data-tooltip="${esc(n.owner)}">${esc(n.time)} · ${esc(progress(n))} · ${esc(n.owner)}</small></span></button>
      ${link("", "process","chevron-right",attr(n.alarm_id)+' aria-label="打开关联告警" data-tooltip="打开关联告警"')}</div>`).join("");
    dom.commit(inbox, `<div class="d-notification-head"><span>值班通知 <span class="d-count">${count}</span></span>
      ${link(unreadOnly ? "查看全部" : "只看未读","inbox-filter","",`aria-pressed="${unreadOnly}"`)}
      ${link("全部已读","read-all","",count ? "" : "disabled")}</div>${rows || empty(unreadOnly ? "未读通知已处理完毕" : "暂无值班通知")}`);
    refreshIcons();
  }
  function renderModal() {
    overlay.hidden = !state.modal;
    find(".d-side").inert = find(".d-main").inert = !!state.modal;
    if (!state.modal) {
      if (modal.firstChild) dom.clear(modal);
      return;
    }
    const {kind, id} = state.modal;
    const details = records => `<div class="d-details">${records.map(([name,value])=>`<div><div class="d-detail-label">${name}</div><div class="d-detail-value">${esc(value)}</div></div>`).join("")}</div>`;
    const actions = html => `<div class="d-modal-actions">${html}</div>`;
    const description = value => `<p class="d-modal-note">${esc(value)}</p>`;
    let title, body;
    if (kind === "connection") {
      title = "连接信息";
      body = details([["运行环境",data.modeName],["在线设备",`${data.stats.online} / ${data.stats.total}`],["连接状态",data.status],["最近同步",when(data.connection.last_sync_at)]])+
        actions(button("连接设置","connection-login")+button(data.demo ? "返回真实联通" : "演示模式","demo")+button("刷新数据","refresh",true));
    } else {
      const item = kind === "room" ? room(id) : kind === "alert" ? alertById(id) : data.events.find(e=>e.event_id === id);
      title = kind === "room" ? "房间详情" : kind === "alert" ? "告警处置" : "事件详情";
      if (!item) {
        body = empty("记录已更新或不再可见",link("关闭","close"));
      } else {
        body = `<div class="d-modal-room"><div><h3>${esc(item.name)}</h3><div class="d-modal-person">${esc(item.person)}</div></div>${badge(item)}</div>`;
        if (kind === "room") {
          body += details([["设备状态",item.online ? "在线" : item.label],["风险评分",score(item)],["责任护理员",item.caregiver || "未设置"],["最近采样",when(item.inferred_at)]]);
          if (item.note) body += description("备注："+item.note);
          const pinned = state.pinned.includes(id);
          body += actions(button(ico(pinned ? "pin-off" : "pin")+(pinned ? "取消置顶" : "置顶房间"), "pin",false,idAttr(id)+` aria-pressed="${pinned}"`)+
            (data.profile.can_edit_rooms ? button("编辑资料","edit-room",false,idAttr(id)) : "")+
            button(item.online ? "查看监控" : "查看离线设备","navigate",true,`data-view="${item.online ? "monitor" : "devices"}"${idAttr(id)}`));
        } else {
          body += details([["发生时间",when(item.created_at)],["当时风险评分",score(item)],["处置状态",item.disposition || "记录未提供"],["处理人",item.owner || "记录未提供"]]);
          if (kind === "event") {
            body += actions(button("关闭","close")+button("录像、曲线与复核","evidence",true,attr(item.event_id)));
          } else {
            const claim = data.profile.can_operate && item.alarm_status === "NEW";
            if (claim) body += description("确认后由当前账户接手，告警继续保持开启。");
            body += actions(button("关联事件","evidence",false,attr(item.event_id))+
              button("更多处置","process",!claim,attr(item.alarm_id))+
              (claim ? button(data.busy ? "正在提交…" : "确认接手","claim",true,attr(id)+` aria-busy="${data.busy}"`+(data.busy ? " disabled" : "")) : ""));
          }
        }
      }
    }
    const close = `<button class="d-icon-button cursor-interaction" data-action="close" aria-label="关闭详情">${ico("x")}</button>`;
    dom.commit(modal, `<header class="d-modal-head"><h2 id="fjn-modal-title">${title}</h2>${close}</header><div class="d-modal-body">${body}</div>`);
  }
  function closePanels() {
    state.inbox = state.account = false;
    state.modal = null;
    drawers();
    renderModal();
  }
  function closeModal() {
    closePanels();
    dom.restoreFocus(root, restoreFocus, find('.d-nav-item[aria-current="page"]'));
  }
  function navigate(view, id="") {
    if (!Object.hasOwn(views,view)) return;
    closePanels();
    if (state.view !== view) {
      state.enlarged = false;
      if (view !== "history") state.todayOnly = false;
    }
    state.view = view;
    state.editor = null;
    state.notice = "";
    state.page = 0;
    if (id && room(id)) {
      state.chosen = id;
      if (view === "devices") {
        state.filters.devices = room(id).online ? "all" : "offline";
        state.queries.devices = "";
      }
      if (view === "residents") state.page = Math.floor(data.rooms.indexOf(room(id))/4);
    }
    state.locate = true;
    requesting = false;
    render();
    content.querySelector(".p-table-wrap")?.scrollTo(0,0);
  }
  const pages = {overview, monitor, multi, alerts, history, devices, residents, models, stats, settings};
  let mediaKey = "";
  function syncMedia() {
    const isMulti = state.view === "multi";
    const ids = [...content.querySelectorAll("[data-camera]")].map(node => node.dataset.camera)
      .filter(id => room(id)?.available && (!isMulti || data.relay));
    const key = JSON.stringify([data.session, state.view, ids]);
    if (mediaKey !== key) {
      mediaKey = key;
      frames.clear();
      messages.clear();
      request("media",{view:state.view,ids});
    }
    for (const node of content.querySelectorAll("[data-camera]")) {
      if (!frames.has(node.dataset.camera)) displayFrame(node.dataset.camera, "");
    }
    for (const [id,frame] of frames) displayFrame(id,frame);
    for (const [id,status] of messages) displayVideoStatus(id,status);
  }
  function displayVideoStatus(id, status) {
    const target = [...content.querySelectorAll("[data-camera]")].find(node=>node.dataset.camera === id);
    if (target && status) target.querySelector("p").textContent = status;
  }
  function displayFrame(id, frame) {
    const target = [...content.querySelectorAll("[data-camera]")].find(node=>node.dataset.camera === id);
    if (!target) return;
    const image = target.querySelector("img");
    image.hidden = !frame;
    if (frame) image.src = "data:image/jpeg;base64,"+frame;
  }
  function render({keepEditor=false}={}) {
    if (!data?.signedIn) return;
    renderHeader();
    content.dataset.page = state.view;
    if (!state.editor || !keepEditor) dom.commit(content, state.editor ? editorPage() : pages[state.view]());
    drawers();
    renderModal();
    refreshIcons();
    if (state.editor) widgets.updateEditor(content.querySelector("form"), state.editor);
    syncMedia();
    window.dispatchEvent(new Event("guard:render"));
  }

  let guardTimer;
  function disarmReset() {
    clearTimeout(guardTimer);
    const reset = find('[data-action="reset"]');
    reset.removeAttribute("data-armed");
    reset.textContent = "重置演示";
    reset.dataset.tooltip = "恢复初始告警与通知，保留已存资料";
  }
  function resetDemo(target) {
    if (!data.demo || data.busy) return;
    if (target.hasAttribute("data-armed")) {
      disarmReset();
      request("reset");
      return;
    }
    target.setAttribute("data-armed","");
    target.textContent = "确认重置演示";
    target.dataset.tooltip = "再次点击确认，Esc 取消";
    announce("再次点击确认重置。四秒内未确认将自动取消。");
    guardTimer = setTimeout(disarmReset,4000);
  }
  function editQuery(value) {
    state.queries[state.view] = value;
    render();
    content.querySelector(".p-table-wrap")?.scrollTo(0,0);
  }
  function changeRoomPin(id) {
    const current = room(id);
    if (!current) return;
    const pinned = state.pinned.includes(id);
    if (pinned) state.pinned = state.pinned.filter(key=>key!==id);
    else state.pinned = [id,...state.pinned].slice(0,4);
    closePanels();
    widgets.rearrange(render);
    dom.restoreFocus(content,restoreFocus);
    flash(pinned ? "已取消房间置顶" : "已在本次值班总览置顶");
  }
  root.addEventListener("click", event => {
    if (!data?.signedIn) return;
    const target = event.target.closest("button");
    const action = target?.dataset.action;
    if (action !== "reset" && find('[data-armed]')) disarmReset();
    if (state.account && !account.contains(event.target) && action !== "account") state.account = false;
    if (state.inbox && !inbox.contains(event.target) && action !== "notifications") state.inbox = false;
    if (!target || target.disabled) { drawers(); return; }
    const id = target.dataset.id || "";
    const camera = target.dataset.room || "";
    if (target.dataset.view) return navigate(target.dataset.view, camera);
    switch (action) {
      case "search": closePanels(); request("search"); return;
      case "motion": request("motion",{reduce:!data.motionPreference}); return;
      case "metric": {
        const index = Number(target.dataset.index);
        const view = target.dataset.destination;
        state.queries[view] = "";
        state.todayOnly = view === "history";
        if (view === "history") state.filters.history = index === 2 ? "warning" : "high";
        if (view === "devices") state.filters.devices = "online";
        if (view === "alerts") state.filters.alerts = "all";
        navigate(view);
        return;
      }
      case "pin": changeRoomPin(camera); return;
      case "expand-video":
        state.enlarged = !state.enlarged;
        render();
        find('[data-action="expand-video"]')?.focus({preventScroll:true});
        return;
      case "today": state.todayOnly = !state.todayOnly; render(); return;
      case "sort": widgets.rearrange(()=>changeSort(id)); return;
      case "clear-query": {
        const input = find(".w-table-query input");
        input.value = "";
        editQuery("");
        input.focus();
        return;
      }
      case "theme":
        state.theme = state.theme === "light" ? "dark" : "light";
        applyTheme();
        request("theme",{mode:state.theme});
        refreshIcons();
        break;
      case "sidebar":
        state.expanded = !state.expanded;
        render({keepEditor:true});
        return;
      case "account":
        state.account = !state.account;
        drawers();
        if (state.account) widgets.reveal(account,"left bottom");
        break;
      case "notifications":
        state.inbox = !state.inbox;
        drawers();
        if (state.inbox) widgets.reveal(inbox,"right top");
        break;
      case "inbox-filter": state.inboxFilter = state.inboxFilter === "all" ? "unread" : "all"; break;
      case "read": case "read-all": request(action,{id}); break;
      case "logout": closePanels(); request("logout"); break;
      case "edit-account": openEditor("account",""); return;
      case "edit-room": openEditor("room",camera); return;
      case "save-edit": saveEditor(); break;
      case "restore-field": {
        if (!state.editor || !Object.hasOwn(state.editor.original,id)) return;
        const input = content.querySelector("form").elements.namedItem(id);
        input.value = state.editor.original[id];
        widgets.fieldError(input);
        widgets.updateEditor(input.form,state.editor);
        input.focus();
        break;
      }
      case "cancel-edit": state.editor = null; requesting = false; render(); return;
      case "previous": case "next": state.page += action === "next" ? 1 : -1; render(); return;
      case "select-room": state.chosen = camera; render(); return;
      case "filter": state.attention = !state.attention; widgets.rearrange(render); find('[data-action="filter"]').focus(); return;
      case "filter-rows":
        state.filters[state.view] = target.dataset.filter;
        widgets.rearrange(render);
        content.querySelector(".p-table-wrap")?.scrollTo(0,0);
        return;
      case "event": case "alert": case "room": case "connection":
        restoreFocus = dom.focusKey(target);
        state.modal = {kind:action,id:camera || id};
        renderModal(); refreshIcons();
        widgets.reveal(modal,"center");
        modal.querySelector("button")?.focus();
        break;
      case "close": closeModal(); return;
      case "claim": request("claim",{id}); break;
      case "reset": closePanels(); resetDemo(target); break;
      case "diagnose": case "refresh": case "demo": case "connection-login":
      case "process": case "tool": case "evidence":
        closePanels();
        request(action,{id});
        break;
    }
    drawers();
    if (state.account && action === "account") account.querySelector("button").focus();
  });
  root.addEventListener("input", event => {
    const input = event.target;
    if (input.matches(".w-table-query input")) {
      if (!event.isComposing) editQuery(input.value);
    } else if (state.editor && input.matches(".n-field input,.n-field textarea")) {
      if (input.getAttribute("aria-invalid")==="true") widgets.fieldError(input);
      widgets.updateEditor(input.form,state.editor);
    }
  });
  root.addEventListener("compositionend", event => {
    if (event.target.matches(".w-table-query input")) editQuery(event.target.value);
  });
  root.addEventListener("submit", event => { event.preventDefault(); saveEditor(); });
  overlay.addEventListener("click", event => { if (event.target === overlay) closeModal(); });
  root.addEventListener("keydown", event => {
    if (event.isComposing || event.keyCode === 229) return;
    if (event.key === "Enter" && state.editor && event.target.tagName === "INPUT") {
      if (event.isComposing || event.keyCode === 229) return;
      event.preventDefault(); saveEditor();
    }
    if (event.key === "Escape") {
      disarmReset();
      if (state.modal) closeModal();
      else if (state.account || state.inbox) {
        const trigger = state.account ? ".d-account" : '[data-action="notifications"]';
        closePanels(); find(trigger).focus();
      } else if (state.enlarged) { state.enlarged = false; render(); }
    }
    if (event.key === "Tab" && state.modal) {
      const buttons = [...modal.querySelectorAll("button:not(:disabled)")];
      const from = event.shiftKey ? buttons[0] : buttons.at(-1);
      if (document.activeElement === from) {
        event.preventDefault();
        (event.shiftKey ? buttons.at(-1) : buttons[0]).focus();
      }
    }
  });
  document.addEventListener("keydown",event=>{
    if (event.isComposing || !data?.signedIn || state.modal || !event.ctrlKey ||
        event.altKey || event.key.toLowerCase() !== "f") return;
    const search = content.querySelector(".w-table-query input");
    if (!search) return;
    event.preventDefault();
    closePanels();
    search.focus();
    search.select();
  });
  function applySnapshot(update) {
    const changed = data?.session !== update.session;
    if (changed) {
      dom.cancelUpdate();
      const {expanded,theme} = state;
      state = {...initial(),expanded,theme};
      requesting = false;
      frames.clear();
      mediaKey = "";
      widgets.reset();
      disarmReset();
      inbox.hidden = overlay.hidden = account.hidden = true;
      dom.clear(content);
      dom.clear(inbox);
      dom.clear(modal);
    }
    const previousUnread = changed ? null : data.notifications?.filter(item=>!item.read).length;
    data = update;
    root.style.visibility = data.signedIn ? "visible" : "hidden";
    if (!data.signedIn) return;
    root.dataset.motion = data.reduceMotion ? "reduce" : "normal";
    if (data.reduceMotion) widgets.stopMotion();
    const nextUnread = data.notifications.filter(item=>!item.read).length;
    if (previousUnread != null && nextUnread > previousUnread && !state.inbox) {
      widgets.pop(find('[data-action="notifications"] .d-icon'));
      announce(`有 ${nextUnread} 条未读通知`);
    }
    state.theme = data.theme;
    if (state.editor?.kind === "room" && !room(state.editor.id)) {
      state.editor = null;
      flash("当前权限范围已发生变化，请重新选择通道。",true);
    }
    render({keepEditor:!changed});
  }
  function receive(json) {
    const update = JSON.parse(json);
    if (data?.session !== update.session || !update.signedIn) {
      dom.cancelUpdate();
      applySnapshot(update);
    } else {
      dom.deferUpdate(() => applySnapshot(update));
    }
  }
  root.style.visibility = "hidden";
  new QWebChannel(qt.webChannelTransport, channel => {
    bridge = channel.objects.guard;
    bridge.snapshot.connect(receive);
    bridge.message.connect(flash);
    bridge.frameReady.connect((id, frame) => {
      frames.set(id,frame);
      displayFrame(id,frame);
    });
    bridge.videoStatus.connect((id, status) => {
      messages.set(id,status);
      displayVideoStatus(id,status);
    });
    bridge.route.connect((view, id)=> {
      if (data?.signedIn) { mediaKey = ""; navigate(view,id); }
    });
    bridge.ready();
  });
})();
