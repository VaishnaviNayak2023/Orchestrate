import express from "express";
import cors from "cors";
import dotenv from "dotenv";
import multer from "multer";
import fs from "node:fs";
import path from "node:path";
import crypto from "node:crypto";
import { spawnSync } from "node:child_process";
import bcrypt from "bcryptjs";
import { fileURLToPath } from "node:url";

dotenv.config();
const __dirname = path.dirname(fileURLToPath(import.meta.url));
const REPO_ROOT = path.resolve(__dirname, "../..");
const DATASET_DIR = path.join(REPO_ROOT, "dataset");
const CODE_DIR = path.join(REPO_ROOT, "code");
const EVAL_DIR = path.join(CODE_DIR, "evaluation");

const app = express();
const PORT = process.env.PORT || 4000;
const dataDir = path.join(__dirname, "data");
const uploadDir = path.join(__dirname, "uploads");
fs.mkdirSync(dataDir, { recursive: true });
fs.mkdirSync(uploadDir, { recursive: true });

app.use(cors({ origin: process.env.CLIENT_ORIGIN || "http://localhost:5173" }));
app.use(express.json({ limit: "2mb" }));
app.use("/media", express.static(path.join(DATASET_DIR, "media")));

const storeFile = path.join(dataDir, "store.json");
const initialStore = {
  customRequests: [],
  plans: [],
  audits: [],
  events: [],
  settings: {
    reviewThreshold: 75,
    autoRun: false,
    notifications: true,
    timezone: "Asia/Kolkata",
  },
  users: [],
};

function readStore() {
  try {
    return { ...structuredClone(initialStore), ...JSON.parse(fs.readFileSync(storeFile, "utf8")) };
  } catch {
    writeStore(initialStore);
    return structuredClone(initialStore);
  }
}
function writeStore(d) {
  fs.writeFileSync(storeFile, JSON.stringify(d, null, 2));
}
let store = readStore();

function logEvent(action, detail) {
  store.events.unshift({ id: crypto.randomUUID(), action, detail, at: new Date().toISOString() });
  store.events = store.events.slice(0, 200);
  writeStore(store);
}

/** RFC-4180 compliant CSV parser supporting embedded quotes and JSON fields. */
function parseCsv(text) {
  const rows = [];
  let row = [];
  let cell = "";
  let inQuotes = false;
  for (let i = 0; i < text.length; i++) {
    const ch = text[i];
    if (inQuotes) {
      if (ch === '"') {
        if (text[i + 1] === '"') {
          cell += '"';
          i++;
        } else {
          inQuotes = false;
        }
      } else {
        cell += ch;
      }
    } else if (ch === '"') {
      inQuotes = true;
    } else if (ch === ",") {
      row.push(cell);
      cell = "";
    } else if (ch === "\n" || ch === "\r") {
      if (ch === "\r" && text[i + 1] === "\n") i++;
      row.push(cell);
      if (row.length > 1 || row[0] !== "") rows.push(row);
      row = [];
      cell = "";
    } else {
      cell += ch;
    }
  }
  if (cell.length > 0 || row.length > 0) {
    row.push(cell);
    if (row.length > 1 || row[0] !== "") rows.push(row);
  }
  if (rows.length < 2) return [];
  const headers = rows[0].map((h) => h.trim());
  return rows.slice(1).map((vals) => {
    const obj = {};
    headers.forEach((h, idx) => {
      obj[h] = vals[idx] ?? "";
    });
    return obj;
  });
}

function safeJson(str, fallback = []) {
  try {
    return JSON.parse(str);
  } catch {
    return fallback;
  }
}

function loadEvaluationReport() {
  const evalPath = path.join(EVAL_DIR, "evaluation.md");
  if (!fs.existsSync(evalPath)) {
    return { total: 0, passed: 0, failed: 0, evidencePass: 0, reasoningPass: 0, decisionPass: 0, perturbations: [], verdicts: {} };
  }
  const md = fs.readFileSync(evalPath, "utf8");
  const numMatch = (re) => {
    const m = md.match(re);
    return m ? Number(m[1]) : 0;
  };
  const total = numMatch(/Total cases evaluated:\s*(\d+)/);
  const passed = numMatch(/Overall PASS:\s*(\d+)\//);
  const failed = numMatch(/\(FAIL:\s*(\d+)\)/);
  const evidencePass = numMatch(/Evidence PASS:\s*(\d+)\//);
  const reasoningPass = numMatch(/Reasoning PASS:\s*(\d+)\//);
  const decisionPass = numMatch(/Decision PASS:\s*(\d+)\//);

  const perturbations = [];
  for (const line of md.split(/\r?\n/)) {
    if (line.startsWith("- ") && (line.includes("PASS") || line.includes("FAIL")) && !line.includes("Total ") && !line.includes("Overall ") && !line.includes("Evidence ") && !line.includes("Reasoning ") && !line.includes("Decision ")) {
      perturbations.push(line.slice(2));
    }
  }

  const verdicts = {};
  for (const line of md.split(/\r?\n/)) {
    const m = line.match(/^\|\s*(case_\d+)\s*\|\s*(PASS|FAIL)\s*\|\s*(PASS|FAIL)\s*\|\s*(PASS|FAIL)\s*\|\s*(PASS|FAIL)\s*\|\s*(.*?)\s*\|$/);
    if (m) {
      verdicts[m[1]] = {
        case_id: m[1],
        verdict: m[2],
        evidence: m[3],
        reasoning: m[4],
        decision: m[5],
        reason: m[6],
      };
    }
  }
  return { total, passed, failed, evidencePass, reasoningPass, decisionPass, perturbations, verdicts, raw: md };
}

function loadUsageReport() {
  const usagePath = path.join(EVAL_DIR, "usage_report.md");
  if (!fs.existsSync(usagePath)) {
    return { requests: 0, calls: 0, cacheHits: 0, inputTokens: 0, outputTokens: 0, totalTokens: 0, costUsd: 0, raw: "" };
  }
  const md = fs.readFileSync(usagePath, "utf8");
  const getInt = (re) => {
    const m = md.match(re);
    return m ? Number(m[1].replaceAll(",", "")) : 0;
  };
  const getFloat = (re) => {
    const m = md.match(re);
    return m ? Number(m[1]) : 0;
  };
  return {
    requests: getInt(/Requests in run:\s*([\d,]+)/),
    calls: getInt(/Total model calls:\s*([\d,]+)/),
    cacheHits: getInt(/Total cache hits:\s*([\d,]+)/),
    inputTokens: getInt(/Total input tokens:\s*([\d,]+)/),
    outputTokens: getInt(/Total output tokens:\s*([\d,]+)/),
    totalTokens: getInt(/Total tokens:\s*([\d,]+)/),
    costUsd: getFloat(/Estimated total cost:\s*\$([\d.]+)/),
    raw: md,
  };
}

function loadDatasetBundle() {
  const reqPath = path.join(DATASET_DIR, "marketing_requests.csv");
  const sampleReqPath = path.join(DATASET_DIR, "sample_marketing_requests.csv");
  const outPath = path.join(REPO_ROOT, "output.csv");
  const tracesPath = path.join(EVAL_DIR, "agent_traces.jsonl");

  const reqRows = fs.existsSync(reqPath) ? parseCsv(fs.readFileSync(reqPath, "utf8")) : [];
  const sampleRows = fs.existsSync(sampleReqPath) ? parseCsv(fs.readFileSync(sampleReqPath, "utf8")) : [];
  const outRows = fs.existsSync(outPath) ? parseCsv(fs.readFileSync(outPath, "utf8")) : [];
  const outMap = Object.fromEntries(outRows.map((r) => [r.case_id, r]));

  const traceMap = {};
  if (fs.existsSync(tracesPath)) {
    for (const line of fs.readFileSync(tracesPath, "utf8").split(/\r?\n/)) {
      if (!line.trim()) continue;
      try {
        const t = JSON.parse(line);
        traceMap[t.case_id] = t;
      } catch {}
    }
  }

  const evalData = loadEvaluationReport();
  const usageData = loadUsageReport();

  const mergedRequests = reqRows.map((req) => {
    const out = outMap[req.case_id];
    const ev = evalData.verdicts[req.case_id];
    const tr = traceMap[req.case_id];
    const allocs = out ? safeJson(out.allocations_json, []) : [];
    const dmetrics = out ? safeJson(out.decision_metrics_json, []) : [];
    const crecs = out ? safeJson(out.creative_recommendations_json, []) : [];
    const comps = out ? safeJson(out.comparisons_json, []) : [];
    const erefs = out ? safeJson(out.evidence_refs_json, []) : [];

    let status = "Pending";
    if (tr?.gate_status === "fallback" || ev?.verdict === "FAIL") status = "Flagged";
    else if (tr?.gate_status === "repaired") status = "Review";
    else if (ev?.verdict === "PASS" || out) status = "Passed";

    const score = ev ? (ev.verdict === "PASS" ? 100 : 40) : (out ? 95 : null);

    return {
      id: req.case_id,
      case_id: req.case_id,
      campaign_id: req.campaign_id,
      name: `${req.campaign_id} · ${req.objective}`,
      channel: req.objective,
      budget: Number(req.budget_usd || 0),
      status,
      owner: req.campaign_id,
      date: req.as_of,
      score,
      as_of: req.as_of,
      decision_deadline: req.decision_deadline,
      question: req.question,
      objective: req.objective,
      success_event: req.success_event,
      secondary_metric: req.secondary_metric,
      secondary_operator: req.secondary_operator,
      secondary_limit_pct: Number(req.secondary_limit_pct || 0),
      allocations: allocs,
      unallocated_budget_usd: out ? Number(out.unallocated_budget_usd || 0) : Number(req.budget_usd || 0),
      decision_metrics: dmetrics,
      creative_recommendations: crecs,
      comparisons: comps,
      evidence_refs: erefs,
      rationale: out?.rationale || "",
      evaluation: ev || null,
      trace: tr || null,
    };
  });

  const allRequests = [...store.customRequests, ...mergedRequests];
  let totalAllocated = 0;
  let totalUnallocated = 0;
  let totalComparisons = 0;
  let totalCreativeRecs = 0;
  let fallbackCount = 0;
  const objectiveCounts = {};

  for (const r of mergedRequests) {
    objectiveCounts[r.objective] = (objectiveCounts[r.objective] || 0) + 1;
    totalAllocated += r.allocations.reduce((s, a) => s + Number(a.allocation_usd || 0), 0);
    totalUnallocated += Number(r.unallocated_budget_usd || 0);
    totalComparisons += r.comparisons.length;
    totalCreativeRecs += r.creative_recommendations.length;
    if (r.trace?.gate_status === "fallback") fallbackCount++;
  }

  return {
    mergedRequests,
    allRequests,
    sampleCount: sampleRows.length,
    evalData,
    usageData,
    stats: {
      scored: mergedRequests.length,
      plans: sampleRows.length,
      comparisons: totalComparisons,
      creativeRecs: totalCreativeRecs,
      flagged: evalData.failed || fallbackCount,
      passed: evalData.passed || mergedRequests.filter((r) => r.status === "Passed").length,
      fallback: fallbackCount,
      totalAllocated: Math.round(totalAllocated * 100) / 100,
      totalUnallocated: Math.round(totalUnallocated * 100) / 100,
      objectiveCounts,
    },
  };
}

function listMediaAssets() {
  const mediaRoot = path.join(DATASET_DIR, "media");
  if (!fs.existsSync(mediaRoot)) return [];
  const assets = [];
  for (const brand of fs.readdirSync(mediaRoot)) {
    const bdir = path.join(mediaRoot, brand);
    if (!fs.statSync(bdir).isDirectory()) continue;
    for (const file of fs.readdirSync(bdir)) {
      const ext = path.extname(file).toLowerCase();
      if ([".jpg", ".jpeg", ".png", ".mp4", ".mov"].includes(ext)) {
        assets.push({
          brand,
          filename: file,
          type: ext === ".mp4" || ext === ".mov" ? "video" : "image",
          url: `/media/${brand}/${file}`,
        });
      }
    }
  }
  return assets;
}

const upload = multer({
  dest: uploadDir,
  limits: { fileSize: 10 * 1024 * 1024 },
  fileFilter: (req, f, cb) => cb(null, /\.csv$/i.test(f.originalname)),
});

app.get("/api/health", (req, res) => {
  res.json({ ok: true, service: "orchestrate-api", version: "2.0.0", repoRoot: REPO_ROOT });
});

app.get("/api/overview", (req, res) => {
  const bundle = loadDatasetBundle();
  res.json({
    ...bundle.stats,
    evaluation: {
      total: bundle.evalData.total,
      passed: bundle.evalData.passed,
      failed: bundle.evalData.failed,
      evidencePass: bundle.evalData.evidencePass,
      reasoningPass: bundle.evalData.reasoningPass,
      decisionPass: bundle.evalData.decisionPass,
      perturbations: bundle.evalData.perturbations,
    },
    usage: bundle.usageData,
  });
});

app.get("/api/requests", (req, res) => {
  const bundle = loadDatasetBundle();
  res.json(bundle.allRequests);
});

app.get("/api/cases/:caseId", (req, res) => {
  const bundle = loadDatasetBundle();
  const item = bundle.allRequests.find((r) => r.id === req.params.caseId);
  if (!item) return res.status(404).json({ error: "Case not found" });
  res.json(item);
});

app.post("/api/requests", (req, res) => {
  const { name, channel, budget, owner } = req.body || {};
  if (!name || !channel || !Number.isFinite(Number(budget)) || Number(budget) <= 0) {
    return res.status(400).json({ error: "Name, channel and a positive budget are required." });
  }
  const item = {
    id: `REQ-${String(Date.now()).slice(-5)}`,
    name: String(name).trim(),
    channel,
    budget: Number(budget),
    owner: owner || "Unassigned",
    status: "Pending",
    score: null,
    date: new Date().toISOString().slice(0, 10),
    allocations: [],
    unallocated_budget_usd: Number(budget),
    decision_metrics: [],
    creative_recommendations: [],
    comparisons: [],
    evidence_refs: [],
    rationale: "Custom workspace request awaiting run.",
  };
  store.customRequests.unshift(item);
  logEvent("Request created", item.id);
  res.status(201).json(item);
});

app.patch("/api/requests/:id", (req, res) => {
  const idx = store.customRequests.findIndex((x) => x.id === req.params.id);
  if (idx >= 0) {
    store.customRequests[idx] = { ...store.customRequests[idx], ...req.body, id: store.customRequests[idx].id };
    logEvent("Request updated", req.params.id);
    return res.json(store.customRequests[idx]);
  }
  logEvent("Review decision recorded", `${req.params.id} -> ${req.body?.status || "updated"}`);
  return res.json({ id: req.params.id, ...req.body });
});

app.get("/api/comparisons", (req, res) => {
  const bundle = loadDatasetBundle();
  const items = [];
  for (const r of bundle.mergedRequests) {
    for (const c of r.comparisons) {
      items.push({ case_id: r.case_id, campaign_id: r.campaign_id, as_of: r.as_of, ...c });
    }
  }
  res.json(items);
});

app.get("/api/creatives", (req, res) => {
  const bundle = loadDatasetBundle();
  const recommendations = [];
  for (const r of bundle.mergedRequests) {
    for (const cr of r.creative_recommendations) {
      recommendations.push({ case_id: r.case_id, campaign_id: r.campaign_id, ...cr });
    }
  }
  res.json({ recommendations, mediaAssets: listMediaAssets() });
});

app.get("/api/evaluation", (req, res) => {
  const evalData = loadEvaluationReport();
  res.json(evalData);
});

app.get("/api/usage", (req, res) => {
  res.json(loadUsageReport());
});

app.post("/api/plans", (req, res) => {
  const { budget, a, b, held } = req.body || {};
  const nums = [budget, a, b, held].map(Number);
  if (nums.some((n) => !Number.isFinite(n) || n < 0)) {
    return res.status(400).json({ error: "Allocation values must be non-negative numbers." });
  }
  const total = nums[1] + nums[2] + nums[3];
  const item = {
    id: crypto.randomUUID(),
    budget: nums[0],
    a: nums[1],
    b: nums[2],
    held: nums[3],
    total,
    remaining: nums[0] - total,
    withinBudget: total <= nums[0],
    createdAt: new Date().toISOString(),
  };
  store.plans.unshift(item);
  logEvent("Case plan saved", item.id);
  res.status(201).json(item);
});

app.get("/api/plans", (req, res) => res.json(store.plans));

app.post("/api/audits", (req, res) => {
  const runEval = spawnSync("py", ["code/evaluator.py"], { cwd: REPO_ROOT, encoding: "utf8", timeout: 120000 });
  const evalData = loadEvaluationReport();
  const result = {
    id: crypto.randomUUID(),
    status: runEval.status === 0 ? "Completed" : "Error",
    count: evalData.total,
    passed: evalData.passed,
    flagged: evalData.failed,
    evidencePass: evalData.evidencePass,
    reasoningPass: evalData.reasoningPass,
    decisionPass: evalData.decisionPass,
    createdAt: new Date().toISOString(),
    checks: [
      "Budget arithmetic",
      "Evidence provenance & as_of cutoff",
      "Scope eligibility & caps",
      "Secondary limit enforcement",
      "Creative requirements",
      "Perturbation invariance",
    ],
  };
  store.audits.unshift(result);
  logEvent("Evaluator audit completed", `${result.passed}/${result.count} PASS`);
  res.status(201).json(result);
});

app.post("/api/run", (req, res) => {
  const proc = spawnSync("py", ["code/main.py"], { cwd: REPO_ROOT, encoding: "utf8", timeout: 180000 });
  const bundle = loadDatasetBundle();
  const result = {
    id: crypto.randomUUID(),
    status: proc.status === 0 ? "Completed" : "Error",
    processed: bundle.stats.scored,
    passed: bundle.evalData.passed,
    flagged: bundle.evalData.failed,
    startedAt: new Date().toISOString(),
    stdout: (proc.stdout || "").slice(-500),
    stderr: (proc.stderr || "").slice(-500),
  };
  logEvent("Full pipeline run completed", `${result.processed} requests (${result.passed} PASS)`);
  res.status(proc.status === 0 ? 202 : 500).json(result);
});

app.post("/api/uploads", upload.single("file"), (req, res) => {
  if (!req.file) return res.status(400).json({ error: "Please upload a CSV file." });
  const content = fs.readFileSync(req.file.path, "utf8");
  fs.unlinkSync(req.file.path);
  const rows = parseCsv(content);
  if (!rows.length) return res.status(400).json({ error: "CSV has no data rows." });
  let imported = 0;
  for (const row of rows) {
    const lower = Object.fromEntries(Object.entries(row).map(([k, v]) => [k.toLowerCase(), v]));
    const name = lower.name || lower.request || lower.request_name || lower.case_id;
    const channel = lower.channel || lower.objective || "Other";
    const budget = Number(lower.budget || lower.budget_usd || lower.amount);
    if (!name || !Number.isFinite(budget) || budget < 0) continue;
    store.customRequests.unshift({
      id: lower.case_id || lower.id || `IMP-${String(Date.now()).slice(-4)}-${imported + 1}`,
      name,
      channel,
      budget,
      owner: lower.owner || lower.campaign_id || "Unassigned",
      status: "Pending",
      score: null,
      date: lower.as_of || new Date().toISOString().slice(0, 10),
      allocations: [],
      unallocated_budget_usd: budget,
      decision_metrics: [],
      creative_recommendations: [],
      comparisons: [],
      evidence_refs: [],
      rationale: lower.question || "Imported CSV request.",
    });
    imported++;
  }
  logEvent("CSV imported", `${req.file.originalname}: ${imported} rows`);
  res.json({ imported, filename: req.file.originalname });
});

app.get("/api/settings", (req, res) => res.json(store.settings));
app.put("/api/settings", (req, res) => {
  store.settings = { ...store.settings, ...req.body };
  logEvent("Settings updated", "Workspace review policy");
  res.json(store.settings);
});

app.get("/api/events", (req, res) => res.json(store.events));
app.get("/api/team", (req, res) =>
  res.json([
    { name: "Maya Chen", email: "maya@orchestrate.demo", role: "Admin", state: "Active" },
    { name: "Alex Rivera", email: "alex@orchestrate.demo", role: "Planner", state: "Active" },
    { name: "Jordan Lee", email: "jordan@orchestrate.demo", role: "Reviewer", state: "Invited" },
  ])
);

app.post("/api/auth/signup", async (req, res) => {
  const { name, email, password } = req.body || {};
  if (!name || !email || !password || password.length < 6) {
    return res.status(400).json({ error: "Name, email and a 6-character password are required." });
  }
  if (store.users.some((u) => u.email === email.toLowerCase())) {
    return res.status(409).json({ error: "An account with this email already exists." });
  }
  const user = { id: crypto.randomUUID(), name, email: email.toLowerCase(), passwordHash: await bcrypt.hash(password, 10) };
  store.users.push(user);
  writeStore(store);
  res.status(201).json({ user: { id: user.id, name: user.name, email: user.email } });
});

app.post("/api/auth/login", async (req, res) => {
  const { email, password } = req.body || {};
  const user = store.users.find((u) => u.email === String(email || "").toLowerCase());
  if (!user || !(await bcrypt.compare(password || "", user.passwordHash))) {
    return res.status(401).json({ error: "Email or password is incorrect." });
  }
  res.json({ user: { id: user.id, name: user.name, email: user.email } });
});

app.get("/api/export/requests", (req, res) => {
  const bundle = loadDatasetBundle();
  const fields = ["id", "name", "channel", "budget", "status", "owner", "score", "date"];
  const csv = [fields.join(","), ...bundle.allRequests.map((r) => fields.map((k) => JSON.stringify(r[k] ?? "")).join(","))].join("\n");
  res.setHeader("Content-Type", "text/csv");
  res.setHeader("Content-Disposition", 'attachment; filename="orchestrate-requests.csv"');
  res.send(csv);
});

app.get("/api/export/output", (req, res) => {
  const outPath = path.join(REPO_ROOT, "output.csv");
  if (!fs.existsSync(outPath)) return res.status(404).json({ error: "output.csv not found" });
  res.download(outPath, "output.csv");
});

app.get("/api/export/evaluation", (req, res) => {
  const evalPath = path.join(EVAL_DIR, "evaluation.md");
  if (!fs.existsSync(evalPath)) return res.status(404).json({ error: "evaluation.md not found" });
  res.download(evalPath, "evaluation.md");
});

if (process.env.NODE_ENV === "production") {
  const dist = path.resolve(__dirname, "../client/dist");
  app.use(express.static(dist));
  app.use((req, res) => {
    if (!req.path.startsWith("/api")) {
      res.sendFile(path.join(dist, "index.html"));
    }
  });
}

app.listen(PORT, () => console.log(`Orchestrate API listening on http://localhost:${PORT} (repo: ${REPO_ROOT})`));
