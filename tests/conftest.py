from __future__ import annotations

import pytest

from mpp.app import App
from mpp.config import (
    AppConfig,
    BackupConfig,
    DatabaseConfig,
    InstagramConfig,
    LoggingConfig,
    MockConfig,
    SchedulerConfig,
    SecurityConfig,
    TelegramConfig,
)
from mpp.core import IncomingMessage, Route
from mpp.database.clock import utcnow


def make_config(tmp_path) -> AppConfig:
    data_dir = tmp_path / "data"
    return AppConfig(
        root=tmp_path,
        data_dir=data_dir,
        db=DatabaseConfig(url=f"sqlite:///{(data_dir / 'mpp.db').as_posix()}"),
        scheduler=SchedulerConfig(),
        security=SecurityConfig(
            master_key_path=data_dir / "keys" / "master.key",
            allow_plaintext_fallback=True,
        ),
        mock=MockConfig(enabled=True, latency_ms=0),
        telegram=TelegramConfig(),
        instagram=InstagramConfig(),
        backup=BackupConfig(dir=data_dir / "backups"),
        logging=LoggingConfig(dir=tmp_path / "logs"),
        mock_mode=True,
        allow_external_staging=False,
    )


@pytest.fixture
def config(tmp_path, monkeypatch):
    monkeypatch.delenv("MPP_MASTER_KEY", raising=False)
    return make_config(tmp_path)


@pytest.fixture
def app(config):
    application = App(config, configure_logs=False)
    application.init_defaults()
    yield application
    application.close()


@pytest.fixture
def source_id(app) -> int:
    from mpp.database import Source

    with app.db.session() as session:
        source = session.query(Source).filter(Source.platform == "mock").first()
        return source.id


def ingest(app, source_id: int, text: str = "سلام", media=None, suffix: str = "1"):
    result = app.content.ingest(
        IncomingMessage(
            source_id=source_id,
            source_message_id=f"test-{suffix}",
            date=utcnow(),
            text=text,
            media=media or [],
            raw={"test": True},
        )
    )
    return result


def make_delivery(app, source_id: int, text: str = "سلام", media=None,
                  destination_external_id: str = "@mock-channel", suffix: str = "1"):
    from mpp.database import Account, Destination

    with app.db.session() as session:
        destination = (
            session.query(Destination)
            .filter(Destination.external_id == destination_external_id)
            .first()
        )
        if destination is None:
            account = session.query(Account).filter(Account.platform == "mock").first()
            destination = Destination(
                platform="mock",
                external_id=destination_external_id,
                title=destination_external_id,
                kind="channel",
                assigned_account_id=account.id,
                enabled=True,
            )
            session.add(destination)
            session.commit()
        destination_id = destination.id
        account_id = destination.assigned_account_id

    result = ingest(app, source_id, text=text, media=media, suffix=suffix)
    app.queue.enqueue(result.message_id, [Route(destination_id, "channel_post")])
    claimed = app.queue.claim_next(account_id)
    assert claimed is not None
    return claimed


# ------------------------------------------------------------------ headless Tk
# Several tests build the real DesktopApp to check its widgets. On a developer
# machine the created Tk root maps a visible window, so every test run flashes
# the owner's screen. Withdraw each root as soon as it is created; the tests
# only ever call update()/after() on it, which works while withdrawn.
@pytest.fixture(autouse=True, scope="session")
def _no_tk_windows(monkeypatch_session=None):
    import tkinter

    original = tkinter.Tk

    class _HiddenTk(original):  # type: ignore[misc, valid-type]
        def __init__(self, *args, **kwargs):
            super().__init__(*args, **kwargs)
            try:
                self.withdraw()
            except Exception:  # noqa: BLE001 - a display-less box is fine too
                pass

    tkinter.Tk = _HiddenTk
    try:
        yield
    finally:
        tkinter.Tk = original
