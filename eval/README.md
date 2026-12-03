# Eval

`eval/jds/*.txt` — job descriptions to judge scoring and tailoring by eye. Format:

```
TITLE: <job title>
COMPANY: <company>
EXPECT: good | medium | poor (optional note for yourself)
<description...>
```

**The 10 files shipped here are SYNTHETIC samples** (companies are labelled `SAMPLE ...`), written to calibrate
the scorer for Sushmitha's profile (business/data analyst roles). Replace them with 10 real JDs you have seen
(paste the text into new files) for a proper check.

```bash
python eval/run_eval.py sushmitha              # score + matched/missing skills (no LLM, free)
python eval/run_eval.py sushmitha --tailor     # also tailor each JD and print the before/after diff (LLM, cached)
```
