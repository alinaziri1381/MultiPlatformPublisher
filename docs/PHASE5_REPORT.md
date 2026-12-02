# گزارش فاز ۵ — اجرای ۱۸ سناریوی الزامی

تاریخ اجرا: ۲۰۲۶-۱۱-۲۴
فایل تست: `tests/test_phase5_scenarios.py` (۱۸ تست، هر سناریو یک تست)
اجرا:

```
PYTHONIOENCODING=utf-8 .venv/Scripts/python.exe -m pytest tests/test_phase5_scenarios.py -q
# 18 passed
PYTHONIOENCODING=utf-8 .venv/Scripts/python.exe -m pytest -q
# 121 passed
```

همهٔ سناریوها آفلاین اجرا شدند: آداپتور تلگرام جعلی (ثبت فراخوانی بدون شبکه)،
کلاینت Telethon جعلی، پلتفرم `mock` برای مسیر کپی/صف، و بکاپ رمزنگاری‌شدهٔ واقعی.

| # | سناریو | تست | نتیجه | شاهد |
|---|---------|------|--------|-------|
| ۱ | فوروارد متن با نمایش منبع | `test_scenario_01_text_is_forwarded_with_source_attribution` | ✅ | `forward` یک‌بار صدا زده شد، `source_ref=@source-channel`، `source_message_ids=(101,)`، مسیر کپی خالی ماند، `remote_id=fwd-1` |
| ۲ | آلبوم کامل | `test_scenario_02_album_is_forwarded_as_one_complete_batch` | ✅ | هر سه شناسه در یک `forward`؛ `forward_messages` تلتون یک‌بار با `[201,202,203]` و `from_peer=@source-channel` |
| ۳ | ویدئو/فایل بدون تبدیل | `test_scenario_03_video_is_forwarded_without_conversion` | ✅ | `media_path=None`، `media_paths=()`، بایت‌های فایل ذخیره‌شده دقیقاً برابر ورودی |
| ۴ | صف صفر در اولین اجرا | `test_scenario_04_first_collector_run_skips_historical_backlog` | ✅ | `poll_once` صفر پیام ingest کرد، checkpoint روی پیام ۹۰۰ لنگر شد، هیچ Message/صفی ساخته نشد |
| ۵ | فواصل ۱۵ث/۶۰ث | `test_scenario_05_batch_gaps_are_15s_and_60s` | ✅ | چهار فاصلهٔ ۱۵ث، سپس ۶۰ث بعد از پنجمین ارسال، سپس ۱۵ث؛ ۷/۷ منتشر |
| ۶ | ترتیب کامل، تک‌ارسال | `test_scenario_06_delivery_is_strictly_serial_and_ordered` | ✅ | حداکثر ارسال هم‌زمان = ۱؛ ترتیب شناسه‌ها صعودی و برابر صف |
| ۷ | پنجرهٔ ۱۰–۲۲ | `test_scenario_07_activity_window_blocks_outside_10_22` | ✅ | ۰۹:۵۹ و ۲۲:۰۰ صفر ارسال، صف دست‌نخورده؛ ۱۰:۰۰ یک ارسال |
| ۸ | قطع VPN وسط دسته | `test_scenario_08_vpn_drop_stops_the_batch_immediately` | ✅ | پس از توقف، فقط ۲ ارسال انجام شد و سومی `pending` ماند (نه failed) |
| ۹ | بازگشت VPN از همان نقطه | `test_scenario_09_vpn_return_resumes_without_duplicates` | ✅ | claim آزاد شد بدون مصرف تلاش (`attempts=0`)، همان تحویل بعد از رفع توقف یک‌بار منتشر شد |
| ۱۰ | FloodWait دقیق | `test_scenario_10_flood_wait_seconds_are_honoured` | ✅ | `retry_after=42` → `not_before≈+42s`، فقط همان حساب pause شد و claim نداد |
| ۱۱ | تکرار خطا → توقف حساب + هشدار | `test_scenario_11_repeated_failure_pauses_account_and_alerts` | ✅ | پس از رسیدن به سقف تلاش: تحویل `failed`، حساب pause شد، هشدار `ACCOUNT_PAUSED` در `check_alerts` |
| ۱۲ | unknown_result و تصمیم مدیر | `test_scenario_12_unknown_result_needs_manager_decision` | ✅ | هیچ claim/تلاش دوباره‌ای نشد؛ `/unknown` در پنل نمایش داد و دکمهٔ «ارسال شده» وضعیت را `published` کرد |
| ۱۳ | ری‌استارت بدون تکرار/گم‌شدن | `test_scenario_13_restart_loses_nothing_and_duplicates_nothing` | ✅ | تحویل نیمه‌کاره `unknown_result` با کد `INTERRUPTED_BY_RESTART`؛ فقط پیام سوم منتشر شد؛ شمارندهٔ ارسال = ۲ |
| ۱۴ | صف ماندگار پس از قطعی طولانی | `test_scenario_14_queue_survives_a_long_outage` | ✅ | نمونهٔ تازهٔ App همان صف را دید و منتشر کرد؛ `expires_at=None` و `ttl=None` |
| ۱۵ | اثرگذاری کش دسترسی | `test_scenario_15_permission_cache_is_used_and_expires` | ✅ | دو تحویل هم‌مقصد = یک `check_permission`؛ پس از انقضای ۳۶۰۰ث بررسی دوباره انجام شد |
| ۱۶ | بکاپ/restore | `test_scenario_16_restore_boots_in_global_stop_and_keeps_published` | ✅ | restore واقعیِ بکاپ `.enc`؛ boot با GLOBAL_STOP، ارسال صفر، published حفظ شد، pending → `needs_manager_review` (`RESTORE_REVIEW`) |
| ۱۷ | پنل: منبع/مقصد و pause/resume | `test_scenario_17_panel_adds_topology_and_pauses_resumes` | ✅ | `/addsource` و `/adddest` رکورد ساختند؛ `/pause` ارسال را صفر کرد و `/resume` همان صف را منتشر کرد |
| ۱۸ | اجرای خودکار ویندوز + تک‌نمونه | `test_scenario_18_windows_autostart_tasks_and_single_instance` | ✅ (ایستا) | `register_tasks.ps1`: تسک `AtLogOn` برای `-m mpp run`، بکاپ روزانه ۰۹:۳۰، `RestartCount 5`، بدون سقف زمان؛ نمونهٔ دوم قفل را نگرفت |

## تغییر کد لازم برای سناریوی ۱۱

پیش از این، پس از تمام‌شدن تلاش‌ها فقط خودِ تحویل `failed` می‌شد و حساب متوقف/هشدار نمی‌شد.
اکنون:

- `DeliveryManager(failure_pause_seconds=3600)` در پایان تلاش‌ها فقط حساب صاحب مقصد را pause می‌کند.
- `App.check_alerts` هشدار `ACCOUNT_PAUSED` را برای هر حساب pause‌شده اضافه می‌کند.

این رفتار با FloodWait (سناریوی ۱۰) هم‌راستاست و ارسال‌های حساب‌های دیگر را متوقف نمی‌کند.

## محدودیت‌ها (صادقانه)

- هیچ ارسال واقعی روی شبکهٔ تلگرام انجام نشد؛ نیاز به `BOT_TOKEN` یا `api_id/api_hash` + session مبدأ و شناسهٔ کانال/گروه واقعی دارد.
- سناریوی ۱۸ فقط محتوای اسکریپت Task Scheduler و قفل تک‌نمونه را بررسی می‌کند؛ تسک واقعی روی ویندوز ثبت نشد (تغییر سیستم خارج از محدودهٔ تست).
- تبچی (`github.com/ramtintz/tabchi`) یک ربات تبلیغاتی Lua روی Telegram-CLI است (ارسال انبوه/عضویت، بدون تست) و برای این سناریوها قابل استفاده نبود؛ منطق تست‌ها بر پایهٔ کد همین پروژه نوشته شد.
