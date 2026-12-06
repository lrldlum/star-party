export function byId(id) {
  const node = document.getElementById(id);
  if (!node) {
    throw new Error(`Missing element ${id}`);
  }
  return node;
}

export function clear(node) {
  while (node.firstChild) {
    node.removeChild(node.firstChild);
  }
}

export function show(node, on) {
  if (!node) {
    return;
  }
  if (on) {
    node.removeAttribute("hidden");
  } else {
    node.setAttribute("hidden", "");
  }
}

export function buildMeter(el) {
  if (el.childElementCount > 0) {
    return;
  }
  for (let i = 0; i < 20; i += 1) {
    const cell = document.createElement("span");
    cell.className = "meter-off";
    el.append(cell);
  }
}

export function setMeter(el, percent) {
  buildMeter(el);
  const clamped = Math.max(0, Math.min(100, Math.round(Number(percent) || 0)));
  const filled = Math.round((clamped / 100) * el.childElementCount);
  el.setAttribute("aria-valuenow", String(clamped));
  Array.from(el.children).forEach((cell, index) => {
    cell.className = index < filled ? "meter-on" : "meter-off";
  });
}

export async function copyText(text) {
  if (!navigator.clipboard || !navigator.clipboard.writeText) {
    return false;
  }
  try {
    await navigator.clipboard.writeText(text);
    return true;
  } catch {
    return false;
  }
}

export function copyButton(text, label) {
  const button = document.createElement("button");
  button.type = "button";
  button.className = "secondary";
  button.textContent = label || "Copy";
  button.addEventListener("click", async () => {
    const ok = await copyText(text);
    button.textContent = ok ? "Copied" : "Copy failed";
    window.setTimeout(() => {
      button.textContent = label || "Copy";
    }, 2000);
  });
  return button;
}
