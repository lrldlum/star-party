"""Host application core: API, storage, auth, invites, config.

``LocalIngest`` is loaded on first use so ``python -m host.core.run`` can reject
a busy port before importing the engine.
"""

__all__ = ["LocalIngest"]


def __getattr__(name: str):
    if name == "LocalIngest":
        from host.core.ingest import LocalIngest
        return LocalIngest
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
