# Showcase

The screen we show to people. MORIARTY breaks a shop's sales report, HOLMES finds out why, and you decide on the fix.

```bash
bash scripts/setup.sh && source .venv/bin/activate
python -m showcase
```

Open http://127.0.0.1:8770. Press Ctrl+C in the terminal to stop. It needs no internet.

- **Real, not acted.** Every case is a new copy of a made-up shop, and the real HOLMES investigates it. The screen only slows the steps down so that people can follow.
- **No cheating.** MORIARTY's answer is locked with a fingerprint before HOLMES starts. It opens only after HOLMES has finished.
- **Nothing is applied.** Approve, Reject and Look again record a decision. HOLMES never changes anything.

| File | What it does |
|---|---|
| `engine.py` | Breaks a copy, runs HOLMES, records the decision, opens the answer |
| `words.py` | Turns HOLMES's findings into plain words |
| `__main__.py` | The local web server |
| `static/` | The page: plain HTML, CSS and JavaScript |

Font: Cabin, by The Cabin Project Authors, SIL Open Font License 1.1 (`static/cabin-LICENSE.txt`).
