"""Phase 2 screens in the phase-1 shell.

Party settings opens from the party switcher, not a sidebar item.
The vote page is the Vote item. Framing lock is the Tonight screen.
Components use plain class names so a later mockup pass can restyle them.
"""

from __future__ import annotations

import html
from datetime import datetime, timedelta, timezone

from .dashboard_page import _NAV, _css, _ic
from .party_access import (
    DEFAULT_MAX_RIGS,
    DEFAULT_MAX_SPECTATORS,
    NEAR_TARGET_ARCMIN,
    ON_TARGET_ARCMIN,
    VOTE_WIN_ORDER,
    offset_band,
)
from .party_score import score_candidate

_CSS = """
.p2{display:flex;flex-direction:column;gap:12px;min-height:0}
.p2h{display:flex;align-items:flex-end;gap:12px}
.p2h .sp{flex:1}
.p2h h1{font-size:28px;line-height:32px;font-weight:750;letter-spacing:-.02em}
.hostag{font-size:10px;font-weight:800;letter-spacing:.08em;color:var(--pri);border:1px solid var(--pri-line);background:var(--pri-bg);border-radius:7px;padding:3px 6px}
.grid2{display:grid;grid-template-columns:1.15fr .85fr;gap:12px}
.card{background:var(--glass);border:1px solid var(--hair);border-radius:16px;padding:14px 14px 12px;box-shadow:var(--hl)}
.card h3{font-size:11px;letter-spacing:.1em;text-transform:uppercase;color:var(--ink3);font-weight:750;margin-bottom:10px;display:flex;align-items:center;gap:8px}
.opts{display:grid;grid-template-columns:repeat(3,1fr);gap:8px}
.opt{border:1px solid var(--line);background:rgba(8,16,26,.45);border-radius:14px;padding:10px;text-align:left;color:var(--ink2);min-height:92px}
.opt.on{border-color:var(--pri-line);background:var(--pri-bg);color:var(--ink)}
.opt b{display:block;color:var(--ink);font-size:14px;margin:4px 0 2px}
.opt span{font-size:12px;line-height:16px;color:var(--ink3)}
.step{display:flex;align-items:center;gap:8px}
.step b{font-size:22px;min-width:28px;text-align:center}
.step button{width:28px;height:28px;border-radius:14px;border:1px solid var(--line2);background:var(--surf3);color:var(--ink)}
.bar{height:6px;border-radius:4px;background:var(--track);overflow:hidden;margin-top:6px}
.bar i{display:block;height:100%;background:var(--pri)}
.bar.ok i{background:var(--acc)}
.rowline{display:flex;align-items:center;gap:8px;padding:8px 0;border-top:1px solid var(--line)}
.rowline:first-of-type{border-top:0}
.tog{width:36px;height:22px;border-radius:11px;background:var(--acc);position:relative;flex:none}
.tog.off{background:var(--surf3);border:1px solid var(--line2)}
.tog u{position:absolute;top:3px;right:3px;width:16px;height:16px;border-radius:8px;background:#fff}
.tog.off u{right:auto;left:3px;background:var(--ink3)}
.seg{display:flex;gap:8px}
.seg button{flex:1;height:42px;border-radius:12px;border:1px solid var(--line);background:transparent;color:var(--ink2);font-weight:700}
.seg button.on{border-color:var(--pri-line);color:var(--pri);background:var(--pri-bg)}
.req{display:flex;align-items:center;gap:10px;padding:8px 0}
.av{width:28px;height:28px;border-radius:14px;background:var(--surf3);display:grid;place-items:center;font-size:11px;font-weight:800;flex:none}
.chip{font-size:11px;font-weight:700;border-radius:8px;padding:2px 6px;border:1px solid var(--line2);color:var(--ink2)}
.btn{height:36px;border-radius:18px;padding:0 14px;font-weight:750;border:1px solid transparent}
.btn.p{background:var(--pri);color:var(--pri-ink)}
.btn.g{background:transparent;border-color:var(--line2);color:var(--ink2)}
.btn.bad{background:transparent;border-color:var(--err-line);color:var(--err)}
.matrix{width:100%;border-collapse:collapse;font-size:12.5px}
.matrix th,.matrix td{padding:6px 4px;border-top:1px solid var(--line);text-align:center;color:var(--ink2)}
.matrix th:first-child,.matrix td:first-child{text-align:left;color:var(--ink)}
.okc{color:var(--acc)}.noc{color:var(--ink3)}
.cand{display:grid;grid-template-columns:1.4fr repeat(4,52px) 72px 90px 110px;gap:8px;align-items:center;padding:8px 0;border-top:1px solid var(--line)}
.cand.head{font-size:10px;letter-spacing:.08em;text-transform:uppercase;color:var(--ink3);font-weight:750}
.sbars{height:4px;border-radius:2px;background:var(--track);margin-top:3px}
.sbars i{display:block;height:100%;background:var(--acc)}
.sbars.lo i{background:var(--warn)}
.total{font-weight:800;font-size:16px}
.tally{height:10px;border-radius:6px;display:flex;overflow:hidden;background:var(--track)}
.veto{border:1px dashed var(--err-line);border-radius:12px;padding:8px 10px;color:var(--err);font-size:13px}
.struck{opacity:.55;text-decoration:line-through}
.clock{font-size:32px;font-weight:750;letter-spacing:.04em}
.framebox{position:relative;height:280px;border-radius:14px;overflow:hidden;background:#081018 center/cover no-repeat}
.fov{position:absolute;border:2px solid var(--pri);border-radius:4px}
.banner{display:flex;align-items:center;gap:10px;padding:10px 12px;border-radius:12px;background:rgba(242,166,94,.12);border:1px solid var(--pri-line)}
.banner.ok{background:var(--acc-bg);border-color:rgba(98,214,190,.35)}
.dot{width:8px;height:8px;border-radius:4px;display:inline-block}
.dot.on{background:var(--acc)}.dot.near{background:var(--warn)}.dot.far{background:var(--err)}.dot.offline{background:var(--ink3)}
.phwrap{width:390px;min-height:844px;overflow:visible;background:var(--bg);color:var(--ink)}
a.ni,a.pty{text-decoration:none;color:inherit}
a.ni.on{background:var(--pri-bg);color:var(--pri);border-color:var(--pri-line)}
.suggest{font-size:12px;color:var(--pri);font-weight:750;letter-spacing:.06em}
"""


def _e(value) -> str:
    return html.escape("" if value is None else str(value), quote=True)


def _part(value: float) -> str:
    width = max(0, min(100, float(value) / 25 * 100))
    klass = "" if value >= 18 else " lo"
    return f'<div class="sbars{klass}"><i style="width:{width:.0f}%"></i></div><div style="font-size:12px;font-weight:700">{value:.0f}</div>'


def _shell(screen: str, body: str, *, kind: str, party: str, target: str) -> str:
    active = {"vote": "vote", "framing": "moon"}.get(screen, "")
    nav = ""
    for icon, label, state, href in _NAV:
        state = "on" if icon == active else ("" if state != "off" else "off")
        extra = '<span class="soon">Soon</span>' if state == "off" else ""
        if icon == "live":
            extra = '<span class="bdg">LIVE</span>'
        nav += (
            f'<a class="ni {state}" href="{_e(href or "#")}" data-nav="{_e(icon)}">'
            f'{_ic(icon)}<span>{_e(label)}</span>{extra}</a>'
        )
    switcher = (
        f'<a class="pty" href="/host/party-settings" data-testid="party-switcher" style="text-decoration:none;color:inherit">'
        f'<div class="th img" style="background-image:url(/dashboard-assets/m42.jpg);background-size:cover"></div>'
        f'<div><div class="a">{_e(party)}</div><div class="b">{_e(target)}</div></div>'
        f'<span class="chev">{_ic("chevd")}</span></a>'
    )
    if kind == "phone":
        return f'''<!doctype html><html><head><meta charset="utf-8"><meta name="viewport" content="width=390">
<title>Star Party</title><style>{_css("phase1.css")}{_CSS}
body{{width:390px;min-height:844px;overflow:visible;background:#04080E}}</style></head>
<body data-layout="phone" data-screen="{_e(screen)}"><div class="phwrap" data-testid="phase2-phone" style="padding:16px 16px 28px">
<div class="suggest">SUGGESTED · NOT A COMMAND</div>{body}</div></body></html>'''
    return f'''<!doctype html><html><head><meta charset="utf-8"><title>Star Party</title>
<style>{_css("phase1.css")}{_CSS}</style></head>
<body data-layout="windows" data-screen="{_e(screen)}" data-testid="phase2-windows">
<div class="win"><div class="bgimg" style="background-image:url(/dashboard-assets/bg_app_starfield@3x.jpg)"></div><div class="bgscrim"></div>
<div class="tbar"><span class="mk">{_ic("star", 2)}</span>Star Party<span class="sp"></span></div>
<div class="side"><div class="brand"><div class="bm">{_ic("star", 2)}</div><div><b>Star Party</b><span>Host app</span></div></div>
{switcher}<div class="nav">{nav}</div></div>
<div class="main"><div class="p2">{body}</div></div></div></body></html>'''


def _settings_body(view: dict, kind: str) -> str:
    vis = view["visibility"]
    cards = ""
    for key, title, copy in (
        ("public", "Public", "Listed in party search. Anyone can request to join."),
        ("unlisted", "Unlisted", "Only people with the link or code can find it."),
        ("invite", "Invite-only", "You invite by name. No link or code."),
    ):
        cards += f'<button type="button" class="opt {"on" if vis == key else ""}" data-visibility="{key}"><b>{title}</b><span>{copy}</span></button>'
    requests = view.get("requests") or []
    if requests:
        req_html = ""
        for person in requests:
            req_html += (
                f'<div class="req" data-testid="join-request"><div class="av">{_e(person["initials"])}</div>'
                f'<div style="flex:1"><b>{_e(person["name"])}</b> <span class="chip">{_e(person["role"])}</span>'
                f'<div style="color:var(--ink3);font-size:12px">{_e(person["detail"])}</div></div>'
                f'<button class="btn bad" type="button">Deny</button><button class="btn p" type="button">Approve</button></div>'
            )
    else:
        req_html = '<div style="color:var(--ink3)">No one is waiting.</div>'
    approval = view.get("approval") or "host"
    terms = view.get("terms") or ""
    join_bit = ""
    if kind == "phone":
        join_bit = (
            '<div class="card" data-testid="join-flow"><h3>What a joining member sees</h3>'
            f'<div style="font-size:13px;color:var(--ink2);white-space:pre-wrap">{_e(terms)}</div>'
            '<label style="display:flex;gap:8px;margin:10px 0;font-weight:650"><input type="checkbox" data-testid="accept-terms"> I accept the party terms</label>'
            '<button class="btn p" type="button" data-testid="request-join">Request to join</button></div>'
        )
    rigs_used, rigs_max = view["rigs_used"], view["rigs_max"]
    spec_used, spec_max = view["spectators_used"], view["spectators_max"]
    return f'''
<div class="p2h"><div><div class="suggest">HOST ONLY</div><h1>Party settings</h1>
<div style="color:var(--ink3);font-size:13px">{_e(view["party"])} · {_e(view["target"])} · changes apply once you save</div></div>
<div class="sp"></div><button class="btn g" type="button">Discard</button><button class="btn p" type="button">Save changes</button></div>
<div class="{"grid2" if kind == "windows" else ""}" data-testid="party-settings">
<div>
<div class="card" data-testid="terms-card"><h3>Visibility <span class="hostag">HOST ONLY</span></h3><div class="opts">{cards}</div>
<div class="rowline"><span>Party code <b>{_e(view["code"])}</b></span></div></div>
<div class="card"><h3>Capacity</h3>
<div class="rowline"><div style="flex:1"><b>Rigs</b><div style="color:var(--ink3);font-size:12px">Host, co-host and contributors who can upload</div>
<div class="bar"><i style="width:{min(100, rigs_used / max(rigs_max, 1) * 100):.0f}%"></i></div></div>
<div class="step"><button type="button">−</button><b>{rigs_max}</b><button type="button">+</button></div></div>
<div class="rowline"><div style="flex:1"><b>Spectators</b><div style="color:var(--ink3);font-size:12px">Watch and chat. No upload.</div>
<div class="bar ok"><i style="width:{min(100, spec_used / max(spec_max, 1) * 100):.0f}%"></i></div></div>
<div class="step"><button type="button">−</button><b>{spec_max}</b><button type="button">+</button></div></div>
<div class="rowline"><div style="flex:1">Waitlist when full</div><div class="tog {"off" if not view.get("waitlist") else ""}"><u></u></div></div>
</div>
<div class="card"><h3>Join terms</h3><div style="font-size:13.5px;line-height:20px;color:var(--ink2);white-space:pre-wrap">{_e(terms)}</div>
<div class="rowline"><div style="flex:1">Members must accept before joining</div><div class="tog {"off" if not view.get("must_accept") else ""}"><u></u></div></div>
<div style="font-size:12px;color:var(--ink3)">Remote control stays off. The ASIAIR is read-only.</div></div>
</div>
<div>
<div class="card"><h3>Join approval</h3><div class="seg">
<button type="button" class="{"on" if approval == "auto" else ""}">Auto-approve</button>
<button type="button" class="{"on" if approval == "host" else ""}">Host approves</button></div>
<div class="rowline"><div style="flex:1">Let the co-host approve too</div><div class="tog {"off" if not view.get("cohost_can_approve", True) else ""}"><u></u></div></div></div>
<div class="card" data-testid="pending-requests"><h3>Pending requests</h3>{req_html}</div>
<div class="card"><h3>Roles</h3>
<table class="matrix"><tr><th>Can…</th><th>Host</th><th>Co-host</th><th>Contributor</th><th>Spectator</th></tr>
<tr><td>View and chat</td><td class="okc">✓</td><td class="okc">✓</td><td class="okc">✓</td><td class="okc">✓</td></tr>
<tr><td>Upload</td><td class="okc">✓</td><td class="okc">✓</td><td class="okc">✓</td><td class="noc">—</td></tr>
<tr><td>Download</td><td class="okc">✓</td><td class="okc">✓</td><td class="okc">✓</td><td class="noc">—</td></tr>
<tr><td>Publish</td><td class="okc">✓</td><td class="okc">✓</td><td class="noc">—</td><td class="noc">—</td></tr>
<tr><td>Vote</td><td class="okc">✓</td><td class="okc">✓</td><td class="okc">✓</td><td class="noc">—</td></tr>
<tr><td>Approve members</td><td class="okc">✓</td><td class="okc">✓</td><td class="noc">—</td><td class="noc">—</td></tr>
<tr><td>Veto and framing</td><td class="okc">✓</td><td class="noc">—</td><td class="noc">—</td><td class="noc">—</td></tr>
</table></div>
{join_bit}
</div></div>'''


def format_countdown(closes_at: datetime | None, now: datetime, *, closed: bool = False) -> dict:
    """A real remaining time, or Closed once the deadline has passed."""
    if closed or closes_at is None or closes_at <= now:
        return {"label": "Voting closed", "clock": "Closed", "detail": "", "closed": True}
    seconds = int((closes_at - now).total_seconds())
    hours, rem = divmod(seconds, 3600)
    minutes = rem // 60
    clock = f"{hours}h {minutes:02d}m" if hours else (f"{minutes}m" if minutes else "under a minute")
    return {"label": "Voting closes in", "clock": clock, "detail": closes_at.strftime("closes %H:%M UTC"), "closed": False}


def _result_card(view: dict) -> str:
    phase = view.get("phase") or "leading"
    title = "Winner" if phase == "winner" else "Leading"
    note = "Framing locks next, as suggested settings." if phase == "winner" else "Not final until the deadline. A vetoed target cannot win."
    leader = view["leader"]
    return (
        f'<div class="card" style="border-color:var(--pri-line)" data-testid="vote-result" data-phase="{phase}">'
        f'<h3>{title}</h3><b>{_e(leader["name"])}</b>'
        f'<div style="color:var(--ink3);font-size:13px">{leader["votes"]} votes · guide {leader["score"]["total"]:.0f}/100</div>'
        f'<div style="font-size:12px;color:var(--ink3);margin-top:6px">{note}</div></div>'
    )


def _vote_body(view: dict) -> str:
    rows = '<div class="cand head"><span>Candidate</span><span>Altitude</span><span>Moon</span><span>Sky</span><span>Filters</span><span>Score</span><span>Votes</span><span></span></div>'
    veto_note = ""
    for cand in view["candidates"]:
        score = cand["score"]
        vetoed = cand.get("vetoed")
        name_cls = "struck" if vetoed else ""
        lead = " lead" if cand.get("leading") and not vetoed else ""
        action = '<span class="chip">Vetoed</span>' if vetoed else (
            '<button class="btn p" type="button">Your vote</button>' if cand.get("mine") else '<button class="btn g" type="button">Vote</button>'
        )
        rows += (
            f'<div class="cand{lead}" data-testid="score-row" data-leading="{"1" if cand.get("leading") else "0"}"><div><b class="{name_cls}">{_e(cand["name"])}</b>'
            f'<div style="color:var(--ink3);font-size:12px">{_e(cand["window"])}</div></div>'
            f'<div>{_part(score["score_alt"])}</div><div>{_part(score["score_moon"])}</div>'
            f'<div>{_part(score["score_sky"])}</div><div>{_part(score["score_filters"])}</div>'
            f'<div class="total">{score["total"]:.0f}<span style="color:var(--ink3);font-size:12px">/100</span></div>'
            f'<div><b>{cand["votes"]}</b><div class="sbars"><i style="width:{min(100, cand["votes"] / max(view["eligible"], 1) * 100):.0f}%;background:var(--pri)"></i></div></div>'
            f'<div>{action}</div></div>'
        )
        if vetoed:
            veto_note = f'<div class="veto">Vetoed by {_e(cand.get("vetoed_by") or "the host")}. {_e(cand.get("reason") or "")}</div>'
    colors = ("var(--pri)", "var(--acc)", "#7FA8FF", "var(--ink3)")
    bits = []
    tally_w = []
    total_votes = sum(c["votes"] for c in view["candidates"]) or 1
    for cand, color in zip(view["candidates"], colors):
        if not cand["votes"]:
            continue
        bits.append(f'<i style="width:{cand["votes"] / total_votes * 100:.1f}%;background:{color}"></i>')
        tally_w.append(f'<span style="color:{color}">● {_e(cand["name"].split(" ")[0])} {cand["votes"]}</span>')
    rule = "Most votes win. A tie uses the guide score, then the host's pick. A vetoed target cannot win."
    clock = view["countdown"]
    return f'''
<div class="p2h"><div><h1>Vote</h1><div style="color:var(--ink3)">{_e(view["subtitle"])}</div></div></div>
<div data-testid="vote-screen" style="display:grid;grid-template-columns:1.4fr .6fr;gap:12px">
<div class="card"><h3>Target candidates <span style="margin-left:auto;font-weight:650;letter-spacing:0;text-transform:none;color:var(--ink3)">Guide score, 25 points each part. Votes decide.</span></h3>
{rows}{veto_note}
<div data-testid="vote-tally" style="margin-top:12px"><div class="tally">{"".join(bits)}</div>
<div style="display:flex;gap:10px;margin-top:6px;font-size:12px">{"".join(tally_w)}</div>
<div style="color:var(--ink3);font-size:12.5px;margin-top:6px">{view["voted"]} of {view["eligible"]} voted. {rule}</div></div>
</div>
<div>
<div class="card"><h3>{_e(clock["label"])}</h3><div class="clock" data-testid="vote-deadline">{_e(clock["clock"])}</div>
<div style="color:var(--ink3);font-size:13px">{_e(clock["detail"])}</div>
<div class="bar"><i style="width:{0 if clock["closed"] else 70}%"></i></div></div>
<div class="card"><h3>Host veto <span class="hostag">HOST ONLY</span></h3>
<div style="font-size:12px;color:var(--err);font-weight:750">REASON · REQUIRED</div>
<textarea data-testid="veto-reason" placeholder="Say why this target is out" style="width:100%;height:72px;margin-top:6px;border-radius:12px;border:1px solid var(--err-line);background:transparent;color:var(--ink);padding:8px"></textarea>
<button class="btn bad" type="button" style="margin-top:8px">Veto candidate</button></div>
{_result_card(view)}
</div></div>'''


def _framing_body(view: dict) -> str:
    frame = view["framing"]
    rows = ""
    for member in view["members"]:
        band = offset_band(member.get("arcmin"))
        if band == "offline":
            label = "offline"
        elif band == "on":
            label = f'On target · {member["arcmin"]:.1f}′'
        elif band == "near":
            label = f'Near · {member["arcmin"]:.1f}′'
        else:
            label = f'Off {member["arcmin"]:.1f}′'
        rows += (
            f'<div class="rowline" data-band="{band}"><span class="dot {band}"></span><b style="flex:1">{_e(member["name"])}</b>'
            f'<span>{_e(label)}</span></div>'
        )
    return f'''
<div class="p2h"><div><div class="suggest">TONIGHT · SUGGESTED SETTINGS</div><h1>Framing</h1>
<div style="color:var(--ink3)">Locked by the host. Nobody's mount is commanded. On target means within {ON_TARGET_ARCMIN:.0f}′.</div></div>
<span class="hostag">HOST ONLY</span></div>
<div data-testid="framing-lock" style="display:grid;grid-template-columns:1.3fr .7fr;gap:12px">
<div>
<div class="framebox" style="background-image:url(/dashboard-assets/m42_v5.jpg)" data-testid="framing-field">
<div class="fov" style="left:18%;top:16%;width:46%;height:58%"></div></div>
<div class="banner"><div><b>Framing locked · v{frame["version"]}</b>
<div style="font-size:13px;color:var(--ink2)">{_e(frame["field"])} · rotation {frame["rotation"]:.1f}° · suggested, not a command</div></div></div>
<div class="card"><h3>What members see</h3>
<div class="banner ok">On target when the solve is within {ON_TARGET_ARCMIN:.0f}′ of this frame. Near is out to {NEAR_TARGET_ARCMIN:.0f}′.</div>
</div></div>
<div>
<div class="card"><h3>Frame <span class="hostag">HOST ONLY</span></h3>
<div class="rowline"><span style="flex:1">Centre RA</span><b>{_e(frame["ra_text"])}</b></div>
<div class="rowline"><span style="flex:1">Centre Dec</span><b>{_e(frame["dec_text"])}</b></div>
<div class="rowline"><span style="flex:1">Rotation</span><b>{frame["rotation"]:.1f}°</b></div>
<div class="rowline"><span style="flex:1">Field of view</span><b>{_e(frame["fov"])}</b></div>
<div class="rowline"><span style="flex:1">Filters</span><b>{_e(frame["filters"])}</b></div>
<div style="font-size:12px;color:var(--ink3)">ASIAIR stays read-only. Remote control is off.</div></div>
<div class="card" data-testid="member-offsets"><h3>Member offsets</h3>{rows}</div>
</div></div>'''


def _phone_vote(view: dict) -> str:
    blocks = ""
    for cand in view["candidates"]:
        score = cand["score"]
        blocks += (
            f'<div class="card" data-testid="score-row" style="margin-top:8px"><b>{_e(cand["name"])}</b>'
            f'<span style="float:right" class="total">{score["total"]:.0f}<small style="color:var(--ink3)">/100</small></span>'
            f'<div style="color:var(--ink3);font-size:12px">{_e(cand["window"])}</div>'
            f'<div>Altitude {_part(score["score_alt"])}</div>'
            f'<div>Moon {_part(score["score_moon"])}</div>'
            f'<div>Sky {_part(score["score_sky"])}</div>'
            f'<div>Filters {_part(score["score_filters"])}</div>'
            f'<div style="margin-top:6px">{cand["votes"]} votes</div></div>'
        )
    clock = view["countdown"]
    phase = view.get("phase") or "leading"
    title = "Winner" if phase == "winner" else "Leading"
    return (
        f'<h1 style="font-size:30px">Vote</h1>'
        f'<div style="color:var(--ink3);font-size:12px">{_e(clock["label"])}</div>'
        f'<div data-testid="vote-deadline" class="clock">{_e(clock["clock"])}</div>'
        f'<div style="color:var(--ink3);font-size:12px">{_e(clock["detail"])}</div>'
        f'{blocks}'
        f'<div class="card" data-testid="vote-result" data-phase="{phase}"><b>{title} · {_e(view["leader"]["name"])}</b>'
        f'<div>{view["leader"]["votes"]} votes</div></div>'
        f'<div class="card" data-testid="vote-tally">Most votes win. A tie uses the guide score, then the host\'s pick. A vetoed target cannot win.</div>'
    )


def _phone_framing(view: dict) -> str:
    frame = view["framing"]
    rows = "".join(
        f'<div class="rowline"><span class="dot {offset_band(m.get("arcmin"))}"></span><b style="flex:1">{_e(m["name"])}</b>'
        f'<span>{_e("offline" if m.get("arcmin") is None else str(m["arcmin"]) + "′")}</span></div>'
        for m in view["members"]
    )
    return (
        f'<div class="suggest">TONIGHT</div><h1 style="font-size:30px">Framing</h1>'
        f'<div class="card" data-testid="framing-lock"><b>Framing locked by host · v{frame["version"]}</b>'
        f'<div style="color:var(--ink2);margin-top:4px">{_e(frame["field"])} · rotation {frame["rotation"]:.1f}°</div>'
        f'<div class="banner ok" style="margin-top:8px">On target within {ON_TARGET_ARCMIN:.0f}′. Suggested settings, not a command.</div>'
        f'<div class="rowline"><span style="flex:1">RA</span><b>{_e(frame["ra_text"])}</b></div>'
        f'<div class="rowline"><span style="flex:1">Dec</span><b>{_e(frame["dec_text"])}</b></div></div>'
        f'<div class="card" data-testid="member-offsets">{rows}</div>'
    )


def render_phase2(screen: str, view: dict, *, kind: str = "windows") -> str:
    if kind == "phone" and screen == "vote":
        body = _phone_vote(view)
    elif kind == "phone" and screen == "framing":
        body = _phone_framing(view)
    elif screen == "settings":
        body = _settings_body(view, kind)
    elif screen == "vote":
        body = _vote_body(view)
    elif screen == "framing":
        body = _framing_body(view)
    else:
        body = _settings_body(view, kind)
    return _shell(screen, body, kind=kind, party=view.get("party") or "Party", target=view.get("target") or "")


def _score_for(ra: float, dec: float, when: datetime) -> dict:
    """Real sky score for the shared party site. Hours are computed, not copied from the mockup."""
    return score_candidate(ra, dec, sites=[(34.0, -118.2)], fovs=[(1.2, 0.8), (0.7, 0.7)], when=when)


def sample_view() -> dict:
    when = datetime(2026, 12, 8, 6, 0, tzinfo=timezone.utc)
    catalog = (
        ("M42 Orion Nebula", 83.822, -5.391, 5, False),
        ("M45 Pleiades", 56.87, 24.12, 2, False),
        ("NGC 7000", 312.0, 44.5, 1, False),
        ("M31 Andromeda", 10.68, 41.27, 0, True),
    )
    candidates = []
    for name, ra, dec, votes, vetoed in catalog:
        candidates.append({
            "name": name,
            "window": "Above 30° from the shared site",
            "votes": votes,
            "mine": name.startswith("M42"),
            "vetoed": vetoed,
            "vetoed_by": "Justin (host)" if vetoed else None,
            "reason": "Too low for the rigs that shared a site. Pick it another night." if vetoed else None,
            "score": _score_for(ra, dec, when),
        })
    from .party_access import ballot_key

    live = [row for row in candidates if not row["vetoed"]]
    leader = max(live, key=lambda row: ballot_key({
        "id": candidates.index(row) + 1, "votes": row["votes"], "score": row["score"], "by_host": row["name"].startswith("M42"),
    }, None))
    for row in candidates:
        row["leading"] = row is leader
    now = datetime(2026, 12, 8, 4, 36, tzinfo=timezone.utc)
    closes = now + timedelta(hours=1, minutes=24)
    return {
        "party": "Orion",
        "target": "M42",
        "visibility": "unlisted",
        "code": "P-sample",
        "rigs_used": 10,
        "rigs_max": DEFAULT_MAX_RIGS,
        "spectators_used": 6,
        "spectators_max": DEFAULT_MAX_SPECTATORS,
        "waitlist": True,
        "approval": "host",
        "cohost_can_approve": True,
        "must_accept": True,
        "terms": "1. Frames stack on the host. The result can be shared under the export terms.\n"
                 "2. One vote each. Most votes win. The guide score breaks a tie.\n"
                 "3. The host can remove a rig that sends bad data.\n"
                 "4. Be kind in chat.\n"
                 "Remote control is off. The ASIAIR is read-only.",
        "requests": [
            {"initials": "PS", "name": "Priya Shah", "role": "Contributor", "detail": "Waiting for approval"},
            {"initials": "TR", "name": "Tomas Reyes", "role": "Contributor", "detail": "Waiting for approval"},
        ],
        "subtitle": "Tonight's target · scores are a guide · one vote each",
        "countdown": format_countdown(closes, now),
        "phase": "leading",
        "eligible": 8,
        "voted": 8,
        "candidates": candidates,
        "leader": leader,
        "win_order": list(VOTE_WIN_ORDER),
        "framing": {
            "version": 2,
            "field": "M42 Orion Nebula",
            "rotation": 12.0,
            "ra_text": "05h 35m 17s",
            "dec_text": "−05° 23′ 28″",
            "fov": "2.9° × 1.9°",
            "filters": "L, Ha",
        },
        "members": [
            {"name": "Justin", "arcmin": 0.3},
            {"name": "Maya", "arcmin": 0.6},
            {"name": "Sam", "arcmin": 6.2},
            {"name": "Amy", "arcmin": 1.4},
            {"name": "Dev", "arcmin": 3.4},
            {"name": "Eve", "arcmin": 0.9},
            {"name": "Rowan", "arcmin": None},
            {"name": "Leo", "arcmin": None},
        ],
    }


def render_sample(screen: str, kind: str = "windows") -> str:
    return render_phase2(screen, sample_view(), kind=kind)
