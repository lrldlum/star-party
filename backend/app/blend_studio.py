"""Read existing filter masters and render desktop products outside the stack's live outputs."""
from contextlib import nullcontext
from pathlib import Path

import numpy as np

from .engine import auto
from .engine.channels import BLEND_MODES, CHANNELS, NARROWBAND, blend_narrowband, combine_rgb
from .engine.outputs import write_jpeg, write_master_fits
from .engine.session import StackSession
from .engine.stretch import StretchParams, apply_stretch


class Studio(StackSession):
    """An in-memory manifest with a private output root. Never commit preview events to the stack."""

    def __init__(self, stack, member, root: Path):
        self.stack = stack
        self.member = member
        self.root = root
        self.m = dict(stack.m, events=[], palettes={}, blends={})
        if member:
            self.m["subs"] = {k: v for k, v in stack.m["subs"].items() if v["member"] == member}
            self.m["exclude_members"] = []

    def _locked(self):
        return nullcontext()

    def _channel_dir(self, channel):
        if self.member:
            return self.stack._member_dir(self.member, channel)
        return self.stack._channel_dir(channel)

    def render(self, action, b):
        have = {c for c in CHANNELS if self._has_master(c)}
        if not have:
            raise ValueError("No masters are ready yet.")
        if action == "blend":
            for step in (b, b.second):
                if step is None:
                    continue
                if step.source not in NARROWBAND or step.target not in BLEND_MODES:
                    raise ValueError("Choose Ha, OIII or SII and a target of R, G, B or L.")
                if step.source not in have:
                    raise ValueError(f"Add {step.source} subs and integrate them before blending.")
        base = next(c for c in CHANNELS if c in have)
        if action == "auto":
            result = self.auto_blend(b.target, pick=b.pick)
        elif action == "palette":
            if b.name == "SHO" and b.weights != (1, 1, 1):
                if not all(0 <= weight <= 1 for weight in b.weights):
                    raise ValueError("Channel strength must be between 0 and 100%.")
                planes = {c: self.channel_master(c) for c in ("SII", "Ha", "OIII")}
                image = auto.palette_image(planes, "SHO") * np.asarray(b.weights, np.float32)
                self.write_pair(auto.to_unit(planes["Ha"]), image, "SHO", list(planes))
                return {}
            result = self.palette(b.name, b.ha_in_green)
            base = "Ha" if "Ha" in have else "color"
        elif action == "combine" and not b.luminance:
            result = self.combine(b.weights, b.strength, b.mode)
            result["outputs"] = result["outputs"]["rgb"]
            base = "R"
        elif action == "blend" and not b.second and ("color" in have or not set("RGB") <= have):
            result = self.blend(b.target, b.strength, b.mode, b.source)
            base = result["base"]
        else:
            return self.composite(action, b, have)

        paths = result["outputs"]
        for key, name in (("fits", "master.fits"), ("preview", "preview.jpg"), ("before", "before.jpg")):
            if key in paths:
                Path(paths[key]).replace(self.root / name)
        if "before" not in paths:
            raw = self.channel_master(base)
            if action in ("combine", "blend"):
                before, _ = apply_stretch(raw, StretchParams.from_dict(self.m["stretch"]))
            else:
                before = auto.to_unit(raw)
            write_jpeg(self.root / "before.jpg", before, max_edge=1600)
        return {k: result[k] for k in ("recipe", "picked", "candidates") if k in result}

    def composite(self, action, b, have):
        # Chain the engine operators on one grid, without feeding stretched JPEGs back into a blend.
        mono = action == "combine" or "color" not in have
        if mono:
            if not set("RGB") <= have:
                raise ValueError("This combination needs R, G and B masters.")
            weights = b.weights if action == "combine" else (1, 1, 1)
            rgb = combine_rgb(*(self.channel_master(c) for c in "RGB"), weights=weights)
        else:
            rgb = self.channel_master("color")
        channels = list("RGB") if mono else ["color"]
        curve = auto.stretch_params(rgb)
        before = auto.apply_stretch(rgb, curve)
        if action == "combine":
            if not 0 <= b.strength <= 1:
                raise ValueError("Luminance strength must be between 0 and 100%.")
            channels.append("L")
            lum = auto.to_unit(self.channel_master("L"))
            image = auto.lrgb(before, (1 - b.strength) * before.mean(axis=2) + b.strength * lum)
            label = "LRGB"
        else:
            label = ""
            lum = None
            for step in [b, b.second] if b.second else [b]:
                use_l = step.target == "L" and "L" in have
                if use_l and lum is None:
                    channels.append("L")
                    lum = self.channel_master("L")
                    lum_curve = auto.stretch_params(lum)
                    before = auto.lrgb(before, auto.apply_stretch(lum, lum_curve))
                channels.append(step.source)
                plane = lum if use_l else rgb
                mixed = blend_narrowband(plane, self.channel_master(step.source), step.target,
                                         step.strength, step.mode, step.source)
                if use_l:
                    lum = mixed
                else:
                    rgb = mixed
                label += f"{step.source}>{step.target} "
            image = auto.apply_stretch(rgb, curve)
            if lum is not None:
                image = auto.lrgb(image, auto.apply_stretch(lum, lum_curve))
        self.write_pair(before, image, label, channels)
        return {}

    def write_pair(self, before, image, label, channels):
        meta = self._meta(channels[0])
        ids = {sid for channel in channels for sid in self.accepted_ids(channel)}
        meta["ncombine"] = len(ids)
        meta["exptime"] = sum((self.m["subs"][sid]["header"] or {}).get("exptime", 0) for sid in ids)
        meta["history"] = [entry for entry in meta["history"] if entry != "Linear data. No stretch applied."]
        meta["filter"] = label.strip()
        meta["history"].append(f"{label} display-stretched (0..1).")
        write_master_fits(self.root / "master.fits", image, meta=meta)
        write_jpeg(self.root / "preview.jpg", image, max_edge=1600)
        write_jpeg(self.root / "before.jpg", before, max_edge=1600)
