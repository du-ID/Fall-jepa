  // 首屏前恢复主题，避免深色/浅色闪烁
  (function () {
    try {
      var saved = localStorage.getItem("fj.theme");
      document.documentElement.setAttribute("data-theme", saved === "dark" ? "dark" : "light");
    } catch (e) {
      document.documentElement.setAttribute("data-theme", "light");
    }
  })();
