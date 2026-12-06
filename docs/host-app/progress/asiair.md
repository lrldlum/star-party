# ASIAIR (host.asiair)

## Goal
Read-only ASIAIR discovery, share pick, watch, pull and reconnect: `host.asiair.create_source` (DESIGN.md 3.4, 3.8-3.10, section 7). No writes to the share.

## Tried
- Ported the phone discovery order, name/header identification, partial-file rule, sha256 dedupe, resume-after-drop and the read-size tuner onto `smbprotocol`/`smbclient` (guest, `require_signing=False`, NTLM). Not the phone's own NTLM stack.
- `smbclient.stat`'s compound query resets impacket's `SimpleSMBServer` (`struct.error: unpack requires a buffer of 2 bytes`) and drops the connection. Size and mtime come from the directory listing instead. `stat` on the facade is still there; it lists the parent. Samba's `scripts/asiair_sim.py` was not started here (it needs sudo and loopback aliases). The same calls are covered by the in-process fake and by `scripts/smb_write_sim.py`.
- Empty `password=""` is dropped by `smbclient.get_smb_tree` (`password or config`). Logon goes through `register_session(..., password="")` so the empty guest password is the one that is sent. `require_secure_negotiate` is off because a guest session has no signing key.

## Known
- Tests, 2026-11-29: `python3 -m pytest host/asiair/tests -q -p no:cacheprovider` → 45 passed, 1 skipped. The skip is the phone's public `M13_blue_0001.fits` sample, which is not in this checkout.
- CI `pytest host backend` failed collection because `test_pipeline.py` exists in both trees. The ASIAIR file is `test_asiair_pipeline.py`.
- 52,188,480-byte synthetic light (6248×4176, 16-bit, one 2,880-byte header):
  - in-process share, drop after 2 MiB: peak 3,211,109 bytes, 0.13 s, reads of at most 1,048,576 bytes (53 reads), sha256 delivered once, spool empty afterwards
  - through `qa/throttle_proxy.py` at 40 MB/s in front of `scripts/smb_write_sim.py`: peak 10,290,944 bytes, 2.29 s, share tree hash unchanged
- Read-only proof: a scanner flags `smbclient.remove` / `open_file(mode="wb")`; the package tree is clean; a monkeypatched `smbclient` raises on any other call; the impacket command log has no WRITE, SET_INFO, LOCK, FLUSH, delete-on-close, or non-`FILE_OPEN` create. Guest logon is `register_session` only.
- Rebased onto `host-app-alpha` `6035c2f` (network PR #8). `host/tests/test_stubs.py` expects the real ASIAIR source and the real `NetworkManager` (port 9, bind `127.0.0.1`). `HOST_STUBS=1` still returns both stubs. Nothing of ours remains under `host/platform/tests`.
- Not ported: `sendToAsiair.ts` (writes; forbidden), the phone upload queue (uploader owns `FrameSink`), `v5Sync.unit.test.ts` (party viewer, not the pull engine), NTLM/MD4 vectors (smbprotocol does that).

- `host/asiair/tests` is a package. Core's `host/tests/test_conftest_packages.py` (PR #9) is the guard; the ASIAIR copy is gone.
- The rebase onto network did not change the pull path. Full `pytest host backend` failed because `frames_pulled` was incremented after `sink.accept` returned, and the baseline was written only when that older file was visited. Directory order can deliver the new light first. The count is now visible inside `accept`, and the baseline test waits until the old name is stored.
- Q-03: a copied Autorun/Plan tree is not an automatic ASIAIR. mDNS/Bonjour names that contain asiair, and the hotspot gateway 10.0.0.1, rank first. A host whose hostname or NetBIOS name is not an ASIAIR name is recorded as "possible ASIAIR, confirm" and is not pulled unless `manual_host` selects it. `test_q03_a_nas_with_a_copied_tree_is_not_auto_picked`.
- QA bridge findings are in `138504d` and locked by `host/asiair/tests/test_qa_findings.py`: BR-2 shared read (`share_access='rwd'`), BR-6 three polls 2.0 s apart plus block size and header size, BR-5 cache reset and backoff, BR-3 Autorun/Plan or an asiair mDNS name, BR-4 Udisk Images and re-list on reconnect, BR-7 header first, BR-1 `require_secure_negotiate=False`, F-01 port precedence, BR-8 resume from the spool offset. The share stays read-only.

- NEW-9: after the host is verified, every exported ASIAIR share is kept (an empty USB stick included) and the active share is picked again on every scan. `test_a_light_that_lands_on_usb_after_connect_is_pulled`.
- NEW-13: a guest-login miss after a restart is reported as "It is unreachable." while reconnecting, not "SMB login failed". `test_a_restart_login_failure_is_reported_as_unreachable`.
- NEW-14: a plain exception from the sink rolls `frames_pulled` back, so the retry is not counted twice. `test_frames_pulled_matches_frames_accepted_after_a_sink_crash`.

## Next
- Real ASIAIR guest SMB on Justin's TUF and M1 (Local Network permission, hotspot `10.0.0.1` and a LAN address). This VM has no ASIAIR.
- QA can run `scripts/asiair_sim.py` (real smbd on `10.0.0.1` / `127.0.0.23`, decoy `127.0.0.22`). The fake transport covers that layout here.

## Never-touch
Live server, `deploy/`, `mobile/`, `backend/` edits, `host/core`, `host/uploader`, `host/network`, `host/web`, `host/platform`, `bridge/` edits, the sim scripts (reference only). No share writes, no secrets.
