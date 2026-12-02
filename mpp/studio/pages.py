"""Studio pages: each one renders a slice of the console snapshot."""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any

from PySide6.QtCore import Qt, QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (
    QDialog,
    QDialogButtonBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPlainTextEdit,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from . import theme, widgets
from ..identity import customer_label
from .context import StudioContext
from .formatting import fa_int, fa_money, since, timestamp, truncate
from .widgets import Card, KeyValue, StatCard, Table


def _button(text: str, slot, *, kind: str = "") -> QPushButton:
    button = QPushButton(text)
    if kind:
        button.setObjectName(kind)
    button.setCursor(Qt.PointingHandCursor)
    button.clicked.connect(slot)
    return button


def _state_badge(ok: bool, ok_text: str, bad_text: str) -> QLabel:
    return widgets.badge(ok_text if ok else bad_text, "ok" if ok else "bad")


def _metric_total(metrics: dict[str, Any]) -> int:
    return sum(
        int(value)
        for value in (metrics or {}).values()
        if isinstance(value, int) and not isinstance(value, bool)
    )


class BasePage(QWidget):
    title = ""
    subtitle = ""

    def __init__(self, ctx: StudioContext) -> None:
        super().__init__()
        self.ctx = ctx
        self.setObjectName("Page")
        root = QVBoxLayout(self)
        root.setContentsMargins(24, 20, 24, 18)
        root.setSpacing(14)

        head = QHBoxLayout()
        head.setSpacing(10)
        titles = QVBoxLayout()
        titles.setSpacing(2)
        titles.addWidget(widgets.label(self.title, "H1"))
        if self.subtitle:
            titles.addWidget(widgets.label(self.subtitle, "Muted"))
        head.addLayout(titles, 1)

        self.updated = widgets.label("—", "MutedSmall")
        head.addWidget(self.updated, 0, Qt.AlignVCenter)
        head.addWidget(
            _button("به‌روزرسانی", self.ctx.refresh, kind="NavMini"),
            0,
            Qt.AlignVCenter,
        )
        root.addLayout(head)

        self.body = QVBoxLayout()
        self.body.setSpacing(14)
        root.addLayout(self.body, 1)

    def apply(self, snapshot: dict[str, Any]) -> None:  # pragma: no cover - UI hook
        at = snapshot.get("at")
        if at:
            self.updated.setText("آخرین به‌روزرسانی: " + timestamp(at))


# --------------------------------------------------------------------- overview
class OverviewPage(BasePage):
    title = "داشبورد عملیات"
    subtitle = "نمای زندهٔ صف انتشار، شبکه و دستیار هوشمند"

    def __init__(self, ctx: StudioContext) -> None:
        super().__init__(ctx)

        stats = QHBoxLayout()
        stats.setSpacing(12)
        self.card_pending = StatCard("در صف انتشار", "—", "منتظر ارسال", theme.PRIMARY, "send")
        self.card_active = StatCard("در حال ارسال", "—", "کارهای فعال", theme.ACCENT, "activity")
        self.card_customers = StatCard("مشتریان", "—", "اشتراک فعال", theme.SUCCESS, "users")
        self.card_bots = StatCard("ربات‌ها", "—", "زیرربات در حال دریافت", theme.WARNING, "bot")
        for card in (self.card_pending, self.card_active, self.card_customers, self.card_bots):
            stats.addWidget(card, 1)
        self.body.addLayout(stats)

        middle = QHBoxLayout()
        middle.setSpacing(14)

        left = QVBoxLayout()
        left.setSpacing(14)
        self.pipeline = Card("وضعیت انتشار", "صف، بازبینی و سرعت پردازش")
        self.pipeline_chips = widgets.chip_row([("—", "muted")])
        self.pipeline.add(self.pipeline_chips)
        self.pipeline_metrics = widgets.MetricStrip(
            [("در صف", "—"), ("در حال ارسال", "—"), ("نیازمند بازبینی", "—"), ("نامشخص", "—")]
        )
        self.pipeline.add(self.pipeline_metrics)
        self.pipeline.add(widgets.divider())
        self.bars = widgets.Bars(84)
        self.pipeline.add(self.bars)
        self.kv_rate = KeyValue("نرخ پردازش", "—")
        self.kv_backlog = KeyValue("عقب‌ماندگی صف", "—")
        self.kv_eta = KeyValue("زمان تقریبی تخلیه", "—")
        for row in (self.kv_rate, self.kv_backlog, self.kv_eta):
            self.pipeline.add(row)
        left.addWidget(self.pipeline, 1)

        self.events = Card("آخرین رویدادها", "از دفتر audit")
        self.events_table = Table(["زمان", "اقدام", "توسط", "هدف"])
        self.events_table.setMinimumHeight(210)
        self.events.add(self.events_table)
        left.addWidget(self.events, 1)

        right = QVBoxLayout()
        right.setSpacing(14)
        self.network = Card("مسیر شبکه")
        self.net_badges = widgets.chip_row([("—", "muted")])
        self.network.add(self.net_badges)
        self.kv_listener = KeyValue("لیسنر", "—", mono=True)
        self.kv_ping = KeyValue("پینگ آخرین تست", "—")
        self.kv_test = KeyValue("آخرین بررسی", "—")
        for row in (self.kv_listener, self.kv_ping, self.kv_test):
            self.network.add(row)
        self.network.add(
            _button("مدیریت شبکه", lambda: self.ctx.navigate and self.ctx.navigate("network"),
                    kind="NavMini")
        )
        right.addWidget(self.network)

        self.assistant = Card("دستیار هوشمند")
        self.ai_badges = widgets.chip_row([("—", "muted")])
        self.assistant.add(self.ai_badges)
        self.kv_model = KeyValue("مدل", "—", mono=True)
        self.kv_usage = KeyValue("مصرف امروز", "—")
        self.kv_blocked = KeyValue("درخواست مسدود", "—")
        for row in (self.kv_model, self.kv_usage, self.kv_blocked):
            self.assistant.add(row)
        self.assistant.add(
            _button("تنظیمات دستیار", lambda: self.ctx.navigate and self.ctx.navigate("ai"),
                    kind="NavMini")
        )
        right.addWidget(self.assistant)

        self.bots_card = Card("ربات‌های زیرمجموعه")
        self.bots_box = QVBoxLayout()
        self.bots_box.setSpacing(6)
        self.bots_card.add_layout(self.bots_box)
        right.addWidget(self.bots_card, 1)

        middle.addLayout(left, 2)
        middle.addLayout(right, 1)
        self.body.addLayout(middle, 1)

    def apply(self, snapshot: dict[str, Any]) -> None:
        super().apply(snapshot)
        console = snapshot.get("console") or {}
        status = console.get("status") or {}
        queue = console.get("queue") or {}
        lag = console.get("queue_lag") or {}
        metrics = console.get("metrics") or {}
        customers = console.get("customers") or []
        bots = console.get("sub_bots") or []
        ai = snapshot.get("ai") or {}
        quota = snapshot.get("quota") or {}
        tunnel = console.get("tunnel") or {}

        self.card_pending.set_value(fa_int(queue.get("pending", 0)))
        self.card_active.set_value(fa_int(queue.get("active_jobs", 0)))
        active_customers = sum(
            1 for row in customers if str(row.get("subscription_status")) in {"active", "trial"}
        )
        self.card_customers.set_value(fa_int(len(customers)))
        self.card_customers.caption and self.card_customers.caption.setText(
            f"{fa_int(active_customers)} اشتراک فعال"
        )
        running = sum(1 for row in bots if row.get("running"))
        self.card_bots.set_value(f"{fa_int(running)}/{fa_int(len(bots))}")

        chips = [
            ("توقف سراسری" if status.get("global_stop") else "انتشار فعال",
             "bad" if status.get("global_stop") else "ok"),
            ("حالت آزمایشی" if status.get("mock_mode") else "ارسال واقعی",
             "warn" if status.get("mock_mode") else "info"),
            ("پروکسی تنظیم‌شده" if status.get("proxy_configured") else "بدون پروکسی",
             "info" if status.get("proxy_configured") else "warn"),
        ]
        self._set_chips(self.pipeline_chips, chips)

        self.pipeline_metrics.set_value("در صف", fa_int(queue.get("pending", 0)))
        self.pipeline_metrics.set_value("در حال ارسال", fa_int(queue.get("publishing", 0)))
        self.pipeline_metrics.set_value("نیازمند بازبینی", fa_int(queue.get("needs_manager_review", 0)))
        self.pipeline_metrics.set_value("نامشخص", fa_int(queue.get("unknown_result", 0)))

        ordered = sorted(
            ((key, int(value)) for key, value in metrics.items()
             if isinstance(value, int) and not isinstance(value, bool)),
            key=lambda item: item[1],
            reverse=True,
        )[:8]
        self.bars.set_values([value for _key, value in ordered])
        self.kv_rate.set_value(f"{fa_int(lag.get('rate_per_min', 0))} در دقیقه")
        self.kv_backlog.set_value(f"{fa_int(lag.get('backlog', 0))} پیام")
        eta = lag.get("eta_seconds")
        self.kv_eta.set_value(
            "—" if not eta else f"{fa_int(int(eta) // 60)} دقیقه"
        )

        audit = console.get("audit") or []
        self.events_table.set_rows(
            [
                (
                    since(row.get("created_at")),
                    truncate(row.get("action"), 34),
                    truncate(row.get("actor"), 22),
                    truncate(row.get("target"), 24),
                )
                for row in audit[:9]
            ]
        )

        net_chips = [
            ("تونل متصل" if tunnel.get("running") else "تونل قطع",
             "ok" if tunnel.get("running") else "bad"),
            ("SOCKS5 آماده" if tunnel.get("socks_ready") else "SOCKS5 خاموش",
             "ok" if tunnel.get("socks_ready") else "warn"),
            ("تلگرام سالم" if tunnel.get("telegram_ready") else "تلگرام نامطمئن",
             "ok" if tunnel.get("telegram_ready") else "warn"),
        ]
        self._set_chips(self.net_badges, net_chips)
        self.kv_listener.set_value(str(tunnel.get("listener") or "—"))
        ping = tunnel.get("ping_ms") or tunnel.get("last_test_ms")
        self.kv_ping.set_value(f"{fa_int(ping)} ms" if ping else "—")
        self.kv_test.set_value(
            ("موفق · " if tunnel.get("last_test_ok") else "ناموفق · ")
            + since(tunnel.get("last_test_at"))
            if tunnel.get("last_test_at") else "—"
        )

        ai_chips = [
            ("دستیار فعال" if ai.get("enabled") else "دستیار خاموش",
             "ok" if ai.get("enabled") else "bad"),
            ("کلید ثبت‌شده" if ai.get("api_key_present") else "بدون کلید",
             "ok" if ai.get("api_key_present") else "warn"),
            ("از تونل محلی" if ai.get("proxy_active") else "اتصال مستقیم",
             "info" if ai.get("proxy_active") else "muted"),
        ]
        self._set_chips(self.ai_badges, ai_chips)
        self.kv_model.set_value(str(ai.get("model_name") or "—"))
        self.kv_usage.set_value(
            f"{fa_int(quota.get('requests', 0))} پاسخ · {fa_int(quota.get('tokens', 0))} توکن"
        )
        self.kv_blocked.set_value(fa_int(quota.get("blocked", 0)))

        while self.bots_box.count():
            child = self.bots_box.takeAt(0)
            if child.widget() is not None:
                child.widget().deleteLater()
        if not bots:
            self.bots_box.addWidget(
                widgets.label("هنوز زیررباتی ساخته نشده است.", "Muted")
            )
        for row in bots[:5]:
            line = QWidget()
            layout = QHBoxLayout(line)
            layout.setContentsMargins(0, 2, 0, 2)
            layout.setSpacing(8)
            dot = QLabel("●")
            dot.setStyleSheet(
                f"color: {theme.SUCCESS if row.get('running') else theme.DANGER}; font-size: 12px;"
            )
            name = widgets.label(
                ("@" + row["username"]) if row.get("username") else f"ربات {row.get('account_id')}",
                "H3",
            )
            layout.addWidget(dot)
            layout.addWidget(name, 1)
            layout.addWidget(
                widgets.badge(
                    "🤖 پاسخ هوشمند" if row.get("ai_enabled") else "منوی معمولی",
                    "info" if row.get("ai_enabled") else "muted",
                )
            )
            self.bots_box.addWidget(line)

    @staticmethod
    def _set_chips(holder: QWidget, chips: Sequence[tuple[str, str]]) -> None:
        layout = holder.layout()
        if layout is None:
            return
        while layout.count():
            child = layout.takeAt(0)
            if child.widget() is not None:
                child.widget().deleteLater()
        for text, kind in chips:
            layout.addWidget(widgets.badge(text, kind))
        layout.addStretch(1)


# ------------------------------------------------------------------------ bots
class SubBotsPage(BasePage):
    title = "ربات‌ها"
    subtitle = "زیرربات‌های مشتری، مدیر و سوییچ دستیار هوشمند هر ربات"

    def __init__(self, ctx: StudioContext) -> None:
        super().__init__(ctx)
        self._selected: int | None = None

        actions = Card("زیرربات‌های مشتری", "پاسخ‌گویی، دستیار هوشمند و همگام‌سازی متن رسمی")
        toolbar = QHBoxLayout()
        toolbar.setSpacing(8)
        self.btn_toggle = _button("توقف/شروع پاسخ‌گویی", self._toggle_enabled, kind="NavMini")
        self.btn_ai = _button("سوییچ دستیار هوشمند", self._toggle_ai, kind="PrimaryButton")
        self.btn_sync = _button("همگام‌سازی متن رسمی", self._sync_branding, kind="NavMini")
        for button in (self.btn_toggle, self.btn_ai, self.btn_sync):
            toolbar.addWidget(button)
        toolbar.addStretch(1)
        self.selection_hint = widgets.label("برای عملیات، یک ردیف را انتخاب کنید.", "MutedSmall")
        toolbar.addWidget(self.selection_hint)
        actions.add_layout(toolbar)

        self.table = Table(
            ["ربات", "پاسخ‌گویی", "دستیار", "منو/دکمه", "پاسخ‌ها", "آخرین نظرسنجی", "خطا"]
        )
        self.table.itemSelectionChanged.connect(self._on_select)
        self.table.setMinimumHeight(220)
        actions.add(self.table)
        self.body.addWidget(actions, 1)

        managers = Card("ربات‌های مدیر", "ربات اصلی و بازوهای عملیاتی")
        self.manager_table = Table(["ربات", "نام", "وضعیت", "توکن", "destinations"])
        self.manager_table.setMinimumHeight(150)
        managers.add(self.manager_table)
        self.body.addWidget(managers, 0)

    def _on_select(self) -> None:
        self._selected = self.table.selected_id(0)
        if self._selected is not None:
            self.selection_hint.setText(f"انتخاب‌شده: ربات {fa_int(self._selected)}")

    def _account_id(self) -> int | None:
        return self._selected or self.table.selected_id(0)

    def _toggle_enabled(self) -> None:
        account_id = self._account_id()
        if account_id is None:
            self.ctx.notify.emit("ربات‌ها", "اول یک ربات را انتخاب کنید.", "warn")
            return
        rows = {int(row["account_id"]): row for row in self.ctx.console.get("sub_bots") or []}
        current = bool((rows.get(account_id) or {}).get("enabled"))
        self.ctx.run_action(
            "پاسخ‌گویی ربات",
            lambda: self.ctx.app.sub_bots.set_enabled(account_id, not current),
        )

    def _toggle_ai(self) -> None:
        account_id = self._account_id()
        if account_id is None:
            self.ctx.notify.emit("ربات‌ها", "اول یک ربات را انتخاب کنید.", "warn")
            return
        rows = {int(row["account_id"]): row for row in self.ctx.console.get("sub_bots") or []}
        current = bool((rows.get(account_id) or {}).get("ai_enabled"))
        self.ctx.run_action(
            "دستیار هوشمند ربات",
            lambda: self.ctx.app.sub_bots.set_ai_enabled(account_id, not current),
        )

    def _sync_branding(self) -> None:
        self.ctx.run_action(
            "همگام‌سازی متن رسمی", lambda: self.ctx.app.sub_bots.sync_branding()
        )

    def apply(self, snapshot: dict[str, Any]) -> None:
        super().apply(snapshot)
        bots = snapshot.get("console", {}).get("sub_bots") or []
        rows = []
        for row in bots:
            cell = widgets.badge(
                "🤖 روشن" if row.get("ai_enabled") else "منوی معمولی",
                "info" if row.get("ai_enabled") else "muted",
            )
            rows.append(
                (
                    fa_int(row.get("account_id")),
                    ("@" + row["username"]) if row.get("username") else (row.get("label") or "—"),
                    "دریافت فعال" if row.get("running") else ("فعال" if row.get("enabled") else "خاموش"),
                    cell,
                    f"{fa_int(row.get('menu_count'))} / {fa_int(row.get('button_count'))}",
                    fa_int(row.get("replies")),
                    since(row.get("last_poll_at")),
                    truncate(row.get("last_error") or "—", 46),
                )
            )
        self.table.set_rows([(r[0], r[2], r[3], r[4], r[5], r[6], r[7]) for r in rows])

        managers = snapshot.get("console", {}).get("bots") or []
        self.manager_table.set_rows(
            [
                (
                    fa_int(row.get("id")),
                    truncate(row.get("label") or row.get("username") or "—", 28),
                    "روشن" if row.get("enabled") else "خاموش",
                    "ثبت‌شده" if row.get("has_token") else "ندارد",
                    fa_int(row.get("destinations")),
                )
                for row in managers
            ]
        )


# -------------------------------------------------------------------------- ai
class AiPage(BasePage):
    title = "دستیار هوشمند"
    subtitle = "تنظیمات اتصال، سقف مصرف و راهنمای سیستم دستیار پشتیبانی"

    def __init__(self, ctx: StudioContext) -> None:
        super().__init__(ctx)
        self._ai: dict[str, Any] = {}

        stats = QHBoxLayout()
        stats.setSpacing(12)
        self.stat_state = StatCard("وضعیت", "—", "دستیار پشتیبانی", theme.PRIMARY, "sparkles")
        self.stat_requests = StatCard("درخواست امروز", "—", "پاسخ به مشتری", theme.ACCENT, "activity")
        self.stat_tokens = StatCard("توکن امروز", "—", "مصرف API", theme.WARNING, "chart")
        self.stat_blocked = StatCard("مسدودشده", "—", "بعد از سقف", theme.DANGER, "shield")
        for card in (self.stat_state, self.stat_requests, self.stat_tokens, self.stat_blocked):
            stats.addWidget(card, 1)
        self.body.addLayout(stats)

        self.hint = QLabel("")
        self.hint.setWordWrap(True)
        self.hint.setObjectName("StudioHint")
        self.hint.setVisible(False)
        self.body.addWidget(self.hint)

        columns = QHBoxLayout()
        columns.setSpacing(14)

        settings_card = Card("تنظیمات اتصال", "کلید API هرگز در این صفحه نمایش داده نمی‌شود")
        self.kv_enabled = KeyValue("وضعیت", "—")
        self.kv_key = KeyValue("کلید API", "—")
        self.kv_model = KeyValue("مدل", "—", mono=True)
        self.kv_base = KeyValue("Base URL", "—", mono=True)
        self.kv_route = KeyValue("مسیر شبکه", "—", mono=True)
        self.kv_limits = KeyValue("سقف روزانه", "—")
        for row in (
            self.kv_enabled, self.kv_key, self.kv_model,
            self.kv_base, self.kv_route, self.kv_limits,
        ):
            settings_card.add(row)
        settings_card.add(widgets.divider())

        buttons = QHBoxLayout()
        buttons.setSpacing(8)
        self.btn_toggle = _button("تغییر وضعیت", self._toggle, kind="PrimaryButton")
        buttons.addWidget(self.btn_toggle)
        buttons.addWidget(_button("ثبت کلید API", self._set_key, kind="NavMini"))
        buttons.addWidget(_button("تغییر مدل", self._set_model, kind="NavMini"))
        buttons.addWidget(_button("تغییر Base URL", self._set_base, kind="NavMini"))
        buttons.addWidget(_button("تست اتصال", self.ctx.test_ai, kind="SuccessButton"))
        buttons.addStretch(1)
        settings_card.add_layout(buttons)

        prompt_card = Card("راهنمای سیستم", "پرامپت پایه‌ای که به هر سؤال مشتری اضافه می‌شود")
        self.prompt = QPlainTextEdit()
        self.prompt.setReadOnly(False)
        self.prompt.setMinimumHeight(230)
        self.prompt.setPlaceholderText("راهنمای سیستم را اینجا ویرایش کنید…")
        self.prompt.setStyleSheet(
            f"background: {theme.SURFACE_ALT}; border: 1px solid {theme.BORDER};"
            "border-radius: 10px; padding: 10px; font-size: 12px;"
        )
        prompt_card.add(self.prompt)
        prompt_actions = QHBoxLayout()
        prompt_actions.setSpacing(8)
        self.btn_save_prompt = _button(
            "ذخیره راهنما", self._save_prompt, kind="PrimaryButton"
        )
        prompt_actions.addWidget(self.btn_save_prompt)
        prompt_actions.addStretch(1)
        prompt_card.add_layout(prompt_actions)

        columns.addWidget(settings_card, 2)
        columns.addWidget(prompt_card, 3)
        self.body.addLayout(columns, 1)

        note = widgets.label(
            "سقف‌ها در پنل تلگرام با دکمه‌های «سقف هر کاربر / هر چت / توکن» تنظیم می‌شوند؛ "
            "۰ یعنی بی‌سقف و شمارنده‌ها هر شب از نو محاسبه می‌شوند.",
            "MutedSmall",
        )
        note.setWordWrap(True)
        self.body.addWidget(note)

    def _toggle(self) -> None:
        enabled = bool(self._ai.get("enabled"))
        self.ctx.run_action(
            "وضعیت دستیار",
            lambda: self.ctx.app.ai_assistant.set_enabled(not enabled),
        )

    def _set_key(self) -> None:
        value = _ask_text(
            self, "ثبت کلید API",
            "کلید API را وارد کنید (رمزنگاری‌شده با AES-GCM ذخیره می‌شود):",
            password=True,
        )
        if not value:
            return
        self.ctx.run_action(
            "کلید API", lambda: self.ctx.app.ai_assistant.set_api_key(value)
        )

    def _set_model(self) -> None:
        value = _ask_text(
            self, "نام مدل", "نام مدل (مثلاً gpt-4o-mini):",
            value=str(self._ai.get("model_name") or ""),
        )
        if not value:
            return
        self.ctx.run_action(
            "نام مدل", lambda: self.ctx.app.ai_assistant.set_model(value)
        )

    def _set_base(self) -> None:
        value = _ask_text(
            self, "Base URL", "آدرس پایهٔ OpenAI-compatible:",
            value=str(self._ai.get("base_url") or ""),
        )
        if not value:
            return
        self.ctx.run_action(
            "Base URL", lambda: self.ctx.app.ai_assistant.set_base_url(value)
        )

    def _save_prompt(self) -> None:
        value = self.prompt.toPlainText().strip()
        self.ctx.run_action(
            "راهنمای سیستم",
            lambda: self.ctx.app.ai_assistant.set_system_prompt(value),
        )

    def apply(self, snapshot: dict[str, Any]) -> None:
        super().apply(snapshot)
        ai = snapshot.get("ai") or {}
        quota = snapshot.get("quota") or {}
        self._ai = ai
        enabled = bool(ai.get("enabled"))
        self.stat_state.set_value("فعال" if enabled else "خاموش")
        self.stat_requests.set_value(fa_int(quota.get("requests", 0)))
        self.stat_tokens.set_value(fa_int(quota.get("tokens", 0)))
        self.stat_blocked.set_value(fa_int(quota.get("blocked", 0)))

        self.kv_enabled.set_value("🟢 فعال" if enabled else "🔴 غیرفعال")
        self.kv_key.set_value(
            f"ثبت‌شده ({ai.get('api_key_masked', '••••')})"
            if ai.get("api_key_present") else "ثبت نشده"
        )
        self.kv_model.set_value(str(ai.get("model_name") or "—"))
        self.kv_base.set_value(str(ai.get("base_url") or "—"))
        self.kv_route.set_value(
            f"تونل محلی · {ai.get('proxy_url')}" if ai.get("proxy_active") else "اتصال مستقیم"
        )
        limits = ai.get("limits") or {}
        self.kv_limits.set_value(
            f"کاربر {fa_int(limits.get('user', 0))} · "
            f"چت {fa_int(limits.get('chat', 0))} · "
            f"توکن {fa_int(limits.get('tokens', 0))}"
        )
        prompt = str(ai.get("system_prompt") or "")
        # Do not overwrite text while the owner is typing in the editor.
        if not self.prompt.hasFocus() and self.prompt.toPlainText() != prompt:
            self.prompt.setPlainText(prompt)
        self._set_hint(self._guidance(ai, snapshot))

    @staticmethod
    def _guidance(ai: dict[str, Any], snapshot: dict[str, Any]) -> list[str]:
        """Concrete next steps, so a network/TLS failure is never a dead end."""
        tunnel = (snapshot.get("console") or {}).get("tunnel") or {}
        error_text = str(tunnel.get("error") or "").upper()
        notes: list[str] = []
        if not ai.get("enabled"):
            notes.append("دستیار خاموش است؛ برای پاسخ خودکار به مشتریان آن را روشن کنید.")
        if not ai.get("api_key_present"):
            notes.append(
                "کلید API ثبت نشده است؛ با دکمهٔ «ثبت کلید API» آن را وارد کنید "
                "(رمزنگاری‌شده ذخیره می‌شود)."
            )
        if "SSL" in error_text or "UNEXPECTED_EOF" in error_text:
            notes.append(
                "خطای TLS/SSL در مسیر تونل دیده شده (UNEXPECTED_EOF)؛ تونل ناپایدار است. "
                "در صفحهٔ «شبکه و تونل» اتصال را دوباره برقرار کنید و «تست سلامت مسیر» بگیرید."
            )
        elif not tunnel.get("running"):
            notes.append(
                "تونل قطع است؛ بدون لیسنر محلی، درخواست‌های دستیار به‌صورت fail-closed رد می‌شوند. "
                "در صفحهٔ «شبکه و تونل» اتصال را برقرار کنید."
            )
        if ai.get("api_key_present") and not tunnel.get("running") and ai.get("proxy_active"):
            notes.append("دستیار از تونل استفاده می‌کند؛ تا اتصال تونل برقرار نشود پاسخ‌ها ناموفق‌اند.")
        return notes

    def _set_hint(self, notes: list[str]) -> None:
        if not notes:
            self.hint.setVisible(False)
            self.hint.setText("")
            return
        self.hint.setText("\n".join(f"• {note}" for note in notes))
        self.hint.setStyleSheet(
            f"background: {theme.WARNING_BG}; color: {theme.WARNING_TEXT};"
            "border-radius: 10px; padding: 10px 14px; font-size: 12px; font-weight: 700;"
        )
        self.hint.setVisible(True)


# --------------------------------------------------------------------- network
class NetworkPage(BasePage):
    title = "شبکه و تونل"
    subtitle = "لیسنر محلی، پروفایل‌های تونل و سلامت مسیر تلگرام"

    def __init__(self, ctx: StudioContext) -> None:
        super().__init__(ctx)
        card = Card("مسیر شبکه")
        self.badges = widgets.chip_row([("—", "muted")])
        card.add(self.badges)
        self.kv_kind = KeyValue("نوع تونل", "—")
        self.kv_listener = KeyValue("لیسنر", "—", mono=True)
        self.kv_pid = KeyValue("PID هسته", "—")
        self.kv_ping = KeyValue("پینگ", "—")
        self.kv_test = KeyValue("آخرین تست", "—")
        self.kv_guidance = KeyValue("راهنما", "—")
        for row in (
            self.kv_kind, self.kv_listener, self.kv_pid,
            self.kv_ping, self.kv_test, self.kv_guidance,
        ):
            card.add(row)
        buttons = QHBoxLayout()
        buttons.setSpacing(8)
        buttons.addWidget(_button("اتصال تونل", self._connect, kind="PrimaryButton"))
        buttons.addWidget(_button("قطع اتصال", self._disconnect, kind="DangerButton"))
        buttons.addWidget(
            _button("تست سلامت مسیر", self._probe, kind="NavMini")
        )
        buttons.addStretch(1)
        card.add_layout(buttons)
        self.body.addWidget(card)

        profiles = Card("پروفایل‌های تونل", "کانفیگ‌های ثبت‌شده و پینگ آخرین اتصال")
        self.table = Table(["#", "نام", "پروتکل", "سرور", "پورت", "فعال", "وضعیت", "پینگ"])
        self.table.setMinimumHeight(220)
        profiles.add(self.table)
        self.body.addWidget(profiles, 1)

    def _connect(self) -> None:
        self.ctx.run_action(
            "اتصال تونل", lambda: self.ctx.app.tunnel_profiles.connect_active()
        )

    def _disconnect(self) -> None:
        self.ctx.run_action("قطع تونل", lambda: self.ctx.app.tunnel_profiles.disconnect())

    def _probe(self) -> None:
        self.ctx.run_action(
            "تست مسیر", lambda: self.ctx.app.tunnel.status(True)
        )

    def apply(self, snapshot: dict[str, Any]) -> None:
        super().apply(snapshot)
        console = snapshot.get("console") or {}
        tunnel = console.get("tunnel") or {}
        chips = [
            ("متصل" if tunnel.get("running") else "قطع", "ok" if tunnel.get("running") else "bad"),
            ("SOCKS5" if tunnel.get("socks_ready") else "SOCKS5 خاموش",
             "ok" if tunnel.get("socks_ready") else "muted"),
            ("HTTP" if tunnel.get("http_ready") else "HTTP خاموش",
             "ok" if tunnel.get("http_ready") else "muted"),
            ("fail-closed" if tunnel.get("fail_closed") else "fail-open",
             "warn" if tunnel.get("fail_closed") else "muted"),
        ]
        layout = self.badges.layout()
        while layout.count():
            child = layout.takeAt(0)
            if child.widget() is not None:
                child.widget().deleteLater()
        for text, kind in chips:
            layout.addWidget(widgets.badge(text, kind))
        layout.addStretch(1)

        self.kv_kind.set_value(str(tunnel.get("kind") or "—"))
        self.kv_listener.set_value(str(tunnel.get("listener") or "—"))
        self.kv_pid.set_value(fa_int(tunnel.get("pid") or 0))
        ping = tunnel.get("ping_ms") or tunnel.get("last_test_ms")
        self.kv_ping.set_value(f"{fa_int(ping)} ms" if ping else "—")
        self.kv_test.set_value(
            ("موفق · " if tunnel.get("last_test_ok") else "ناموفق · ")
            + since(tunnel.get("last_test_at"))
            if tunnel.get("last_test_at") else "—"
        )
        guidance = tunnel.get("guidance") or []
        self.kv_guidance.set_value(
            truncate("؛ ".join(str(item) for item in guidance), 90) if guidance
            else str(tunnel.get("error") or "—")
        )

        self.table.set_rows(
            [
                (
                    fa_int(row.get("id")),
                    truncate(row.get("name") or "—", 28),
                    str(row.get("protocol") or "—"),
                    str(row.get("server_host") or "—"),
                    fa_int(row.get("server_port") or 0),
                    "بله" if row.get("is_active") else "—",
                    str(row.get("last_status") or "—"),
                    f"{fa_int(row.get('last_ping_ms'))} ms" if row.get("last_ping_ms") else "—",
                )
                for row in (console.get("tunnels") or [])
            ]
        )


# ------------------------------------------------------------------- customers
class CustomersPage(BasePage):
    title = "مشتریان و تعرفه"
    subtitle = "اشتراک‌ها، اعتبار و پلن‌های فروش"

    def __init__(self, ctx: StudioContext) -> None:
        super().__init__(ctx)
        customers = Card("مشتریان", "وضعیت اشتراک، اعتبار و سهمیهٔ روزانه")
        self.table = Table(
            ["#", "نام", "پلن", "وضعیت", "اعتبار", "سهمیهٔ باقی‌مانده", "ارسال کل"]
        )
        self.table.setMinimumHeight(240)
        customers.add(self.table)
        self.body.addWidget(customers, 1)

        plans = Card("پلن‌ها", "قیمت، مدت و محدودیت هر پلن")
        self.plans_table = Table(["کد", "نام", "قیمت", "مدت", "گروه", "سهمیه"])
        self.plans_table.setMinimumHeight(170)
        plans.add(self.plans_table)
        self.body.addWidget(plans, 0)

    def apply(self, snapshot: dict[str, Any]) -> None:
        super().apply(snapshot)
        console = snapshot.get("console") or {}
        self.table.set_rows(
            [
                (
                    fa_int(row.get("customer_id")),
                    truncate(customer_label(row) or "—", 30),
                    str(row.get("plan_name") or row.get("plan_code") or "—"),
                    str(row.get("subscription_status") or "—"),
                    fa_int(row.get("credit_balance")),
                    fa_int(row.get("remaining_daily_quota")),
                    fa_int(row.get("total_sent_count")),
                )
                for row in (console.get("customers") or [])
            ]
        )
        self.plans_table.set_rows(
            [
                (
                    str(row.get("code") or "—"),
                    truncate(row.get("name") or "—", 24),
                    fa_money(row.get("price_toman")),
                    f"{fa_int(row.get('duration_days'))} روز",
                    fa_int(row.get("group_limit")),
                    fa_int(row.get("daily_quota")),
                )
                for row in (console.get("plans") or [])
            ]
        )


# ------------------------------------------------------------------------ logs
class LogsPage(BasePage):
    title = "رویدادها و متریک‌ها"
    subtitle = "دفتر audit و شمارنده‌های ۲۴ ساعت گذشته"

    def __init__(self, ctx: StudioContext) -> None:
        super().__init__(ctx)
        metrics_card = Card("متریک‌ها", "۲۴ ساعت گذشته")
        self.metrics = widgets.MetricStrip([("—", "—")])
        metrics_card.add(self.metrics)
        self.body.addWidget(metrics_card)

        audit_card = Card("دفتر رویدادها", "۱۰۰ رویداد آخر")
        self.table = Table(["زمان", "اقدام", "توسط", "هدف", "جزئیات"])
        self.table.setMinimumHeight(320)
        audit_card.add(self.table)
        self.body.addWidget(audit_card, 1)

    def apply(self, snapshot: dict[str, Any]) -> None:
        super().apply(snapshot)
        console = snapshot.get("console") or {}
        metrics = {
            key: value for key, value in (console.get("metrics") or {}).items()
            if isinstance(value, int) and not isinstance(value, bool)
        }
        top = sorted(metrics.items(), key=lambda item: item[1], reverse=True)[:6]

        layout = self.metrics.layout()
        while layout.count():
            child = layout.takeAt(0)
            if child.widget() is not None:
                child.widget().deleteLater()
            elif child.layout() is not None:
                while child.layout().count():
                    inner = child.layout().takeAt(0)
                    if inner.widget() is not None:
                        inner.widget().deleteLater()
        for key, value in top:
            block = QVBoxLayout()
            block.setSpacing(0)
            value_label = QLabel(fa_int(value))
            value_label.setStyleSheet("font-size: 17px; font-weight: 800;")
            block.addWidget(value_label)
            block.addWidget(widgets.label(_metric_label(key), "MutedSmall"))
            layout.addLayout(block)
        layout.addStretch(1)

        self.table.set_rows(
            [
                (
                    timestamp(row.get("created_at")),
                    truncate(row.get("action"), 40),
                    truncate(row.get("actor"), 20),
                    truncate(row.get("target"), 26),
                    truncate(row.get("detail"), 60),
                )
                for row in (console.get("audit") or [])
            ]
        )


_METRIC_FA = {
    "message_ingested": "پیام دریافتی",
    "job_enqueued": "کار ایجادشده",
    "delivery_enqueued": "تحویل در صف",
    "scheduler_processed": "پردازش زمان‌بند",
    "bot_updates_received": "آپدیت ربات",
    "bot_poll_failures": "خطای polling",
    "bot_channel_posts_received": "پست کانال",
    "bot_channel_posts_enqueued": "پست در صف",
    "backup_created": "بکاپ",
}


def _metric_label(key: str) -> str:
    return _METRIC_FA.get(key, key)


# -------------------------------------------------------------------- settings
class SettingsPage(BasePage):
    title = "تنظیمات و درباره"
    subtitle = "مسیرهای نصب، نسخه و دسترسی سریع"

    def __init__(self, ctx: StudioContext) -> None:
        super().__init__(ctx)
        info = Card("اطلاعات نصب")
        self.kv_version = KeyValue("نسخه", "—")
        self.kv_root = KeyValue("پوشهٔ نصب", "—", mono=True)
        self.kv_db = KeyValue("دیتابیس", "—", mono=True)
        self.kv_config = KeyValue("تنظیمات", "—", mono=True)
        self.kv_schema = KeyValue("نسخهٔ schema", "—")
        for row in (self.kv_version, self.kv_root, self.kv_db, self.kv_config, self.kv_schema):
            info.add(row)
        self.body.addWidget(info)

        about = Card("درباره", "MPP Studio — اپ مستقل مرکز فرمان")
        about.add(
            widgets.label(
                "این اپ همان دیتابیس و تنظیمات نسخهٔ نصبی MultiPlatformPublisher را می‌خواند؛ "
                "هیچ داده‌ای را جای دیگری نمی‌نویسد و کلیدها را نمایش نمی‌دهد.",
                "Muted", wrap=True,
            )
        )
        self.body.addWidget(about)
        self.body.addStretch(1)

    def apply(self, snapshot: dict[str, Any]) -> None:
        super().apply(snapshot)
        console = snapshot.get("console") or {}
        status = console.get("status") or {}
        self.kv_version.set_value(str(status.get("mode") or "3.0.0").split()[0])
        root = getattr(self.ctx.app, "root", None) or ""
        self.kv_root.set_value(str(root or "—"))
        db = getattr(self.ctx.app, "db", None)
        self.kv_db.set_value(str(getattr(db, "path", None) or "—"))
        config = getattr(self.ctx.app, "config", None)
        self.kv_config.set_value(str(getattr(config, "path", None) or "—"))
        schema = (console.get("status") or {}).get("panels") or {}
        self.kv_schema.set_value(str(schema.get("schema") or "—"))


# ------------------------------------------------------------------------ misc
class _TextDialog(QDialog):
    def __init__(self, parent: QWidget, title: str, prompt: str,
                 value: str = "", *, password: bool = False) -> None:
        super().__init__(parent)
        self.setWindowTitle(title)
        self.setLayoutDirection(Qt.RightToLeft)
        self.setMinimumWidth(430)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(20, 18, 20, 16)
        layout.setSpacing(12)
        layout.addWidget(widgets.label(prompt, "Muted", wrap=True))
        self.field = QLineEdit(value)
        if password:
            self.field.setEchoMode(QLineEdit.Password)
        layout.addWidget(self.field)
        buttons = QDialogButtonBox()
        ok = buttons.addButton("ثبت", QDialogButtonBox.AcceptRole)
        ok.setObjectName("PrimaryButton")
        buttons.addButton("انصراف", QDialogButtonBox.RejectRole)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)
        self.field.setFocus()

    def value(self) -> str:
        return self.field.text().strip()


def _ask_text(parent: QWidget, title: str, prompt: str, value: str = "",
              *, password: bool = False) -> str:
    dialog = _TextDialog(parent, title, prompt, value, password=password)
    if dialog.exec() == QDialog.Accepted:
        return dialog.value()
    return ""


def open_folder(path: str) -> None:
    if path:
        QDesktopServices.openUrl(QUrl.fromLocalFile(path))
