# Checkpoint Project Structure Analysis

## Scope examined

This analysis describes the uploaded `AI_CA_Project_PHASE9B` checkpoint as extracted for Phase 9B.1. The uploaded ZIP was not modified. The extracted working copy contains the full application repository plus historical project artifacts; the UCI source workbook and normalized dataset used for Phase 9B.1 validation were kept outside this repository tree.

## Repository map

```text
AI_CA_Project_PHASE9B/
├── backend/
│   ├── app/                 FastAPI application: routes, models, services, security
│   ├── experiments/         Dataset adapters, manifests, metrics, FCAS, results
│   ├── tests/               Backend and experiment regression suites
│   ├── data/                Local app state, sample data, processed datasets/reports
│   ├── scripts/             Backend utility scripts
│   ├── main.py              Compatibility/entry-point module
│   ├── requirements.txt     Python dependency pins
│   └── README.md            Backend setup and implementation history
├── client/
│   └── src/                 React application, pages, components, contexts, API client
├── docs/
│   ├── phase9a/             Phase 9A dataset and evaluation documents
│   ├── phase9b/             Original Phase 9B FCAS report/specification (preserved)
│   └── phase9b1/            Phase 9B.1 correction report and change artifacts
├── package.json             Vite/React/TypeScript frontend scripts and dependencies
├── pnpm-lock.yaml           Frontend dependency lockfile
└── historical root files    Earlier flat copies, phase notes, and demo artifacts
```

## Application layers and ownership boundaries

### Backend application

`backend/app/` is the production application. It is organized into:

- `api/routes/`: HTTP route modules and API surface.
- `services/`: business logic for analysis, anomaly detection, classification, reporting, invoices, RAG, audit, and security.
- `models/`: request/response and domain schemas.
- `dependencies/` and `core/`: request dependencies, shared configuration, and cross-cutting behavior.

The application is launched through the backend's FastAPI entry point; the README documents `PYTHONPATH=. uvicorn app.main:app`. The production anomaly detector lives at `backend/app/services/anomaly_detection.py`. Phase 9B.1 intentionally leaves this file and its API behavior untouched.

### Experiment subsystem

`backend/experiments/` contains research/evaluation code rather than production routes:

- `adapters/`: canonicalization for UCI Online Retail, IEEE-CIS, and SROIE inputs.
- `fcas/`: FCAS score, experimental baselines, and runner.
- `manifests/`: source, split, and quality metadata.
- `scripts/`: local data preparation.
- `metrics.py`, `quality.py`, and `schemas.py`: evaluation utilities and metadata models.
- `results/`: archived Phase 9B results and a separate Phase 9B.1 output directory.

This separation provides a natural boundary for the corrections: the Phase 9B.1 changes are confined to experimental FCAS code/tests and additive documentation/result files. The earlier Phase 9B result JSON and representative CSV remain in `results/uci_fcas/`.

### Frontend

The frontend is a Vite, React 19, TypeScript application. `client/src/pages/` provides user-facing workflows; `components/` contains shared UI and analysis/data views; `contexts/` manages application state; `lib/api.ts` centralizes API calls. `package.json` exposes `dev`, `check`, and `build` scripts, with `pnpm-lock.yaml` for repeatable installs.

### Data and generated state

`backend/data/` contains bundled sample data and local application-state artifacts, including processed CSVs/metadata and report/security data. It is not the location for raw Phase 9A/9B research inputs. The normalized UCI file is absent from the supplied archive; Phase 9B.1 retrieves and regenerates it outside the deliverable project tree to avoid embedding source data in the new checkpoint.

## Structural findings and risks

1. **Clear experiment/production separation:** FCAS and dataset adapters are contained in `backend/experiments/`; production services live in `backend/app/`. This supports isolated experimental changes and avoids accidental API changes.
2. **Historical duplication at repository root:** the checkpoint contains numerous flat root-level Python/TypeScript files that overlap with newer `backend/app/` and `client/src/` modules. They appear to be earlier phase snapshots, demo scripts, or compatibility copies. Phase 9B.1 does not delete or consolidate them because that could alter legacy workflows outside its scope.
3. **Large local state footprint:** `backend/data/` contains hundreds of files, including processed uploads/reports. These are runtime/application artifacts rather than FCAS source code. The checkpoint is consequently larger and noisier than a source-only repository.
4. **Mixed phase history:** root markdown/text files, phase-specific docs, shell verification scripts, and multiple pasted-context notes are retained together. New Phase 9B.1 records are therefore placed in a dedicated `docs/phase9b1/` directory rather than rewriting historical reports.
5. **Test organization:** FCAS and dataset evaluation tests are grouped under `backend/tests/experiments/`, while production service/API tests sit directly under `backend/tests/`. There is no root `pytest.ini`, `pyproject.toml`, or `conftest.py`; tests are run with `PYTHONPATH=backend`.

## Phase 9B.1 change surface

Changed implementation files:

- `backend/experiments/fcas/scorer.py`
- `backend/experiments/fcas/baselines.py`
- `backend/experiments/fcas/run_experiment.py`
- `backend/experiments/metrics.py` (stable top-K tie ordering)
- `backend/tests/experiments/test_fcas.py`

Additive deliverables are under `docs/phase9b1/` and `backend/experiments/results/uci_fcas_phase9b1/`. No production routes, frontend behavior, OCR, RAG, audit, security, or original Phase 8/9A/9B checkpoint files were intentionally modified.
