/* Delay pointer hints until the user slows down. Keyboard hints are immediate. */
(function () {
  'use strict';
  const app = document.getElementById('fjn');
  if (!app) return;
  const tooltip = document.createElement('div');
  tooltip.id = 'reference-tooltip';
  tooltip.setAttribute('role', 'tooltip');
  tooltip.hidden = true;
  document.body.appendChild(tooltip);
  let active = null;
  let pending = null;
  let showTimer = 0;
  let warmUntil = 0;
  let lastPoint = null;

  function hide() {
    clearTimeout(showTimer);
    pending = null;
    if (active) {
      warmUntil = performance.now() + 500;
      const ids = (active.getAttribute('aria-describedby') || '').split(/\s+/).filter(id => id && id !== tooltip.id);
      if (ids.length) active.setAttribute('aria-describedby', ids.join(' '));
      else active.removeAttribute('aria-describedby');
    }
    active = null;
    tooltip.hidden = true;
  }

  function show(trigger, keyboard=false) {
    if (!trigger || !app.contains(trigger) || !trigger.dataset.tooltip) return;
    const warm = performance.now() < warmUntil || !!active;
    const before = {left:parseFloat(tooltip.style.left), top:parseFloat(tooltip.style.top)};
    hide();
    active = trigger;
    tooltip.textContent = trigger.dataset.tooltip;
    const colors = getComputedStyle(app);
    tooltip.style.background = colors.getPropertyValue('--d-surface');
    tooltip.style.color = colors.getPropertyValue('--d-text');
    tooltip.style.borderColor = colors.getPropertyValue('--d-border');
    tooltip.hidden = false;
    const r = trigger.getBoundingClientRect();
    const t = tooltip.getBoundingClientRect();
    const placement = trigger.dataset.tooltipPlacement || 'top';
    let left = r.left + (r.width - t.width) / 2;
    let top = r.top - t.height - 7;
    if (placement === 'right') { left = r.right + 7; top = r.top + (r.height - t.height) / 2; }
    if (placement === 'left') { left = r.left - t.width - 7; top = r.top + (r.height - t.height) / 2; }
    if (placement === 'bottom' || top < 8) top = r.bottom + 7;
    tooltip.style.left = Math.max(8, Math.min(left, innerWidth - t.width - 8)) + 'px';
    tooltip.style.top = Math.max(8, Math.min(top, innerHeight - t.height - 8)) + 'px';
    const motion = !keyboard && !window.EquiWidgets?.skipMotion();
    for (const animation of tooltip.getAnimations()) animation.cancel();
    const dx = before.left - parseFloat(tooltip.style.left);
    const dy = before.top - parseFloat(tooltip.style.top);
    if (motion && warm && Math.hypot(dx,dy) < 150) {
      window.EquiWidgets.animate(tooltip, [{transform:`translate(${dx}px,${dy}px)`},{transform:"none"}],150);
    } else if (motion) {
      window.EquiWidgets.animate(tooltip, [{opacity:0,transform:"translateY(3px)"},{opacity:1,transform:"none"}],140);
    }
    const ids = new Set((trigger.getAttribute('aria-describedby') || '').split(/\s+/).filter(Boolean));
    ids.add(tooltip.id);
    trigger.setAttribute('aria-describedby', Array.from(ids).join(' '));
  }

  function schedule(target) {
    clearTimeout(showTimer);
    pending = target;
    showTimer = setTimeout(() => { if (pending === target && target.matches(":hover")) show(target); }, 180);
  }

  app.addEventListener('pointerover', event => {
    if (event.pointerType !== "mouse" || event.buttons) return;
    const target = event.target.closest('[data-tooltip]');
    if (!target || active === target || pending === target) return;
    if (performance.now() < warmUntil || active) show(target);
    else schedule(target);
  });
  app.addEventListener("pointermove", event => {
    if (!pending) return;
    if (!lastPoint || Math.hypot(event.clientX-lastPoint.x,event.clientY-lastPoint.y) > 4) {
      lastPoint = {x:event.clientX, y:event.clientY};
      schedule(pending);
    }
  }, {passive:true});
  app.addEventListener('pointerout', event => {
    const trigger = active || pending;
    if (trigger && !trigger.contains(event.relatedTarget)) hide();
  });
  app.addEventListener('focusin', event => {
    if (event.target.matches(":focus-visible")) show(event.target.closest('[data-tooltip]'), true);
  });
  app.addEventListener('focusout', hide);
  app.addEventListener('pointerdown', hide);
  app.addEventListener('keydown', event => { if (event.key === 'Escape') hide(); });
  addEventListener('resize', hide);
  addEventListener('scroll', hide, true);
  new MutationObserver(() => {
    if (active && (!active.isConnected || active.closest("[hidden],[inert]") || !active.dataset.tooltip ||
      app.style.visibility === "hidden")) hide();
  }).observe(app, {childList:true,subtree:true,attributes:true,attributeFilter:["hidden","inert","data-tooltip","style"]});
})();
