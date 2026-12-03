# JobPilot

A personal job-hunting agent. Every day it does the following:

1. **Fetch:** pulls live UK postings from Adzuna, Reed, and optionally Greenhouse/Lever company boards.
2. **Filter and score:** keeps UK jobs posted in the last 3 days, removes duplicates and excluded keywords, then scores each job 0–100 against the candidate's resume. Scoring uses local NLP only, with no LLM.
3. **Tailor:** for the best matches (score ≥ 65, at most 20 a day), makes one cheap LLM call to rewrite the summary and bullets and draft a cover letter of up to 180 words. A **no-fabrication validator** then checks the result, and it is rendered to PDF.
4. **Notify:** sends each match to the candidate's Telegram chat with the PDF and **✅ Approve / ⏭ Skip** buttons.
5. **Track:** records everything in SQLite and reports a per-candidate funnel (`jobpilot stats`).

Nothing is ever submitted automatically. LinkedIn and Naukri are not automated, because that breaks their terms of service.

## Setup

```bash
uv venv && uv pip install -e ".[dev]"        # or: python -m venv .venv && pip install -e ".[dev]"
uv pip install -e ".[nlp]"                    # optional: sentence-transformers + KeyBERT (better similarity)
cp .env.example .env                          # then fill in the keys below
```

| Key | Where to get it | Cost |
|---|---|---|
| `ADZUNA_APP_ID`, `ADZUNA_APP_KEY` | https://developer.adzuna.com/ (register an app) | free |
| `REED_API_KEY` | https://www.reed.co.uk/developers/jobseeker | free |
| `ANTHROPIC_API_KEY` | https://console.anthropic.com → API keys | pay-as-you-go |
| `TELEGRAM_BOT_TOKEN` | message **@BotFather** on Telegram → `/newbot` | free |

PDF rendering uses `tectonic` (LaTeX) if it is installed. Otherwise it falls back to WeasyPrint, which works out of the box.

## Profiles

```bash
jobpilot init-profile alice                      # creates profiles/alice/config.yaml
jobpilot import-resume alice ~/cv.pdf            # PDF -> profiles/alice/resume.json (1 LLM call)
#   -> REVIEW resume.json: every tailored CV is built only from it
jobpilot import-applied alice                    # optional: profiles/alice/applied.yaml, never re-suggest these
```

To get a `telegram_chat_id`: run `jobpilot serve`, send `/start` to your bot, and the bot replies with the id. Put that id in `config.yaml`.

`profiles/*` is git-ignored except `example/`, because real profiles contain personal data and this repo is public.

## Daily use

```bash
jobpilot serve          # keep running: handles button presses, runs the pipeline daily
                        # (07:30 UK) and sends a summary at 21:00 IST. Times are set in .env.
jobpilot run-daily      # or run the whole pipeline once, now
jobpilot fetch | score | tailor | notify [name]   # individual steps
jobpilot mark <match_id> applied|replied|interview|rejected|offer
jobpilot stats          # fetched → matched → approved → applied → replied → interview
```

Pressing **Approve** marks the job `to_apply` and sends the cover letter as copyable text. A **📨 Mark applied** button then appears for after you have submitted the application yourself.

Output for each match goes to `output/<candidate>/<date>/<company>_<title>/`: `resume.pdf`, `cover_letter.txt`, `jd.txt`, `diff.md` (base vs tailored), and `resume.json`.

## How scoring works (no LLM)

| Weight | Signal |
|---|---|
| 40% | Resume ↔ JD similarity. Uses MiniLM embeddings when `[nlp]` is installed, otherwise TF-IDF. |
| 35% | Share of the JD's skills (from `data/skills.yaml`) that the resume has |
| 15% | Job title vs `target_titles` (fuzzy) |
| 10% | Seniority fit. Senior/Lead titles and "5+ years" requirements are penalised against `years_experience`. |

When `needs_sponsorship: true`, jobs from employers on the Home Office Register of Licensed Sponsors get a +5 boost and a tag. The register is downloaded weekly.

To judge quality by eye, run `python eval/run_eval.py <name> [--tailor]`. It prints the score, matched/missing skills, and the tailoring diff for each JD in `eval/jds/`.

## The no-fabrication rule

The LLM receives the base resume and returns new wording for the summary and bullets only. Employers, titles, dates, education and project names are copied from the base resume, so the LLM cannot change them. `resume/validator.py` rejects the output if the tailored CV or cover letter contains any of these:

- a skill or tool (from `skills.yaml`) that the base resume doesn't mention
- a number not in the base resume
- a capitalised name (company, product) not in the base resume
- an inflating word ("expert", "advanced", "extensive", …) the base resume doesn't use
- more bullets than the base entry had, or a cover letter over 180 words

If the output fails, the LLM gets one retry with the problems listed. If it fails again, the untailored base CV is sent and the Telegram message says so.

## Cost

The LLM is used only for (a) the one-time resume import and (b) tailoring jobs that pass the score threshold. Every output is cached by `(job, candidate)`. With Claude Haiku 5.5 ($0.10 / $0.50 per 1M tokens), one tailoring call is about 3k tokens in and 1k out, roughly **$0.001**. Twenty a day costs about **2–3 cents**. `jobpilot stats` shows the running total. To switch provider, set `LLM_PROVIDER` / `LLM_MODEL` in `.env` (`anthropic`, `openai`, `gemini`, `ollama`).

## Known limitations

- Adzuna returns only a ~500-character JD snippet, so its scores lean on title and skills more than Reed's full descriptions do.
- The validator can't tell whether a fact is placed in the wrong context (e.g. presenting portfolio work as employment). The prompt forbids this, and `diff.md` is there for you to check.
- Skills not listed in `data/skills.yaml` are invisible to matching. Add them there.

## Roadmap

- **M2:** Gmail reader that classifies replies and updates the status
- **M3:** Playwright autofill for Greenhouse/Lever that stops before Submit
- **M4:** recruiter-contact helper with a drafted outreach message
- **M5:** FastAPI dashboard
