"""Operations-console commands: bots, credentials, tunnels, sessions, plans,
quota, moderation, helpers and repetition chains.

Every handler returns an exit code and honours ``--json`` through the helpers
in :mod:`mpp.console`. Secrets are only ever *inputs* (``--*-file`` or a hidden
prompt) and are masked in output.
"""

from __future__ import annotations

import asyncio
from pathlib import Path

from .console import (
    emit_result,
    emit_rows,
    open_app,
    require_confirm,
    resolve_customer,
    secret_input,
)

MASK = "••••••••"


def _text_or_file(args, text_attr: str = "text", file_attr: str = "file") -> str:
    raw_path = str(getattr(args, file_attr, "") or "").strip()
    if raw_path:
        source = Path(raw_path)
        if not source.is_file():
            raise ValueError(f"file not found: {source}")
        return source.read_text(encoding="utf-8")
    return str(getattr(args, text_attr, "") or "")


# ------------------------------------------------------------------ credentials


def cmd_credentials_list(args, config) -> int:
    with open_app(config) as app:
        rows = [
            {
                "id": row["id"],
                "label": row["label"],
                "api_id": row["api_id"],
                "api_hash": MASK,
                "enabled": row["enabled"],
                "has_secret": row["has_secret"],
            }
            for row in app.api_credentials.list_credentials()
        ]
    return emit_rows(args, rows, ["id", "label", "api_id", "api_hash", "enabled", "has_secret"])


def cmd_credentials_add(args, config) -> int:
    api_hash = secret_input(args, "hash_file", "api_hash", "API hash (input hidden): ")
    if not api_hash:
        raise ValueError("api_hash is required (--hash-file or the hidden prompt)")
    with open_app(config) as app:
        row = app.api_credentials.add(args.label, args.api_id, api_hash, actor="cli")
    payload = {"id": row["id"], "label": row["label"], "api_id": row["api_id"],
               "api_hash": MASK, "enabled": row["enabled"]}
    return emit_result(args, payload, f"credential #{row['id']} added (api_hash stored encrypted)")


def cmd_credentials_update(args, config) -> int:
    api_hash = ""
    if args.hash_file or getattr(args, "api_hash", ""):
        api_hash = secret_input(args, "hash_file", "api_hash", "API hash (input hidden): ")
    enabled = True if args.enable else (False if args.disable else None)
    with open_app(config) as app:
        row = app.api_credentials.update(
            args.credential_id, label=args.label, api_id=args.api_id,
            api_hash=api_hash or None, enabled=enabled, actor="cli",
        )
    payload = {"id": row["id"], "label": row["label"], "api_id": row["api_id"],
               "api_hash": MASK, "enabled": row["enabled"]}
    return emit_result(args, payload, f"credential #{row['id']} updated")


def cmd_credentials_remove(args, config) -> int:
    require_confirm(args, "remove this credential")
    with open_app(config) as app:
        removed = app.api_credentials.delete(args.credential_id, actor="cli")
    if not removed:
        raise ValueError(f"credential #{args.credential_id} not found")
    return emit_result(args, {"id": args.credential_id, "removed": True},
                       f"credential #{args.credential_id} removed")


# ------------------------------------------------------------------------ bots


def cmd_bots_list(args, config) -> int:
    with open_app(config) as app:
        rows = app.bots.list_bots()
    return emit_rows(
        args, rows,
        ["id", "label", "username", "status", "enabled", "has_token", "destinations"],
    )


def cmd_bots_add(args, config) -> int:
    token = secret_input(args, "token_file", "token", "Telegram bot token (input hidden): ")
    if not token:
        raise ValueError("a bot token is required (--token-file or the hidden prompt)")
    with open_app(config) as app:
        if args.no_verify:
            app.bots.verifier = lambda _token: {
                "ok": False, "error": "verification skipped (--no-verify)"
            }
        row = app.bots.add(args.name, token, actor="cli")
    payload = {k: row[k] for k in ("id", "label", "username", "verified", "error")}
    state = "verified" if row["verified"] else f"stored unverified ({row['error']})"
    return emit_result(args, payload, f"bot #{row['id']} {state}")


def cmd_bots_verify(args, config) -> int:
    with open_app(config) as app:
        row = app.bots.verify(args.account_id, actor="cli")
    payload = {k: row[k] for k in ("id", "ok", "username", "error")}
    if not row["ok"]:
        return emit_result(args, payload, f"bot #{row['id']} verification failed: {row['error']}")
    return emit_result(args, payload, f"bot #{row['id']} verified as @{row['username']}")


def cmd_bots_toggle(args, config, enabled: bool) -> int:
    with open_app(config) as app:
        row = app.bots.toggle(args.account_id, enabled, actor="cli")
    return emit_result(args, row,
                       f"bot #{args.account_id} {'enabled' if enabled else 'disabled'}")


def cmd_bots_remove(args, config) -> int:
    require_confirm(args, "remove this bot")
    with open_app(config) as app:
        removed = app.bots.remove(args.account_id, actor="cli")
    if not removed:
        raise ValueError(f"bot #{args.account_id} not found")
    return emit_result(args, {"id": args.account_id, "removed": True},
                       f"bot #{args.account_id} removed")


# ----------------------------------------------------------------- onboarding


def cmd_onboarding_status(args, config) -> int:
    with open_app(config) as app:
        summary = app.onboarding.summary()
    rows = [
        {
            "customer_id": row["customer_id"],
            "code": row["code"],
            "telegram_user_id": row["telegram_user_id"] or "-",
            "consent": "yes" if row["consent"]["given"] else "no",
            "slot1": row["slot1"]["status"],
            "slot2": row["slot2"]["status"],
            "channel": row["channel"]["status"],
            "state": row["state"],
            "activated_at": row["activated_at"] or "-",
            "error": (row["slot1"]["last_error"] or row["slot2"]["last_error"]
                      or row["channel"]["error"] or "")[:80],
        }
        for row in summary["rows"]
    ]
    policy = summary["policy"]
    if not getattr(args, "json", False):
        print(
            "onboarding policy: "
            f"{'enabled' if policy['enabled'] else 'disabled'} | channel: "
            f"{policy['chat_ref'] or '-'} | verifier bot: "
            f"#{policy['verifier_account_id'] or 0} | subscribers: {summary['total']}"
        )
    return emit_rows(
        args, rows,
        ["customer_id", "code", "telegram_user_id", "consent", "slot1", "slot2",
         "channel", "state", "activated_at", "error"],
    )


def cmd_onboarding_policy(args, config) -> int:
    with open_app(config) as app:
        row = app.onboarding.set_policy(
            chat_ref=args.channel,
            verifier_account_id=int(args.verifier),
            enabled=bool(args.enable) and not bool(args.disable),
            actor="cli",
        )
    return emit_result(
        args, row,
        "policy saved: "
        f"{'enabled' if row['enabled'] else 'disabled'} channel={row['chat_ref'] or '-'} "
        f"verifier=#{row['verifier_account_id']}",
    )


def cmd_onboarding_identify(args, config) -> int:
    with open_app(config) as app:
        customer = resolve_customer(app, args.customer)
        row = app.onboarding.set_telegram_user_id(
            int(customer["id"]), args.telegram_id,
            username=getattr(args, "username", "") or "", actor="cli",
        )
    return emit_result(
        args,
        {"customer_id": row["customer_id"], "telegram_user_id": row["telegram_user_id"],
         "state": row["state"]},
        f"customer #{row['customer_id']} telegram id saved (state: {row['state']})",
    )


def cmd_onboarding_consent(args, config) -> int:
    with open_app(config) as app:
        customer = resolve_customer(app, args.customer)
        row = app.onboarding.record_consent(int(customer["id"]), actor="cli")
    return emit_result(
        args,
        {"customer_id": row["customer_id"], "consent_at": row["consent"]["at"],
         "state": row["state"]},
        f"consent recorded for customer #{row['customer_id']}",
    )


def cmd_onboarding_bot_add(args, config) -> int:
    token = secret_input(args, "token_file", "token", "Telegram bot token (input hidden): ")
    if not token:
        raise ValueError("a bot token is required (--token-file or the hidden prompt)")
    with open_app(config) as app:
        customer = resolve_customer(app, args.customer)
        row = app.onboarding.submit_bot(
            int(customer["id"]), int(args.slot), token, actor="cli"
        )
    slot = row[f"slot{int(args.slot)}"]
    return emit_result(
        args,
        {"customer_id": row["customer_id"], "slot": slot["slot"],
         "bot_user_id": slot["bot_user_id"], "username": slot["username"],
         "can_join_groups": slot["can_join_groups"],
         "can_read_all_group_messages": slot["can_read_all_group_messages"],
         "status": slot["status"], "state": row["state"], "error": slot["last_error"]},
        f"slot {slot['slot']} verified as @{slot['username'] or '-'} "
        f"(bot id {slot['bot_user_id']}); overall: {row['state']}",
    )


def cmd_onboarding_bot_revoke(args, config) -> int:
    with open_app(config) as app:
        customer = resolve_customer(app, args.customer)
        row = app.onboarding.revoke_bot(
            int(customer["id"]), int(args.slot), actor="cli"
        )
    return emit_result(
        args,
        {"customer_id": row["customer_id"], "slot": int(args.slot),
         "state": row["state"]},
        f"slot {args.slot} detached; overall: {row['state']}",
    )


def cmd_onboarding_bot_reverify(args, config) -> int:
    with open_app(config) as app:
        customer = resolve_customer(app, args.customer)
        row = app.onboarding.reverify_bot(
            int(customer["id"]), int(args.slot), actor="cli"
        )
    slot = row[f"slot{int(args.slot)}"]
    return emit_result(
        args,
        {"customer_id": row["customer_id"], "slot": slot["slot"],
         "status": slot["status"], "state": row["state"]},
        f"slot {slot['slot']} -> {slot['status']} (overall: {row['state']})",
    )


def cmd_onboarding_channel(args, config) -> int:
    with open_app(config) as app:
        customer = resolve_customer(app, args.customer)
        row = app.onboarding.check_channel(int(customer["id"]), actor="cli")
    channel = row["channel"]
    return emit_result(
        args,
        {"customer_id": row["customer_id"], "channel": channel["status"],
         "error": channel["error"], "state": row["state"]},
        f"channel check: {channel['status']}"
        + (f" ({channel['error']})" if channel["error"] else "")
        + f"; overall: {row['state']}",
    )


def cmd_onboarding_destination(args, config) -> int:
    with open_app(config) as app:
        customer = resolve_customer(app, args.customer)
        result = app.onboarding.check_destination(
            int(customer["id"]), int(args.slot), args.chat, actor="cli"
        )
    return emit_result(
        args, result,
        f"destination {result['chat_ref']} ({result['chat_title'] or '-'}): "
        f"{result['status']} | member={result['is_member']} | "
        f"can_send={result['can_send']}"
        + (f" | {result['error']}" if result["error"] else ""),
    )


def cmd_onboarding_verify_all(args, config) -> int:
    with open_app(config) as app:
        report = app.onboarding.verify_all(actor="cli")
    return emit_result(
        args, report,
        f"re-verified {report['checked']} subscriber(s); {report['changed']} changed; "
        f"{len(report['failures'])} failure(s)",
    )


# --------------------------------------------------------------------- tunnels


def cmd_tunnels_list(args, config) -> int:
    with open_app(config) as app:
        rows = app.tunnel_profiles.list_profiles()
    return emit_rows(
        args, rows,
        ["id", "name", "protocol", "server_host", "server_port", "is_active",
         "last_status", "last_ping_ms"],
    )


def cmd_tunnels_add(args, config) -> int:
    uri = secret_input(args, "uri_file", "uri", "Tunnel URI (input hidden): ")
    if not uri:
        raise ValueError("a tunnel URI is required (--uri-file or the hidden prompt)")
    with open_app(config) as app:
        row = app.tunnel_profiles.save(
            args.name, uri,
            auto_connect=not args.no_auto_connect,
            set_active=not args.no_activate,
            actor="cli",
        )
    payload = {k: row[k] for k in ("id", "name", "protocol", "server_host",
                                   "server_port", "is_active", "auto_connect")}
    return emit_result(args, payload, f"tunnel #{row['id']} saved ({row['protocol']} {row['server_host']})")


def cmd_tunnels_select(args, config) -> int:
    with open_app(config) as app:
        row = app.tunnel_profiles.select_active(args.profile_id, actor="cli")
    return emit_result(args, {"id": row["id"], "name": row["name"], "is_active": True},
                       f"active tunnel: {row['name']}")


def cmd_tunnels_remove(args, config) -> int:
    require_confirm(args, "remove this tunnel profile")
    with open_app(config) as app:
        removed = app.tunnel_profiles.delete(args.profile_id, actor="cli")
    if not removed:
        raise ValueError(f"tunnel profile #{args.profile_id} not found")
    return emit_result(args, {"id": args.profile_id, "removed": True},
                       f"tunnel profile #{args.profile_id} removed")


def cmd_tunnels_connect(args, config) -> int:
    with open_app(config) as app:
        result = app.tunnel_profiles.connect_active(actor="cli")
    return emit_result(args, result, f"tunnel {result['profile']}: connected={result['ok']}")


def cmd_tunnels_disconnect(args, config) -> int:
    with open_app(config) as app:
        result = app.tunnel_profiles.disconnect(actor="cli")
    return emit_result(args, result, "tunnel disconnected")


def cmd_tunnels_test(args, config) -> int:
    with open_app(config) as app:
        result = app.tunnel_profiles.test_active(actor="cli")
    message = f"tunnel {result['profile']}: ok={result['ok']} latency={result['latency_ms']}ms"
    return emit_result(args, result, message)


def cmd_tunnels_status(args, config) -> int:
    with open_app(config) as app:
        result = app.tunnel.status()
    if getattr(args, "json", False):
        return emit_result(args, result, "")
    lines = [
        f"kind       : {result['kind']}",
        f"listener   : {result['listener']} (ready={result['listener_ready']})",
        f"http       : {result['http_listener']} (ready={result['http_ready']})",
        f"core       : {result['core'] or '(not found)'}",
        f"running    : {result['running']}",
        f"imported   : {result['imported']} ({result['imported_kind'] or '-'})",
    ]
    print("\n".join(lines))
    return 0


# ------------------------------------------------------------------- sessions


def cmd_sessions_list(args, config) -> int:
    with open_app(config) as app:
        rows = app.sessions.list_sessions()
    return emit_rows(
        args, rows,
        ["id", "label", "credential", "tunnel", "status", "enabled", "session_exists",
         "phone_masked", "last_error"],
    )


def cmd_sessions_health(args, config) -> int:
    with open_app(config) as app:
        rows = app.sessions.health_report()
    return emit_rows(
        args, rows,
        ["id", "label", "status", "enabled", "needs_relogin", "flood_until",
         "last_verified_at", "last_error"],
    )


def cmd_sessions_register(args, config) -> int:
    with open_app(config) as app:
        row = app.sessions.register(
            args.label,
            credential_id=args.credential_id,
            tunnel_profile_id=args.tunnel_profile_id,
            phone=args.phone or "",
            actor="cli",
        )
    payload = {k: row[k] for k in ("id", "label", "credential_id", "tunnel_profile_id",
                                   "session_file", "status")}
    return emit_result(args, payload, f"session #{row['id']} registered: {row['session_file']}")


def cmd_sessions_status(args, config) -> int:
    with open_app(config) as app:
        if args.account_id is None:
            rows = app.sessions.list_sessions()
            return emit_rows(
                args, rows,
                ["id", "label", "status", "enabled", "credential", "tunnel",
                 "last_verified_at", "last_error"],
            )
        result = asyncio.run(app.sessions.check(args.account_id))
    if result.get("ok"):
        message = (f"session #{result['id']}: authorized as "
                   f"{result.get('name') or '(no name)'}")
    else:
        message = f"session #{result['id']}: {result.get('status')} — {result.get('error')}"
    return emit_result(args, result, message)


def cmd_sessions_login(args, config) -> int:
    with open_app(config) as app:
        result = asyncio.run(app.sessions.login(args.account_id, phone=args.phone or ""))
    message = f"session #{result['id']} logged in as {result.get('name') or result.get('username') or 'account'}"
    return emit_result(args, result, message)


def cmd_sessions_logout(args, config) -> int:
    require_confirm(args, "log out this session")
    with open_app(config) as app:
        result = asyncio.run(app.sessions.logout(args.account_id, revoke=not args.keep_server))
    message = (f"session #{args.account_id} logged out "
               f"(server_revoked={result['revoked']}, removed={len(result['removed'])} file(s))")
    return emit_result(args, result, message)


def cmd_sessions_attach_credential(args, config) -> int:
    with open_app(config) as app:
        row = app.sessions.attach_credential(args.account_id, args.credential_id, actor="cli")
    return emit_result(
        args,
        {"id": row["id"], "credential_id": row["credential_id"], "credential": row["credential"]},
        f"session #{row['id']} now uses credential {row['credential']} (#{row['credential_id']})",
    )


def cmd_sessions_attach_tunnel(args, config) -> int:
    profile_id = None if args.clear else args.tunnel_profile_id
    if profile_id is None and not args.clear:
        raise ValueError("give --tunnel-profile-id or --clear")
    with open_app(config) as app:
        row = app.sessions.attach_tunnel(args.account_id, profile_id, actor="cli")
    target = row["tunnel"] or "(global proxy)"
    return emit_result(
        args,
        {"id": row["id"], "tunnel_profile_id": row["tunnel_profile_id"], "tunnel": row["tunnel"]},
        f"session #{row['id']} tunnel: {target}",
    )


def cmd_sessions_toggle(args, config, enabled: bool) -> int:
    with open_app(config) as app:
        row = app.sessions.set_enabled(args.account_id, enabled, actor="cli")
    return emit_result(args, {"id": row["id"], "enabled": row["enabled"]},
                       f"session #{row['id']} {'enabled' if enabled else 'disabled'}")


# ---------------------------------------------------------------------- plans


def cmd_plans_list(args, config) -> int:
    with open_app(config) as app:
        rows = app.plans.list_plans(include_inactive=True)
    return emit_rows(args, rows, ["code", "name", "group_limit", "active", "note"])


def cmd_plans_save(args, config) -> int:
    active = True if args.active else (False if args.inactive else None)
    with open_app(config) as app:
        row = app.plans.save(
            args.code,
            name=args.name,
            group_limit=args.groups,
            active=active,
            note=args.note,
            actor="cli",
        )
    payload = {k: row[k] for k in ("code", "name", "group_limit", "active", "note")}
    return emit_result(args, payload,
                       f"plan {row['code']}: groups={row['group_limit']} active={row['active']}")


def cmd_plans_delete(args, config) -> int:
    require_confirm(args, "delete this plan")
    with open_app(config) as app:
        removed = app.plans.delete(args.code, actor="cli")
    if not removed:
        raise ValueError(f"plan not found: {args.code}")
    return emit_result(args, {"code": args.code, "removed": True}, f"plan {args.code} deleted")


# ---------------------------------------------------------------------- quota


def cmd_quota_show(args, config) -> int:
    with open_app(config) as app:
        customer = resolve_customer(app, args.customer)
    payload = {
        key: customer[key]
        for key in ("id", "code", "plan_code", "balance", "group_limit", "groups_selected",
                    "quota_limit", "quota_used", "daily_limit", "daily_used", "daily_reset_on")
    }
    daily = f"{customer['daily_used']}/{customer['daily_limit']}" if customer["daily_limit"] else "unlimited"
    period = (f"{customer['quota_used']}/{customer['quota_limit']}"
              if customer["quota_limit"] else "unlimited")
    return emit_result(
        args, payload,
        f"{customer['code']}: daily={daily} period={period} balance={customer['balance']}",
    )


def cmd_quota_set_daily(args, config) -> int:
    with open_app(config) as app:
        customer = resolve_customer(app, args.customer)
        if args.reset:
            app.customers.reset_daily_used(customer["id"], actor="cli")
        result = app.customers.set_daily_quota(customer["id"], args.limit, actor="cli")
    payload = {"customer": customer["code"], **result}
    return emit_result(
        args, payload,
        f"{customer['code']}: daily_limit={result['daily_limit']} used={result['daily_used']}",
    )


def cmd_quota_reset_daily(args, config) -> int:
    with open_app(config) as app:
        customer = resolve_customer(app, args.customer)
        app.customers.reset_daily_used(customer["id"], actor="cli")
    return emit_result(args, {"customer": customer["code"], "daily_used": 0},
                       f"{customer['code']}: daily counter reset")


def cmd_quota_set_period(args, config) -> int:
    with open_app(config) as app:
        customer = resolve_customer(app, args.customer)
        result = app.customers.set_quota(customer["id"], args.limit, actor="cli")
    return emit_result(args, {"customer": customer["code"], **result},
                       f"{customer['code']}: quota_limit={result['quota_limit']}")


# ----------------------------------------------------------------- moderation


def cmd_moderation_rules(args, config) -> int:
    with open_app(config) as app:
        rows = app.moderation.rules()
    return emit_rows(args, rows,
                     ["id", "name", "rule_type", "category", "severity", "action", "enabled"])


def cmd_moderation_add_rule(args, config) -> int:
    pattern = _text_or_file(args, "pattern", "pattern_file")
    if not pattern.strip():
        raise ValueError("the rule pattern cannot be empty")
    with open_app(config) as app:
        row = app.moderation.add_rule(
            args.name, pattern,
            rule_type=args.type, category=args.category,
            severity=args.severity, action=args.action, actor="cli",
        )
    return emit_result(args, row, f"moderation rule #{row['id']} added ({row['action']})")


def cmd_moderation_toggle(args, config, enabled: bool) -> int:
    with open_app(config) as app:
        changed = app.moderation.toggle_rule(args.rule_id, enabled, actor="cli")
    if not changed:
        raise ValueError(f"moderation rule #{args.rule_id} not found")
    return emit_result(args, {"id": args.rule_id, "enabled": enabled},
                       f"rule #{args.rule_id} {'enabled' if enabled else 'disabled'}")


def cmd_moderation_inspect(args, config) -> int:
    text = _text_or_file(args)
    media = [part.strip() for part in (args.media or "").split(",") if part.strip()]
    if not text.strip() and not media:
        raise ValueError("give --text, --file or --media")
    with open_app(config) as app:
        verdict = app.moderation.inspect(text=text, media=media)
    message = ("allowed" if verdict["allowed"]
               else f"{verdict['action']}: {verdict['rule']} ({verdict['reason_fa']})")
    return emit_result(args, verdict, message)


def cmd_moderation_events(args, config) -> int:
    with open_app(config) as app:
        rows = app.moderation.events(args.limit, unreviewed_only=args.unreviewed)
    return emit_rows(
        args, rows,
        ["id", "customer_id", "classification", "action_taken", "category", "rule_triggered",
         "reviewed", "created_at"],
    )


def cmd_moderation_review(args, config) -> int:
    with open_app(config) as app:
        reviewed = app.moderation.review(args.event_id, actor="cli")
    if not reviewed:
        raise ValueError(f"moderation event #{args.event_id} not found")
    return emit_result(args, {"id": args.event_id, "reviewed": True},
                       f"event #{args.event_id} marked reviewed")


# -------------------------------------------------------------------- helpers


def cmd_helpers_list(args, config) -> int:
    with open_app(config) as app:
        rows = app.helpers.list_helpers()
    return emit_rows(args, rows,
                     ["id", "telegram_user_id", "username", "status", "completed_tasks_count",
                      "active_batch_number"])


def cmd_helpers_import(args, config) -> int:
    """Load the owner's groups into the HELP-2026 cooperation list."""
    text = _text_or_file(args)
    with open_app(config) as app:
        result = app.import_destinations(
            text, getattr(args, "account", None) or None, helper_pool=True
        )
    imported = len(result["imported"])
    existing = len(result["existing"])
    errors = len(result["errors"])
    return emit_result(
        args, result,
        f"{imported} گروه به لیست همکاری اضافه شد، {existing} تکراری، {errors} خطا",
    )


def cmd_helpers_register(args, config) -> int:
    with open_app(config) as app:
        row = app.helpers.register(
            args.telegram_id, username=args.username or "",
            full_name=args.name or "", actor="cli",
        )
    return emit_result(args, row,
                       f"helper #{row['id']} registered ({row['telegram_user_id']})")


def cmd_helpers_assign(args, config) -> int:
    with open_app(config) as app:
        result = app.helpers.assign_batch(args.helper_id, size=args.size, actor="cli")
    if not result.get("ok"):
        return emit_result(args, result, f"no task assigned: {result.get('reason')}")
    return emit_result(
        args, result,
        f"helper #{args.helper_id}: {result['size']} task(s) in batch {result['batch_number']}",
    )


def cmd_helpers_tasks(args, config) -> int:
    with open_app(config) as app:
        rows = app.helpers.tasks(helper_id=args.helper, status=args.status, limit=args.limit)
    return emit_rows(
        args, rows,
        ["id", "helper", "destination", "batch_number", "status", "last_error"],
    )


def cmd_helpers_set_task(args, config) -> int:
    with open_app(config) as app:
        row = app.helpers.set_task_status(
            args.task_id, args.status, error=args.error or "", actor="cli"
        )
    return emit_result(args, row, f"task #{row['id']}: {row['previous']} -> {row['status']}")


def cmd_helpers_verify(args, config) -> int:
    with open_app(config) as app:
        row = app.helpers.verify(app, args.task_id)
    return emit_result(args, row, f"task #{row['id']}: {row['status']}")


# ---------------------------------------------------------------- repetition


def cmd_chains_list(args, config) -> int:
    with open_app(config) as app:
        customer_id = None
        if args.customer:
            customer_id = resolve_customer(app, args.customer)["id"]
        rows = app.repetition.list_chains(customer_id)
    return emit_rows(
        args, rows,
        ["id", "customer_id", "name", "enabled", "interval_minutes", "max_repetitions",
         "repetitions_completed", "status", "messages"],
    )


def cmd_chains_create(args, config) -> int:
    with open_app(config) as app:
        customer = resolve_customer(app, args.customer)
        row = app.repetition.create_chain(
            customer["id"], args.name,
            interval_minutes=args.interval,
            max_repetitions=args.max,
            actor="cli",
        )
    return emit_result(args, row, f"chain #{row['id']} created for {customer['code']}")


def cmd_chains_messages(args, config) -> int:
    with open_app(config) as app:
        rows = app.repetition.messages(args.chain_id)
    return emit_rows(args, rows,
                     ["id", "text", "media_path", "media_type", "enabled", "send_count"])


def cmd_chains_add_message(args, config) -> int:
    text = _text_or_file(args)
    if not text.strip() and not args.media:
        raise ValueError("a chain message needs --text/--file or --media")
    with open_app(config) as app:
        row = app.repetition.add_message(
            args.chain_id, text=text or None, media_path=args.media or None,
            media_type=args.media_type or None, actor="cli",
        )
    return emit_result(args, row, f"message #{row['id']} added to chain #{args.chain_id}")


def cmd_chains_toggle(args, config, enabled: bool) -> int:
    with open_app(config) as app:
        changed = app.repetition.set_chain_enabled(args.chain_id, enabled, actor="cli")
    if not changed:
        raise ValueError(f"chain #{args.chain_id} not found")
    return emit_result(args, {"id": args.chain_id, "enabled": enabled},
                       f"chain #{args.chain_id} {'enabled' if enabled else 'disabled'}")


def cmd_chains_interval(args, config) -> int:
    with open_app(config) as app:
        changed = app.repetition.set_interval(args.chain_id, args.minutes, actor="cli")
    if not changed:
        raise ValueError(f"chain #{args.chain_id} not found")
    return emit_result(args, {"id": args.chain_id, "interval_minutes": args.minutes},
                       f"chain #{args.chain_id}: every {args.minutes} minute(s)")


def cmd_chains_run(args, config) -> int:
    with open_app(config) as app:
        result = app.repetition.run_cycle(
            args.chain_id, dry_run=not args.apply, actor="cli"
        )
    mode = "dry-run" if not args.apply else "queued"
    message = f"chain #{args.chain_id} ({mode}): {result.get('reason') or result.get('queued', 0)}"
    return emit_result(args, result, message)