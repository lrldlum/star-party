import { deleteJson, fetchQr, getJson, postJson } from "./api.js";
import { byId, clear, copyButton, show } from "./dom.js";

const blobs = [];

export function bindInvites() {
  byId("invite-form").addEventListener("submit", (event) => {
    event.preventDefault();
    createInvite();
  });
}

export async function refreshInvites() {
  const body = await getJson("/host/api/invites");
  renderList(Array.isArray(body.invites) ? body.invites : []);
}

export function clearInviteSecrets() {
  const box = byId("invite-reveal");
  clear(box);
  show(box, false);
  while (blobs.length) {
    URL.revokeObjectURL(blobs.pop());
  }
}

async function createInvite() {
  const err = byId("invite-error");
  const label = byId("invite-label").value.trim();
  const ttl = Number(byId("invite-ttl").value);
  const uses = Number(byId("invite-uses").value);
  if (!Number.isInteger(ttl) || ttl < 5 || ttl > 10080) {
    err.textContent = "Expiry must be between 5 and 10080 minutes.";
    return;
  }
  if (!Number.isInteger(uses) || uses < 1 || uses > 100) {
    err.textContent = "Max uses must be between 1 and 100.";
    return;
  }
  err.textContent = "";
  const button = byId("invite-create");
  button.disabled = true;
  try {
    const created = await postJson("/host/api/invites", {
      label,
      ttl_minutes: ttl,
      max_uses: uses,
    });
    reveal(created);
    await refreshInvites();
  } catch (error) {
    err.textContent = error.message;
  } finally {
    button.disabled = false;
  }
}

function reveal(created) {
  clearInviteSecrets();
  const box = byId("invite-reveal");
  show(box, true);
  const note = document.createElement("p");
  note.className = "note";
  note.textContent = "This is the only time you can see this invite token. It will not be shown again.";
  const tokenLine = document.createElement("p");
  const tokenLabel = document.createElement("span");
  tokenLabel.textContent = "Invite token: ";
  const token = document.createElement("code");
  token.id = "reveal-token-value";
  token.textContent = created.token ? String(created.token) : "";
  tokenLine.append(tokenLabel, token);
  box.append(note, tokenLine);

  const links = document.createElement("div");
  links.id = "reveal-links";
  const pairs = [
    ["LAN link", created.links && created.links.lan],
    ["Tunnel link", created.links && created.links.tunnel],
  ];
  let any = false;
  pairs.forEach(([name, url]) => {
    if (!url) {
      return;
    }
    any = true;
    links.append(linkBlock(name, String(url)));
  });
  if (!any) {
    const missing = document.createElement("p");
    missing.textContent = "Turn on LAN sharing or the tunnel to get a link. The token above is the only copy.";
    links.append(missing);
  }
  box.append(links);
}

function linkBlock(name, url) {
  const block = document.createElement("div");
  block.className = "link-block";
  const heading = document.createElement("p");
  heading.className = "link-name";
  heading.textContent = name;
  const text = document.createElement("p");
  text.className = "link-text";
  text.textContent = url;
  const img = document.createElement("img");
  img.className = "qr";
  img.alt = `QR code for the ${name}`;
  img.width = 180;
  img.height = 180;
  block.append(heading, text, copyButton(url, "Copy"), img);
    fetchQr(url)
    .then((blob) => {
      if (!img.isConnected) {
        return;
      }
      const objectUrl = URL.createObjectURL(blob);
      blobs.push(objectUrl);
      img.src = objectUrl;
    })
    .catch((error) => {
      const fail = document.createElement("p");
      fail.textContent = error.message;
      block.append(fail);
    });
  return block;
}

let listStamp = "";

function friendlyExpiry(iso) {
  const when = new Date(iso);
  if (Number.isNaN(when.getTime())) return String(iso);
  const clock = new Intl.DateTimeFormat(undefined, { hour: "numeric", minute: "2-digit" }).format(when);
  const left = when.getTime() - Date.now();
  if (left <= 0) return `ended ${clock}`;
  const hours = Math.floor(left / 3600000);
  const mins = Math.floor((left % 3600000) / 60000);
  return `until ${clock} · ${hours} h ${mins} m left`;
}

function resetRevoke(button, label) {
  button.dataset.confirm = "";
  button.textContent = "Revoke";
  button.classList.remove("danger-fill");
  button.setAttribute("aria-label", `Revoke invite ${label}`);
  const cancel = button.parentElement && button.parentElement.querySelector(".revoke-cancel");
  if (cancel) cancel.remove();
}

function confirmRevoke(id, button, label) {
  if (button.dataset.confirm !== "1") {
    button.dataset.confirm = "1";
    const again = window.matchMedia("(pointer: coarse)").matches ? "Tap again to revoke" : "Click again to revoke";
    button.textContent = again;
    button.classList.add("danger-fill");
    button.setAttribute("aria-label", `${again} invite ${label}`);
    const cancel = document.createElement("button");
    cancel.type = "button";
    cancel.className = "secondary revoke-cancel";
    cancel.textContent = "Cancel";
    cancel.setAttribute("aria-label", `Cancel revoke invite ${label}`);
    cancel.addEventListener("click", () => resetRevoke(button, label));
    button.after(cancel);
    window.setTimeout(() => {
      if (button.dataset.confirm === "1") resetRevoke(button, label);
    }, 5000);
    return;
  }
  revoke(id, button, label);
}

function showUndo(id, label) {
  const toast = byId("invite-undo");
  if (!toast) return;
  clear(toast);
  const text = document.createElement("span");
  text.textContent = `Invite revoked (${label}). `;
  const undo = document.createElement("button");
  undo.type = "button";
  undo.className = "secondary";
  undo.textContent = "Undo";
  undo.setAttribute("aria-label", `Undo revoke invite ${label}`);
  undo.addEventListener("click", () => restoreInvite(id, undo));
  toast.append(text, undo);
  show(toast, true);
  const stamp = String(Date.now());
  toast.dataset.stamp = stamp;
  window.setTimeout(() => {
    if (toast.dataset.stamp === stamp) {
      clear(toast);
      show(toast, false);
    }
  }, 10000);
}

async function restoreInvite(id, button) {
  button.disabled = true;
  try {
    await postJson(`/host/api/invites/${encodeURIComponent(id)}/restore`);
    const toast = byId("invite-undo");
    clear(toast);
    show(toast, false);
    listStamp = "";
    await refreshInvites();
  } catch (error) {
    byId("invite-error").textContent = error.message;
    button.disabled = false;
  }
}

function refreshExpiry() {
  document.querySelectorAll(".invite-expiry").forEach((node) => {
    if (node.dataset.expires) node.textContent = ` · ${friendlyExpiry(node.dataset.expires)}`;
  });
}

function renderList(invites) {
  const stamp = JSON.stringify(invites);
  if (stamp === listStamp) {
    refreshExpiry();
    return;
  }
  listStamp = stamp;
  const list = byId("invite-list");
  clear(list);
  const revoked = invites.filter((invite) => invite.state === "revoked");
  const expired = invites.filter((invite) => invite.state && invite.state !== "active" && invite.state !== "revoked");
  const active = invites.filter((invite) => !invite.state || invite.state === "active");
  if (!active.length && !revoked.length && !expired.length) {
    const item = document.createElement("li");
    item.textContent = "No invites yet.";
    list.append(item);
    return;
  }
  active.forEach((invite) => {
    const item = document.createElement("li");
    const text = document.createElement("p");
    const label = invite.label ? String(invite.label) : "Untitled";
    const state = invite.state ? String(invite.state) : "unknown";
    const uses = Number(invite.uses) || 0;
    const maxUses = Number(invite.max_uses) || 0;
    const expires = invite.expires_at ? friendlyExpiry(invite.expires_at) : "";
    text.textContent = `${label} · ${state} · uses ${uses} of ${maxUses}`;
    if (expires) {
      const when = document.createElement("span");
      when.className = "invite-expiry";
      when.dataset.expires = String(invite.expires_at);
      when.textContent = ` · ${expires}`;
      text.append(when);
    }
    item.append(text);
    if (state === "active" && invite.id) {
      const button = document.createElement("button");
      button.type = "button";
      button.className = "danger";
      button.textContent = "Revoke";
      button.setAttribute("aria-label", `Revoke invite ${label}`);
      button.addEventListener("click", () => confirmRevoke(String(invite.id), button, label));
      item.append(button);
    }
    list.append(item);
  });
  appendToggle(list, "revoked", revoked);
  appendToggle(list, "expired", expired);
}

function appendToggle(list, kind, rows) {
  if (!rows.length) return;
  const item = document.createElement("li");
  const button = document.createElement("button");
  button.type = "button";
  button.className = "secondary";
  button.textContent = `Show ${kind} (${rows.length})`;
  const extra = document.createElement("ul");
  extra.hidden = true;
  rows.forEach((invite) => {
    const row = document.createElement("li");
    const label = invite.label ? String(invite.label) : "Untitled";
    row.textContent = `${label} · ${invite.state}`;
    extra.append(row);
  });
  button.setAttribute("aria-expanded", "false");
  button.addEventListener("click", () => {
    extra.hidden = !extra.hidden;
    const open = !extra.hidden;
    button.setAttribute("aria-expanded", open ? "true" : "false");
    button.textContent = `${open ? "Hide" : "Show"} ${kind} (${rows.length})`;
  });
  item.append(button, extra);
  list.append(item);
}

async function revoke(id, button, label) {
  button.disabled = true;
  try {
    await deleteJson(`/host/api/invites/${encodeURIComponent(id)}`);
    byId("invite-error").textContent = "";
    listStamp = "";
    await refreshInvites();
    showUndo(id, label);
  } catch (error) {
    byId("invite-error").textContent = error.message;
    button.disabled = false;
  }
}

export function resetInviteList() {
  listStamp = "";
}
