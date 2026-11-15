(function (global) {
  "use strict";

  function $(sel, root) { return (root || document).querySelector(sel); }
  function $all(sel, root) { return Array.prototype.slice.call((root || document).querySelectorAll(sel)); }

  function esc(value) {
    if (value === null || value === undefined || value === "") return "—";
    return String(value).replace(/[&<>"']/g, function (c) {
      return { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c];
    });
  }

  // 表单 value 不能用 esc：esc 会把空串渲染成占位符「—」
  function escAttr(value) {
    if (value === null || value === undefined) return "";
    return String(value).replace(/[&<>"']/g, function (c) {
      return { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c];
    });
  }

  function shortId(id) {
    if (!id) return "—";
    return String(id).slice(0, 8);
  }

  function fmtMs(ms) {
    if (!ms) return "—";
    return new Date(ms).toLocaleString("zh-CN", { hour12: false });
  }

  function fmtDuration(ms) {
    if (typeof ms !== "number" || ms < 0) return "—";
    var seconds = Math.floor(ms / 1000);
    if (seconds < 60) return seconds + " 秒";
    var minutes = Math.floor(seconds / 60);
    if (minutes < 60) return minutes + " 分钟";
    return Math.floor(minutes / 60) + " 小时 " + (minutes % 60) + " 分钟";
  }

  function fmtIso(iso) {
    if (!iso) return "—";
    var d = new Date(iso);
    if (isNaN(d.getTime())) return iso;
    return d.toLocaleString("zh-CN", { hour12: false });
  }

  function ago(iso) {
    if (!iso) return "—";
    var t = new Date(iso).getTime();
    if (isNaN(t)) return "—";
    var diff = Date.now() - t;
    if (diff < 0) diff = 0;
    var s = Math.floor(diff / 1000);
    if (s < 60) return s + " 秒前";
    var m = Math.floor(s / 60);
    if (m < 60) return m + " 分钟前";
    var h = Math.floor(m / 60);
    if (h < 24) return h + " 小时前";
    return Math.floor(h / 24) + " 天前";
  }

  function fmtSec(seconds) {
    seconds = Number(seconds);
    if (!isFinite(seconds)) return "—";
    if (seconds <= 0) return "0 秒";
    if (seconds < 60) return seconds + " 秒";
    var minutes = Math.floor(seconds / 60);
    if (minutes < 60) return minutes + " 分钟";
    var hours = Math.floor(minutes / 60);
    return hours + " 小时" + (minutes % 60 ? " " + (minutes % 60) + " 分" : "");
  }

  function fmtBytes(bytes) {
    var n = Number(bytes);
    if (!isFinite(n) || n <= 0) return "—";
    if (n < 1024) return n + " B";
    var kb = n / 1024;
    if (kb < 1024) return kb.toFixed(1) + " KB";
    var mb = kb / 1024;
    if (mb < 1024) return mb.toFixed(1) + " MB";
    return (mb / 1024).toFixed(2) + " GB";
  }

  function escInput(value) {
    return String(value === null || value === undefined ? "" : value).replace(/[&<>"']/g, function (c) {
      return { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c];
    });
  }

  function toast(title, message, kind) {
    var root = $("#toast-root");
    var el = document.createElement("div");
    el.className = "toast " + (kind || "");
    el.innerHTML = "<b>" + esc(title) + "</b><span>" + esc(message) + "</span>";
    root.appendChild(el);
    setTimeout(function () {
      el.style.opacity = "0";
      el.style.transform = "translateY(8px)";
      el.style.transition = ".25s";
      setTimeout(function () { el.remove(); }, 260);
    }, 4200);
  }

  global.FJ_UTILS = {
    $: $,
    $all: $all,
    esc: esc,
    escAttr: escAttr,
    shortId: shortId,
    fmtMs: fmtMs,
    fmtDuration: fmtDuration,
    fmtIso: fmtIso,
    ago: ago,
    fmtSec: fmtSec,
    fmtBytes: fmtBytes,
    escInput: escInput,
    toast: toast
  };
})(typeof window === "undefined" ? {} : window);