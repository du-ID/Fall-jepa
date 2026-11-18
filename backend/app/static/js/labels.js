(function (global) {
  "use strict";

  var ROLE_LABEL = {
    SYSTEM_ADMIN: "系统管理员",
    ORGANIZATION_ADMIN: "机构管理员",
    CARE_STAFF: "护理人员",
    FAMILY: "家属",
    VIEWER: "只读访客"
  };
  var LEVEL_LABEL = { SAFE: "安全", WARNING: "预警", CRITICAL: "危急" };
  var LEVEL_CLASS = { SAFE: "ok", WARNING: "warn", CRITICAL: "bad" };
  var ALARM_STATUS_LABEL = {
    NEW: "待处理", ASSIGNED: "已接手", ACKNOWLEDGED: "已确认",
    IN_PROGRESS: "处理中", RESOLVED: "已关闭"
  };
  var ALARM_STATUS_CLASS = {
    NEW: "bad", ASSIGNED: "warn", ACKNOWLEDGED: "info",
    IN_PROGRESS: "violet", RESOLVED: "ok"
  };
  var ALARM_ACTION_LABEL = {
    CREATED: "告警创建", ASSIGNED: "接手", ACKNOWLEDGED: "确认收到",
    IN_PROGRESS: "到场处理", RESOLVED: "关闭告警", ESCALATED: "超时升级"
  };
  var ESCALATE_ROLE_LABEL = {
    ORGANIZATION_ADMIN: "机构管理员", SYSTEM_ADMIN: "系统管理员"
  };
  var EVENT_RESULTS = [
    ["CONFIRMED_FALL", "确认跌倒"],
    ["FALSE_ALARM", "误报"],
    ["NEAR_FALL", "险些跌倒"],
    ["NO_PERSON", "无人"],
    ["DEVICE_ERROR", "设备异常"],
    ["UNKNOWN", "未知"]
  ];
  var ALARM_ACTORS = ["SYSTEM_ADMIN", "ORGANIZATION_ADMIN", "CARE_STAFF"];
  var COMMAND_ROLES = ["SYSTEM_ADMIN", "ORGANIZATION_ADMIN"];
  var AUDIT_ROLES = ["SYSTEM_ADMIN", "ORGANIZATION_ADMIN"];
  var FAMILY_ADMIN_ROLES = ["ORGANIZATION_ADMIN"];
  var USER_ADMIN_ROLES = ["SYSTEM_ADMIN", "ORGANIZATION_ADMIN"];
  var ORG_MANAGER_ROLES = ["SYSTEM_ADMIN", "ORGANIZATION_ADMIN"];
  var PUSH_ADMIN_ROLES = ["SYSTEM_ADMIN", "ORGANIZATION_ADMIN"];
  var STATUS_LABEL = { ACTIVE: "启用", INACTIVE: "停用" };
  // 开户申请状态（历史定义，实际运行时会被下方发布状态同名变量覆盖）
  var APP_APPLICATION_STATUS_LABEL = {
    PENDING: "待审核", APPROVED: "已通过", REJECTED: "已驳回", ACTIVATED: "已激活"
  };
  var APP_APPLICATION_STATUS_CLASS = {
    PENDING: "warn", APPROVED: "info", REJECTED: "bad", ACTIVATED: "ok"
  };
  var VIDEO_STATUS_LABEL = {
    PENDING_UPLOAD: "待上传", UPLOADED: "已上传", FAILED: "上传失败", DELETED: "已删除"
  };
  var LIVE_STATUS_LABEL = {
    REQUESTED: "等待设备接入", CONNECTING: "连接中", ACTIVE: "播放中",
    ENDED: "已结束", FAILED: "连接失败", TIMEOUT: "已超时"
  };
  var LIVE_STATUS_CLASS = {
    REQUESTED: "warn", CONNECTING: "info", ACTIVE: "ok", ENDED: "gray",
    FAILED: "bad", TIMEOUT: "warn"
  };
  var LIVE_VIEW_ROLES = ["SYSTEM_ADMIN", "ORGANIZATION_ADMIN", "CARE_STAFF"];
  // 画质预设必须与后端 live_session.RESOLUTIONS / FPS_PRESETS / QUALITY_PRESETS 一致
  var LIVE_RESOLUTIONS = [
    ["640x360", "360p · 640×360"],
    ["854x480", "480p · 854×480"],
    ["1280x720", "720p · 1280×720"]
  ];
  var LIVE_FPS = [5, 8, 15];
  var LIVE_QUALITY = [[50, "低"], [70, "中"], [88, "高"]];

  var DEVICE_TYPE_LABEL = { EDGE: "Edge", PC: "PC", MOBILE: "移动端", UNKNOWN: "未上报" };

  var MODEL_LIFECYCLE_LABEL = {
    CANDIDATE: "候选", CANARY: "灰度", PRODUCTION: "生产", DEPRECATED: "已下线"
  };
  var MODEL_LIFECYCLE_CLASS = {
    CANDIDATE: "gray", CANARY: "warn", PRODUCTION: "ok", DEPRECATED: "gray"
  };
  var DEPLOY_STATUS_CLASS = {
    SUCCESS: "ok", ROLLED_BACK: "ok", FAILED: "bad", TIMEOUT: "bad",
    PENDING: "gray", SENT: "warn", IN_PROGRESS: "warn"
  };
  var DEPLOY_KIND_LABEL = { DEPLOY: "发布", ROLLBACK: "回滚" };

  var NOTIFY_TYPE_LABEL = {
    ALARM_CREATED: "跌倒告警",
    ALARM_ESCALATED: "告警升级",
    DEVICE_OFFLINE: "设备离线",
    APP_UPDATE: "App 更新"
  };
  var NOTIFY_TYPES = [
    ["ALARM_CREATED", "跌倒告警"],
    ["ALARM_ESCALATED", "告警升级"],
    ["DEVICE_OFFLINE", "设备离线"],
    ["APP_UPDATE", "App 更新"]
  ];
  var NOTIFY_LEVELS = [["CRITICAL", "危急"], ["WARNING", "预警"]];
  var DELIVERY_LABEL = {
    PENDING: "待发送", ACCEPTED: "已受理", DELIVERED: "已送达",
    CLICKED: "已点击", FAILED: "发送失败", SKIPPED: "仅站内"
  };
  var DELIVERY_CLASS = {
    PENDING: "gray", ACCEPTED: "info", DELIVERED: "ok",
    CLICKED: "violet", FAILED: "bad", SKIPPED: "gray"
  };

  var APP_PLATFORM_LABEL = { ANDROID: "Android", IOS: "iOS", HARMONYOS: "HarmonyOS" };
  // 移动端 App 发布状态
  var APP_STATUS_LABEL = { PUBLISHED: "已发布", DRAFT: "待发布", WITHDRAWN: "已下线" };
  var APP_STATUS_CLASS = { PUBLISHED: "ok", DRAFT: "gray", WITHDRAWN: "warn" };

  var PAGE_META = {
    overview: ["总览", "设备风险与告警态势"],
    devices: ["设备", "设备在线状态、风险与命令下发"],
    events: ["事件", "风险事件记录"],
    alarms: ["告警", "告警处置时间线与状态机"],
    audit: ["审计日志", "登录、处置、越权拒绝的完整留痕"],
    family: ["家属管理", "为住户创建家属账号并维护绑定关系"],
    users: ["用户管理", "本机构员工账号、角色与启停状态"],
    orgs: ["组织与房间", "机构主数据与房间台账（住户档案的房间来源）"],
    rules: ["告警规则", "触发条件、重复抑制与超时升级策略"],
    models: ["模型", "模型注册、灰度发布、回滚与 OTA 进度"],
    apps: ["移动端 App", "版本发布、强制更新与安装覆盖率"]
  };

  global.FJ_LABELS = {
    ROLE_LABEL: ROLE_LABEL,
    LEVEL_LABEL: LEVEL_LABEL,
    LEVEL_CLASS: LEVEL_CLASS,
    ALARM_STATUS_LABEL: ALARM_STATUS_LABEL,
    ALARM_STATUS_CLASS: ALARM_STATUS_CLASS,
    ALARM_ACTION_LABEL: ALARM_ACTION_LABEL,
    ESCALATE_ROLE_LABEL: ESCALATE_ROLE_LABEL,
    EVENT_RESULTS: EVENT_RESULTS,
    ALARM_ACTORS: ALARM_ACTORS,
    COMMAND_ROLES: COMMAND_ROLES,
    AUDIT_ROLES: AUDIT_ROLES,
    FAMILY_ADMIN_ROLES: FAMILY_ADMIN_ROLES,
    USER_ADMIN_ROLES: USER_ADMIN_ROLES,
    ORG_MANAGER_ROLES: ORG_MANAGER_ROLES,
    PUSH_ADMIN_ROLES: PUSH_ADMIN_ROLES,
    STATUS_LABEL: STATUS_LABEL,
    APP_APPLICATION_STATUS_LABEL: APP_APPLICATION_STATUS_LABEL,
    APP_APPLICATION_STATUS_CLASS: APP_APPLICATION_STATUS_CLASS,
    VIDEO_STATUS_LABEL: VIDEO_STATUS_LABEL,
    LIVE_STATUS_LABEL: LIVE_STATUS_LABEL,
    LIVE_STATUS_CLASS: LIVE_STATUS_CLASS,
    LIVE_VIEW_ROLES: LIVE_VIEW_ROLES,
    LIVE_RESOLUTIONS: LIVE_RESOLUTIONS,
    LIVE_FPS: LIVE_FPS,
    LIVE_QUALITY: LIVE_QUALITY,
    DEVICE_TYPE_LABEL: DEVICE_TYPE_LABEL,
    MODEL_LIFECYCLE_LABEL: MODEL_LIFECYCLE_LABEL,
    MODEL_LIFECYCLE_CLASS: MODEL_LIFECYCLE_CLASS,
    DEPLOY_STATUS_CLASS: DEPLOY_STATUS_CLASS,
    DEPLOY_KIND_LABEL: DEPLOY_KIND_LABEL,
    NOTIFY_TYPE_LABEL: NOTIFY_TYPE_LABEL,
    NOTIFY_TYPES: NOTIFY_TYPES,
    NOTIFY_LEVELS: NOTIFY_LEVELS,
    DELIVERY_LABEL: DELIVERY_LABEL,
    DELIVERY_CLASS: DELIVERY_CLASS,
    APP_PLATFORM_LABEL: APP_PLATFORM_LABEL,
    APP_STATUS_LABEL: APP_STATUS_LABEL,
    APP_STATUS_CLASS: APP_STATUS_CLASS,
    PAGE_META: PAGE_META
  };
})(typeof window === "undefined" ? {} : window);