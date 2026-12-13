# Orchestrate Web App (`webapp/`)

Full-stack React + Express dashboard integrated directly with the `hackerrank-orchestrate-december26` campaign budget agent (`../code/`), dataset (`../dataset/`), generated `../output.csv`, and evaluation reports (`../code/evaluation/`).

## Integrated Capabilities
- Reads all 500 scored requests (`../dataset/marketing_requests.csv`), 37 golden samples (`../dataset/sample_output.csv`), generated plans (`../output.csv`), evaluation verdicts (`../code/evaluation/evaluation.md`), token usage (`../code/evaluation/usage_report.md`), and execution traces (`../code/evaluation/agent_traces.jsonl`).
- Serves creative images/videos from `../dataset/media/` at `/media/*` for the Creative Inspector.
- Triggers real Python runs (`py code/main.py`) via `POST /api/run` and evaluator checks (`py code/evaluator.py`) via `POST /api/audits`.
- Exports `../output.csv` (`GET /api/export/output`), `evaluation.md` (`GET /api/export/evaluation`), and summary CSV (`GET /api/export/requests`).

## Run Locally
```bash
cd webapp
npm install
cp .env.example .env
npm run dev
```
- Frontend: `http://localhost:5173`
- API server: `http://localhost:4000`

## Production Build & Start
```bash
cd webapp
npm run build
NODE_ENV=production npm start
```
Note: `webapp/` is kept separate from `code/` so `code.zip` excludes `node_modules/` and frontend build artifacts per `../SUBMISSION.md`.
