"""Phase 1 live dashboard. The markup follows the approved mockups in docs/design/phase1.

Windows is the host page (storage card, pause, invite). The phone layout is the
joiner view: the same array, a small free-space line, and no byte counts.
"""

from __future__ import annotations

import html
from datetime import datetime, timezone
from pathlib import Path

_CSS = Path(__file__).resolve().parent / "static" / "dashboard"
_ASSETS = Path(__file__).resolve().parent / "static" / "host" / "assets"

FILTER_ORDER = ("L", "R", "G", "B", "Ha", "OIII", "SII", "OSC", "UV/IR-cut", "L-eXtreme", "Other")
FCOL = {
    "L": "--f-l", "R": "--f-r", "G": "--f-g", "B": "--f-b", "Ha": "--f-ha", "OIII": "--f-oiii",
    "SII": "--f-sii", "OSC": "--f-osc", "UV/IR-cut": "--f-uv", "L-eXtreme": "--f-lex", "Other": "--f-other",
}
_STATUS_COLOR = {"imaging": "var(--acc)", "uploading": "var(--pri)", "idle": "var(--ink3)", "offline": "var(--line2)"}
_NAV = (
    ("moon", "Tonight", "", "/tonight"),
    ("sky", "Sky", "", "/sky-checker"),
    ("bortle", "Bortle", "", "/bortle"),
    ("vote", "Vote", "", "/party/vote"),
    ("live", "Live", "on", "/host/dashboard"),
    ("array", "Telescopes / Array", "", "/asiair"),
    ("calib", "Calibration", "", "/library"),
    ("masters", "Masters", "", "/party/masters"),
    ("chat", "Chat", "", "/party"),
    ("users", "Profile", "", "/profile"),
)

_ICONS = {
    "moon": '<path d="M20 14.5A8 8 0 019.5 4a8 8 0 1010.5 10.5z"/>',
    "sky": '<path d="M7 18a4.5 4.5 0 01-.6-8.96A6 6 0 0118 10.5a3.75 3.75 0 01-.5 7.5z"/>',
    "bortle": '<path d="M12 21s7-5.8 7-11a7 7 0 10-14 0c0 5.2 7 11 7 11z"/><circle cx="12" cy="10" r="2.5"/>',
    "vote": '<path d="M4 13l4 4 8-9"/><rect x="3" y="3" width="18" height="18" rx="4"/>',
    "live": '<circle cx="12" cy="12" r="2.2"/><path d="M7.8 7.8a6 6 0 000 8.4M16.2 7.8a6 6 0 010 8.4M5 5a10 10 0 000 14M19 5a10 10 0 010 14"/>',
    "array": '<rect x="3" y="3" width="7.5" height="7.5" rx="2"/><rect x="13.5" y="3" width="7.5" height="7.5" rx="2"/><rect x="3" y="13.5" width="7.5" height="7.5" rx="2"/><rect x="13.5" y="13.5" width="7.5" height="7.5" rx="2"/>',
    "quality": '<path d="M4 20V10M10 20V4M16 20v-8M22 20H2"/>',
    "calib": '<circle cx="12" cy="12" r="8"/><circle cx="12" cy="12" r="3"/><path d="M12 2v3M12 19v3M2 12h3M19 12h3"/>',
    "masters": '<path d="M12 3l9 5-9 5-9-5 9-5z"/><path d="M3 13l9 5 9-5"/>',
    "archive": '<rect x="3" y="4" width="18" height="5" rx="1.5"/><path d="M5 9v9a2 2 0 002 2h10a2 2 0 002-2V9M10 13h4"/>',
    "chat": '<path d="M4 6.5A2.5 2.5 0 016.5 4h11A2.5 2.5 0 0120 6.5v8a2.5 2.5 0 01-2.5 2.5H10l-4.5 3.5V17A1.5 1.5 0 014 15.5z"/>',
    "gallery": '<rect x="3" y="4" width="18" height="16" rx="3"/><circle cx="9" cy="10" r="1.8"/><path d="M21 16l-5-5-8 8"/>',
    "back": '<path d="M15 5l-7 7 7 7"/>',
    "chevd": '<path d="M5 9l7 7 7-7"/>',
    "dots": '<circle cx="5" cy="12" r="1.3" fill="currentColor"/><circle cx="12" cy="12" r="1.3" fill="currentColor"/><circle cx="19" cy="12" r="1.3" fill="currentColor"/>',
    "check": '<path d="M5 12.5l4.5 4.5L19 7"/>',
    "x": '<path d="M6 6l12 12M18 6L6 18"/>',
    "up": '<path d="M12 16V4M7 9l5-5 5 5"/><path d="M4 15v3a2 2 0 002 2h12a2 2 0 002-2v-3"/>',
    "clock": '<circle cx="12" cy="12" r="9"/><path d="M12 7v5l3 2"/>',
    "refresh": '<path d="M20 11a8 8 0 00-14-4.5L4 9M4 4v5h5M4 13a8 8 0 0014 4.5L20 15M20 20v-5h-5"/>',
    "hdd": '<rect x="3" y="13" width="18" height="7" rx="2.5"/><path d="M5 13l2.5-8h9L19 13M7.5 16.5h.01M11 16.5h4"/>',
    "users": '<circle cx="9" cy="8" r="3.5"/><path d="M2.5 20a6.5 6.5 0 0113 0M16 4.8a3.5 3.5 0 010 6.4M18 14.2a6.5 6.5 0 013.5 5.8"/>',
    "pause": '<rect x="6" y="5" width="4" height="14" rx="1"/><rect x="14" y="5" width="4" height="14" rx="1"/>',
    "plus": '<path d="M12 5v14M5 12h14"/>',
    "zoom": '<circle cx="11" cy="11" r="7"/><path d="M21 21l-4.3-4.3M11 8v6M8 11h6"/>',
    "star": '<path d="M12 3l2.6 5.6 6.1.7-4.5 4.2 1.2 6L12 16.5 6.6 19.5l1.2-6L3.3 9.3l6.1-.7z"/>',
}
_SHARED = """
:root{--f-osc:#F2A65E;--f-l:#DCE6F0;--f-r:#FF7A7A;--f-g:#7FD88F;--f-b:#7FA8FF;--f-ha:#E0566A;--f-oiii:#62D6BE;--f-sii:#C9B6FF;--f-uv:#9DB8FF;--f-lex:#F7A8C8;--f-other:#76839E}
.red{--f-osc:#FF0000;--f-l:#FF0000;--f-r:#D00000;--f-g:#A00000;--f-b:#780000;--f-ha:#E00000;--f-oiii:#B00000;--f-sii:#900000;--f-uv:#780000;--f-lex:#C00000;--f-other:#7A0000}
.av{position:relative}
.sch{display:inline-flex;align-items:center;gap:6px;height:24px;padding:0 10px 0 9px;border-radius:12px;font-size:12px;font-weight:700;white-space:nowrap;border:1px solid transparent}
.sch svg{width:13px;height:13px}
.sch.ok{color:var(--acc);background:var(--acc-bg);border-color:rgba(98,214,190,.28)}
.sch.pri{color:var(--pri);background:rgba(100,77,196,.13);border-color:rgba(100,77,196,.34)}
.sch.mut2{color:var(--ink2);background:rgba(163,180,197,.10);border-color:rgba(163,180,197,.22)}
.sch.off{color:var(--ink3);background:transparent;border:1px dashed var(--line2)}
.pd{width:7px;height:7px;border-radius:50%;background:var(--acc);box-shadow:0 0 0 3px rgba(98,214,190,.22);display:inline-block}
.hole{width:7px;height:7px;border-radius:50%;border:1.5px solid var(--ink3);display:inline-block}
.up{display:inline-flex;align-items:center;gap:5px;font-size:12.5px;font-weight:650;white-space:nowrap}
.up svg{width:13px;height:13px}
.up.ok{color:var(--acc)}.up.pr{color:var(--pri)}.up.mu{color:var(--ink2)}.up.er{color:var(--err)}
.fdot{width:9px;height:9px;border-radius:50%;display:inline-block;flex:none}
.hdot{position:absolute;right:-2px;bottom:-2px;width:11px;height:11px;border-radius:50%;background:var(--pri);border:2px solid #0B1520}
.mbar{height:4px;border-radius:2px;background:var(--track);overflow:hidden}.mbar i{display:block;height:100%;border-radius:2px;background:linear-gradient(90deg,var(--pri),var(--pri2))}
.ratebar{background:rgba(201,188,255,.45)}
.hostt{display:inline-block;font-size:9px;font-weight:800;letter-spacing:.06em;color:var(--pri);border:1px solid rgba(100,77,196,.5);border-radius:4px;padding:0 4px;line-height:13px;vertical-align:1px}
.red .sch.ok,.red .sch.pri,.red .sch.mut2{background:#140000;border-color:#4D0000;color:#FF0000}
/* Offline chip stays readable in red night: #940000 is 58% of full red. The row
   stays dim; the chip is not faded a second time by the row opacity. */
.red .sch.off{color:#940000;border-color:#940000;opacity:1}
.red .is-off{opacity:1 !important}
.red .is-off .av,.red .is-off .t3,.red .is-off .c3,.red .is-off .c4,.red .is-off .c5,.red .is-off .c6{opacity:.55}
.red .is-off .t1{color:#990000;opacity:1}
.red .pd{background:#FF0000;box-shadow:none}.red .hole{border-color:#7A0000}.red .up.ok,.red .up.pr,.red .up.mu,.red .up.er{color:#FF0000}
.red .mbar i{background:#FF0000 !important}.red .hdot{background:#FF0000 !important;border-color:#000 !important}
.red .hostt{color:#FF0000 !important;border-color:#FF0000 !important}
html.red,body.red{background:#000 !important}
.red .win,.red .stage{background:#000 !important}
.red .live,.red .livechip,.red .chip.live{color:#000 !important;background:#FF0000 !important}
.red .live i,.red .livechip i,.red .chip.live i{background:#000 !important}
.red .tog.on::after,.red .nv .tg::after{background:#000 !important}
.red .ratebar{background:#4D0000 !important}
.red .gchip{color:#FF0000 !important;background:#1F0000 !important;border-color:#4D0000 !important}
/* Same redify matrix as the iPhone night shots. Photos, badge art, and the preview. */
.red .av,.red .img,.red img,.red [role="img"]{filter:url(#redify)}
button.navbtn,button.nv{font-family:inherit;appearance:none;-webkit-appearance:none;cursor:pointer;text-align:left}
button.navbtn{color:inherit;background:none;border:0;padding:0;width:100%}
button.nv{width:100%}
"""
_SVGDEF = '<svg width="0" height="0" style="position:absolute"><filter id="redify" color-interpolation-filters="sRGB"><feColorMatrix type="matrix" values="0.40 0.75 0.25 0 0  0 0 0 0 0  0 0 0 0 0  0 0 0 1 0"/></filter></svg>'
_PAGE_JS = """
<script>
(function(){
  var key="sp-night";
  function on(){try{return localStorage.getItem(key)==="1";}catch(e){return false;}}
  function tell(next){try{if(window.starparty&&window.starparty.setNight)window.starparty.setNight(!!next);}catch(e){}}
  function apply(next){
    document.documentElement.classList.toggle("red", next);
    document.body.classList.toggle("red", next);
    var nv=document.getElementById("night-toggle");
    if(nv) nv.setAttribute("aria-pressed", next ? "true" : "false");
    var sky=null;
    if(sky){
      var href=sky.getAttribute("data-href")||"";
      var base=href.replace(/([?&])red=1&?/,"$1").replace(/[?&]$/,"");
      var nextHref=next?base+(base.indexOf("?")>=0?"&":"?")+"red=1":base;
      sky.setAttribute("data-href", nextHref);
      sky.setAttribute("onclick", "location.href='"+nextHref+"'");
    }
    try{localStorage.setItem(key,next?"1":"0");}catch(e){}
    tell(next);
  }
  apply(on());
  document.querySelectorAll("[data-win]").forEach(function(btn){btn.addEventListener("click",function(){var act=btn.getAttribute("data-win");try{if(window.starparty&&window.starparty.windowControl)window.starparty.windowControl(act);}catch(e){}});});
  var nv=document.getElementById("night-toggle");
  if(nv) nv.addEventListener("click", function(){apply(!document.body.classList.contains("red"));});
  function post(url, body){
    return fetch(url,{method:"POST",credentials:"include",headers:{"Content-Type":"application/json","X-StarParty-Desktop":"1"},body:JSON.stringify(body)});
  }
  fetch("/host/api/status",{credentials:"include",headers:{"X-StarParty-Desktop":"1"}}).then(function(r){return r.ok?r.json():null;}).then(function(st){
    var b=st&&st.backend; var acts=document.querySelector(".acts"); if(!b||!acts||document.getElementById("gpu-chip"))return;
    var chip=document.createElement("span"); chip.id="gpu-chip"; chip.className="chip ok"; chip.setAttribute("data-testid","stack-backend"); chip.style.cssText="height:32px;padding:0 12px";
    chip.textContent="Stacking: "+(b.active||"cpu")+" · "+(b.gpu_name||"no graphics card"); acts.insertBefore(chip,acts.firstChild);
  }).catch(function(){});
  var pause=document.getElementById("pause-preview");
  if(pause) pause.addEventListener("click", function(){
    var paused=pause.getAttribute("data-paused")!=="1";
    post("/host/api/party/preview",{paused:paused}).then(function(r){
      if(r.ok){location.reload();return;}
      r.json().then(function(b){return (b&&b.detail)||"Could not change the preview.";},function(){return "Could not change the preview.";}).then(function(msg){
        var keep=pause.innerHTML;pause.textContent=msg;setTimeout(function(){pause.innerHTML=keep;},3500);});
    }).catch(function(){var keep=pause.innerHTML;pause.textContent="Could not reach the host.";setTimeout(function(){pause.innerHTML=keep;},3500);});
  });
  var invite=document.getElementById("invite-btn");
  function closeInvite(){var m=document.getElementById("invite-modal");if(m)m.remove();}
  if(invite) invite.addEventListener("click", function(){
    closeInvite();
    var m=document.createElement("div"); m.id="invite-modal"; m.setAttribute("data-testid","invite-modal");
    m.style.cssText="position:fixed;inset:0;z-index:60;background:rgba(3,6,11,.7);display:grid;place-items:center";
    m.innerHTML='<div style="width:420px;max-width:92vw;background:#121A2A;border:1px solid #1E2A3D;border-radius:18px;padding:20px;color:#F3F5FA;font:600 14px Inter,system-ui,sans-serif">'+
      '<div style="font-size:18px;font-weight:800">Invite to this party</div>'+
      '<div style="color:#9AA6BF;margin:6px 0 12px;font-weight:500">Type the name or email of the person. This makes a private invite link for them that you can copy and send.</div>'+
      '<input id="invite-who" data-testid="invite-who" placeholder="Name or email" style="width:100%;box-sizing:border-box;padding:10px 12px;border-radius:12px;border:1px solid #1E2A3D;background:#080C16;color:#F3F5FA;font:600 14px Inter,system-ui,sans-serif">'+
      '<div id="invite-result" data-testid="invite-result" style="margin-top:10px;word-break:break-all;color:#9AA6BF;font-weight:500"></div>'+
      '<div style="display:flex;gap:10px;justify-content:flex-end;margin-top:14px">'+
      '<button type="button" id="invite-cancel" style="padding:9px 16px;border-radius:12px;border:1px solid #1E2A3D;background:transparent;color:#F3F5FA;font:700 14px Inter,system-ui,sans-serif">Close</button>'+
      '<button type="button" id="invite-copy" hidden style="padding:9px 16px;border-radius:12px;border:1px solid #1E2A3D;background:transparent;color:#F3F5FA;font:700 14px Inter,system-ui,sans-serif">Copy link</button>'+
      '<button type="button" id="invite-go" data-testid="invite-create" style="padding:9px 16px;border-radius:12px;border:0;background:#644DC4;color:#fff;font:700 14px Inter,system-ui,sans-serif">Create invite</button></div></div>';
    document.body.appendChild(m);
    var who=document.getElementById("invite-who"); who.focus();
    document.getElementById("invite-cancel").onclick=closeInvite;
    m.addEventListener("click",function(ev){if(ev.target===m)closeInvite();});
    document.addEventListener("keydown",function esc(ev){if(ev.key==="Escape"){closeInvite();document.removeEventListener("keydown",esc);}});
    var res=document.getElementById("invite-result"),go=document.getElementById("invite-go"),copy=document.getElementById("invite-copy"),link="";
    go.onclick=function(){
      var label=(who.value||"").trim();
      if(!label){res.style.color="#C9BCFF";res.textContent="Type a name or email first.";return;}
      go.disabled=true;res.style.color="#9AA6BF";res.textContent="Creating the invite…";
      post("/host/api/party/invite",{label:label.slice(0,60),max_uses:1}).then(function(r){return r.json().then(function(b){return {ok:r.ok,b:b};});}).then(function(x){
        go.disabled=false;
        if(!x.ok){res.style.color="#C9BCFF";res.textContent=(x.b&&x.b.detail)||"Could not create the invite.";return;}
        var l=(x.b.links&&(x.b.links.lan||x.b.links.tunnel))||x.b.token||"";
        if(!l){res.style.color="#C9BCFF";res.textContent="The host made no link. Open a party first.";return;}
        link=l;res.style.color="#7FD3BF";res.textContent="Invite for "+label+(l.indexOf("http")===0?": ":" (invite code): ")+l;copy.hidden=false;
        var line=document.getElementById("invite-line");if(line){line.hidden=false;line.textContent="Invite link for "+label+": "+l;}
      }).catch(function(){go.disabled=false;res.style.color="#C9BCFF";res.textContent="Could not reach the host.";});
    };
    copy.onclick=function(){try{navigator.clipboard.writeText(link);copy.textContent="Copied";}catch(e){copy.textContent="Select and copy the link above";}};
    who.addEventListener("keydown",function(ev){if(ev.key==="Enter")go.click();});
  });
})();
</script>
"""


def asset_dir() -> Path:
    return _ASSETS


def _e(value) -> str:
    return html.escape("" if value is None else str(value), quote=True)


def _ic(name: str, sw: float = 1.75) -> str:
    return (
        f'<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="{sw}" '
        f'stroke-linecap="round" stroke-linejoin="round">{_ICONS[name]}</svg>'
    )


def _css(name: str) -> str:
    return (_CSS / name).read_text(encoding="utf-8")


def format_hours(hours: float) -> str:
    minutes = round(float(hours) * 60)
    return f"{minutes // 60}h {minutes % 60:02d}m"


def format_ago(seconds: int | None) -> str:
    if seconds is None:
        return "—"
    seconds = max(0, int(seconds))
    if seconds < 60:
        return f"{seconds} s ago"
    if seconds < 3600:
        return f"{seconds // 60} min ago"
    return f"{seconds // 3600} h {(seconds % 3600) // 60:02d} m ago"


def upload_label(state: str, progress: int | None, queued: int) -> tuple[str, str, int | None]:
    """Return (css class, text, bar percent or None)."""
    if state in {"accepted", "synced"}:
        return "ok", "Synced", None
    if state in {"processing", "uploading"}:
        pct = 0 if progress is None else int(progress)
        return "pr", f"Uploading {pct}%", pct
    if state == "queued":
        return "mu", f"Queued · {int(queued or 0)}", None
    if state == "rejected":
        return "er", "Last rejected", None
    if state == "failed":
        return "er", "Failed", None
    return "mu", "—", None


def _status_chip(status: str) -> str:
    label = {"imaging": "Imaging", "uploading": "Uploading", "idle": "Idle", "offline": "Offline"}.get(status, status or "—")
    cls = {"imaging": "ok", "uploading": "pri", "idle": "mut2", "offline": "off"}.get(status, "mut2")
    mark = {
        "imaging": '<i class="pd"></i>',
        "uploading": _ic("up", 2),
        "idle": '<i style="width:7px;height:7px;border-radius:50%;background:var(--ink3);display:inline-block"></i>',
        "offline": '<i class="hole"></i>',
    }.get(status, "")
    return f'<span class="sch {cls}" data-status-chip="{_e(status)}">{mark}{_e(label)}</span>'


def _upload_html(rig: dict) -> str:
    cls, text, bar = upload_label(rig.get("upload_state") or "", rig.get("upload_progress"), rig.get("queued_count") or 0)
    icon = {"ok": _ic("check", 2.2), "pr": _ic("up", 2), "mu": _ic("clock", 2), "er": _ic("x", 2.2)}[cls if cls in {"ok", "pr", "mu", "er"} else "mu"]
    extra = ""
    if bar is not None and (rig.get("upload_state") in {"processing", "uploading"}):
        extra = f'<div class="mbar" style="margin-top:6px;width:96px"><i style="width:{int(bar)}%"></i></div>'
    return f'<span class="up {cls}">{icon}{_e(text)}</span>{extra}'


def _avatar(rig: dict, size: int, assets: str) -> str:
    host = '<i class="hdot"></i>' if rig.get("host") else ""
    photo = rig.get("photo") or ""
    if photo:
        src = photo if photo.startswith("/") or photo.startswith("http") or photo.startswith("data:") else f"{assets}/{photo}"
        ring = "" if str(photo).startswith("av_") else "border:1px solid var(--hair);"
        if size >= 36 and str(photo).startswith("av_"):
            src = f"{assets}/" + ("av_justin_44.png" if "justin" in photo else photo.replace(".png", "_44.png"))
        return f'<div class="av" style="width:{size}px;height:{size}px;background-image:url({_e(src)});background-size:cover;{ring}">{host}</div>'
    letter = _e((rig.get("name") or "?")[:1])
    return f'<div class="av" style="width:{size}px;height:{size}px;display:grid;place-items:center;background:var(--surf3);color:var(--ink);font-weight:700">{letter}{host}</div>'


def _fdot(name: str) -> str:
    token = FCOL.get(name, "--f-other")
    return f'<i class="fdot" style="background:var({token})"></i>'


def empty_view() -> dict:
    return {
        "name": "—",
        "target": "",
        "target_title": "—",
        "subtitle": "No party is open",
        "host_name": "Host",
        "host_detail": "Host",
        "live": False,
        "version": 0,
        "preview_age_s": None,
        "preview_paused": False,
        "preview_image": "",
        "online": 0,
        "array_size": 0,
        "counts": {"imaging": 0, "uploading": 0, "idle": 0, "offline": 0},
        "integration_hours": 0,
        "accept_rate": None,
        "accepted": 0,
        "rejected": 0,
        "filters": [],
        "storage": None,
        "role": "host",
        "rigs": [],
        "viewer_name": "",
        "viewer": None,
        "empty": True,
        "chat_badge": 0,
        "party_thumb": "",
    }


def sample_view(role: str = "host") -> dict:
    """The approved fictional Orion party. Every number matches the mockup."""
    raw = [
        dict(name="Justin", host=True, photo="av_justin_32.png", status="imaging", age=38, target="M42", filt="OSC", exposure_s=180, segs=[("OSC", 180, 64, 3)], upload_state="accepted", upload_progress=None, queued_count=0, camera="ASI2600MC", scope=""),
        dict(name="Maya", photo="av_c_maya.png", status="imaging", age=71, target="M42", filt="OSC", exposure_s=120, segs=[("OSC", 120, 70, 5)], upload_state="accepted", upload_progress=None, queued_count=0),
        dict(name="Sam", photo="av_c_nova.png", status="uploading", age=212, target="M42", filt="OIII", exposure_s=300, segs=[("OIII", 300, 18, 1)], upload_state="uploading", upload_progress=81, queued_count=0),
        dict(name="Amy", photo="rig_amy_192.jpg", status="imaging", age=95, target="M42", filt="Ha", exposure_s=300, segs=[("Ha", 300, 26, 1)], upload_state="accepted", upload_progress=None, queued_count=0),
        dict(name="Dev", photo="rig_dev_192.jpg", status="imaging", age=12, target="M42", filt="Ha", exposure_s=300, segs=[("Ha", 300, 22, 2)], upload_state="rejected", upload_progress=None, queued_count=0),
        dict(name="Eve", photo="rig_eve_192.jpg", status="uploading", age=340, target="M42", filt="R", exposure_s=120, segs=[("L", 120, 36, 2), ("R", 120, 14, 1)], upload_state="queued", upload_progress=None, queued_count=9),
        dict(name="Marco", photo="rig_marco_192.jpg", status="imaging", age=51, target="M42", filt="B", exposure_s=180, segs=[("L", 180, 30, 2), ("G", 180, 24, 1), ("B", 180, 22, 1)], upload_state="accepted", upload_progress=None, queued_count=0),
        dict(name="Jenna", photo="rig_jenna_192.jpg", status="idle", age=840, target="M43", filt="R", exposure_s=180, segs=[("R", 180, 28, 2)], upload_state="accepted", upload_progress=None, queued_count=0),
        dict(name="Rowan", photo="rig_rowan_192.jpg", status="offline", age=2580, target="M42", filt="OSC", exposure_s=240, segs=[("OSC", 240, 24, 4)], upload_state="accepted", upload_progress=None, queued_count=0),
        dict(name="Leo", photo="av_c_leo.png", status="offline", age=4320, target="M42", filt="Ha", exposure_s=300, segs=[("Ha", 300, 14, 0)], upload_state="failed", upload_progress=None, queued_count=0),
    ]
    return _view_from_rigs(raw, role=role, name="Orion", target="M42", target_title="M42 · Orion Nebula",
                           live=True, version=42, preview_age=42, preview_image="m42.jpg",
                           storage={"free_gb": 148.2, "used_gb": 363.8, "total_gb": 512.0},
                           host_name="Justin", host_detail="Host · ASI2600MC", chat_badge=3,
                           subtitle_suffix="host dashboard" if role == "host" else "live party")


def _view_from_rigs(raw, *, role, name, target, target_title, live, version, preview_age, preview_image, storage, host_name, host_detail, chat_badge, subtitle_suffix, preview_paused=False) -> dict:
    filters = {key: {"seconds": 0.0, "frames": 0} for key in FILTER_ORDER}
    accepted = rejected = 0
    integration = 0.0
    rigs = []
    for row in raw:
        acc = sum(seg[2] for seg in row["segs"])
        rej = sum(seg[3] for seg in row["segs"])
        received = acc + rej
        rate = (acc / received) if received else None
        hours_up = sum((seg[2] + seg[3]) * seg[1] for seg in row["segs"]) / 3600
        hours_acc = sum(seg[2] * seg[1] for seg in row["segs"]) / 3600
        accepted += acc
        rejected += rej
        integration += sum(seg[2] * seg[1] for seg in row["segs"])
        for filt, exp, got, _bad in row["segs"]:
            bucket = filters.setdefault(filt, {"seconds": 0.0, "frames": 0})
            bucket["seconds"] += got * exp
            bucket["frames"] += got
        rigs.append({
            **row,
            "accepted": acc,
            "rejected": rej,
            "rate": rate,
            "hours_up": hours_up,
            "hours_acc": hours_acc,
        })
    online = sum(1 for row in rigs if row["status"] != "offline")
    counts = {key: sum(1 for row in rigs if row["status"] == key) for key in ("imaging", "uploading", "idle", "offline")}
    shown = [{"name": key, "seconds": bucket["seconds"], "frames": bucket["frames"]} for key, bucket in filters.items() if bucket["frames"]]
    received = accepted + rejected
    viewer = next((row for row in rigs if row["name"] == "Maya"), rigs[0] if rigs else None)
    store = None
    if storage:
        total = float(storage["total_gb"])
        used = float(storage.get("used_gb") if storage.get("used_gb") is not None else total - float(storage["free_gb"]))
        store = {
            "role": role,
            "free_gb": float(storage["free_gb"]),
            "used_gb": used,
            "total_gb": total,
            "used_pct": (used / total * 100) if total else 0,
        }
    n = len(rigs)
    subtitle = f"{target_title} · {subtitle_suffix} · {n} rigs" if role == "host" else f"Hosted by {host_name} · {n} rigs · {online} online"
    return {
        "name": name,
        "target": target,
        "target_title": target_title,
        "subtitle": subtitle,
        "host_name": host_name,
        "host_detail": host_detail,
        "live": live,
        "version": version,
        "preview_age_s": preview_age,
        "preview_at": None,
        "preview_paused": preview_paused,
        "preview_image": preview_image,
        "online": online,
        "array_size": n,
        "counts": counts,
        "integration_hours": integration / 3600,
        "accept_rate": (accepted / received) if received else None,
        "accepted": accepted,
        "rejected": rejected,
        "filters": shown,
        "storage": store,
        "role": role,
        "rigs": rigs,
        "viewer_name": viewer["name"] if viewer else "",
        "viewer": viewer,
        "empty": n == 0,
        "chat_badge": chat_badge,
        "party_thumb": preview_image,
    }


def view_from_payload(payload: dict | None, *, role: str = "host", now: datetime | None = None) -> dict:
    """Map a telemetry payload onto the dashboard view. Joiner storage drops byte counts."""
    now = now or datetime.now(timezone.utc)
    payload = payload or {}
    party = payload.get("party") or {}
    totals = payload.get("totals") or {}
    preview = payload.get("preview") or {}
    array = list(payload.get("array") or [])
    members = {str(row.get("member_id")): row for row in (payload.get("members") or []) if isinstance(row, dict)}
    if not party and not array:
        view = empty_view()
        view["role"] = role
        view["storage"] = _storage_from_payload(payload.get("storage"), role)
        return view
    rigs = []
    for row in array:
        if not isinstance(row, dict):
            continue
        stats = members.get(str(row.get("member_id"))) or {}
        age = _age(row.get("last_frame_at"), now)
        rigs.append({
            "name": row.get("name") or "Rig",
            "host": bool(row.get("host")),
            "photo": row.get("photo_url") or "",
            "status": row.get("status") or "offline",
            "age": age,
            "target": row.get("target") or party.get("target") or "",
            "filt": row.get("filter") or "—",
            "exposure_s": row.get("exposure_s"),
            "upload_state": row.get("upload_state") or "none",
            "upload_progress": row.get("upload_progress"),
            "queued_count": row.get("queued_count") or 0,
            "accepted": int(stats.get("frames_accepted") or 0),
            "rejected": int(stats.get("frames_rejected") or 0),
            "rate": stats.get("accept_rate"),
            "hours_up": float(stats.get("hours_uploaded") or 0),
            "hours_acc": float(stats.get("hours_accepted") or 0),
            "camera": row.get("camera") or "",
            "scope": row.get("scope") or "",
            "segs": [],
        })
    by_filter = (totals.get("by_filter") or {})
    filters = []
    for key in list(FILTER_ORDER) + [key for key in by_filter if key not in FILTER_ORDER]:
        bucket = by_filter.get(key)
        if not bucket:
            continue
        filters.append({"name": key, "seconds": float(bucket.get("integration_s") or 0), "frames": int(bucket.get("frames_accepted") or 0)})
    received = int(totals.get("frames_received") or 0)
    accepted = int(totals.get("frames_accepted") or 0)
    rejected = int(totals.get("frames_rejected") or 0)
    counts = {key: sum(1 for row in rigs if row["status"] == key) for key in ("imaging", "uploading", "idle", "offline")}
    host = next((row for row in rigs if row.get("host")), None)
    target = party.get("target") or ""
    title = f"{target} · Orion Nebula" if target == "M42" else (target or "—")
    name = party.get("name") or "Star Party"
    online = int(totals.get("online") if totals.get("online") is not None else sum(1 for row in rigs if row["status"] != "offline"))
    n = len(rigs)
    paused = bool(preview.get("paused"))
    age_s = preview.get("age_s")
    if age_s is None and preview.get("updated_at"):
        age_s = _age(preview.get("updated_at"), now)
    return {
        "name": name,
        "party_id": party.get("id"),
        "target": target,
        "target_title": title,
        "subtitle": (f"{title} · host dashboard · {n} rigs" if role == "host" else f"Hosted by {(host or {}).get('name') or 'the host'} · {n} rigs · {online} online"),
        "host_name": (host or {}).get("name") or "Host",
        "host_detail": " · ".join(bit for bit in ("Host", (host or {}).get("camera") or None) if bit),
        "live": bool(payload.get("live") if "live" in payload else party.get("live")),
        "version": int(preview.get("version") or 0),
        "preview_age_s": None if age_s is None else int(age_s),
        "preview_at": preview.get("updated_at"),
        "preview_paused": paused,
        "preview_image": payload.get("preview_image") or "",
        "online": online,
        "array_size": n,
        "counts": counts,
        "integration_hours": float(totals.get("integration_hours") or 0),
        "accept_rate": totals.get("accept_rate") if received else (accepted / received if received else None),
        "accepted": accepted,
        "rejected": rejected,
        "filters": filters,
        "storage": _storage_from_payload(payload.get("storage"), role),
        "role": role,
        "rigs": rigs,
        "viewer_name": "",
        "viewer": rigs[0] if rigs else None,
        "empty": n == 0,
        "chat_badge": int(payload.get("chat_badge") or 0),
        "party_thumb": payload.get("preview_image") or "",
    }


def _storage_from_payload(storage: dict | None, role: str) -> dict | None:
    if not isinstance(storage, dict):
        return None
    if role != "host":
        if storage.get("free_gb") is None and storage.get("free_pct") is None:
            return None
        free = storage.get("free_gb")
        total = storage.get("total_gb")
        used_pct = None
        if storage.get("free_pct") is not None:
            used_pct = 100 - float(storage["free_pct"])
        elif free is not None and total:
            used_pct = 100 - (float(free) / float(total) * 100)
        return {"role": "joiner", "free_gb": free, "used_gb": None, "total_gb": total, "used_pct": used_pct}
    if "used_bytes" in storage and "free_bytes" in storage:
        used = int(storage["used_bytes"])
        free = int(storage["free_bytes"])
        total = used + free
        gb = 1024 ** 3
        return {
            "role": "host",
            "free_gb": round(free / gb, 1),
            "used_gb": round(used / gb, 1),
            "total_gb": round(total / gb) if total else 0,
            "used_pct": (used / total * 100) if total else 0,
        }
    if storage.get("free_gb") is None:
        return None
    total = float(storage.get("total_gb") or 0)
    free = float(storage["free_gb"])
    used = float(storage["used_gb"]) if storage.get("used_gb") is not None else max(0.0, total - free)
    return {"role": role, "free_gb": free, "used_gb": used, "total_gb": total, "used_pct": (used / total * 100) if total else 0}


def _age(stamp, now: datetime) -> int | None:
    if not stamp:
        return None
    try:
        parsed = datetime.fromisoformat(str(stamp).replace("Z", "+00:00"))
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    if now.tzinfo is None:
        now = now.replace(tzinfo=timezone.utc)
    return max(0, int((now - parsed).total_seconds()))


def _clock(stamp) -> str:
    if not stamp:
        return ""
    try:
        parsed = datetime.fromisoformat(str(stamp).replace("Z", "+00:00"))
    except ValueError:
        return ""
    return parsed.strftime("%H:%M")


def _preview_chip(view: dict) -> str:
    age = view.get("preview_age_s")
    if view.get("preview_paused") or (age is not None and age > 120):
        clock = _clock(view.get("preview_at"))
        if clock:
            return f"Preview · paused · last good {clock}"
        return "Preview · paused"
    if age is None:
        return "Preview · waiting"
    return f"Preview · updated {format_ago(age)}"


def _dash(value, text: str) -> str:
    return "—" if value else text


def render_dashboard(payload: dict | None, *, kind: str = "windows", red: bool = False, asset_prefix: str = "/dashboard-assets", now: datetime | None = None, role: str | None = None) -> str:
    role = role or ("joiner" if kind == "phone" else "host")
    view = view_from_payload(payload, role=role, now=now)
    return render_view(view, kind=kind, red=red, asset_prefix=asset_prefix)


def render_view(view: dict, *, kind: str = "windows", red: bool = False, asset_prefix: str = "/dashboard-assets") -> str:
    if kind == "phone":
        return _phone(view, red, asset_prefix)
    return _windows(view, red, asset_prefix)


def _kpi(label: str, value: str, sub: str, icon: str, bar: str) -> str:
    return (
        f'<div class="kvi" style="flex:1" data-testid="kpi-{_e(label.lower().replace(" ", "-"))}">'
        f'<div class="k">{icon}{_e(label)}</div><div class="v">{value}</div>{bar}'
        f'<div class="s" style="margin-top:6px">{sub}</div></div>'
    )


def _windows(view: dict, red: bool, assets: str) -> str:
    nav = ""
    for icon, label, state, href in _NAV:
        extra = ""
        if state == "on":
            extra = '<span class="bdg" style="background:var(--live);min-width:auto;height:18px;border-radius:5px;font-size:9.5px;letter-spacing:.06em;padding:0 5px">LIVE</span>'
        if state == "off":
            extra = '<span class="soon">Soon</span>'
        href_attr = f' data-href="{_e(href)}"' if href else ""
        nav += f'<button type="button" class="ni navbtn {state}"{href_attr} onclick="{("if(location.pathname!==\'"+href+"\')location.href=\'"+href+"\'" if href else "")}">{_ic(icon)}<span>{_e(label)}</span>{extra}</button>'
    counts = view["counts"]
    rate = view["accept_rate"]
    rate_txt = "—" if rate is None else f"{rate * 100:.1f}"
    integ = "—" if view["empty"] else format_hours(view["integration_hours"])
    online_v = "—" if view["empty"] else f'{view["online"]}<small>/ {view["array_size"]}</small>'
    segs = "".join(f'<i style="flex:1;border-radius:3px;background:{_STATUS_COLOR[row["status"]]}"></i>' for row in view["rigs"]) or '<i style="flex:1"></i>'
    filt_bar = ""
    total_s = sum(item["seconds"] for item in view["filters"]) or 1
    if view["filters"]:
        filt_bar = "".join(
            f'<i style="width:{item["seconds"] / total_s * 100:.2f}%;border-radius:2px;background:var({FCOL.get(item["name"], "--f-other")})"></i>'
            for item in view["filters"]
        )
    acc_bar = f'<div class="bar ratebar" style="height:5px;margin-top:7px"><i style="width:{0 if rate is None else rate * 100:.1f}%;background:var(--acc)"></i></div>'
    store = view.get("storage") or {}
    if view["role"] == "host" and store.get("free_gb") is not None:
        storage_v = f'{store["free_gb"]:.1f}<small>GB free</small>'
        storage_s = f'{store["used_gb"]:.1f} of {store["total_gb"]:.0f} GB used · {store["used_pct"]:.0f}%'
        storage_bar = f'<div class="bar" style="height:5px;margin-top:7px"><i style="width:{store["used_pct"]:.1f}%;background:linear-gradient(90deg,var(--pri),var(--pri2))"></i></div>'
    else:
        storage_v, storage_s, storage_bar = "—", "No disk figures", ""
    kpis = (
        _kpi("Array online", online_v, f'<b class="ok">{counts["imaging"]} imaging</b> · <b class="pr">{counts["uploading"]} uploading</b> · {counts["idle"]} idle', _ic("users"), f'<div class="bar" style="height:5px;margin-top:7px;gap:2px;background:transparent">{segs}</div>')
        + _kpi("Integration", integ, f'accepted exposure · {view["integration_hours"]:.2f} h' if not view["empty"] else "accepted exposure", _ic("clock"), f'<div class="bar" style="height:5px;margin-top:7px;gap:2px;background:transparent">{filt_bar}</div>')
        + _kpi("Accept rate", f"{rate_txt}<small>%</small>" if rate is not None else "—", f'<b class="ok">{view["accepted"]} accepted</b> · <b class="er">{view["rejected"]} rejected</b>', _ic("check"), acc_bar)
        + _kpi("Host storage", storage_v, storage_s, _ic("hdd"), storage_bar)
    )
    rows = ""
    if view["empty"]:
        rows = '<div class="ar" data-testid="dashboard-empty" style="height:auto;padding:18px 14px"><div class="t2">Waiting for the first sub.</div></div>'
    for rig in view["rigs"]:
        row_cls = " is-off" if rig["status"] == "offline" else (" is-idle" if rig["status"] == "idle" else "")
        opacity = ' style="opacity:.55"' if rig["status"] == "offline" else (' style="opacity:.82"' if rig["status"] == "idle" else "")
        host = '<span class="hostt">HOST</span>' if rig.get("host") else ""
        exp = "—" if rig.get("exposure_s") in (None, "") else f'{_num(rig["exposure_s"]):.0f} s'
        rate_s = "—" if rig.get("rate") is None else f'{rig["rate"] * 100:.0f}% acc.'
        rows += (
            f'<div class="ar{row_cls}" data-testid="rig-{_e(rig["name"])}" data-status="{_e(rig["status"])}" data-upload="{_e(rig.get("upload_state") or "")}"{opacity}>'
            f'<div class="c1">{_avatar(rig, 32, assets)}<div style="min-width:0"><div class="t1 ell" style="font-size:13.5px;display:flex;gap:6px;align-items:center">{_e(rig["name"])}{host}</div>'
            f'<div class="t3">{_e(format_ago(rig.get("age")))}</div></div></div>'
            f'<div class="c2">{_status_chip(rig["status"])}</div>'
            f'<div class="c3"><div style="display:flex;align-items:center;gap:6px;font-size:13px;font-weight:700">{_fdot(rig["filt"])}{_e(rig["filt"])}<span class="mu" style="font-weight:600">{exp}</span></div><div class="t3">{_e(rig.get("target") or "")}</div></div>'
            f'<div class="c4">{_upload_html(rig)}</div>'
            f'<div class="c5"><div style="font-size:13px;font-weight:700"><span class="ok">{rig["accepted"]}</span> <span class="mu" style="font-weight:500">/</span> <span class="er">{rig["rejected"]}</span></div><div class="t3">{rate_s}</div></div>'
            f'<div class="c6"><div class="hh mu">{_ic("up", 2.2)}{rig["hours_up"]:.2f} h</div><div class="hh ok">{_ic("check", 2.4)}{rig["hours_acc"]:.2f} h</div></div></div>'
        )
    mx = max((item["seconds"] for item in view["filters"]), default=1) or 1
    frows = "".join(
        f'<div class="fr"><div class="fl">{_fdot(item["name"])}<b>{_e(item["name"])}</b></div>'
        f'<div class="bar" style="height:8px;flex:1"><i style="width:{item["seconds"] / mx * 100:.1f}%;background:var({FCOL.get(item["name"], "--f-other")});border-radius:4px"></i></div>'
        f'<div class="fv">{format_hours(item["seconds"] / 3600)}</div><div class="fn mu">{item["frames"]} fr</div></div>'
        for item in view["filters"]
    ) or '<div class="fr"><div class="t3">No accepted frames yet.</div></div>'
    legend = (
        f'<span class="legend">{_status_chip("imaging")}<span>· frame within 2× exposure + 90 s</span>'
        f'{_status_chip("uploading")}<span>&lt; 10 min</span>'
        f'{_status_chip("idle")}<span>&lt; 30 min</span>{_status_chip("offline")}<span>older</span></span>'
    )
    live = '<span class="livechip"><i style="width:7px;height:7px;border-radius:50%;background:#fff"></i>LIVE</span>' if view["live"] else ""
    paused = "1" if view.get("preview_paused") else "0"
    pause_label = "Resume preview" if view.get("preview_paused") else "Pause preview"
    thumb = f"{assets}/{view['party_thumb']}" if view.get("party_thumb") and not str(view["party_thumb"]).startswith("/") else (view.get("party_thumb") or "")
    preview = f"{assets}/{view['preview_image']}" if view.get("preview_image") and not str(view["preview_image"]).startswith("/") else (view.get("preview_image") or "")
    ver = f'LIVE · v{view["version"]}' if view["live"] else "IDLE"
    cls = "red" if red else ""
    return f'''<!doctype html><html><head><meta charset="utf-8"><title>Star Party</title><style>{_css("phase1.css")}{_SHARED}
.win{{background:#03060B}}
.main{{padding:14px 18px 16px;display:flex;flex-direction:column;gap:12px}}
.phd{{height:48px;align-items:center;flex:none}}
.h2{{margin-top:0}}
.kprow{{display:flex;gap:12px;flex:none}}
.kprow .kvi{{padding:10px 14px 11px}}
.cols{{display:flex;gap:14px;flex:1;min-height:0}}
.lcol{{width:342px;display:flex;flex-direction:column;gap:12px;flex:none}}
.fcard{{flex:1;display:flex;flex-direction:column;min-height:0;overflow:auto}}
.fr{{display:flex;align-items:center;gap:10px;padding:0 14px;height:34px}}
.fl{{width:52px;display:flex;align-items:center;gap:7px;font-size:13px}}
.fv{{width:62px;text-align:right;font-size:13px;font-weight:700}}.fn{{width:42px;text-align:right;font-size:11.5px}}
.acard{{flex:1;min-width:0;display:flex;flex-direction:column;min-height:0}}
.abody{{flex:1;min-height:0;overflow:auto}}
.ah,.ar{{display:flex;align-items:center;gap:8px;padding:0 14px}}
.ah{{height:26px;border-top:1px solid var(--line);font-size:10.5px;font-weight:750;letter-spacing:.07em;text-transform:uppercase;color:var(--ink3);flex:none}}
.ar{{height:44px;border-top:1px solid var(--line)}}
.c1{{width:136px;display:flex;align-items:center;gap:9px;flex:none;min-width:0}}
.c2{{width:96px;flex:none}}.c3{{width:88px;flex:none}}.c4{{width:108px;flex:none}}.c5{{width:86px;flex:none}}.c6{{flex:1;text-align:right;min-width:0}}
.afoot{{margin-top:auto;border-top:1px solid var(--line);height:34px;display:flex;align-items:center;padding:0 14px;flex:none}}
.hh{{display:flex;align-items:center;justify-content:flex-end;gap:4px;font-size:12.5px;font-weight:700;line-height:17px}}.hh svg{{width:11px;height:11px}}
.legend{{display:flex;align-items:center;gap:6px;font-size:11px;color:var(--ink3);font-weight:600;flex-wrap:wrap}}.legend .sch{{height:20px;font-size:11px;padding:0 8px 0 7px}}.legend .sch svg{{width:11px;height:11px}}
.tbar{{-webkit-app-region:drag}}
.tbar .mk,.tbar .caption,.tbar button{{-webkit-app-region:no-drag}}
.caption{{display:flex;height:32px;margin-right:-14px}}
.caption button{{width:46px;height:32px;border:0;background:transparent;color:#9AA6BF;display:grid;place-items:center;padding:0}}
.caption button svg{{width:10px;height:10px}}
.caption button.close:hover{{background:#E81123;color:#fff}}
.red .caption button{{color:#FF0000}}
.red .caption button.close:hover{{background:#FF0000;color:#000}}
html.native-caption .caption{{visibility:hidden}}
.stage .ov{{position:absolute}}
.gchip{{display:inline-flex;align-items:center;gap:5px;height:26px;padding:0 10px;border-radius:13px;font-size:12px;font-weight:700;color:#F3F5FA;background:rgba(3,6,11,.62);border:1px solid rgba(255,255,255,.14);white-space:nowrap}}.gchip svg{{width:13px;height:13px}}
.ni.navbtn{{width:100%}}
button.btn{{font-family:inherit;appearance:none;-webkit-appearance:none;border:0;cursor:pointer;color:inherit}}
.gchip,.chip,.stage{{cursor:default}}
#invite-line{{font-size:12px;color:var(--ink2);padding:0 4px}}
</style></head><body class="{cls}" data-testid="dashboard-root" data-layout="windows" data-role="{_e(view["role"])}" data-empty="{str(view["empty"]).lower()}">{_SVGDEF}
<div class="win"><div class="bgimg" style="background-image:url({_e(assets)}/bg_app_starfield@3x.jpg)"></div><div class="bgscrim"></div>
<div class="tbar"><span class="mk"><img src="/static/starparty-icon.png" alt="" width="18" height="18" style="display:block;border-radius:4px"></span>Star Party<span class="sp"></span>{_caption()}</div>
<div class="side"><div class="brand"><div class="bm" style="background:none"><img src="/static/starparty-icon.png" alt="" width="34" height="34" style="display:block;border-radius:8px"></div><div><b>Star Party</b><span>Host app</span></div></div>
<a class="pty" href="/party/settings{("?id=" + str(view["party_id"])) if view.get("party_id") else ""}" data-testid="party-switcher" style="text-decoration:none;color:inherit"><div class="th img" style="background-image:url({_e(thumb)});background-size:cover"></div><div><div class="a">{_e(view["name"])}</div><div class="b">{_e(view["target"] or "—")} · {view["online"]} online</div></div><span class="chev">{_ic("chevd")}</span></a>
<div class="nav">{nav}</div>
<div class="sfoot"><button type="button" class="nv" id="night-toggle" data-testid="night-vision" aria-pressed="{str(red).lower()}"><i></i>Night vision<span class="tg"></span></button>
<div class="me" data-testid="profile-link" role="link" tabindex="0" style="cursor:pointer" onclick="location.href='/profile'">{_avatar({"name": view["host_name"], "photo": view["rigs"][0]["photo"] if view["rigs"] else "", "host": True}, 30, assets)}<div><div class="t">{_e(view["host_name"])}</div><div class="s">{_e(view["host_detail"])}</div></div></div></div></div>
<div class="main">
<div class="phd"><div class="tt"><div class="h2">{_e(view["name"])}{live}</div><div class="sub">{_e(view["target_title"])} · host dashboard · {view["array_size"]} rigs</div></div>
<div class="acts"><span class="chip ok" style="height:32px;padding:0 12px">{_ic("users")}{view["online"]}/{view["array_size"]} online</span>
<button type="button" class="btn s" id="pause-preview" data-paused="{paused}" data-testid="pause-preview" style="height:36px;font-size:13.5px">{_ic("pause")}{_e(pause_label)}</button>
<button type="button" class="btn p" id="invite-btn" data-testid="invite" style="height:36px;font-size:13.5px">{_ic("plus")}Invite</button></div></div>
<div id="invite-line" hidden></div>
<div class="kprow">{kpis}</div>
<div class="cols">
 <div class="lcol">
  <div class="stage" style="height:226px"><div class="img" style="background-image:url({_e(preview)});background-position:42% 50%;background-size:cover"></div><div class="dim" style="background:rgba(3,6,11,.18)"></div>
   <div class="ov" style="left:12px;top:12px"><span class="livechip"><i style="width:7px;height:7px;border-radius:50%;background:#fff"></i>{_e(ver)}</span></div>
   <div class="ov" style="right:12px;top:12px"><span class="gchip">Combined</span></div>
   <div class="ov" style="left:12px;bottom:12px"><span class="gchip" data-testid="preview-age">{_ic("refresh", 2)}{_e(_preview_chip(view))}</span></div>
   <div class="ov" style="right:12px;bottom:12px"><span class="gchip">Asinh · auto</span></div></div>
  <div class="glass fcard"><div class="ch" style="padding-bottom:6px"><div class="lbl">Integration by filter</div><div class="r"><b style="font-size:15px;color:var(--ink)">{integ if not view["empty"] else "—"}</b>total</div></div>{frows}<div class="t3" style="padding:6px 14px 8px">Accepted frames only · rejected frames excluded</div></div>
 </div>
 <div class="glass acard"><div class="ch" style="padding-bottom:8px"><div><div class="lbl">Live array</div><div class="t3" style="margin-top:2px">Current exposure and upload state</div></div></div>
  <div class="ah"><div class="c1">Rig</div><div class="c2">Status</div><div class="c3">Filter · exp</div><div class="c4">Upload</div><div class="c5">Frames</div><div class="c6" style="white-space:nowrap;display:flex;justify-content:flex-end;align-items:center;gap:3px">Hours <span style="width:11px;display:flex">{_ic("up", 2.4)}</span>/<span style="width:11px;display:flex">{_ic("check", 2.6)}</span></div></div>
  <div class="abody">{rows}</div><div class="afoot">{legend}</div></div>
</div></div></div>{_PAGE_JS}</body></html>'''


def _phone(view: dict, red: bool, assets: str) -> str:
    counts = view["counts"]
    rate = view["accept_rate"]
    store = view.get("storage") or {}
    viewer = view.get("viewer") or {}
    seg = "".join(f'<i style="flex:1;height:5px;border-radius:3px;background:{_STATUS_COLOR[row["status"]]}"></i>' for row in view["rigs"])
    total_s = sum(item["seconds"] for item in view["filters"]) or 1
    fseg = "".join(
        f'<i style="width:{item["seconds"] / total_s * 100:.2f}%;height:5px;border-radius:3px;background:var({FCOL.get(item["name"], "--f-other")})"></i>'
        for item in view["filters"]
    )
    rate_w = 0 if rate is None else rate * 100
    my = viewer or {}
    my_h = f'{my.get("hours_acc", 0):.2f}' if my else "—"
    kv = f'''<div style="display:grid;grid-template-columns:1fr 1fr;gap:8px">
<div class="kvi" data-testid="kpi-array-online"><div class="k">Array online</div><div class="v">{("—" if view["empty"] else str(view["online"]))}<small>/ {view["array_size"]}</small></div><div style="display:flex;gap:2px;margin-top:8px">{seg}</div><div class="t3" style="margin-top:6px">{counts["imaging"]} imaging · {counts["uploading"]} uploading<br>{counts["idle"]} idle · {counts["offline"]} offline</div></div>
<div class="kvi"><div class="k">Integration</div><div class="v">{("—" if view["empty"] else format_hours(view["integration_hours"]))}</div><div style="display:flex;gap:2px;margin-top:8px">{fseg}</div><div class="t3" style="margin-top:6px">accepted · {view["integration_hours"]:.2f} h total</div></div>
<div class="kvi"><div class="k">Accept rate</div><div class="v">{("—" if rate is None else f"{rate * 100:.1f}")}<small>%</small></div><div class="bar ratebar" style="height:5px;margin-top:8px"><i style="width:{rate_w:.1f}%;background:var(--acc)"></i></div><div class="t3" style="margin-top:6px"><b style="color:var(--acc)">{view["accepted"]} in</b> · <b style="color:var(--err)">{view["rejected"]} rejected</b></div></div>
<div class="kvi" data-testid="kpi-my-hours"><div class="k">My hours</div><div class="v">{my_h}<small>h accepted</small></div><div class="t3" style="margin-top:8px">{my.get("accepted", 0)} in · {my.get("rejected", 0)} rejected · {("—" if my.get("rate") is None else f'{my["rate"]*100:.0f}%')}</div><div class="t3">of {my.get("hours_up", 0):.2f} h uploaded</div></div></div>'''
    mx = max((item["seconds"] for item in view["filters"]), default=1) or 1
    fr = "".join(
        f'<div class="row" style="gap:10px;height:30px"><div style="width:78px;display:flex;align-items:center;gap:7px;font-size:13.5px;font-weight:700">{_fdot(item["name"])}{_e(item["name"])}</div>'
        f'<div class="bar" style="flex:1;height:8px"><i style="width:{item["seconds"] / mx * 100:.1f}%;background:var({FCOL.get(item["name"], "--f-other")})"></i></div>'
        f'<div style="width:58px;text-align:right;font-size:13.5px;font-weight:700">{format_hours(item["seconds"] / 3600)}</div></div>'
        for item in view["filters"]
    )
    if view["empty"]:
        ar = '<div class="row" data-testid="dashboard-empty" style="padding:16px 0"><div class="t2">Waiting for the first sub.</div></div>'
    else:
        ar = ""
        for rig in view["rigs"]:
            host = ' <span class="hostt">HOST</span>' if rig.get("host") else ""
            _cls, text, bar = upload_label(rig.get("upload_state") or "", rig.get("upload_progress"), rig.get("queued_count") or 0)
            prog = f'<div class="mbar" style="margin-top:7px"><i style="width:{int(bar)}%"></i></div>' if bar is not None and rig.get("upload_state") in {"uploading", "processing"} else ""
            exp = "—" if rig.get("exposure_s") in (None, "") else f'{_num(rig["exposure_s"]):.0f} s'
            row_cls = " is-off" if rig["status"] == "offline" else (" is-idle" if rig["status"] == "idle" else "")
            fade = ";opacity:.55" if rig["status"] == "offline" else (";opacity:.85" if rig["status"] == "idle" else "")
            ar += (
                f'<div class="row{row_cls}" data-testid="rig-{_e(rig["name"])}" data-status="{_e(rig["status"])}" data-upload="{_e(rig.get("upload_state") or "")}" '
                f'style="padding:10px 0;border-top:1px solid var(--line);align-items:flex-start;gap:11px{fade}">'
                f'{_avatar(rig, 36, assets)}<div class="grow"><div class="row" style="gap:6px"><span class="t1 ell" style="font-size:15px">{_e(rig["name"])}{host}</span><span class="grow"></span>{_status_chip(rig["status"])}</div>'
                f'<div class="row" style="gap:8px;margin-top:5px"><span class="t3" style="display:flex;align-items:center;gap:6px;font-weight:600">{_fdot(rig["filt"])}<b style="color:var(--ink);font-weight:700">{_e(rig["filt"])}</b> · {exp} · {_e(rig.get("target") or "")}</span><span class="grow"></span><span class="up {_cls}">{_e(text)}</span></div>{prog}'
                f'<div class="t3" style="margin-top:4px">{rig["accepted"]} in · {rig["rejected"]} rejected · last frame {_e(format_ago(rig.get("age")))}</div></div></div>'
            )
    hmax = max((rig["hours_up"] for rig in view["rigs"]), default=1) or 1
    hr = "".join(
        f'<div style="padding:9px 0;border-top:1px solid var(--line)"><div class="row" style="gap:10px">{_avatar(rig, 26, assets)}'
        f'<span class="t1 grow ell" style="font-size:14.5px">{_e(rig["name"])}</span>'
        f'<span style="font-size:13px;font-weight:700"><span style="color:var(--acc)">{rig["hours_acc"]:.2f}</span> <span class="mu">/</span> {rig["hours_up"]:.2f} h</span></div>'
        f'<div style="position:relative;height:6px;border-radius:3px;background:var(--track);margin:8px 0 0 36px">'
        f'<i style="position:absolute;left:0;top:0;height:6px;border-radius:3px;width:{rig["hours_up"] / hmax * 100:.1f}%;background:rgba(163,180,197,.38)"></i>'
        f'<i style="position:absolute;left:0;top:0;height:6px;border-radius:3px;width:{rig["hours_acc"] / hmax * 100:.1f}%;background:var(--acc)"></i></div></div>'
        for rig in view["rigs"]
    )
    storage_line = ""
    if store.get("free_gb") is not None and store.get("total_gb"):
        pct = store.get("used_pct") or 0
        storage_line = (
            f'<div class="row" data-testid="joiner-storage" style="margin-top:10px;gap:8px;padding:0 4px;color:var(--ink3)">'
            f'<span style="display:flex;width:16px">{_ic("hdd")}</span>'
            f'<span class="t3">Host PC · <b style="color:var(--ink2)">{store["free_gb"]:.0f} GB free</b> of {store["total_gb"]:.0f} GB</span>'
            f'<span class="grow"></span><div class="bar" style="width:70px;height:4px"><i style="width:{pct:.0f}%;background:linear-gradient(90deg,var(--pri),var(--pri2))"></i></div></div>'
        )
    preview = f"{assets}/{view['preview_image']}" if view.get("preview_image") and not str(view["preview_image"]).startswith("/") else (view.get("preview_image") or "")
    badge = f'<span style="position:absolute;top:-6px;right:-2px;min-width:22px;height:22px;border-radius:11px;background:var(--live);color:#fff;font-size:12px;font-weight:800;display:grid;place-items:center">{view["chat_badge"]}</span>' if view.get("chat_badge") else ""
    live = f'LIVE · v{view["version"]}' if view["live"] else "IDLE"
    cls = "red" if red else ""
    sb = '<div class="sb"><span>9:41</span><span class="ic"><svg width="18" height="12" viewBox="0 0 18 12"><rect x="0" y="8" width="3" height="4" rx="1" fill="currentColor"/><rect x="5" y="5.5" width="3" height="6.5" rx="1" fill="currentColor"/><rect x="10" y="3" width="3" height="9" rx="1" fill="currentColor"/><rect x="15" y="0" width="3" height="12" rx="1" fill="currentColor"/></svg></span></div>'
    return f'''<!doctype html><html><head><meta charset="utf-8"><title>Star Party</title><style>{_css("v5_phone.css")}{_SHARED}
html,body{{width:390px;height:auto!important;overflow:visible!important}}
.ph{{height:auto!important;min-height:844px;padding-bottom:0}}
.dock{{position:absolute}}.hi{{position:absolute}}
.stage{{position:relative;overflow:hidden;border:1px solid var(--hair);box-shadow:var(--shadow);background:#02050A}}
.stage .ov{{position:absolute;z-index:3}}
.gchip{{display:inline-flex;align-items:center;gap:5px;height:26px;padding:0 10px;border-radius:13px;font-size:12px;font-weight:700;color:#F3F5FA;background:rgba(3,6,11,.62);border:1px solid rgba(255,255,255,.14);white-space:nowrap}}.gchip svg{{width:14px;height:14px}}
.tabs5 div,.tabs5 button{{height:40px;font-size:14px}}
.tabs5 button{{font:inherit;color:inherit;background:none;border:1px solid transparent;border-radius:12px;flex:1;display:flex;align-items:center;justify-content:center;gap:6px;cursor:pointer}}
.tabs5 button.on{{background:rgba(100,77,196,.16);color:var(--pri);border-color:rgba(100,77,196,.35)}}
</style></head><body class="{cls}" data-testid="dashboard-root" data-layout="phone" data-role="joiner" data-empty="{str(view["empty"]).lower()}">{_SVGDEF}
<div class="ph"><div class="bgimg" style="background-image:url({_e(assets)}/bg_app_starfield@3x.jpg);background-size:cover"></div><div class="bgscrim"></div>{sb}
<div class="tb"><div class="bk">{_ic("back")}Parties</div><div class="tbr"><div class="ibtn" data-testid="party-tools-btn" aria-label="More">{_ic("dots")}</div></div></div>
<div class="hd"><div class="kick">{_e(view["name"])} · Live party</div><div class="h1">{_e(view["target_title"])}</div><div class="sub" style="font-size:14px;line-height:19px;margin-top:4px">{_e(view["subtitle"])}</div></div>
<div class="body" style="margin-top:14px">
<div class="tabs5" data-testid="live-tabs"><button type="button" class="on" data-testid="live-tab-dashboard">{_ic("array")}Dashboard</button><button type="button" data-testid="live-tab-frames">{_ic("masters")}Frames</button><button type="button" data-testid="live-tab-timeline">{_ic("clock")}Timeline</button></div>
<div class="stage" style="height:224px;margin-top:12px;border-radius:22px"><div class="img" style="background-image:url({_e(preview)});background-position:42% 50%;position:absolute;inset:0"></div>
 <div class="ov" style="left:12px;top:12px"><span class="chip live" style="height:28px;font-weight:800"><i style="width:7px;height:7px;border-radius:50%"></i>{_e(live)}</span></div>
 <div class="ov" style="right:12px;top:12px"><span class="gchip">{_ic("zoom")}Tap to zoom</span></div>
 <div class="ov" style="left:12px;bottom:12px"><span class="gchip" data-testid="preview-age">{_ic("refresh", 2)}{_e(_preview_chip(view))}</span></div>
 <div class="ov" style="right:12px;bottom:12px"><span class="gchip">Asinh · auto</span></div></div>
<div style="margin-top:12px">{kv}</div>
{storage_line}
<div class="lbl" style="margin-top:18px">Integration by filter</div>
<div class="card" style="padding:8px 16px 12px"><div class="row" style="padding:4px 0 6px"><span class="t2 grow">Accepted frames only</span><b style="font-size:17px">{("—" if view["empty"] else format_hours(view["integration_hours"]))}</b></div>{fr}</div>
<div class="row" style="margin-top:18px;align-items:baseline"><div class="lbl grow" style="margin:0">Live array</div><span class="t3">{view["online"]}/{view["array_size"]} online</span></div>
<div class="card" style="margin-top:8px;padding:2px 16px 4px">{ar}</div>
<div class="row" style="margin-top:18px;align-items:baseline"><div class="lbl grow" style="margin:0">Hours by member</div><span class="t3"><b style="color:var(--acc)">accepted</b> / uploaded</span></div>
<div class="card" style="margin-top:8px;padding:2px 16px 6px">{hr}</div>
<div style="height:110px"></div></div>
<div class="dock"><div class="row"><div class="bb56">{_ic("back")}<span>Back</span></div><div class="btn s" style="position:relative">{_ic("chat")}Chat{badge}</div><div class="btn p">{_ic("up")}Add subs</div></div></div><div class="hi"></div>
</div>{_PAGE_JS}</body></html>'''


def _caption() -> str:
    """In-page min / max / close. Windows hides these and uses titleBarOverlay."""
    return (
        '<div class="caption" data-testid="window-caption">'
        '<button type="button" data-win="minimize" aria-label="Minimize">'
        '<svg viewBox="0 0 10 10"><path d="M1 5h8" stroke="currentColor" stroke-width="1"/></svg></button>'
        '<button type="button" data-win="maximize" aria-label="Maximize">'
        '<svg viewBox="0 0 10 10"><rect x="1.5" y="1.5" width="7" height="7" fill="none" stroke="currentColor" stroke-width="1"/></svg></button>'
        '<button type="button" class="close" data-win="close" aria-label="Close">'
        '<svg viewBox="0 0 10 10"><path d="M2 2l6 6M8 2L2 8" stroke="currentColor" stroke-width="1"/></svg></button>'
        "</div>"
    )


def _num(value) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        return 0.0
