"""JobPilot CLI.  `jobpilot --help`"""
from __future__ import annotations

import json
import logging
import shutil
from pathlib import Path
from typing import Optional

import typer

from .config import PROFILES_DIR, list_candidates, load_candidate, profile_dir, settings

app = typer.Typer(add_completion=False, help="JobPilot — personal job-hunting agent.", no_args_is_help=True)


@app.callback()
def _main(verbose: bool = typer.Option(False, "--verbose", "-v")):
    logging.basicConfig(level=logging.DEBUG if verbose else logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    for noisy in ("httpx", "httpcore", "telegram", "apscheduler", "fontTools", "weasyprint"):
        logging.getLogger(noisy).setLevel(logging.ERROR)


def _names(name: Optional[str]) -> list[str]:
    names = [name] if name else list_candidates()
    if not names:
        typer.echo("No candidate profiles yet. Run `jobpilot init-profile <name>`.")
        raise typer.Exit(1)
    return names


@app.command("init-profile")
def init_profile(name: str):
    """Create profiles/<name>/config.yaml from the example."""
    d = profile_dir(name)
    if (d / "config.yaml").exists():
        typer.echo(f"{d / 'config.yaml'} already exists")
        raise typer.Exit(1)
    d.mkdir(parents=True, exist_ok=True)
    text = (PROFILES_DIR / "example" / "config.yaml").read_text().replace("name: example", f"name: {name}")
    (d / "config.yaml").write_text(text)
    typer.echo(f"Created {d / 'config.yaml'} — edit it, then run `jobpilot import-resume {name} <resume.pdf>`.")


@app.command("import-resume")
def import_resume_cmd(name: str, pdf: Path, force: bool = typer.Option(False, help="Overwrite resume.json")):
    """PDF resume -> profiles/<name>/resume.json (one LLM call). Review the JSON afterwards!"""
    from .resume.importer import import_resume, write_resume

    data = import_resume(pdf)
    out = write_resume(data, profile_dir(name) / "resume.json", force=force)
    shutil.copy(pdf, profile_dir(name) / "base_resume.pdf")
    typer.echo(f"Wrote {out}. Review it carefully: it is the single source of truth for every tailored CV.")


@app.command("import-applied")
def import_applied_cmd(name: str, path: Path = typer.Argument(None, help="YAML list of {company, title, status}")):
    """Record applications made outside JobPilot so they are never suggested again."""
    from .pipeline import import_applied

    path = path or profile_dir(name) / "applied.yaml"
    n = import_applied(load_candidate(name), path)
    typer.echo(f"Imported {n} applications for {name}")


@app.command()
def fetch(name: Optional[str] = typer.Argument(None), limit: int = 50):
    """Fetch new postings from all configured sources."""
    from .pipeline import fetch as do_fetch

    for n in _names(name):
        typer.echo(f"{n}: {do_fetch(load_candidate(n), limit=limit)} new jobs")


@app.command()
def score(name: Optional[str] = typer.Argument(None), show: int = typer.Option(10, help="Print the top N")):
    """Filter + score unseen jobs (no LLM)."""
    from sqlmodel import select

    from . import db
    from .pipeline import score as do_score

    for n in _names(name):
        cand = load_candidate(n)
        typer.echo(f"{n}: {do_score(cand)}")
        with db.session() as s:
            c = db.get_or_create_candidate(s, n)
            rows = s.exec(
                select(db.Match, db.Job).join(db.Job, db.Job.id == db.Match.job_id)
                .where(db.Match.candidate_id == c.id, db.Match.status == "scored")
                .order_by(db.Match.score.desc()).limit(show)
            ).all()
        for m, j in rows:
            typer.echo(f"  #{m.id:<5} {m.score:5.1f}  {j.title[:50]:<50} {j.company[:30]}")


@app.command()
def tailor(name: Optional[str] = typer.Argument(None), limit: Optional[int] = None):
    """Tailored CV + cover letter for the best matches (LLM, cached)."""
    from .pipeline import tailor as do_tailor

    for n in _names(name):
        ids = do_tailor(load_candidate(n), limit=limit)
        typer.echo(f"{n}: tailored {len(ids)}")


@app.command()
def notify(name: Optional[str] = typer.Argument(None)):
    """Send tailored matches to Telegram."""
    from .pipeline import notify as do_notify

    for n in _names(name):
        typer.echo(f"{n}: sent {do_notify(load_candidate(n))}")


@app.command("run-daily")
def run_daily(name: Optional[str] = typer.Argument(None)):
    """fetch -> score -> tailor -> notify for one or all candidates."""
    from .pipeline import run_daily as do_run

    do_run(_names(name))


@app.command()
def mark(match_id: int, status: str = typer.Argument(..., help="approve|skip|applied|replied|interview|rejected|offer")):
    """Update a match/application status by hand."""
    from .pipeline import set_status

    m, j, a = set_status(match_id, status)
    typer.echo(f"#{m.id} {j.title} @ {j.company}: match={m.status} application={a.status if a else '-'}")


@app.command()
def stats(name: Optional[str] = typer.Argument(None)):
    """Per-candidate funnel."""
    from .pipeline import stats as do_stats

    for n in _names(name):
        st = do_stats(n)
        cost = st.pop("llm_cost_usd")
        typer.echo(f"\n{n}")
        for k, v in st.items():
            typer.echo(f"  {k:<11} {v}")
    typer.echo(f"\nLLM spend so far (all candidates): ${cost:.4f}")


@app.command()
def serve():
    """Run the Telegram bot (Approve/Skip buttons) + daily scheduler. Keep this running."""
    from .scheduler import serve as do_serve

    do_serve()


@app.command("sponsors-refresh")
def sponsors_refresh():
    """Download the latest UK Register of Licensed Sponsors."""
    from .sponsors import download

    typer.echo(f"Saved {download()}")


@app.command("render")
def render(name: str, out: Path = typer.Option(Path("output/base_resume.pdf"))):
    """Render the base resume.json to PDF (to check the template)."""
    from .resume.render import render_pdf

    resume = json.loads((profile_dir(name) / "resume.json").read_text())
    engine = render_pdf(resume, out)
    typer.echo(f"Wrote {out} with {engine}")


@app.command("check-config")
def check_config():
    """Show which integrations are configured."""
    cfg = settings()
    ok = lambda b: "yes" if b else "NO"  # noqa: E731
    typer.echo(f"Adzuna:   {ok(cfg.adzuna_app_id and cfg.adzuna_app_key)}")
    typer.echo(f"Reed:     {ok(cfg.reed_api_key)}")
    typer.echo(f"LLM:      {cfg.llm_provider}/{cfg.llm_model}")
    typer.echo(f"Telegram: {ok(cfg.telegram_bot_token)}")
    for n in list_candidates():
        c = load_candidate(n)
        has_resume = (profile_dir(n) / "resume.json").exists()
        typer.echo(f"  {n}: resume={ok(has_resume)} telegram_chat_id={ok(c.telegram_chat_id)} titles={len(c.target_titles)}")


if __name__ == "__main__":
    app()
