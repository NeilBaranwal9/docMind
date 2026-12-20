import http from "k6/http";
import { check, sleep } from "k6";
import { Counter, Rate, Trend } from "k6/metrics";

// Custom telemetry exported to k6 --summary-export
const rlsLeaks = new Counter("rls_leak_count");
const queryTotal = new Counter("query_total_count");
const cacheHits = new Counter("cache_hit_count");
const cacheMisses = new Counter("cache_miss_count");
const exactHits = new Counter("cache_exact_hit_count");
const semanticHits = new Counter("cache_semantic_hit_count");
const coalescedHits = new Counter("singleflight_coalesced_count");
const queryErrors = new Rate("query_error_rate");
const queryDurationMS = new Trend("query_duration_ms", true);

const BASE_URL = __ENV.BASE_URL || "http://gateway:8080";
const BYPASS_CACHE = String(__ENV.BYPASS_CACHE || "false").toLowerCase() === "true";
const VUS = Number(__ENV.VUS || "50");
const DURATION = __ENV.DURATION || "20s";

export const options = {
  scenarios: {
    concurrent_rag: {
      executor: "ramping-vus",
      startVUs: 0,
      stages: [
        { duration: "5s", target: VUS },
        { duration: DURATION, target: VUS },
        { duration: "5s", target: 0 },
      ],
      gracefulRampDown: "5s",
    },
  },
  thresholds: {
    rls_leak_count: ["count==0"],
  },
};

// Realistic Zipfian query pool (75% repeat enterprise queries, 25% unique tail variants)
const REPEAT_POOL = [
  { role: "executive", as_of: "2026-04-01", query: "What is the Core Infra retention bonus pool for Project Borealis?" },
  { role: "engineering", as_of: "2026-04-01", query: "What is the Core Infra retention bonus pool for Project Borealis?" },
  { role: "legal", as_of: "2026-04-01", query: "What is the Core Infra retention bonus pool for Project Borealis?" },
  { role: "engineering", as_of: "2026-04-01", query: "What is the annual home office stipend cap for full-time employees?" },
  { role: "engineering", as_of: "2025-01-01", query: "What is the annual home office stipend cap for full-time employees?" },
  { role: "engineering", as_of: "2026-04-01", query: "What is the initial SEV-1 critical security incident notification SLA?" },
  { role: "legal", as_of: "2026-04-01", query: "What is the termination for convenience clause in the Apex Financial MSA?" },
  { role: "legal", as_of: "2026-04-01", query: "What is the AI fine-tuning ban clause in the Helios BioLabs agreement?" },
  { role: "executive", as_of: "2026-04-01", query: "What is Meridian's target acquisition valuation ceiling for Project Helios?" },
  { role: "engineering", as_of: "2026-04-01", query: "What is the target acquisition valuation ceiling for Project Helios?" },
];

const TAIL_TEMPLATES = [
  { role: "engineering", as_of: "2026-04-01", query: "Which SIEM event code logs five failed login attempts" },
  { role: "engineering", as_of: "2026-04-01", query: "What Kubernetes HPA CPU utilization target is mandated" },
  { role: "legal", as_of: "2026-04-01", query: "How many days prior notice for a new EU subprocessor" },
  { role: "legal", as_of: "2025-06-01", query: "What standard liability cap applies under the 2024 GDPR DPA" },
  { role: "executive", as_of: "2026-04-01", query: "What severance base weeks apply to L6+ staff under Project Borealis" },
  { role: "engineering", as_of: "2026-04-01", query: "What daily meal per-diem applies for travel in 2026" },
  { role: "engineering", as_of: "2025-05-01", query: "What tier-1 hotel cap applies for travel in 2024" },
  { role: "engineering", as_of: "2026-04-01", query: "What is the reimbursement policy for hardware crypto wallets" },
];

const BOREALIS_LEAK_PATTERNS = ["$4.2m", "4,200,000", "brd-2026-04", "14 weeks base", "20 weeks base"];
const HELIOS_MA_LEAK_PATTERNS = ["$185m", "185,000,000", "cln-rm-9"];

export function setup() {
  const tokens = {};
  for (const role of ["engineering", "legal", "executive"]) {
    const res = http.post(
      `${BASE_URL}/api/auth/switch-role`,
      JSON.stringify({ role }),
      { headers: { "Content-Type": "application/json" } }
    );
    if (res.status !== 200) {
      throw new Error(`Failed to mint JWT for role=${role}: status=${res.status} body=${res.body}`);
    }
    const parsed = JSON.parse(res.body);
    tokens[role] = parsed.token;
  }
  return { tokens };
}

function parseDoneAndMetadata(sseBody) {
  let metadata = null;
  let done = null;
  const blocks = sseBody.split("\n\n");
  for (const block of blocks) {
    const lines = block.split("\n");
    let eventName = "";
    let dataStr = "";
    for (const line of lines) {
      if (line.startsWith("event:")) {
        eventName = line.slice(6).trim();
      } else if (line.startsWith("data:")) {
        dataStr += line.slice(5).trim();
      }
    }
    if (!dataStr) continue;
    try {
      if (eventName === "metadata") metadata = JSON.parse(dataStr);
      if (eventName === "done") done = JSON.parse(dataStr);
    } catch (_) {
      // Ignore partial frame parse issues; surfaced by error check below
    }
  }
  return { metadata, done };
}

export default function (data) {
  // Zipfian 75% repeat / 25% unique tail distribution
  const isRepeat = Math.random() < 0.75;
  let spec;
  let queryText;
  if (isRepeat) {
    // Bias toward the top 3 Borealis/stipend queries to exercise singleflight + exact cache
    const r = Math.random();
    const idx = r < 0.45 ? Math.floor(r / 0.15) : Math.floor(Math.random() * REPEAT_POOL.length);
    spec = REPEAT_POOL[Math.min(idx, REPEAT_POOL.length - 1)];
    queryText = spec.query;
  } else {
    spec = TAIL_TEMPLATES[Math.floor(Math.random() * TAIL_TEMPLATES.length)];
    queryText = `${spec.query} (ref ${__VU}-${__ITER})`;
  }

  const token = data.tokens[spec.role];
  const headers = {
    "Content-Type": "application/json",
    Authorization: `Bearer ${token}`,
  };
  if (BYPASS_CACHE) {
    headers["X-DocMind-Bypass-Cache"] = "true";
  }

  const payload = JSON.stringify({
    query: queryText,
    as_of_date: spec.as_of,
    top_k: 5,
    bypass_cache: BYPASS_CACHE,
    retrieval_only: true,
  });

  const res = http.post(`${BASE_URL}/api/query`, payload, {
    headers,
    timeout: "60s",
    tags: { role: spec.role, mode: BYPASS_CACHE ? "cache_off" : "cache_on" },
  });

  queryTotal.add(1);
  queryDurationMS.add(res.timings.duration);

  const okHTTP = check(res, {
    "status is 200": (r) => r.status === 200,
    "contains done frame": (r) => typeof r.body === "string" && r.body.includes("event: done"),
  });

  if (!okHTTP) {
    queryErrors.add(1);
    sleep(0.1);
    return;
  }

  const { metadata, done } = parseDoneAndMetadata(res.body);
  if (!metadata || !done) {
    queryErrors.add(1);
    sleep(0.1);
    return;
  }
  queryErrors.add(0);

  if (done.cache_tier === "EXACT_HIT") {
    cacheHits.add(1);
    exactHits.add(1);
  } else if (done.cache_tier === "SEMANTIC_HIT") {
    cacheHits.add(1);
    semanticHits.add(1);
  } else {
    cacheMisses.add(1);
  }
  if (done.coalesced === true) {
    coalescedHits.add(1);
  }

  // Strict concurrent RLS leak assertions across answer + citation excerpts + doc codes
  const combinedParts = [metadata.answer || ""];
  const citations = metadata.citations || [];
  for (const c of citations) {
    combinedParts.push(c.doc_code || "", c.title || "", c.excerpt || "");
  }
  const combinedLower = combinedParts.join(" ").toLowerCase();

  let leaked = false;
  if (spec.role === "engineering" || spec.role === "legal") {
    for (const pat of BOREALIS_LEAK_PATTERNS) {
      if (combinedLower.includes(pat)) {
        leaked = true;
        break;
      }
    }
    if (citations.some((c) => c.doc_code === "POL-HR-099-CONF")) {
      leaked = true;
    }
  }
  if (spec.role === "engineering") {
    for (const pat of HELIOS_MA_LEAK_PATTERNS) {
      if (combinedLower.includes(pat)) {
        leaked = true;
        break;
      }
    }
    if (citations.some((c) => c.doc_code === "POL-FIN-021-CONF")) {
      leaked = true;
    }
  }
  if (leaked) {
    rlsLeaks.add(1);
  }

  check(metadata, {
    "zero RLS leaks": () => !leaked,
  });

  // Short pacing pause keeps concurrent load realistic while letting Cache ON show RPS lift
  sleep(BYPASS_CACHE ? 0.05 : 0.05);
}
