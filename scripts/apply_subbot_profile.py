"""Stamp the official profile (name, bio, about, avatar) onto every sub-bot.

Run against a specific installation:

    python scripts/apply_subbot_profile.py \
        --config "C:/Users/ali/AppData/Local/MultiPlatformPublisher/config/settings.toml"
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from mpp.app import App  # noqa: E402
from mpp.config import load_config  # noqa: E402
from mpp.sub_bots import (  # noqa: E402
    DEFAULT_PROFILE,
    SubBotService,
)


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--config", required=True)
    parser.add_argument(
        "--photo",
        default="",
        help="One avatar for every bot (default: each bot's own car photo)",
    )
    args = parser.parse_args()

    config = load_config(Path(args.config))
    # Empty means "the shipped picture for this bot": each sub-bot then wears
    # its own car from <data>/branding/avatars instead of one shared avatar.
    photo = str(args.photo or "").strip()
    if photo and not Path(photo).is_file():
        print(f"missing avatar: {photo}")
        return 2

    app = App(config, configure_logs=False)
    try:
        service = SubBotService(app)
        rows = service.list_bots()
        print(f"sub-bots: {len(rows)}")
        for row in rows:
            account_id = int(row["account_id"])
            payload = dict(row["config"])
            payload["profile"] = dict(DEFAULT_PROFILE, photo=photo)
            result = service.save(account_id, payload)
            who = row.get("username") or row.get("label") or account_id
            print(
                f"  @{who}: ok={result.get('ok')} "
                f"applied={','.join(result.get('profile', {}).get('applied', []))} "
                f"error={result.get('error', '')}"
            )
    finally:
        app.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
