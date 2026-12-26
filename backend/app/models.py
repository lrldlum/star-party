from __future__ import annotations

from datetime import datetime, timezone

from sqlalchemy import Boolean, DateTime, Float, ForeignKey, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from .db import Base


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


class User(Base):
    __tablename__ = "users"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    email: Mapped[str] = mapped_column(String(255), unique=True, index=True)
    password_hash: Mapped[str] = mapped_column(String(255))
    display_name: Mapped[str] = mapped_column(String(80))
    share_consent: Mapped[bool] = mapped_column(Boolean, default=False)
    latitude: Mapped[float | None] = mapped_column(Float, nullable=True)
    longitude: Mapped[float | None] = mapped_column(Float, nullable=True)
    # Bortle class shown on the profile and member cards. source is auto (from the site),
    # manual (the member typed a class) or sqm (derived from a Sky Quality Meter reading).
    # Manual wins over SQM, and SQM wins over the automatic estimate.
    bortle: Mapped[int | None] = mapped_column(Integer, nullable=True)  # effective class
    # sqm | manual | estimated. "auto" is accepted on input as estimated.
    bortle_source: Mapped[str | None] = mapped_column(String(16), nullable=True)
    bortle_manual: Mapped[int | None] = mapped_column(Integer, nullable=True)  # kept when an SQM reading wins
    sqm: Mapped[float | None] = mapped_column(Float, nullable=True)  # mag/arcsec², optional measurement
    sqm_measured_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    sqm_device: Mapped[str | None] = mapped_column(String(80), nullable=True)
    bortle_latitude: Mapped[float | None] = mapped_column(Float, nullable=True)  # site the class was tied to
    bortle_longitude: Mapped[float | None] = mapped_column(Float, nullable=True)
    # Imaging ecosystem chosen during onboarding (asiair, seestar, nina, ...). Null until setup.
    ecosystem_id: Mapped[str | None] = mapped_column(String(32), nullable=True)
    # Push preference toggles. Null on older rows means on.
    notify_join_requests: Mapped[bool] = mapped_column(Boolean, default=True, server_default="1")
    notify_party_reminders: Mapped[bool] = mapped_column(Boolean, default=True, server_default="1")
    notify_stalled_rigs: Mapped[bool] = mapped_column(Boolean, default=True, server_default="1")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class Device(Base):
    __tablename__ = "devices"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    name: Mapped[str] = mapped_column(String(80))
    token_hash: Mapped[str] = mapped_column(String(64), unique=True, index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    last_seen: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    # Host mode: guest devices expire (guest_session_days). Null is not a forever token.
    expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    # Host mode: set when the device token was issued from an invite, so revoke can find it.
    invite_id: Mapped[str | None] = mapped_column(String(32), nullable=True, index=True)


class PairCode(Base):
    __tablename__ = "pair_codes"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    code: Mapped[str] = mapped_column(String(12), index=True)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class Target(Base):
    __tablename__ = "targets"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    name: Mapped[str] = mapped_column(String(160))
    name_source: Mapped[str] = mapped_column(String(40), default="coordinates")
    center_ra: Mapped[float] = mapped_column(Float)
    center_dec: Mapped[float] = mapped_column(Float)
    preview_key: Mapped[str | None] = mapped_column(String(240), nullable=True)
    previous_preview_key: Mapped[str | None] = mapped_column(String(240), nullable=True)
    master_key: Mapped[str | None] = mapped_column(String(240), nullable=True)
    stack_version: Mapped[int] = mapped_column(Integer, default=0)
    accepted_count: Mapped[int] = mapped_column(Integer, default=0)
    rejected_count: Mapped[int] = mapped_column(Integer, default=0)
    total_exposure: Mapped[float] = mapped_column(Float, default=0)
    snr: Mapped[float | None] = mapped_column(Float, nullable=True)
    status: Mapped[str] = mapped_column(String(24), default="collecting")
    restack_needed: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    stacked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class Sub(Base):
    __tablename__ = "subs"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    target_id: Mapped[int | None] = mapped_column(ForeignKey("targets.id"), index=True, nullable=True)
    filename: Mapped[str] = mapped_column(String(240))
    sha256: Mapped[str] = mapped_column(String(64), unique=True, index=True)
    size_bytes: Mapped[int] = mapped_column(Integer)
    object_key: Mapped[str] = mapped_column(String(240))
    status: Mapped[str] = mapped_column(String(24), default="queued", index=True)
    reject_reason: Mapped[str | None] = mapped_column(String(240), nullable=True)
    flags: Mapped[str] = mapped_column(String(160), default="")
    exptime: Mapped[float] = mapped_column(Float, default=0)
    gain: Mapped[float | None] = mapped_column(Float, nullable=True)
    filter_name: Mapped[str | None] = mapped_column(String(40), nullable=True)
    # Master this sub feeds: "color" (OSC/Bayer) or a mono filter from FITS FILTER
    # (L, R, G, B, Ha, OIII, SII; "other" if unrecognized). See engine/channels.py.
    channel: Mapped[str | None] = mapped_column(String(8), nullable=True, index=True)
    bayerpat: Mapped[str | None] = mapped_column(String(8), nullable=True)
    instrument: Mapped[str | None] = mapped_column(String(80), nullable=True)
    object_name_header: Mapped[str | None] = mapped_column(String(80), nullable=True)
    imagetyp: Mapped[str | None] = mapped_column(String(40), nullable=True)
    width: Mapped[int | None] = mapped_column(Integer, nullable=True)
    height: Mapped[int | None] = mapped_column(Integer, nullable=True)
    is_mono: Mapped[bool] = mapped_column(Boolean, default=False)
    ra: Mapped[float | None] = mapped_column(Float, nullable=True)
    dec: Mapped[float | None] = mapped_column(Float, nullable=True)
    pixscale: Mapped[float | None] = mapped_column(Float, nullable=True)
    rotation: Mapped[float | None] = mapped_column(Float, nullable=True)
    solved_by: Mapped[str | None] = mapped_column(String(40), nullable=True)
    wcs_header: Mapped[str | None] = mapped_column(Text, nullable=True)
    star_count: Mapped[int | None] = mapped_column(Integer, nullable=True)
    fwhm_px: Mapped[float | None] = mapped_column(Float, nullable=True)
    fwhm_arcsec: Mapped[float | None] = mapped_column(Float, nullable=True)
    eccentricity: Mapped[float | None] = mapped_column(Float, nullable=True)
    background: Mapped[float | None] = mapped_column(Float, nullable=True)
    rms: Mapped[float | None] = mapped_column(Float, nullable=True)
    snr: Mapped[float | None] = mapped_column(Float, nullable=True)
    weight: Mapped[float] = mapped_column(Float, default=0)
    downweight_note: Mapped[str | None] = mapped_column(String(160), nullable=True)
    thumb_key: Mapped[str | None] = mapped_column(String(240), nullable=True)
    integrated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    purged_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    error: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class TargetMaster(Base):
    """One per-filter master of a target (the tabs on the phone's master screen).

    ``Target.master_key`` / ``preview_key`` keep pointing at the primary master
    (color when there are OSC subs), so older clients keep working.
    """
    __tablename__ = "target_masters"
    __table_args__ = (UniqueConstraint("target_id", "channel", name="uq_target_master_channel"),)
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    target_id: Mapped[int] = mapped_column(ForeignKey("targets.id"), index=True)
    channel: Mapped[str] = mapped_column(String(8))
    master_key: Mapped[str | None] = mapped_column(String(240), nullable=True)
    preview_key: Mapped[str | None] = mapped_column(String(240), nullable=True)
    sub_count: Mapped[int] = mapped_column(Integer, default=0)
    total_exposure: Mapped[float] = mapped_column(Float, default=0)
    contributor_count: Mapped[int] = mapped_column(Integer, default=0)
    snr: Mapped[float | None] = mapped_column(Float, nullable=True)
    stack_version: Mapped[int] = mapped_column(Integer, default=0)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class Upload(Base):
    __tablename__ = "uploads"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    filename: Mapped[str] = mapped_column(String(240))
    sha256: Mapped[str] = mapped_column(String(64), index=True)
    size: Mapped[int] = mapped_column(Integer)
    received: Mapped[int] = mapped_column(Integer, default=0)
    completed: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class Job(Base):
    __tablename__ = "jobs"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    kind: Mapped[str] = mapped_column(String(24), index=True)
    sub_id: Mapped[int | None] = mapped_column(ForeignKey("subs.id"), nullable=True)
    target_id: Mapped[int | None] = mapped_column(ForeignKey("targets.id"), nullable=True, index=True)
    status: Mapped[str] = mapped_column(String(16), default="pending", index=True)
    run_after: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    attempts: Mapped[int] = mapped_column(Integer, default=0)
    error: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class Follow(Base):
    __tablename__ = "follows"
    __table_args__ = (UniqueConstraint("user_id", "target_id"),)
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    target_id: Mapped[int] = mapped_column(ForeignKey("targets.id"), index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class PushToken(Base):
    __tablename__ = "push_tokens"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    token: Mapped[str] = mapped_column(String(255), unique=True)
    platform: Mapped[str] = mapped_column(String(20), default="unknown")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class PushDispatch(Base):
    """One sent club-night alert. The unique key stops a reminder or stall from firing twice."""

    __tablename__ = "push_dispatches"
    __table_args__ = (UniqueConstraint("user_id", "kind", "dedupe_key"),)
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    kind: Mapped[str] = mapped_column(String(32), index=True)
    dedupe_key: Mapped[str] = mapped_column(String(160))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class Party(Base):
    __tablename__ = "parties"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    host_user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    status: Mapped[str] = mapped_column(String(16), default="voting", index=True)
    night_label: Mapped[str] = mapped_column(String(80))
    vote_closes_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    target_id: Mapped[int | None] = mapped_column(ForeignKey("targets.id"), nullable=True)
    winning_nomination_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    closed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    # The target the host picked (as typed or chosen in search). None on voted parties made before Nov 21 2026,
    # which show the winning nomination / target name instead.
    target_label: Mapped[str | None] = mapped_column(String(160), nullable=True)
    # Party name (Nov 22 2026): optional at creation, defaults to "<target> · <date>", host can rename.
    name: Mapped[str | None] = mapped_column(String(80), nullable=True)
    # Observing site for the sky forecast. Copied from the host at creation; the host can rename it.
    latitude: Mapped[float | None] = mapped_column(Float, nullable=True)
    longitude: Mapped[float | None] = mapped_column(Float, nullable=True)
    discovery_radius_miles: Mapped[int | None] = mapped_column(Integer, nullable=True)
    # A snapshot of the selected rig's optical field, so editing or deleting the rig doesn't change the match.
    reference_fov_width: Mapped[float | None] = mapped_column(Float, nullable=True)
    reference_fov_height: Mapped[float | None] = mapped_column(Float, nullable=True)
    # Half the host rig's field-of-view diagonal, plus a margin. Lights centered farther away are not stacked.
    target_match_radius_deg: Mapped[float | None] = mapped_column(Float, nullable=True)
    site_name: Mapped[str | None] = mapped_column(String(80), nullable=True)
    elevation_m: Mapped[float | None] = mapped_column(Float, nullable=True)
    # Phase 2 access. visibility: public | invite | unlisted. Unlisted never appears in search or listing.
    # Policies are the terms a joiner accepts. remote_control stays false: the ASIAIR is read-only.
    visibility: Mapped[str] = mapped_column(String(16), default="public", server_default="public")
    session_starts_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    session_ends_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    max_rigs: Mapped[int] = mapped_column(Integer, default=12, server_default="12")
    join_approval: Mapped[bool] = mapped_column(Boolean, default=False, server_default="0")
    voting_policy: Mapped[str | None] = mapped_column(Text, nullable=True)
    acquisition_policy: Mapped[str | None] = mapped_column(Text, nullable=True)
    export_policy: Mapped[str | None] = mapped_column(Text, nullable=True)
    tie_break: Mapped[str] = mapped_column(String(24), default="votes", server_default="votes")
    max_spectators: Mapped[int] = mapped_column(Integer, default=25, server_default="25")
    waitlist_enabled: Mapped[bool] = mapped_column(Boolean, default=False, server_default="0")
    cohost_can_approve: Mapped[bool] = mapped_column(Boolean, default=True, server_default="1")
    remote_control: Mapped[bool] = mapped_column(Boolean, default=False, server_default="0")
    # Why a party left the live list: "host" (host or co-host closed it) or "inactivity".
    # Null on parties closed before this column existed. Data is kept either way.
    close_reason: Mapped[str | None] = mapped_column(String(16), nullable=True)
    # Last host action (rename, access, target, framing, approve). Joins and votes are read from their own rows.
    activity_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    # The party this host's ASIAIR feeds. A closed row that stays selected is a tombstone:
    # ingest stops instead of falling through to whichever party was created last.
    ingest_selected: Mapped[bool] = mapped_column(Boolean, default=False, server_default="0")
    # Status before the party was closed, so an inactivity reopen puts it back.
    # Null on rows closed before this column existed.
    status_before_close: Mapped[str | None] = mapped_column(String(16), nullable=True)
    # Co-host failover (Dec 2026). Heartbeat is stamped by the acting operator.
    # acting_host_user_id is set only while a co-host is running the party.
    host_heartbeat_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    heartbeat_timeout_s: Mapped[int | None] = mapped_column(Integer, nullable=True)
    acting_host_user_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    failover_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    failover_reason: Mapped[str | None] = mapped_column(String(16), nullable=True)
    replica_revision: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    replica_updated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    # pc: Windows/GPU host, larger parties, full-resolution raw stacking.
    # mobile_2p: phone-hosted 2-person session, preview-resolution stacking.
    host_mode: Mapped[str] = mapped_column(String(16), default="pc", server_default="pc")
    # Hard member cap. Null on PC parties (capacity is max_rigs). 2 on mobile_2p.
    max_members: Mapped[int | None] = mapped_column(Integer, nullable=True)
    # Host-controlled public watch link. Hash is for lookup; the token is kept so the host can copy it again.
    spectator_token_hash: Mapped[str | None] = mapped_column(String(64), nullable=True, unique=True, index=True)
    spectator_token: Mapped[str | None] = mapped_column(String(80), nullable=True)


class Nomination(Base):
    __tablename__ = "nominations"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    party_id: Mapped[int] = mapped_column(ForeignKey("parties.id"), index=True)
    user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    name: Mapped[str] = mapped_column(String(120))
    ra: Mapped[float] = mapped_column(Float)
    dec: Mapped[float] = mapped_column(Float)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class Vote(Base):
    __tablename__ = "votes"
    __table_args__ = (UniqueConstraint("party_id", "user_id"),)
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    party_id: Mapped[int] = mapped_column(ForeignKey("parties.id"), index=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    nomination_id: Mapped[int] = mapped_column(ForeignKey("nominations.id"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class PartyMessage(Base):
    __tablename__ = "party_messages"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    party_id: Mapped[int] = mapped_column(ForeignKey("parties.id"), index=True)
    user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    kind: Mapped[str] = mapped_column(String(16), default="chat")
    body: Mapped[str] = mapped_column(String(500))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    # The phone's id for one composed message (uuid): a resend of it (retap after a reconnect, retry) is the same message.
    client_id: Mapped[str | None] = mapped_column(String(64), nullable=True)


class PartyMute(Base):
    __tablename__ = "party_mutes"
    __table_args__ = (UniqueConstraint("party_id", "user_id"),)
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    party_id: Mapped[int] = mapped_column(ForeignKey("parties.id"), index=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class PartyReport(Base):
    __tablename__ = "party_reports"
    __table_args__ = (UniqueConstraint("message_id", "user_id"),)
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    party_id: Mapped[int] = mapped_column(ForeignKey("parties.id"), index=True)
    message_id: Mapped[int] = mapped_column(ForeignKey("party_messages.id"), index=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class Notification(Base):
    __tablename__ = "notifications"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    target_id: Mapped[int | None] = mapped_column(ForeignKey("targets.id"), nullable=True)
    title: Mapped[str] = mapped_column(String(160))
    body: Mapped[str] = mapped_column(String(400))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    read_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class PartyMember(Base):
    """Who is in a Star Party, and what happened to their subs when they left.

    subs_on_leave: None while present, "kept" (default: subs stay in the shared
    stack and keep their credit) or "withdrawn" (member opted to pull them out).
    """

    __tablename__ = "party_members"
    __table_args__ = (UniqueConstraint("party_id", "user_id"),)
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    party_id: Mapped[int] = mapped_column(ForeignKey("parties.id"), index=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    joined_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    left_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    subs_on_leave: Mapped[str | None] = mapped_column(String(12), nullable=True)
    withdrawn_count: Mapped[int] = mapped_column(Integer, default=0)
    # Chat: newest party message this member has seen (unread badge = newer chat messages from others).
    last_read_message_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    # Dark-site trip: this party only. Null means the profile class. Never carries home coordinates.
    session_bortle: Mapped[int | None] = mapped_column(Integer, nullable=True)
    # host | co-host | contributor | spectator. Null on older rows means host for the host, else contributor.
    role: Mapped[str] = mapped_column(String(16), default="contributor", server_default="contributor")
    terms_accepted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    # active | pending | denied. Pending is waiting on the host for an invite-only party.
    join_status: Mapped[str] = mapped_column(String(16), default="active", server_default="active")
    # Older per-member goals. New goals live on rig_filter_goals, one row per rig.
    filter_goals: Mapped[str | None] = mapped_column(Text, nullable=True)
    # Co-host presence. Used to pick who can take over when the primary host is offline.
    last_heartbeat_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class PartyRsvp(Base):
    """A signed-in person saying they plan to attend a scheduled club night."""

    __tablename__ = "party_rsvps"
    __table_args__ = (UniqueConstraint("party_id", "user_id"),)
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    party_id: Mapped[int] = mapped_column(ForeignKey("parties.id"), index=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class RigFilterGoal(Base):
    """Hours one rig plans to contribute to this party, per filter.

    Keyed by rig, so one member with two rigs can set two goals. The party
    total for a filter is the sum of these rows. JSON, e.g. {"L": 4, "Ha": 2}.
    """

    __tablename__ = "rig_filter_goals"
    __table_args__ = (UniqueConstraint("party_id", "rig_id"),)
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    party_id: Mapped[int] = mapped_column(ForeignKey("parties.id"), index=True)
    rig_id: Mapped[int] = mapped_column(ForeignKey("rigs.id"), index=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    filter_goals: Mapped[str | None] = mapped_column(Text, nullable=True)


class Rig(Base):
    """A member's named imaging rig (camera, telescope, mount, reducer, binning). Private to its owner;
    other members only ever see the snapshot stored with a sub (name, camera, image scale)."""

    __tablename__ = "rigs"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    name: Mapped[str] = mapped_column(String(80))
    spec: Mapped[str] = mapped_column(Text)  # JSON: camera, telescope, mount, reducer, binning
    is_default: Mapped[bool] = mapped_column(Boolean, default=False)  # also "active rig" = the member's avatar
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    # Rig photo = the member's avatar (rig-avatars SPEC 1.3/1.5): object keys rig_photos/{user}/{rig}/{hash}_{size}.jpg
    photo_key: Mapped[str | None] = mapped_column(String(240), nullable=True)  # key prefix (without _{size}.jpg)
    photo_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)
    photo_blurhash: Mapped[str | None] = mapped_column(String(64), nullable=True)
    photo_updated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class VoteVeto(Base):
    """Host veto of a nomination. The reason is required and stays visible."""

    __tablename__ = "vote_vetoes"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    party_id: Mapped[int] = mapped_column(ForeignKey("parties.id"), index=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    nomination_id: Mapped[int] = mapped_column(ForeignKey("nominations.id"), index=True)
    reason: Mapped[str] = mapped_column(String(500))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class FramingLock(Base):
    """Suggested framing after the vote. Never a command to a mount. Versioned; the host edits it."""

    __tablename__ = "framing_locks"
    __table_args__ = (UniqueConstraint("party_id", "version"),)
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    party_id: Mapped[int] = mapped_column(ForeignKey("parties.id"), index=True)
    version: Mapped[int] = mapped_column(Integer)
    ra: Mapped[float] = mapped_column(Float)
    dec: Mapped[float] = mapped_column(Float)
    reference_field: Mapped[str] = mapped_column(String(160))
    rotation_deg: Mapped[float] = mapped_column(Float, default=0.0)
    mosaic_tile: Mapped[str | None] = mapped_column(String(80), nullable=True)
    filters_json: Mapped[str] = mapped_column(Text, default="[]")
    note: Mapped[str | None] = mapped_column(String(500), nullable=True)
    created_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class Invite(Base):
    """Host-mode invite. The token is stored only as sha256 hex (DESIGN.md 3.7)."""

    __tablename__ = "invites"
    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    token_hash: Mapped[str] = mapped_column(String(64), unique=True, index=True)
    label: Mapped[str | None] = mapped_column(String(80), nullable=True)
    party_id: Mapped[int] = mapped_column(ForeignKey("parties.id"), index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    max_uses: Mapped[int] = mapped_column(Integer, default=10)
    uses: Mapped[int] = mapped_column(Integer, default=0)
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class PartyPin(Base):
    """A short callout dropped on the live stack. Coordinates are normalized to [0, 1]."""

    __tablename__ = "party_pins"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    party_id: Mapped[int] = mapped_column(ForeignKey("parties.id"), index=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    x: Mapped[float] = mapped_column(Float)
    y: Mapped[float] = mapped_column(Float)
    note: Mapped[str] = mapped_column(String(140))
    author: Mapped[str] = mapped_column(String(80))
    color: Mapped[str | None] = mapped_column(String(16), nullable=True)
    icon: Mapped[str | None] = mapped_column(String(16), nullable=True)
    pinned: Mapped[bool] = mapped_column(Boolean, default=False, server_default="0")
    ttl_s: Mapped[int | None] = mapped_column(Integer, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
