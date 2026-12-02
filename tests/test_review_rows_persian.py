from __future__ import annotations


def test_review_rows_show_title_and_persian_reason(app, source_id):
    from mpp.core import IncomingMessage
    from mpp.database import Delivery, Destination, PublicationJob
    from mpp.database.clock import utcnow

    ingested = app.ingest_message(
        IncomingMessage(
            source_id=source_id,
            source_message_id="review-row-1",
            date=utcnow(),
            text="پیام تست بررسی",
            media=[],
            raw={"test": True},
        )
    )

    with app.db.session() as session:
        destination = Destination(
            platform="mock",
            external_id="-100999",
            title="گروه آزمایشی خودرو",
            enabled=True,
            assigned_account_id=1,
        )
        session.add(destination)
        session.flush()
        job = PublicationJob(message_id=ingested.message_id, status="running")
        session.add(job)
        session.flush()
        delivery = Delivery(
            job_id=job.id,
            destination_id=destination.id,
            operation_type="channel_post",
            status="needs_manager_review",
            last_error_code="PERMISSION_DENIED",
            last_error_text="destination permission is 'denied' (only 'permitted' is allowed)",
        )
        session.add(delivery)
        session.commit()
        delivery_id = delivery.id

    rows = app.review_rows(limit=10)
    row = next(row for row in rows if row[0] == delivery_id)

    assert row[2] == "گروه آزمایشی خودرو"
    assert row[3] == "ربات در این گروه عضو نیست یا اجازهٔ ارسال ندارد"
    # The raw English text must not leak into the operator view.
    assert "destination permission" not in row[3]

    text = app.review_text(limit=10)
    assert "گروه آزمایشی خودرو" in text
    assert "ربات در این گروه عضو نیست" in text


def test_explain_error_fa_falls_back_to_raw_text():
    from mpp.app import explain_error_fa

    assert explain_error_fa("PERMISSION_DENIED", "whatever") == (
        "ربات در این گروه عضو نیست یا اجازهٔ ارسال ندارد"
    )
    unknown = explain_error_fa("SOME_NEW_CODE", "engine says no")
    assert unknown == "SOME_NEW_CODE engine says no"
    assert explain_error_fa(None, None) == ""
