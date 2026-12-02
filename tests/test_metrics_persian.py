from __future__ import annotations


def test_metrics_text_uses_persian_labels(app):
    app.metrics.incr("delivery_published")
    app.metrics.incr("bot_poll_failures", 2)
    app.metrics.incr("delivery_needs_manager_review", 5)

    text = app.metrics_text(24)

    assert "ارسال موفق: 1" in text
    assert "خطای اتصال به تلگرام: 2" in text
    assert "منتظر بررسی مدیر: 5" in text
    # No raw internal name should reach the operator.
    assert "delivery_published" not in text
    assert "bot_poll_failures" not in text


def test_metrics_text_without_events_explains_itself(app):
    text = app.metrics_text(24)
    assert "هنوز هیچ رویدادی ثبت نشده است." in text
