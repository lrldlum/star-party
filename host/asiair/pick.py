"""Choose the active ASIAIR share (DESIGN.md section 7 item 3)."""

from __future__ import annotations

from host.asiair.names import ASIAIR_SHARES, LIGHT_ROOTS, is_light_path
from host.asiair.share import ReadOnlyShare, walk_files


def _light_mtimes(share: ReadOnlyShare, roots: list[str] | None = None) -> list[int]:
    found: list[int] = []
    seen: set[str] = set()
    for root in (roots if roots else LIGHT_ROOTS):
        try:
            st = share.stat(root or "")
        except FileNotFoundError:
            continue
        if not st.is_dir:
            try:
                share.scandir(root)
            except FileNotFoundError:
                continue
        for item in walk_files(share, root):
            if item.path in seen or not is_light_path(item.path):
                continue
            seen.add(item.path)
            found.append(item.mtime_ns)
    return found


def pick_active_share(available: dict[str, ReadOnlyShare], light_roots: list[str] | None = None) -> str:
    """eMMC unless it has no lights and Udisk does; if both have lights, the newer one."""
    emmc = "EMMC Images" if "EMMC Images" in available else None
    udisk = "Udisk Images" if "Udisk Images" in available else None
    if emmc and udisk:
        emmc_times = _light_mtimes(available[emmc], light_roots)
        udisk_times = _light_mtimes(available[udisk], light_roots)
        if not emmc_times and udisk_times:
            return udisk
        if emmc_times and udisk_times and max(udisk_times) > max(emmc_times):
            return udisk
        return emmc
    if emmc:
        return emmc
    if udisk:
        return udisk
    for name in ASIAIR_SHARES:
        if name in available:
            return name
    return next(iter(available))
