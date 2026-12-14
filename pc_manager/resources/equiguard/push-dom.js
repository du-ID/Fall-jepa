// Preserve live controls while applying authorized snapshot changes.
(() => {
  "use strict";
  const desired = new WeakMap();
  const templateAttributes = new WeakMap();
  let pointerDown = false;
  let composing = false;
  let pending = null;

  function elementKey(node) {
    if (node.nodeType !== Node.ELEMENT_NODE) return "";
    if (node.id) return "id:" + node.id;
    if (node.dataset.key) return "key:" + node.dataset.key;
    if (node.hasAttribute("data-lucide")) return "icon:" + node.dataset.lucide;
    if (node.dataset.camera) return "camera:" + node.dataset.camera;
    const action = node.dataset.action;
    if (action || node.dataset.view || node.dataset.room || node.dataset.id) {
      return JSON.stringify([
        node.localName, action || "", node.dataset.id || "", node.dataset.room || "",
        node.dataset.view || "", node.dataset.filter || "", node.getAttribute("name") || ""
      ]);
    }
    if (node.localName === "tr" || node.classList.contains("p-person")) {
      const owner = node.querySelector("[data-id],[data-room]");
      if (owner) return node.localName + ":" + (owner.dataset.id || owner.dataset.room);
    }
    return "";
  }

  function compatible(oldNode, nextNode) {
    if (oldNode.nodeType !== nextNode.nodeType) return false;
    if (oldNode.nodeType !== Node.ELEMENT_NODE) return true;
    if (oldNode.localName === "svg" && nextNode.hasAttribute("data-lucide")) {
      return oldNode.dataset.lucide === nextNode.dataset.lucide;
    }
    return oldNode.localName === nextNode.localName;
  }

  function rememberAttributes(node) {
    if (node.nodeType !== Node.ELEMENT_NODE) return;
    templateAttributes.set(node, new Map([...node.attributes].map(attribute => [attribute.name, attribute.value])));
    for (const child of node.children) rememberAttributes(child);
  }

  function updateNode(oldNode, nextNode) {
    if (oldNode.isEqualNode(nextNode)) return;
    if (oldNode.nodeType !== Node.ELEMENT_NODE) {
      oldNode.nodeValue = nextNode.nodeValue;
      return;
    }
    // Lucide replaces its <i> placeholders. Keep an already rendered matching icon.
    if (oldNode.localName === "svg" && nextNode.hasAttribute("data-lucide")) return;
    const frame = oldNode.localName === "img" && oldNode.closest("[data-camera]");
    const previousAttributes = templateAttributes.get(oldNode) ||
      new Map([...oldNode.attributes].map(attribute => [attribute.name, attribute.value]));
    for (const [name] of previousAttributes) {
      if (frame && ["src", "hidden"].includes(name)) continue;
      if (!nextNode.hasAttribute(name)) oldNode.removeAttribute(name);
    }
    for (const attribute of nextNode.attributes) {
      if (frame && ["src", "hidden"].includes(attribute.name)) continue;
      if (previousAttributes.get(attribute.name) !== attribute.value) {
        oldNode.setAttribute(attribute.name, attribute.value);
      }
    }
    templateAttributes.set(oldNode, new Map([...nextNode.attributes].map(attribute => [attribute.name, attribute.value])));
    updateChildren(oldNode, nextNode);
  }

  function updateChildren(parent, nextParent) {
    const previous = [...parent.childNodes];
    const matched = new Set();
    const keyed = new Map(previous.map(node => [elementKey(node), node]).filter(([key]) => key));
    let cursor = parent.firstChild;
    for (const next of [...nextParent.childNodes]) {
      const key = elementKey(next);
      let current = key ? keyed.get(key) : cursor;
      if (!current || matched.has(current) || elementKey(current) !== key || !compatible(current, next)) {
        current = key ? null : previous.find(node =>
          !matched.has(node) && !elementKey(node) && compatible(node, next)
        );
      }
      if (!current) {
        current = next.cloneNode(true);
        rememberAttributes(current);
        parent.insertBefore(current, cursor);
      } else {
        if (current !== cursor) parent.insertBefore(current, cursor);
        updateNode(current, next);
      }
      matched.add(current);
      cursor = current.nextSibling;
    }
    for (const node of previous) {
      const decoration = node.nodeType === Node.ELEMENT_NODE &&
        node.hasAttribute("data-push-preserve") && node.getAttribute("aria-hidden") === "true";
      if (!matched.has(node) && !decoration) node.remove();
    }
  }

  function focusKey(node) {
    if (!(node instanceof Element)) return null;
    const owner = node.parentElement?.closest("[data-key],[data-id],[data-room],[data-camera]");
    return {
      key: elementKey(node), tag: node.localName, name: node.getAttribute("name"),
      label: node.getAttribute("aria-label"), owner: owner ? elementKey(owner) : ""
    };
  }

  function findFocus(target, identity) {
    if (!identity) return null;
    return [...target.querySelectorAll("button,input,textarea,select,a,[tabindex]")].find(node => {
      if (node.disabled || node.closest("[hidden],[inert]")) return false;
      const key = focusKey(node);
      return key.key === identity.key && key.tag === identity.tag &&
        key.name === identity.name && (identity.key || key.label === identity.label) && key.owner === identity.owner;
    });
  }

  function restoreFocus(target, identity, fallback=null) {
    const replacement = findFocus(target, identity) || fallback;
    if (replacement && !replacement.disabled && !replacement.closest("[hidden],[inert]")) {
      replacement.focus({preventScroll: true});
    }
  }

  function commit(target, html) {
    if (desired.get(target) === html) return false;
    desired.set(target, html);
    const active = document.activeElement;
    const identity = target.contains(active) ? focusKey(active) : null;
    const scroll = [target, ...target.querySelectorAll("*")]
      .filter(node => node.scrollTop || node.scrollLeft)
      .map(node => [node, node.scrollTop, node.scrollLeft]);
    const template = document.createElement("template");
    template.innerHTML = html;
    updateChildren(target, template.content);
    for (const [node, top, left] of scroll) {
      if (node.isConnected) {
        node.scrollTop = top;
        node.scrollLeft = left;
      }
    }
    if (identity && !active.isConnected) {
      restoreFocus(target, identity, target.closest('[role="dialog"]')?.querySelector("button:not(:disabled)"));
    }
    return true;
  }

  function clear(target) {
    desired.delete(target);
    target.replaceChildren();
  }

  function refreshIcons(target) {
    const placeholders = [...target.querySelectorAll("i[data-lucide]")];
    if (!placeholders.length) return;
    for (const node of placeholders) node.setAttribute("data-push-icon", node.dataset.lucide);
    window.lucide.createIcons({root: target, nameAttr: "data-push-icon", attrs: {width: 16, height: 16}});
    for (const node of target.querySelectorAll("[data-push-icon]")) node.removeAttribute("data-push-icon");
  }

  function flush() {
    if (pointerDown || composing || !pending) return;
    const work = pending;
    pending = null;
    work();
  }

  function deferUpdate(work) {
    if (pointerDown || composing) pending = work;
    else {
      pending = null;
      work();
    }
  }

  document.addEventListener("pointerdown", () => { pointerDown = true; }, true);
  for (const name of ["pointerup", "pointercancel"]) {
    document.addEventListener(name, () => {
      pointerDown = false;
      // Let the click complete against the control that received pointerdown.
      setTimeout(flush, 0);
    }, true);
  }
  document.addEventListener("compositionstart", () => { composing = true; }, true);
  document.addEventListener("compositionend", () => { composing = false; setTimeout(flush, 0); }, true);
  window.addEventListener("blur", () => { pointerDown = false; composing = false; setTimeout(flush, 0); });
  const cancelUpdate = () => { pending = null; };
  window.EquiGuardDOM = {commit, clear, focusKey, restoreFocus, deferUpdate, cancelUpdate, refreshIcons};
})();
