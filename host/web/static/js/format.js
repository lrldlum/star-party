export function formatBytes(value) {
  const n = Number(value);
  if (!Number.isFinite(n) || n < 0) {
    return "0 B";
  }
  const units = ["B", "KiB", "MiB", "GiB", "TiB"];
  let size = n;
  let index = 0;
  while (size >= 1024 && index < units.length - 1) {
    size /= 1024;
    index += 1;
  }
  const digits = index === 0 ? 0 : 1;
  return `${size.toFixed(digits)} ${units[index]}`;
}

export function isManualAddress(raw) {
  if (!raw) {
    return true;
  }
  if (raw.includes("/") || raw.includes("\\") || raw.includes(" ")) {
    return false;
  }
  if (raw.startsWith("[") && raw.endsWith("]") && raw.length > 2) {
    const inner = raw.slice(1, -1);
    return inner.includes(":") && !inner.includes("[") && !inner.includes("]");
  }
  return !raw.includes(":");
}

export function formatAgo(epochSeconds, nowMs) {
  if (epochSeconds == null || epochSeconds === "") {
    return "no frames yet";
  }
  const epoch = Number(epochSeconds);
  if (!Number.isFinite(epoch)) {
    return "no frames yet";
  }
  const delta = Math.max(0, Math.round(nowMs / 1000 - epoch));
  if (delta < 5) {
    return "just now";
  }
  if (delta < 60) {
    return `${delta} s ago`;
  }
  if (delta < 3600) {
    const minutes = Math.round(delta / 60);
    return minutes === 1 ? "1 min ago" : `${minutes} min ago`;
  }
  if (delta < 86400) {
    const hours = Math.round(delta / 3600);
    return hours === 1 ? "1 h ago" : `${hours} h ago`;
  }
  const days = Math.round(delta / 86400);
  return days === 1 ? "1 d ago" : `${days} d ago`;
}

export function usedPercent(used, cap) {
  const capN = Number(cap);
  if (!Number.isFinite(capN) || capN <= 0) {
    return 0;
  }
  const usedN = Number(used);
  if (!Number.isFinite(usedN) || usedN <= 0) {
    return 0;
  }
  return Math.max(0, Math.min(100, Math.round((usedN / capN) * 100)));
}

export function memberLabel(count) {
  const n = Number(count) || 0;
  return n === 1 ? "1 member" : `${n} members`;
}

const VIA_WORDS = {
  manual: "typed address",
  hotspot: "ASIAIR hotspot",
  bonjour: "Bonjour",
  mdns: "mDNS",
  gateway: "default gateway",
  subnet: "network scan",
};

export function pulledCount(live, recovered) {
  const pulled = Number(live) || 0;
  const back = Number(recovered) || 0;
  if (back > 0 && pulled === 0) {
    return { label: "Recovered", value: String(back) };
  }
  if (back > 0) {
    return { label: "Pulled", value: `${pulled} (${back} recovered)` };
  }
  return { label: "Pulled", value: String(pulled) };
}

export function viaWords(via) {
  if (!via) {
    return "not found yet";
  }
  return VIA_WORDS[via] || String(via);
}

export function safePreviewPath(url) {
  if (typeof url !== "string" || !url.startsWith("/") || url.startsWith("//")) {
    return "";
  }
  if (url.includes("\\") || url.includes(" ")) {
    return "";
  }
  return url;
}

export function cacheBust(url, subs, nowMs) {
  const path = safePreviewPath(url);
  if (!path) {
    return "";
  }
  const join = path.includes("?") ? "&" : "?";
  return `${path}${join}_=${Number(subs) || 0}-${Number(nowMs) || 0}`;
}
