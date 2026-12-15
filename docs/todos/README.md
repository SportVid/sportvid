# Open work (TODO lists)

These lists are where the project's open work is tracked. Each file covers one area:

| File                         | Covers                                                                                           |
| ---------------------------- | ------------------------------------------------------------------------------------------------ |
| [BACKEND.md](BACKEND.md)     | Django API (`backend/`), Celery tasks, auth, the data model, backend ↔ analyser data transfer    |
| [FRONTEND.md](FRONTEND.md)   | Vue app (`frontend/`)                                                                            |
| [INFERENCE.md](INFERENCE.md) | gRPC analyser (`analyser/`), Ray Serve plugins (`inference_ray/`), shared packages (`packages/`) |
| [INFRA.md](INFRA.md)         | Docker, deployment, servers, CI, logging and monitoring, repo hygiene                            |
| [PIPELINE.md](PIPELINE.md)   | Research roadmap for the analysis pipeline (stages 1–5)                                          |

## Conventions

- These lists track open work only, not merge or deploy state: that is in git (`git log --first-parent develop`; `deploy-dev`/`deploy-prod` are what runs on the servers; `git branch -r --contains <hash>` shows where a commit is). Manual server steps that git can't show go to INFRA.md.
- One checkbox per task. Open items stay in their topic section. When an item is done, move it as a one-line `[x]` entry with its commit hash to the "Done" section at the end of the file. Use the hash on `develop`; for work not merged yet, name the branch next to the hash. Delete those entries after the next release note.
- Every item says where it came from:
  - `code`: open work that concerns a specific place in the code. Since 2026-12-01 the code has no `TODO`/`FIXME` comments: each such item is listed in the **Open TODOs** section of the component's document in `docs/components/` (tracked in git, so everyone sees it), naming the file and function. The tag names the file and links that document. When the task is done, delete the entry there and move the item here to "Done".
  - `audit Bn/Vn/Dn/Sn/Un`: a finding of the 2026-10-23 platform alignment audit. The audit report itself (`ALIGNMENT_REPORT.md`) is not kept on this branch; every finding that is still open is listed here with its ID. 🔴 marks deployment blockers.
  - No tag: added by hand, e.g. found while fixing something else.
- Rules referenced as `T1`–`T19` are the adopted target rules in `ARCHITECTURE.md` (Part B), which also shows each rule's status; `ADR 000n` refers to `docs/adr/`.
- TODO comments in the code are fine while you work, but before you merge to `develop` move them to the component's **Open TODOs** in `docs/components/` and add a matching line here. Long explanations go to `docs/components/` too; see its README for what stays in code.

Last sweep: 2026-12-11, `develop` @ `9923e935` (no TODO/FIXME comments in the code outside `inference_ray/third_party/`, line links checked by script, `code` items matched with the Open TODOs in `docs/components/`).
