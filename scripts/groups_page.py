"""Build a local HTML checklist of destination groups.

Each row links to the chat in Telegram and offers a one-click copy of the
manager bot's @username, so the bot can be added by hand. Ticked rows are
remembered in the browser's localStorage.

    python -m scripts.groups_page [--out groups.html]
"""

from __future__ import annotations

import argparse
from html import escape
from pathlib import Path

from mpp.app import App
from mpp.config import PROJECT_ROOT, load_config
from mpp.database import Destination

PAGE = """<!DOCTYPE html>
<html lang="fa" dir="rtl">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>گروه‌های مقصد — افزودن ربات</title>
<style>
  :root {{ color-scheme: dark; }}
  * {{ box-sizing: border-box; }}
  body {{
    margin: 0; padding: 28px 20px 60px;
    font-family: "Segoe UI", Tahoma, sans-serif;
    background: #0f1420; color: #e6ebf5;
  }}
  .wrap {{ max-width: 980px; margin: 0 auto; }}
  h1 {{ font-size: 21px; margin: 0 0 6px; }}
  .muted {{ color: #8b99b3; font-size: 13px; line-height: 1.9; }}
  .bar {{
    position: sticky; top: 0; z-index: 5; background: #0f1420f2;
    backdrop-filter: blur(6px); padding: 14px 0; margin-bottom: 8px;
    display: flex; flex-wrap: wrap; gap: 10px; align-items: center;
    border-bottom: 1px solid #1e2839;
  }}
  input[type="search"] {{
    flex: 1 1 240px; padding: 10px 12px; border-radius: 10px;
    border: 1px solid #26324a; background: #131a28; color: #e6ebf5; font-size: 14px;
  }}
  button {{
    font-family: inherit; font-size: 13px; cursor: pointer;
    border-radius: 10px; border: 1px solid #26324a;
    background: #182135; color: #dbe4f5; padding: 9px 13px;
  }}
  button:hover {{ background: #1e2a42; }}
  button.primary {{ background: #2b6cf6; border-color: #2b6cf6; color: #fff; font-weight: 600; }}
  button.primary:hover {{ background: #3a78fb; }}
  .progress {{ font-size: 13px; color: #9fb0cc; }}
  .progress b {{ color: #4ade80; }}
  table {{ width: 100%; border-collapse: collapse; font-size: 14px; }}
  th, td {{ padding: 10px 8px; text-align: right; border-bottom: 1px solid #1b2333; }}
  th {{ color: #8b99b3; font-weight: 500; font-size: 12px; position: sticky; top: 78px; background: #0f1420; }}
  td.idx {{ color: #6f7f99; width: 46px; }}
  td.g {{ font-weight: 500; }}
  a.open {{ color: #6ea8ff; text-decoration: none; white-space: nowrap; }}
  a.open:hover {{ text-decoration: underline; }}
  .idv {{ color: #6f7f99; font-size: 12px; direction: ltr; text-align: left; white-space: nowrap; }}
  tr.done {{ opacity: .45; }}
  tr.done td.g {{ text-decoration: line-through; }}
  .row-actions {{ display: flex; gap: 8px; justify-content: flex-start; }}
  .toast {{
    position: fixed; inset-inline: 0; bottom: 18px; margin: auto; width: max-content;
    background: #16a34a; color: #fff; padding: 9px 18px; border-radius: 999px;
    font-size: 13px; opacity: 0; transition: opacity .2s; pointer-events: none;
  }}
  .toast.show {{ opacity: 1; }}
  @media (max-width: 620px) {{
    th:nth-child(3), td:nth-child(3) {{ display: none; }}
  }}
</style>
</head>
<body>
<div class="wrap">
  <h1>گروه‌های مقصد — افزودن ربات</h1>
  <p class="muted">
    این صفحه {count} گروه خودرویی فعال را نشان می‌دهد. خروجی تلگرام برای این گروه‌ها هیچ یوزرنیمی نداشت،
    پس لینک عمومی (t.me/name) وجود ندارد و لینک‌های <b>t.me/c/…</b> هم فقط با حسابی باز می‌شوند که
    از قبل عضو همان گروه باشد — این‌ها لینک عضویت نیستند.
    روی هر ردیف دکمهٔ <b>«کپی نام گروه»</b> بزنید و نام را در جست‌وجوی تلگرام پیست کنید؛ گروه را باز کنید،
    <b>Add members</b> بزنید و {username} را اضافه کنید.
    تیک هر گروه در همین مرورگر ذخیره می‌شود و با شمارهٔ ردیف می‌توانید به من بگویید کدام‌ها تمام شده‌اند.
  </p>

  <div class="bar">
    <button class="primary" id="copyBot">کپی {username}</button>
    <input type="search" id="q" placeholder="جست‌وجوی نام گروه…">
    <span class="progress"><b id="doneCount">0</b> / {count} انجام شد</span>
    <button id="reset">صفر کردن تیک‌ها</button>
  </div>

  <table>
    <thead>
      <tr><th>#</th><th>گروه</th><th>شناسه</th><th>وضعیت</th></tr>
    </thead>
    <tbody>
{rows}
    </tbody>
  </table>
</div>
<div class="toast" id="toast"></div>
<script>
  const USERNAME = {username_js};
  const STORE = "mpp-added-groups";
  const done = new Set(JSON.parse(localStorage.getItem(STORE) || "[]"));
  const toast = document.getElementById("toast");
  let toastTimer;

  function showToast(text) {{
    toast.textContent = text;
    toast.classList.add("show");
    clearTimeout(toastTimer);
    toastTimer = setTimeout(() => toast.classList.remove("show"), 1400);
  }}

  async function copy(text) {{
    try {{
      await navigator.clipboard.writeText(text);
    }} catch (err) {{
      const area = document.createElement("textarea");
      area.value = text;
      document.body.appendChild(area);
      area.select();
      document.execCommand("copy");
      area.remove();
    }}
    showToast(text + " کپی شد");
  }}

  function render() {{
    for (const tr of document.querySelectorAll("tbody tr")) {{
      const id = tr.dataset.id;
      const box = tr.querySelector("input[type=checkbox]");
      const isDone = done.has(id);
      box.checked = isDone;
      tr.classList.toggle("done", isDone);
    }}
    document.getElementById("doneCount").textContent = done.size;
  }}

  document.getElementById("copyBot").addEventListener("click", () => copy(USERNAME));

  document.querySelectorAll("tbody tr").forEach((tr) => {{
    tr.querySelector("input[type=checkbox]").addEventListener("change", (event) => {{
      const id = tr.dataset.id;
      if (event.target.checked) done.add(id); else done.delete(id);
      localStorage.setItem(STORE, JSON.stringify([...done]));
      render();
    }});
    tr.querySelector("button.copy").addEventListener("click", () => copy(USERNAME));
    tr.querySelector("button.copytitle").addEventListener("click", () =>
      copy(tr.querySelector("td.g").textContent.trim())
    );
  }});

  document.getElementById("q").addEventListener("input", (event) => {{
    const needle = event.target.value.trim().toLowerCase();
    for (const tr of document.querySelectorAll("tbody tr")) {{
      tr.style.display = tr.dataset.title.includes(needle) ? "" : "none";
    }}
  }});

  document.getElementById("reset").addEventListener("click", () => {{
    done.clear();
    localStorage.removeItem(STORE);
    render();
    showToast("تیک‌ها پاک شد");
  }});

  render();
</script>
</body>
</html>
"""

ROW = """      <tr data-id="{id}" data-title="{title_attr}">
        <td class="idx">{n}</td>
        <td class="g">{title}</td>
        <td class="idv">{chat_id}</td>
        <td>
          <div class="row-actions">
            <button class="copy" type="button">کپی {username}</button>
            <button class="copytitle" type="button">کپی نام گروه</button>
            <label><input type="checkbox" aria-label="انجام شد"> انجام شد</label>
          </div>
        </td>
      </tr>"""


def _link(external_id: str) -> str:
    value = (external_id or "").strip()
    if value.startswith("@") or value.startswith("https://") or value.startswith("http://"):
        return value if value.startswith("http") else f"https://t.me/{value.lstrip('@')}"
    digits = value.lstrip("-")
    for prefix in ("100",):
        if digits.startswith(prefix) and len(digits) > len(prefix):
            digits = digits[len(prefix):]
            break
    return f"https://t.me/c/{digits}"


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", default="groups.html")
    parser.add_argument("--json", action="store_true", help="print the rows as JSON")
    args = parser.parse_args()

    config = load_config()
    app = App(config, configure_logs=False)
    try:
        with app.db.session() as session:
            destinations = (
                session.query(Destination)
                .filter(Destination.platform == "telegram", Destination.enabled.is_(True))
                .order_by(Destination.id)
                .all()
            )
            items = [
                (d.id, d.title or d.external_id, d.external_id)
                for d in destinations
            ]
    finally:
        app.close()

    username = f"@{config.telegram.bot_username.lstrip('@')}"
    if args.json:
        import json

        print(json.dumps([{"id": i, "title": t, "link": _link(e)} for i, t, e in items],
                         ensure_ascii=False, indent=2))
        return 0

    rows = []
    for index, (dest_id, title, external_id) in enumerate(items, start=1):
        value = (external_id or "").strip()
        chat_id = value[4:] if value.startswith("-100") else value.lstrip("-")
        rows.append(
            ROW.format(
                id=dest_id,
                n=index,
                title=escape(title),
                title_attr=escape(title.lower(), quote=True),
                chat_id=escape(chat_id),
                username=escape(username),
            )
        )

    target = Path(args.out)
    if not target.is_absolute():
        target = PROJECT_ROOT / target
    target.write_text(
        PAGE.format(
            count=len(items),
            rows="\n".join(rows),
            username=escape(username),
            username_js=__import__("json").dumps(username),
        ),
        encoding="utf-8",
    )
    print(f"wrote {target} ({len(items)} groups)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
