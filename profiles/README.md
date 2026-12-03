# Profiles

One folder per candidate: `profiles/<name>/`

| file | what |
|---|---|
| `config.yaml` | preferences (titles, locations, thresholds, Telegram chat id) |
| `resume.json` | base resume in [JSON Resume](https://jsonresume.org/schema) format — the **only** source of facts for tailoring |
| `applied.yaml` | optional: applications made outside JobPilot (`jobpilot import-applied <name>`) |

Real profiles hold personal data, so everything here except `example/` is git-ignored.
