"""UI tests: build the real Tkinter window and refresh every page.

These run on the local Windows desktop (Tk 8.6). When no display is available
(e.g. a headless CI box) the test skips instead of failing.
"""

from __future__ import annotations

import threading
import time

import pytest

tk = pytest.importorskip("tkinter")

from mpp.admin.desktop import PAGES, DesktopApp  # noqa: E402
from mpp.database import Delivery  # noqa: E402
from tests.conftest import make_delivery  # noqa: E402


@pytest.fixture
def desktop(app):
    # This Windows Python occasionally fails the very first Tk() with "Can't
    # find a usable init.tcl" (a transient file/handle hiccup). One retry keeps
    # the real UI test running; a genuinely headless box still skips.
    last_error: tk.TclError | None = None
    for _attempt in range(2):
        try:
            window = DesktopApp(app, refresh_ms=60000)
            break
        except tk.TclError as exc:  # pragma: no cover - environment specific
            last_error = exc
            time.sleep(0.2)
    else:  # pragma: no cover - headless environment
        pytest.skip(f"Tk display unavailable: {last_error}")
    yield window
    window.close()


def test_every_page_builds_and_refreshes(desktop):
    for key in PAGES:
        desktop.show(key)
        assert desktop._current == key
        page = desktop._pages[key]
        page.refresh()
    desktop.refresh()
    desktop.set_status("آزمون", "ok")
    assert desktop.status_var.get() == "آزمون"


def test_background_status_thread_builds_a_snapshot(desktop):
    """Smoke test: the off-Tk worker thread starts, snapshots and stops."""
    desktop._stop_worker.clear()
    worker = threading.Thread(
        target=desktop._status_loop, name="mpp-status-test", daemon=True
    )
    worker.start()
    try:
        deadline = time.time() + 15
        while time.time() < deadline and desktop._status_queue.empty():
            time.sleep(0.05)
        assert not desktop._status_queue.empty(), "the worker produced no snapshot"
        desktop._drain_status()
        assert isinstance(desktop._snapshot, dict)
        assert "status" in desktop._snapshot and "monitoring" in desktop._snapshot
    finally:
        desktop._stop_worker.set()
        worker.join(timeout=10)
    assert not worker.is_alive()


def test_dashboard_renders_cards_from_the_engine(desktop):
    desktop.show("dashboard")
    page = desktop._pages["dashboard"]
    cards = page.cards_frame.winfo_children()
    assert len(cards) == 12
    assert "سلامت کلی سامانه" in page.banner_title.cget("text")


def test_groups_page_lists_a_real_group(desktop, app, source_id):
    make_delivery(app, source_id, destination_external_id="@@ui-group", suffix="ui-1")
    desktop.show("groups")
    page = desktop._pages["groups"]
    rows = page.tree.get_children()
    assert rows
    titles = [page.tree.item(item, "values")[-1] for item in rows]
    assert any("@@ui-group" in str(title) for title in titles)


def test_customers_page_creates_and_shows_a_customer(desktop, app):
    desktop.show("customers")
    page = desktop._pages["customers"]
    page.new_code.set("ui-customer")
    page.new_name.set("مشتری رابط")
    page.new_credits.set("5")
    page._create_customer()
    assert page.tree.get_children()
    detail = page.detail_title.cget("text")
    assert "ui-customer" in detail


def test_customer_notify_group_can_be_set_from_the_ui(desktop, app):
    desktop.show("customers")
    page = desktop._pages["customers"]
    page.new_code.set("ui-notify")
    page.new_credits.set("2")
    page._create_customer()
    label = next(iter(page._notify_map))
    page.notify_var.set(label)
    page._set_notify()
    customer = app.customers.list_customers()[0]
    assert customer["notify_destination_id"] == page._notify_map[label]


def test_emergency_controls_call_the_backend(desktop, app):
    desktop.show("emergency")
    page = desktop._pages["emergency"]
    page._pause()
    assert app.is_forwarding_paused() is True
    page._resume()
    assert app.is_forwarding_paused() is False
    app.set_global_stop(True)
    page.refresh()
    assert "فعال" in page.stop_state.cget("text")
    app.set_global_stop(False)


def test_header_pill_prefers_global_stop_over_other_health_signals(
    desktop, app, source_id
):
    claimed = make_delivery(
        app, source_id, destination_external_id="@@ui-pill", suffix="ui-3"
    )
    with app.db.session() as session:
        delivery = session.get(Delivery, claimed.delivery_id)
        delivery.status = "failed"
        delivery.last_error_code = "PERMISSION_DENIED"
        session.commit()
    desktop.show("dashboard")
    app.set_global_stop(True)
    desktop.refresh()
    assert "توقف سراسری" in desktop.pills["health"].cget("text")
    app.set_global_stop(False)


def test_account_groups_tab_renders_on_a_hidden_root(app):
    """Smoke test: the tab builds and paints on a withdrawn Tk root."""
    from mpp.admin.desktop import AccountGroupsPage

    try:
        root = tk.Tk()
    except tk.TclError as exc:  # pragma: no cover - headless environment
        pytest.skip(f"Tk display unavailable: {exc}")
    root.withdraw()

    class Shell:
        def __init__(self) -> None:
            self.app = app
            self.root = root
            self._closed = False
            self.fonts = {
                "base": ("Tahoma", 10), "small": ("Tahoma", 9),
                "label": ("Tahoma", 9), "h1": ("Tahoma", 16, "bold"),
                "h2": ("Tahoma", 11, "bold"), "value": ("Tahoma", 20, "bold"),
            }
            self.status: list[tuple[str, str]] = []

        def set_status(self, text, tone="muted"):
            self.status.append((text, tone))

        def flash(self, text, tone="muted"):
            self.status.append((text, tone))

        def run_async(self, *_args, **_kwargs):
            return False

    shell = Shell()
    try:
        page = AccountGroupsPage(shell, root)
        page.pack(fill="both", expand=True)
        page._applied(
            {
                "ok": True,
                "source": "export",
                "counts": {"total": 2, "group": 2, "channel": 0,
                           "with_link": 2, "public": 1},
                "account": {"name": "کاربر تست", "username": "tester",
                            "phone_masked": "***", "bio": ""},
                "bio_links": [],
                "rows": [
                    {"title": "گروه عضو", "kind": "group", "external_id": "-1001",
                     "link": "https://t.me/joined_group", "username": "joined_group",
                     "extra_links": [], "members": 3, "note": "", "left": False,
                     "source": "export"},
                    {"title": "گروه خارج‌شده", "kind": "group", "external_id": "-1002",
                     "link": "https://t.me/c/1002", "username": "", "extra_links": [],
                     "members": 0, "note": "", "left": True, "source": "export"},
                ],
            }
        )
        root.update_idletasks()
        assert len(page.tree.get_children()) == 1
        assert "۱ مورد" in page.summary.cget("text")
        assert "پنهان" in page.summary.cget("text")

        page.include_left.set(True)
        page._render()
        root.update_idletasks()
        assert len(page.tree.get_children()) == 2
        assert "۲ مورد" in page.summary.cget("text")
        assert "پنهان" not in page.summary.cget("text")

        page.tree.selection_set("0")
        page._copy_selected()
        assert shell.status[-1][0] == "لینک کپی شد."
    finally:
        root.destroy()


def test_errors_page_shows_classification(desktop, app, source_id):
    claimed = make_delivery(
        app, source_id, destination_external_id="@@ui-err", suffix="ui-2"
    )
    with app.db.session() as session:
        delivery = session.get(Delivery, claimed.delivery_id)
        delivery.status = "failed"
        delivery.last_error_code = "PERMISSION_DENIED"
        session.commit()
    desktop.show("errors")
    page = desktop._pages["errors"]
    assert page.tree.get_children()
    values = [
        page.tree.item(item, "values") for item in page.tree.get_children()
    ]
    assert any("دائمی" in str(row) for row in values)
