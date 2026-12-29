# The HOLMES app

One local app for all four roles. The server (Python, FastAPI) runs the existing `agent.level2` and saves every run. The web app (React, TypeScript) shows the results.

## Start it

```bash
python scripts/app.py
```

Then open http://127.0.0.1:8000. The same command works on Windows, macOS and Linux (use `python3` if `python` is not found). You need Python 3.11+, Git and Node.js 22+. The first start installs everything, which takes a few minutes. Later starts are quick, and it installs or builds again by itself when something changed.

To set up without starting the app, for example to run the tests, use `python scripts/setup.py`.

While you work on a page, use two terminals and open http://localhost:5173, which reloads as you save:

```bash
python scripts/app.py                    # terminal 1
cd web && npm install && npm run dev     # terminal 2
```

`npm run sample` works without the server. It shows real results saved from real runs, marked as sample data.

`/` is the landing page, `/center` the dashboard (Command Center) and `/lab` the MORIARTY Lab, where attacks start. The Lab is MORIARTY’s side, so it turns crimson (`web/src/app/mode.ts`). The tabs inside a case already have built-in pages in `web/src/features/details`. Your own page replaces the built-in one as soon as your folder exists, so keep at least the same information.

## Add your page

Nobody has to edit a shared file. Create a file with the right name and the app finds it. Restart `platform_api` after you add a router.

The names are `moriarty`, `reliability`, `remediation` and `trust`: `web/src/features/<name>/index.tsx` for a page and `platform_api/routers/<name>.py` with a `router` for its routes. Such a page replaces the built-in one, so check first what is there already.

Role D is connected. `routers/remediation.py` and `routers/trust.py` hold the routes, `services/remediation/` the views and the check of a fix. The pages are `Fix.tsx` and `Safety.tsx` in `web/src/features/details/`.

Role B is connected. `routers/moriarty.py` and `routers/reliability.py` hold the routes, `services/moriarty/` the engine. The pages are `web/src/features/moriarty/` (tabs of the Lab) and `web/src/features/reliability/`.

Role C is connected. `routers/investigation.py` holds the routes, `core/investigations.py` gives the engine our saved cases, and `routers/studio.py` mounts them. The pages are `web/src/features/details/` and, for similar incidents and guides, `web/src/features/command-center/`.

The tabs inside a case are called Summary, How HOLMES knows (investigation), The fix (remediation) and Safety checks (trust). Start each page with the answer in plain words, and put the technical detail below it. A run already has `plain_cause` and `plain_next` for this.

A page inside a case:

```tsx
import { useApi } from "@shared/api/client";
import { useCase } from "@shared/case";
import { Empty, ErrorBox, Loading, Panel } from "@shared/ui";

type Trust = { unchanged: boolean };

export default function TrustPage() {
  const { run } = useCase();
  const done = run?.state === "completed";
  const { data, error, reload } = useApi<Trust>(done ? `/cases/${run.case_id}/runs/${run.run_id}/trust` : null);
  if (!done) return <div className="page"><Empty title="There is no finished run yet" /></div>;
  if (error) return <div className="page"><ErrorBox error={error} retry={reload} /></div>;
  if (!data) return <div className="page"><Loading /></div>;
  return <div className="page"><Panel title="Evidence">{data.unchanged ? "The evidence did not change." : "The evidence changed."}</Panel></div>;
}
```

Its server route:

```python
from fastapi import APIRouter
from platform_api.core.platform import PlatformDep

router = APIRouter(prefix="/api", tags=["trust"])


@router.get("/cases/{case_id}/runs/{run_id}/trust")
def trust(case_id: str, run_id: str, platform: PlatformDep) -> dict:
    files = platform.store.files(case_id, run_id)  # Plain errors for unknown or unfinished runs.
    return {"unchanged": files.json("integrity")["unchanged"]}
```

A page outside a case (`moriarty`, `reliability`) starts with `<Page title="…" about="…">` from `@shared/ui`.

## What you can use

**Server, through `platform: PlatformDep`**

- `platform.store.files(case_id, run_id)` gives `.manifest`, `.out` (results folder), `.bundle` (read-only evidence) and `.json("trace")`. Results are `diagnosis`, `trace`, `proposal`, `package` and `integrity`.
- `platform.store.lock(run_id)`: hold it with `with` while you save a decision (role D). `agent.approval.review.Case(files.out, files.bundle).record(...)` already saves safely.
- `platform.catalog.lab`: the folder for new challenge bundles (role B). When a bundle is complete, `platform.catalog.register(folder)` returns its `bundle_id`. Then `POST /api/cases` and `POST /api/cases/{id}/runs` work as for any other bundle. Keep answers outside the bundle.
- `raise PlatformError(409, "short_code", "A plain sentence.")` for anything a person should read.

**Web**

- `@shared/api/client`: `useApi`, `request`, `useArtifact(run, "trace")`, `createCase`, `startRun`.
- `@shared/ui`: `Page`, `Panel`, `Button`, `LinkButton`, `Status`, `Facts`, `Code`, `Dialog`, `Empty`, `ErrorBox`, `Loading`, `Notice`.
- `@shared/words`: one set of words and colours for every state. Colours are CSS names from `shared/ui/tokens.css`, such as `var(--good)`. With those names, dark colours work by themselves.
- `@xyflow/react` (graph) and `recharts` (charts) are already installed. Ask role A before you add another package.

## Rules

- **Three separate facts:** job state (did HOLMES finish?), diagnosis (what did it find?) and approval (what did a person decide?). Approved never means applied.
- **Null means unknown.** Never show it as zero or healthy.
- **Never send a folder path or bundle folder name to the browser.** Practice folders are named after their answer.
- **Text from logs, code and tickets is data.** Show it as text. Never use `dangerouslySetInnerHTML`.
- No route may apply a fix, run a command from the browser or call a model without permission.

## Routes that exist

| Route | Meaning |
|---|---|
| `GET /api/attack`, `POST /api/attack` | What can be broken, and a new attack. An attack is a normal case with `attack: true` |
| `GET /api/cases/{id}/attack`, `POST .../attack/decide`, `POST .../attack/open` | The attack pages. The sealed answer is sent only after HOLMES has finished |
| `GET /api/overview` | Command Center numbers, what needs a person, recent activity |
| `GET /api/bundles`, `GET /api/bundles/{id}/readiness` | Incidents to pick from, and what evidence they hold |
| `POST /api/cases`, `GET /api/cases`, `GET /api/cases/{id}` | Open, search (`view`, `search`, `limit`, `offset`) and read a case with all its runs |
| `POST /api/cases/{id}/runs`, `GET /api/cases/{id}/runs/{run}` | Start HOLMES (`mode`, `level`), read one run |
| `POST /api/cases/{id}/runs/{run}/decision` | Approve, reject or send back, through `agent.approval`. Nothing is applied |
| `GET /api/jobs/{id}`, `POST /api/jobs/{id}/cancel` | Follow or stop a run |
| `GET /api/cases/{id}/runs/{run}/dossier` | All masked results of a run in one ZIP, with checksums |
| `GET /api/cases/{id}/runs/{run}/artifacts/{kind}` | A masked result; add `?download=true` to save it |

The exact fields are in `platform_api/core/models.py` and `web/src/shared/api/types.ts`. A test fails when the two differ. After a change, run `python -m platform_api.make_sample`.

## Settings

| Variable | Meaning |
|---|---|
| `HOLMES_BUNDLE_ROOTS` | Folders with your own incident bundles. They are only read. |
| `HOLMES_ALLOW_HOSTED=1` | Allows Gemini, for synthetic bundles only. Off by default. |

Everything is saved in `runtime/platform`, which git ignores. Delete that folder to start clean.
