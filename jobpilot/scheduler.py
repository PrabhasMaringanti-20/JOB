"""Long-running process: Telegram button handler + APScheduler (daily run, daily summary, weekly sponsor refresh)."""
from __future__ import annotations

import asyncio
import logging

from apscheduler.schedulers.asyncio import AsyncIOScheduler
from apscheduler.triggers.cron import CronTrigger

from .config import list_candidates, load_candidate, settings

log = logging.getLogger(__name__)


def serve() -> None:
    from .notify.telegram_bot import _send_text, build_app, summary_text
    from .pipeline import run_daily

    cfg = settings()
    if not cfg.telegram_bot_token:
        raise SystemExit("TELEGRAM_BOT_TOKEN is not set in .env")
    app = build_app(cfg.telegram_bot_token)

    async def daily_job():
        await asyncio.to_thread(run_daily, list_candidates(), cfg)

    async def summary_job():
        for name in list_candidates():
            cand = load_candidate(name)
            if cand.telegram_chat_id:
                await _send_text(cfg.telegram_bot_token, cand.telegram_chat_id, summary_text(name))

    async def sponsor_job():
        from .sponsors import ensure_fresh

        await asyncio.to_thread(ensure_fresh)

    async def post_init(_app):
        sched = AsyncIOScheduler()
        sched.add_job(daily_job, CronTrigger.from_crontab(cfg.daily_run_cron, timezone=cfg.daily_run_tz), id="daily")
        sched.add_job(summary_job, CronTrigger.from_crontab(cfg.summary_cron, timezone=cfg.summary_tz), id="summary")
        sched.add_job(sponsor_job, CronTrigger(day_of_week="mon", hour=6, timezone="Europe/London"), id="sponsors")
        sched.start()
        for job in sched.get_jobs():
            log.info("scheduled %s next at %s", job.id, job.next_run_time)

    app.post_init = post_init
    log.info("JobPilot bot running; candidates: %s", ", ".join(list_candidates()) or "(none)")
    app.run_polling()
