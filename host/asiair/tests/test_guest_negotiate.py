"""Guest SMB has no signing key, so secure negotiate is an explicit option.

Setting the flag on one ClientConfig instance does not reach the next connection.
These failed while login only assigned the flag on a throwaway instance.
"""

from __future__ import annotations

from host.asiair import smb_io


def test_guest_login_option_disables_secure_negotiate_for_the_session(monkeypatch):
    seen: dict = {}

    class ClientConfig:
        require_secure_negotiate = True

    class Client:
        def register_session(self, *args, **kwargs):
            seen["option"] = kwargs.get("require_secure_negotiate")
            seen["during"] = ClientConfig().require_secure_negotiate
            seen["signing"] = kwargs.get("require_signing")
            seen["password"] = kwargs.get("password")

    client = Client()
    client.ClientConfig = ClientConfig
    monkeypatch.setattr(smb_io, "smbclient", client)
    options = smb_io.guest_login_options()
    assert options["require_secure_negotiate"] is False
    assert options["require_signing"] is False
    assert options["password"] == ""
    assert options["username"] == "guest"
    session = smb_io.SmbSession("10.0.0.1", 445)
    session._login()
    assert seen["option"] is False
    assert seen["during"] is False
    assert seen["signing"] is False
    assert seen["password"] == ""
    assert ClientConfig().require_secure_negotiate is True
