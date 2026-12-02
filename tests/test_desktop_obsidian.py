"""Dark Obsidian desktop: eight operational tabs, worker queue, validation."""

from __future__ import annotations

import threading
import time

import pytest

tk = pytest.importorskip("tkinter")

from mpp.admin import desktop
from mpp.admin.desktop import (
    DesktopApp,
    LivePage,
    ValidationError,
    require_int,
    require_text,
)

OPERATIONAL_TABS = (
    "bots",
    "api_sessions",
    "tunnels",
    "customers",
    "quota",
    "chains",
    "moderation",
    "helpers",
)


@pytest.fixture
def window(app):
    last_error: tk.TclError | None = None
    for _attempt in range(2):
        try:
            desktop_window = DesktopApp(app, refresh_ms=60000)
            break
        except tk.TclError as exc:  # pragma: no cover - headless box
            last_error = exc
            time.sleep(0.2)
    else:  # pragma: no cover - headless environment
        pytest.skip(f"Tk display unavailable: {last_error}")
    yield desktop_window
    desktop_window.close()


def _wait(window: DesktopApp, event: threading.Event, timeout: float = 8.0) -> bool:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline and not event.is_set():
        window.root.update()
        window._poll_tasks()
        time.sleep(0.02)
    return event.is_set()


def test_eight_operational_tabs_are_registered():
    assert set(OPERATIONAL_TABS) <= set(desktop.PAGES)
    nav = dict(desktop.NAV_ITEMS)
    for key in OPERATIONAL_TABS:
        assert key in nav


def test_every_operational_tab_builds_and_applies_live_data(window):
    for key in OPERATIONAL_TABS:
        window.show(key)
        page = window._pages[key]
        if isinstance(page, LivePage):
            page.apply(page.load())
        else:
            page.refresh()
        assert page.winfo_exists()
    assert window._current == OPERATIONAL_TABS[-1]


def test_background_work_never_blocks_the_ui_thread(window):
    seen: dict[str, object] = {}
    finished = threading.Event()

    def work():
        seen["thread"] = threading.current_thread().name
        time.sleep(0.25)
        return 42

    def done(result):
        seen["result"] = result
        finished.set()

    started = time.monotonic()
    assert window.run_async("آزمون پس‌زمینه", work, done) is True
    elapsed = time.monotonic() - started

    assert elapsed < 0.15, f"run_async blocked the caller for {elapsed:.3f}s"
    assert "mpp-task" in str(seen["thread"])
    assert _wait(window, finished)
    assert seen["result"] == 42
    assert window._busy == 0


def test_worker_errors_reach_the_ui_callback(window):
    seen: list[BaseException] = []
    finished = threading.Event()

    def boom():
        raise ZeroDivisionError("boom")

    def failed(exc):
        seen.append(exc)
        finished.set()

    window.run_async("عملیات خطادار", boom, None, failed)
    assert _wait(window, finished)
    assert isinstance(seen[0], ZeroDivisionError)
    assert window._busy == 0


def test_tree_sorting_is_numeric_and_toggleable(window):
    tree = desktop.build_tree(window.content, ("نام", "مقدار"), height=3)
    desktop.fill_tree(
        tree,
        [(1, ("ب", "۲"), None), (2, ("الف", "۱۰"), None), (3, ("ج", "۳"), None)],
    )
    desktop.sort_tree(tree, "مقدار")
    assert [tree.set(item, "مقدار") for item in tree.get_children()] == ["۲", "۳", "۱۰"]
    desktop.sort_tree(tree, "مقدار", reverse=True)
    assert [tree.set(item, "مقدار") for item in tree.get_children()] == ["۱۰", "۳", "۲"]


def test_form_validation_runs_before_any_service_call():
    assert require_int("۱۲", "تعداد") == 12
    assert require_text("  مقدار  ", "نام") == "مقدار"
    with pytest.raises(ValidationError):
        require_int("دوازده", "تعداد")
    with pytest.raises(ValidationError):
        require_int("-1", "تعداد", minimum=0)
    with pytest.raises(ValidationError):
        require_text("   ", "نام")


def test_session_tab_never_renders_the_api_hash(window, app):
    secret = "s" * 40
    app.api_credentials.add("desk-secret-check", 98765, secret)
    window.show("api_sessions")
    page = window._pages["api_sessions"]
    page.apply(page.load())

    rendered = []
    for tree in (page.cred_tree, page.tree):
        for item in tree.get_children():
            rendered.extend(str(value) for value in tree.item(item, "values"))
    text = " ".join(rendered)
    assert secret not in text
    assert "••••••••" in text


def test_bot_form_rejects_a_malformed_token_before_calling_the_service(
    window, app, monkeypatch
):
    calls: list[tuple] = []
    monkeypatch.setattr(app.bots, "add", lambda *args, **kwargs: calls.append(args))
    window.show("bots")
    page = window._pages["bots"]
    page.token_var.set("not-a-token")
    page._add()
    assert calls == []
    assert "قالب" in window.status_var.get()


def test_customer_plans_can_be_saved_and_assigned_from_the_ui(window, app):
    window.show("customers")
    page = window._pages["customers"]
    page.plan_code.set("ui-plan")
    page.plan_name.set("پلن رابط کاربری")
    page.plan_groups.set("۳")
    page._save_plan()
    saved = app.plans.get("ui-plan")
    assert saved is not None and saved["group_limit"] == 3

    customer = app.customers.create_customer("ui-plan-customer", initial_credits=1)
    page.refresh()
    page.tree.selection_set(str(customer["id"]))
    page.plan_assign.set("ui-plan")
    page._assign_plan()
    detail = app.customers.get_customer(customer["id"])
    assert detail["plan_code"] == "ui-plan"
    assert detail["group_limit"] == 3


def test_close_waits_for_in_flight_worker_actions(window):
    window.run_async("کار کوتاه", lambda: time.sleep(0.2), lambda _result: None)
    assert window._task_threads
    window.close()
    assert all(not thread.is_alive() for thread in window._task_threads)


def test_close_stops_the_snapshot_worker_and_marks_the_window_closed(window):
    window._stop_worker.clear()
    worker = threading.Thread(target=window._status_loop, name="mpp-status-test", daemon=True)
    window._worker = worker
    worker.start()

    window.close()

    assert window._closed is True
    assert not worker.is_alive()
