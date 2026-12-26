"""Desktop listener uses a stable port per variant so localStorage survives restarts."""

import socket

from host.core import run


def test_preferred_ports_differ_for_test_and_prod(monkeypatch):
    monkeypatch.delenv("STARPARTY_DESKTOP_PORT", raising=False)
    monkeypatch.setenv("STARPARTY_DESKTOP_VARIANT", "test")
    assert run.desktop_preferred_port() == run.DESKTOP_PORT_TEST
    monkeypatch.setenv("STARPARTY_DESKTOP_VARIANT", "prod")
    assert run.desktop_preferred_port() == run.DESKTOP_PORT_PROD
    assert run.DESKTOP_PORT_TEST != run.DESKTOP_PORT_PROD
    monkeypatch.delenv("STARPARTY_DESKTOP_VARIANT")
    monkeypatch.setenv("STARPARTY_USER_DATA", "C:\\Users\\x\\AppData\\Local\\StarPartyTestData")
    assert run.desktop_preferred_port() == run.DESKTOP_PORT_TEST


def test_desktop_listener_is_stable_and_falls_back_when_busy(monkeypatch):
    monkeypatch.setenv("STARPARTY_DESKTOP", "1")
    monkeypatch.delenv("STARPARTY_DESKTOP_PORT", raising=False)
    monkeypatch.setenv("STARPARTY_DESKTOP_VARIANT", "test")
    a = run.open_desktop_listener()
    try:
        port_a = a.getsockname()[1]
        assert port_a == run.DESKTOP_PORT_TEST
        b = run.open_desktop_listener()  # preferred busy: ephemeral fallback, no crash
        try:
            assert b.getsockname()[1] != port_a
        finally:
            b.close()
    finally:
        a.close()
    c = run.open_desktop_listener()
    try:
        assert c.getsockname()[1] == run.DESKTOP_PORT_TEST
    finally:
        c.close()
    assert socket  # imported for clarity
