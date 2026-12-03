"""Telegram notifications with inline Approve / Skip buttons, one chat per candidate.

* send_matches(): used by `notify` / `run-daily` (works without the long-running bot).
* run_bot():      long-running process that handles button presses and runs the scheduler.
"""
from __future__ import annotations

import asyncio
import html
import logging
from pathlib import Path

from telegram import Bot, InlineKeyboardButton, InlineKeyboardMarkup, Update
from telegram.ext import Application, CallbackQueryHandler, CommandHandler, ContextTypes

from .. import db

log = logging.getLogger(__name__)


def _money(v: float | None) -> str:
    return f"£{v:,.0f}" if v else ""


def format_match(m: db.Match, j: db.Job) -> str:
    e = html.escape
    salary = " – ".join(x for x in (_money(j.salary_min), _money(j.salary_max)) if x)
    if j.salary_min and j.salary_max and j.salary_min == j.salary_max:
        salary = _money(j.salary_min)
    lines = [
        f"<b>{e(j.title)}</b>",
        f"🏢 {e(j.company or '?')}   📍 {e(j.location or '?')}",
    ]
    if salary:
        lines.append(f"💷 {salary}")
    tag = ""
    if m.sponsor is True:
        tag = "   ✅ Licensed sponsor"
    elif m.sponsor is False:
        tag = "   ⚠️ Not on sponsor register"
    lines.append(f"⭐ Score <b>{m.score:.0f}</b>/100{tag}")
    if m.matched_skills:
        lines.append(f"👍 {e(', '.join(m.matched_skills[:3]))}")
    if m.missing_skills:
        lines.append(f"🔸 Missing: {e(', '.join(m.missing_skills[:3]))}")
    if m.status == "tailor_failed":
        lines.append("ℹ️ Tailoring didn't pass the fact check, so this is the base CV.")
    lines.append(f'🔗 <a href="{e(j.url, quote=True)}">Apply here</a>   (#{m.id})')
    return "\n".join(lines)


def keyboard(match_id: int, approved: bool = False) -> InlineKeyboardMarkup:
    if approved:
        return InlineKeyboardMarkup([[InlineKeyboardButton("📨 Mark applied", callback_data=f"applied:{match_id}")]])
    return InlineKeyboardMarkup([[
        InlineKeyboardButton("✅ Approve", callback_data=f"approve:{match_id}"),
        InlineKeyboardButton("⏭ Skip", callback_data=f"skip:{match_id}"),
    ]])


async def _send_matches(token: str, chat_id: str, rows) -> int:
    sent = 0
    async with Bot(token) as bot:
        for m, j in rows:
            text = format_match(m, j)
            pdf = Path(m.output_dir) / "resume.pdf" if m.output_dir else None
            try:
                if pdf and pdf.exists():
                    with pdf.open("rb") as fh:
                        await bot.send_document(
                            chat_id, fh, filename=f"{_cv_name(m)}.pdf", caption=text, parse_mode="HTML",
                            reply_markup=keyboard(m.id),
                        )
                else:
                    await bot.send_message(chat_id, text, parse_mode="HTML", reply_markup=keyboard(m.id),
                                           disable_web_page_preview=True)
                sent += 1
            except Exception as e:
                log.warning("Telegram send failed for match %s: %s", m.id, e)
                break
    return sent


def _cv_name(m: db.Match) -> str:
    with db.session() as s:
        c = s.get(db.Candidate, m.candidate_id)
    return f"{(c.name if c else 'resume').replace(' ', '_')}_resume"


def send_matches(token: str, chat_id: str, rows) -> int:
    return asyncio.run(_send_matches(token, chat_id, rows))


async def _send_text(token: str, chat_id: str, text: str) -> None:
    async with Bot(token) as bot:
        await bot.send_message(chat_id, text, parse_mode="HTML")


def send_text(token: str, chat_id: str, text: str) -> None:
    asyncio.run(_send_text(token, chat_id, text))


# ---------------------------------------------------------------- bot (button handling)
async def on_button(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    from ..pipeline import set_status

    q = update.callback_query
    action, _, mid = (q.data or "").partition(":")
    if action not in {"approve", "skip", "applied"} or not mid.isdigit():
        await q.answer("Unknown action")
        return
    with db.session() as s:
        m = s.get(db.Match, int(mid))
        cand = s.get(db.Candidate, m.candidate_id) if m else None
    # Only the candidate's own chat may act on their matches.
    if not cand or str(q.message.chat.id) != str(cand.telegram_chat_id):
        await q.answer("Not allowed from this chat", show_alert=True)
        return
    m, j, _ = set_status(int(mid), action)
    if action == "skip":
        await q.answer("Skipped")
        await q.edit_message_reply_markup(None)
        return
    if action == "approve":
        await q.answer("Approved — marked to apply")
        await q.edit_message_reply_markup(keyboard(m.id, approved=True))
        cover = ""
        if m.output_dir and (Path(m.output_dir) / "cover_letter.txt").exists():
            cover = (Path(m.output_dir) / "cover_letter.txt").read_text().strip()
        msg = f"✅ <b>{html.escape(j.title)} — {html.escape(j.company)}</b>\n🔗 {html.escape(j.url)}\n\n"
        msg += f"<b>Cover letter</b> (tap to copy):\n<pre>{html.escape(cover)}</pre>" if cover else "No cover letter was generated."
        await q.message.reply_text(msg, parse_mode="HTML", disable_web_page_preview=True)
        return
    await q.answer("Marked as applied 🎉")
    await q.edit_message_reply_markup(None)


async def on_start(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    await update.message.reply_text(
        f"JobPilot here. Your chat id is {update.effective_chat.id} — put it in your profile's config.yaml "
        "as telegram_chat_id."
    )


def summary_text(name: str) -> str:
    from datetime import date, datetime

    from ..pipeline import stats

    st = stats(name, since=datetime.combine(date.today(), datetime.min.time()))
    return (
        f"📊 <b>JobPilot daily summary — {html.escape(name)}</b>\n"
        f"Fetched: {st['fetched']}\nMatched: {st['matched']}\nSent to you: {st['notified']}\n"
        f"Approved: {st['approved']}\nApplied: {st['applied']}"
    )


def build_app(token: str) -> Application:
    app = Application.builder().token(token).build()
    app.add_handler(CommandHandler("start", on_start))
    app.add_handler(CallbackQueryHandler(on_button))
    return app
