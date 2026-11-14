from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path

import httpx
import smbclient

from .config import load, save
from .upload import upload_bytes, upload_path
from .watch import connect_asiair, is_light_name, iter_folder, iter_share, list_shares, read_share_file, wait_until_stable


def client_from_config() -> httpx.Client:
    config = load()
    if not config.get("token") or not config.get("server"):
        sys.exit("Pair this computer first: stacktogether-bridge pair --server URL --code CODE")
    return httpx.Client(
        base_url=config["server"].rstrip("/"),
        headers={"Authorization": f"Bearer {config['token']}"},
        timeout=120,
    )


def cmd_pair(args: argparse.Namespace) -> None:
    response = httpx.post(
        args.server.rstrip("/") + "/api/pair",
        json={"code": args.code, "device_name": args.name},
        timeout=30,
    )
    if response.status_code >= 400:
        detail = response.json().get("detail", response.text)
        sys.exit(f"Pairing failed: {detail}")
    payload = response.json()
    save({"server": args.server.rstrip("/"), "token": payload["token"], "name": payload["user"]["display_name"]})
    print(f"Paired as {payload['user']['display_name']}. Token stored in ~/.config/stacktogether/bridge.json")


def _print_result(name: str, result: dict) -> None:
    if result.get("deduped"):
        print(f"  skip {name} (already uploaded)")
    else:
        print(f"  queued {name} as sub {result.get('sub_id')}")


def cmd_folder(args: argparse.Namespace) -> None:
    directory = Path(args.dir).expanduser()
    print(f"Watching {directory} (read-only). Ctrl-C to stop.")
    seen: set[str] = set()
    with client_from_config() as client:
        while True:
            for path in iter_folder(directory):
                key = str(path.resolve())
                if key in seen:
                    continue
                size = wait_until_stable(lambda path=path: path.stat().st_size)
                if size <= 0 or path.stat().st_size != size:
                    continue
                try:
                    result = upload_path(client, path)
                except Exception as exc:
                    print(f"  retry later {path.name}: {exc}")
                    continue
                seen.add(key)
                _print_result(path.name, result)
            if args.once:
                return
            time.sleep(args.interval)


def cmd_asiair(args: argparse.Namespace) -> None:
    connect_asiair(args.host, args.port)
    shares = [args.share] if args.share else list_shares(args.host, args.port)
    print(f"ASIAIR {args.host}:{args.port} shares: {', '.join(shares)}")
    print("Read-only. Nothing on the ASIAIR will be changed.")
    seen: set[str] = set()
    with client_from_config() as client:
        while True:
            for share in shares:
                for unc in iter_share(args.host, share, port=args.port):
                    if unc in seen or not is_light_name(unc):
                        continue
                    try:
                        size = wait_until_stable(lambda unc=unc: smbclient.stat(unc, port=args.port).st_size)
                        if size <= 0:
                            continue
                        data = read_share_file(unc, port=args.port)
                    except Exception as exc:
                        print(f"  could not read {unc}: {exc}")
                        continue
                    name = unc.rsplit("\\", 1)[-1]
                    try:
                        result = upload_bytes(client, name, data)
                    except Exception as exc:
                        print(f"  retry later {name}: {exc}")
                        continue
                    seen.add(unc)
                    _print_result(name, result)
            if args.once:
                _status(client)
                return
            time.sleep(args.interval)


def _status(client: httpx.Client) -> None:
    response = client.get("/api/me/subs", params={"limit": 8})
    if response.status_code >= 400:
        return
    print("Recent subs on your account:")
    for sub in response.json().get("subs", []):
        fwhm = f"{sub['fwhm_arcsec']:.2f}\"" if sub.get("fwhm_arcsec") else "-"
        target = sub.get("target_id") or "-"
        print(f"  {sub['status']:10} {sub['filename']}  target {target}  fwhm {fwhm}")


def cmd_status(_: argparse.Namespace) -> None:
    with client_from_config() as client:
        me = client.get("/api/me")
        me.raise_for_status()
        stats = me.json()["stats"]
        print(f"{me.json()['user']['display_name']}: {stats['sub_count']} subs, {stats['exposure_s']/3600:.2f} h, {stats['target_count']} fields")
        _status(client)


def main() -> None:
    parser = argparse.ArgumentParser(prog="stacktogether-bridge", description="Upload calibrated lights to StackTogether. Never writes to an ASIAIR.")
    sub = parser.add_subparsers(dest="command", required=True)
    pair = sub.add_parser("pair", help="Redeem a pairing code from the website")
    pair.add_argument("--server", required=True)
    pair.add_argument("--code", required=True)
    pair.add_argument("--name", default="bridge")
    pair.set_defaults(func=cmd_pair)
    folder = sub.add_parser("watch-folder", help="Upload new FITS from a local folder")
    folder.add_argument("--dir", required=True)
    folder.add_argument("--interval", type=float, default=2)
    folder.add_argument("--once", action="store_true")
    folder.set_defaults(func=cmd_folder)
    air = sub.add_parser("watch-asiair", help="Read new lights from an ASIAIR SMB share")
    air.add_argument("--host", required=True)
    air.add_argument("--port", type=int, default=445)
    air.add_argument("--share", default="")
    air.add_argument("--interval", type=float, default=3)
    air.add_argument("--once", action="store_true")
    air.set_defaults(func=cmd_asiair)
    status = sub.add_parser("status", help="Show what this account has uploaded")
    status.set_defaults(func=cmd_status)
    args = parser.parse_args()
    args.func(args)


if __name__ == "__main__":
    main()
