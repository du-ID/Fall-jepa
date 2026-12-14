// EquiGuard's input feedback and motion run locally, only while controls need it.
(() => {
  "use strict";
  const root = document.getElementById("fjn");
  const reduced = matchMedia("(prefers-reduced-motion: reduce)");
  const canHover = matchMedia("(hover: hover) and (pointer: fine)");
  const easeOut = "cubic-bezier(.23, 1, .32, 1)";
  const activeMotion = new Map();
  let keyboard = false;

  function skipMotion() {
    return reduced.matches || keyboard || document.hidden || root.dataset.motion === "reduce";
  }
  function animate(element, frames, duration=180) {
    if (!element || skipMotion()) return;
    activeMotion.get(element)?.cancel();
    const animation = element.animate(frames, {duration, easing:easeOut});
    activeMotion.set(element, animation);
    const release = () => {
      if (activeMotion.get(element) === animation) activeMotion.delete(element);
    };
    animation.onfinish = animation.oncancel = release;
  }
  function pop(element) {
    animate(element, [{transform:"scale(.91)",opacity:.65},{transform:"scale(1.045)",offset:.64},{transform:"none",opacity:1}]);
  }

  const stack = document.createElement("aside");
  stack.className = "w-toasts";
  stack.setAttribute("aria-label","操作反馈");
  root.appendChild(stack);
  const timers = new Map();
  function dismiss(item) {
    clearTimeout(timers.get(item));
    timers.delete(item);
    item.remove();
  }
  function toast(text, error=false) {
    if (!text) return;
    const existing = [...stack.children].find(node=>node.firstElementChild.textContent === text);
    const item = existing || document.createElement("div");
    if (!existing) {
      item.className = "w-toast";
      const message = document.createElement("span");
      message.textContent = text;
      const close = document.createElement("button");
      close.type = "button";
      close.textContent = "×";
      close.setAttribute("aria-label", "关闭这条提示");
      close.onclick = event => { event.stopPropagation(); dismiss(item); };
      item.append(message,close);
      stack.prepend(item);
      animate(item,[{opacity:0,transform:"translateY(8px) scale(.98)"},{opacity:1,transform:"none"}],200);
      if (stack.children.length > 3) dismiss(stack.lastElementChild);
    }
    item.classList.toggle("is-error", !!error);
    item.setAttribute("role",error ? "alert" : "status");
    const pause = () => clearTimeout(timers.get(item));
    const resume = () => {
      pause();
      if (!item.matches(":hover, :focus-within")) timers.set(item, setTimeout(()=>dismiss(item),error ? 6500 : 3000));
    };
    item.onpointerenter = pause;
    item.onpointerleave = resume;
    closeFocus(item, pause, resume);
    resume();
  }
  function closeFocus(item, pause, resume) {
    const close = item.querySelector("button");
    close.onfocus = pause;
    close.onblur = () => {
      if (item.isConnected) setTimeout(resume,0);
    };
  }

  // A critically damped follower, with an analytic solution for any elapsed time.
  // Retargeting changes the destination without throwing away current velocity.
  const rails = new Map();
  let tick = 0;
  function step(now) {
    tick = 0;
    for (const [mark, m] of rails) {
      if (!mark.isConnected || !mark.getClientRects().length) {
        rails.delete(mark);
        continue;
      }
      const dt = Math.max(0, now - m.time) / 1000;
      m.time = now;
      const speed = 30;
      const distance = m.x - m.target;
      const impulse = m.v + speed * distance;
      const decay = Math.exp(-speed * dt);
      m.x = m.target + (distance + impulse * dt) * decay;
      m.v = (m.v - speed * impulse * dt) * decay;
      if (skipMotion() || (Math.abs(m.x - m.target) < .12 && Math.abs(m.v) < 2)) {
        m.x = m.target;
        rails.delete(mark);
      }
      mark.style.transform = `translateX(${m.x}px)`;
    }
    if (rails.size) tick = requestAnimationFrame(step);
  }
  function positionTabs() {
    for (const mark of root.querySelectorAll(".w-marker")) {
      const target = mark.parentElement.querySelector('[aria-pressed="true"]');
      if (!target || !mark.getClientRects().length) continue;
      const left = target.offsetLeft;
      const previous = mark.dataset.position;
      mark.style.width = target.offsetWidth + "px";
      if (previous === String(left)) continue;
      mark.dataset.position = left;
      if (previous == null || skipMotion()) {
        rails.delete(mark);
        mark.style.transform = `translateX(${left}px)`;
      } else {
        const current = rails.get(mark) || {x:Number(previous),v:0,time:performance.now()};
        current.target = left;
        rails.set(mark,current);
        if (!tick) tick = requestAnimationFrame(step);
      }
    }
  }
  function stopMotion() {
    for (const animation of activeMotion.values()) animation.finish();
    activeMotion.clear();
    for (const [mark,m] of rails) mark.style.transform = `translateX(${m.target}px)`;
    rails.clear();
    cancelAnimationFrame(tick);
    tick = 0;
  }
  function reset() {
    for (const item of [...stack.children]) dismiss(item);
    stopMotion();
    hideHints();
  }
  function updateEditor(form, edit) {
    if (!form) return;
    let changed = false;
    for (const input of form.querySelectorAll("input,textarea")) {
      const remaining = input.maxLength - input.value.length;
      const meter = input.closest(".n-field").querySelector(".w-count");
      meter.querySelector("circle:last-child").style.strokeDashoffset = 100 * remaining / input.maxLength;
      meter.querySelector(".w-remaining").textContent = `${input.value.length}/${input.maxLength}`;
      meter.dataset.level = remaining <= 0 ? "full" : remaining < 5 ? "near" : "";
      const dirty = input.value !== edit.original[input.name];
      const field = input.closest(".n-field");
      field.classList.toggle("w-changed",dirty);
      field.querySelector('[data-action="restore-field"]').hidden = !dirty;
      changed ||= dirty;
    }
    const note = form.querySelector(".w-dirty");
    note.classList.toggle("dirty", changed);
    const message = form.getAttribute("aria-busy") === "true" ? "正在保存…" :
      changed ? "有未保存的修改" : "显示资料仅保存在当前工作站";
    if (note.textContent !== message) note.textContent = message;
  }
  function fieldError(input, message="") {
    const help = input.closest(".n-field").querySelector("[data-help]");
    input.setAttribute("aria-invalid", String(!!message));
    help.textContent = message || help.dataset.help;
    help.className = message ? "n-field-error" : "n-field-help";
    if (message) help.setAttribute("role","alert");
    else help.removeAttribute("role");
  }
  function showErrors(form, errors) {
    for (const field of form.querySelectorAll("input,textarea")) fieldError(field,errors[field.name]);
    const invalid = form.querySelector('[aria-invalid="true"]');
    if (invalid) {
      invalid.focus();
      animate(invalid, [{transform:"translateX(-3px)"},{transform:"translateX(3px)"},{transform:"none"}],160);
    }
  }
  function validateEditor(form, edit, rooms) {
    const errors = {};
    const normalized = value => value.normalize("NFKC").trim().replace(/\s+/g," ").toLowerCase();
    if (!edit.draft.name.trim()) errors.name = edit.kind === "room" ? "请填写房间名称" : "请填写账户显示名称";
    if (edit.kind === "room") {
      if (!edit.draft.person.trim()) errors.person = "请填写住户姓名";
      if (!errors.name && rooms.some(r=>r.id !== edit.id && normalized(r.name) === normalized(edit.draft.name))) {
        errors.name = "该房间名称已被使用，请换一个名称";
      }
    }
    showErrors(form,errors);
    return !Object.keys(errors).length;
  }
  function saving(form, busy) {
    const submit = form.querySelector('[data-action="save-edit"]');
    submit.disabled = busy;
    submit.setAttribute("aria-busy",String(busy));
    form.setAttribute("aria-busy",String(busy));
    if (busy) form.querySelector(".w-dirty").textContent = "正在保存…";
  }

  // Animate only user-initiated layout changes. Unsolicited room updates stay still.
  function rearrange(work) {
    if (skipMotion()) { work(); return; }
    const nodes = root.querySelectorAll("tbody tr[data-key], .d-room[data-room]");
    const start = new Map([...nodes].map(node=>[node, node.getBoundingClientRect()]));
    work();
    const scale = root.getBoundingClientRect().width / root.offsetWidth;
    for (const [item, rect] of start) {
      if (!item.isConnected) continue;
      const next = item.getBoundingClientRect();
      const x = (rect.left - next.left)/scale;
      const y = (rect.top - next.top)/scale;
      if (Math.abs(x) + Math.abs(y) < 1) continue;
      animate(item, [{transform:`translate(${x}px,${y}px)`}, {transform:"none"}],220);
    }
  }
  function reveal(element, origin) {
    if (element.hidden) return;
    element.style.transformOrigin = origin;
    animate(element,[{transform:"scale(.97) translateY(3px)",opacity:0},{transform:"none",opacity:1}],190);
  }

  function count(element, value) {
    const text = String(value || "");
    if (element.textContent === text) return;
    element.textContent = text;
    if (text) pop(element);
  }

  let hints;
  const nav = [...root.querySelectorAll(".d-nav-item")];
  nav.forEach((item,index) => {
    const digit = (index+1)%10;
    item.setAttribute("aria-keyshortcuts", `Alt+${digit}`);
    item.dataset.keycap = digit;
  });
  function hideHints() {
    clearTimeout(hints);
    root.classList.remove("show-keys");
  }
  window.addEventListener("blur",hideHints);
  document.addEventListener("keyup",event => { if (event.key === "Alt") hideHints(); });
  document.addEventListener("keydown", event => {
    if (event.isComposing || event.ctrlKey || event.metaKey || event.shiftKey) return;
    if (event.key === "Escape") hideHints();
    if (root.querySelector(".n-editor") || !root.querySelector(".d-modal-layer").hidden) return;
    if (event.target.closest?.("input, textarea")) return;
    if (event.key === "Alt" && !event.repeat) {
      hints = setTimeout(()=>root.classList.add("show-keys"),340);
    } else if (event.altKey && /^\d$/.test(event.key)) {
      event.preventDefault();
      hideHints();
      const link = nav[(Number(event.key)+9)%10];
      link.click();
      link.focus({preventScroll:true});
    }
  });
  root.addEventListener("keydown", event => {
    if (event.isComposing) return;
    const group = event.target.closest(".p-tabs, thead, .p-room-switch, .d-nav");
    if (!group) return;
    const vertical = group.classList.contains("d-nav");
    const direction = vertical ? ["ArrowUp","ArrowDown"] : ["ArrowLeft","ArrowRight"];
    if (!direction.includes(event.key) && !["Home","End"].includes(event.key)) return;
    const controls = [...group.querySelectorAll("button:not(:disabled)")];
    const index = controls.indexOf(event.target.closest("button"));
    if (index < 0) return;
    event.preventDefault();
    const next = event.key==="Home" ? 0 : event.key==="End" ? controls.length-1 :
      (index + (event.key===direction[0] ? -1 : 1) + controls.length)%controls.length;
    controls[next].focus();
    if (group.classList.contains("p-tabs")) controls[next].click();
  });

  window.EquiWidgets = {
    toast, reset, animate, pop, positionTabs, skipMotion, stopMotion, rearrange, count, reveal,
    updateEditor, fieldError, showErrors, validateEditor, saving
  };
  window.addEventListener("guard:render", positionTabs);
  document.addEventListener("visibilitychange", () => { if (document.hidden) stopMotion(); });
  reduced.addEventListener("change", stopMotion);
  root.addEventListener("pointerdown", () => { keyboard = false; root.classList.remove("w-keyboard"); }, true);
  document.addEventListener("keydown", () => { keyboard = true; root.classList.add("w-keyboard"); stopMotion(); }, true);
  if (canHover.matches) root.addEventListener("pointermove", () => {
    if (keyboard) { keyboard = false; root.classList.remove("w-keyboard"); }
  }, {passive:true});
})();
