"""Persist the additive part of each personal master for live party stacking."""

from __future__ import annotations

import hashlib
import json
import os
import tempfile
from collections.abc import Callable
from pathlib import Path

import numpy as np

from .background import subtract_spatial_background
from .outputs import publish_tmp
from .party_accumulator import PartyAccumulator
from .personal_masters import PersonalMasterSub, add_weighted_sub
from .preempt import check as preempt_check


class PartyStack:
    """One filter and resolution of the party stack, backed by rebuildable caches."""

    def __init__(self, cache: Path, channel: str, resolution: str):
        self.cache = cache
        self.channel = channel
        self.prefix = f"party-v1-{resolution}-{channel}-"

    def _path(self, member: str) -> Path:
        key = hashlib.sha256(member.encode()).hexdigest()
        return self.cache / f"{self.prefix}{key}.npy"

    def prune(self, members: set[str]) -> None:
        """Remove cached contributions that are no longer in the group."""
        keep = {self._path(member) for member in members}
        for path in self.cache.glob(f"{self.prefix}*.npy"):
            if path not in keep:
                path.unlink(missing_ok=True)

    def _contribution(
        self, member: str, inputs: list[tuple[str, int, float]],
        load: Callable[[str], np.ndarray],
        rig_for: Callable[[str], str],
    ) -> np.ndarray:
        path = self._path(member)
        try:
            saved = np.load(path, mmap_mode="r", allow_pickle=False)
            previous = json.loads(str(saved["inputs"].item()))
            if (not isinstance(previous, list) or saved["S"].shape != saved["W"].shape
                    or saved["S"].dtype != np.float32 or saved["W"].dtype != np.float32):
                raise ValueError("invalid party contribution")
        except (OSError, EOFError, ValueError, KeyError, IndexError):
            saved, previous = None, []

        current = [list(entry) for entry in inputs]
        if saved is not None and previous == current:
            return saved

        append = saved is not None and previous == current[:len(previous)]
        pending = inputs[len(previous):] if append else inputs
        shape = load(pending[0][0]).shape
        signature = json.dumps(current, separators=(",", ":"))
        dtype = np.dtype([("inputs", f"U{len(signature)}"), ("S", "f4", shape), ("W", "f4", shape)])
        scratch = self.cache.parent / "tmp"
        scratch.mkdir(exist_ok=True)
        fd, name = tempfile.mkstemp(dir=scratch, prefix="party-", suffix=".tmp")
        os.close(fd)
        tmp = Path(name)
        try:
            state = np.lib.format.open_memmap(tmp, mode="w+", dtype=dtype, shape=())
            try:
                state["inputs"] = signature
                if append:
                    state["S"] = saved["S"]
                    state["W"] = saved["W"]
                else:
                    state["S"].fill(0)
                    state["W"].fill(0)
                del saved  # release the old mapping before replacing it on Windows
                for sid, _, weight in pending:
                    preempt_check()
                    frame, model = subtract_spatial_background(load(sid))
                    del model
                    sub = PersonalMasterSub(member, rig_for(sid), self.channel, frame, weight)
                    add_weighted_sub(state["S"], state["W"], sub)
                state.flush()
            finally:
                del state
            publish_tmp(tmp, path)
        finally:
            tmp.unlink(missing_ok=True)
        return np.load(path, mmap_mode="r", allow_pickle=False)

    def update(
        self, members: dict[str, list[tuple[str, int, float]]],
        load: Callable[[str], np.ndarray], rig_for: Callable[[str], str], *, render: bool = True,
    ) -> tuple[np.ndarray, int] | None:
        self.prune(set(members))
        accumulator = self.accumulate(members, load, rig_for, render=render)
        if accumulator is None:
            return None
        return accumulator.master(self.channel), int(accumulator.coverage(self.channel).max())

    def accumulate(
        self, members: dict[str, list[tuple[str, int, float]]],
        load: Callable[[str], np.ndarray], rig_for: Callable[[str], str], *, render: bool = True,
    ) -> PartyAccumulator | None:
        """Load or refresh the specified contributions without pruning other groups."""
        accumulator = None
        for member, inputs in members.items():
            preempt_check()
            state = self._contribution(member, inputs, load, rig_for)
            if render:
                sums, weights = state["S"], state["W"]
                if accumulator is None:
                    accumulator = PartyAccumulator(sums.shape)
                accumulator.replace(member, self.channel, sums, weights, copy=False)
        return accumulator
