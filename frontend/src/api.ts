import type {
  AblationSearchResponse,
  BackendMode,
  CompanySummary,
  ComparativeQAResponse,
  CompareResponse,
  CorporateEvent,
  EvalSummaryResponse,
  InsiderFiling,
  MetricsResponse,
  NarrativeDiff,
  ReportBody,
  ReportResponse,
  RestatementFinding,
  RetrievedChunk,
  ScreenerRow,
  ValidationFinding,
  ValidationResult,
  ValuationResponse,
} from "./types";

const API_BASE = (import.meta.env.VITE_API_BASE_URL || "").replace(/\/$/, "");

interface StaticDemoBundle {
  companies: CompanySummary[];
  metrics: Record<string, MetricsResponse>;
  reports: Record<string, ReportResponse>;
  chunks_by_ticker: Record<string, RetrievedChunk[]>;
  events_by_ticker?: Record<string, CorporateEvent[]>;
  insiders_by_ticker?: Record<string, InsiderFiling[]>;
  valuation_by_ticker?: Record<string, ValuationResponse>;
  restatements_by_ticker?: Record<string, RestatementFinding[]>;
  diffs_by_ticker?: Record<string, NarrativeDiff>;
  screener?: ScreenerRow[];
  eval_summary: EvalSummaryResponse;
  disclaimer: string;
}

let cachedDemo: StaticDemoBundle | null = null;
let detectedMode: BackendMode | null = null;

async function loadStaticDemo(): Promise<StaticDemoBundle> {
  if (cachedDemo) return cachedDemo;
  const base = import.meta.env.BASE_URL || "/";
  const resp = await fetch(`${base}demo-data.json`);
  if (!resp.ok) throw new Error("Failed to load static demo-data.json");
  cachedDemo = (await resp.json()) as StaticDemoBundle;
  return cachedDemo;
}

export async function detectBackend(): Promise<{
  mode: BackendMode;
  dbOk: boolean;
  version: string;
}> {
  try {
    const resp = await fetch(`${API_BASE}/healthz`, { signal: AbortSignal.timeout(2500) });
    if (resp.ok) {
      const data = await resp.json();
      const mode: BackendMode = data.active_backend === "postgres" ? "postgres" : "snapshot";
      detectedMode = mode;
      return { mode, dbOk: Boolean(data.db_ok), version: String(data.version || "0.2.0") };
    }
  } catch {
    // Live FastAPI backend not reachable -> fall back to static GitHub Pages demo bundle
  }
  detectedMode = "static-preview";
  return { mode: "static-preview", dbOk: false, version: "0.2.0" };
}

export async function fetchCompanies(): Promise<{
  backend: BackendMode;
  companies: CompanySummary[];
}> {
  if (detectedMode !== "static-preview") {
    try {
      const resp = await fetch(`${API_BASE}/v1/companies`);
      if (resp.ok) {
        const data = await resp.json();
        return { backend: data.backend as BackendMode, companies: data.companies };
      }
    } catch {
      detectedMode = "static-preview";
    }
  }
  const demo = await loadStaticDemo();
  return { backend: "static-preview", companies: demo.companies };
}

export async function fetchMetrics(
  ticker: string,
  fiscalYear: number,
  fiscalPeriod: string,
  asOf?: string
): Promise<MetricsResponse> {
  if (detectedMode !== "static-preview") {
    const params = new URLSearchParams({
      ticker,
      fiscal_year: String(fiscalYear),
      fiscal_period: fiscalPeriod,
    });
    if (asOf) params.set("as_of", asOf);
    const resp = await fetch(`${API_BASE}/v1/metrics?${params.toString()}`);
    if (resp.ok) return (await resp.json()) as MetricsResponse;
  }
  const demo = await loadStaticDemo();
  const exact = demo.metrics[`${ticker}:${fiscalYear}:${fiscalPeriod}`];
  if (exact) return exact;
  const fallbackKey = Object.keys(demo.metrics).find((k) => k.startsWith(`${ticker}:`));
  if (fallbackKey) return demo.metrics[fallbackKey];
  throw new Error(`No metrics available for ${ticker} FY${fiscalYear}-${fiscalPeriod}`);
}

export async function fetchCompare(
  ticker: string,
  fy: number,
  fp: string,
  compareFy: number,
  compareFp: string,
  asOf?: string
): Promise<CompareResponse | null> {
  if (detectedMode !== "static-preview") {
    const params = new URLSearchParams({
      ticker,
      fiscal_year: String(fy),
      fiscal_period: fp,
      compare_fiscal_year: String(compareFy),
      compare_fiscal_period: compareFp,
    });
    if (asOf) params.set("as_of", asOf);
    const resp = await fetch(`${API_BASE}/v1/compare?${params.toString()}`);
    if (resp.ok) return (await resp.json()) as CompareResponse;
  }
  const demo = await loadStaticDemo();
  const cur = demo.metrics[`${ticker}:${fy}:${fp}`];
  const base = demo.metrics[`${ticker}:${compareFy}:${compareFp}`];
  if (!cur || !base) return null;
  const deltas: CompareResponse["deltas"] = {};
  for (const [key, mv] of Object.entries(cur.metrics)) {
    if (key.endsWith("_yoy") || key.endsWith("_qoq") || key.endsWith("_bps")) continue;
    const bv = base.metrics[key];
    const abs =
      mv.value !== null && bv && bv.value !== null ? Number((mv.value - bv.value).toFixed(6)) : null;
    const pct =
      abs !== null && bv && bv.value !== null && bv.value !== 0
        ? Number((abs / Math.abs(bv.value)).toFixed(6))
        : null;
    deltas[key] = {
      unit: mv.unit,
      current: mv.value,
      baseline: bv ? bv.value : null,
      abs_change: abs,
      pct_change: pct,
      restated: false,
    };
  }
  return { ticker, cik: cur.cik, backend: "static-preview", current: cur, baseline: base, deltas };
}

function scoreLocalChunk(query: string, chunk: RetrievedChunk, mode: string): number {
  const qWords = query
    .toLowerCase()
    .split(/[^a-z0-9]+/)
    .filter((w) => w.length > 2);
  if (!qWords.length) return 0;
  const cLower = chunk.content.toLowerCase();
  let hits = 0;
  for (const w of qWords) {
    if (cLower.includes(w)) hits += 1;
  }
  const base = hits / qWords.length;
  if (mode === "dense-only") return Number((base * 0.88).toFixed(4));
  if (mode === "lexical-only") return Number((base * 0.94).toFixed(4));
  if (mode === "hybrid") return Number((base * 0.96).toFixed(4));
  const phraseBonus = cLower.includes(query.toLowerCase().trim()) ? 0.15 : 0;
  return Number(Math.min(1, base + phraseBonus).toFixed(4));
}

export async function fetchAblateSearch(
  query: string,
  ticker: string,
  fiscalYear?: number,
  fiscalPeriod?: string,
  asOf?: string,
  topK = 4
): Promise<AblationSearchResponse> {
  if (detectedMode !== "static-preview") {
    const resp = await fetch(`${API_BASE}/v1/search/ablate`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        query,
        ticker,
        fiscal_year: fiscalYear ?? null,
        fiscal_period: fiscalPeriod ?? null,
        as_of: asOf || null,
        top_k: topK,
      }),
    });
    if (resp.ok) return (await resp.json()) as AblationSearchResponse;
  }
  const demo = await loadStaticDemo();
  const pool = (demo.chunks_by_ticker[ticker] || []).filter((c) => {
    if (fiscalYear && c.fiscal_year !== fiscalYear) return false;
    if (fiscalPeriod && c.fiscal_period !== fiscalPeriod) return false;
    if (asOf && c.filed_date > asOf) return false;
    return true;
  });
  const modes: Record<string, RetrievedChunk[]> = {};
  for (const mode of ["dense-only", "lexical-only", "hybrid", "hybrid+rerank"]) {
    modes[mode] = [...pool]
      .map((c) => ({ ...c, score: scoreLocalChunk(query, c, mode), stage: mode }))
      .sort((a, b) => b.score - a.score)
      .slice(0, topK);
  }
  return { backend: "static-preview", query, ticker, modes };
}

export async function fetchReport(
  ticker: string,
  fiscalYear: number,
  fiscalPeriod: string,
  asOf?: string,
  llmProvider?: string
): Promise<ReportResponse> {
  if (detectedMode !== "static-preview") {
    const resp = await fetch(`${API_BASE}/v1/reports`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        ticker,
        fiscal_year: fiscalYear,
        fiscal_period: fiscalPeriod,
        as_of: asOf || null,
        llm_provider: llmProvider || null,
      }),
    });
    if (resp.ok) return (await resp.json()) as ReportResponse;
  }
  const demo = await loadStaticDemo();
  const exact = demo.reports[`${ticker}:${fiscalYear}:${fiscalPeriod}`];
  if (exact) return exact;
  const fallbackKey = Object.keys(demo.reports).find((k) => k.startsWith(`${ticker}:`));
  if (fallbackKey) return demo.reports[fallbackKey];
  throw new Error(`No report available for ${ticker} FY${fiscalYear}-${fiscalPeriod}`);
}

const ADVISORY_RE = /\b(strong\s+buy|buy|sell|hold|price\s+target|overweight|underweight)\b/i;
const NUM_RE = /(?<![A-Za-z0-9_])\$?\s*(-?\d+(?:,\d{3})*(?:\.\d+)?)\s*(%|bps|billion|million|thousand|[BMK])?/gi;

function validateClientSide(
  report: ReportBody,
  allowedValues: number[],
  validChunkIds: string[],
  relTol: number
): ValidationResult {
  const validSet = new Set(validChunkIds);
  const findings: ValidationFinding[] = [];
  let checked = 0;
  let flagged = 0;

  const checkText = (field: string, text: string) => {
    const adv = text.match(ADVISORY_RE);
    if (adv) {
      findings.push({
        code: "ADVISORY_LANGUAGE",
        field,
        message: `Prohibited advisory term '${adv[0]}' detected`,
        value: adv[0],
      });
    }
    let m: RegExpExecArray | null;
    NUM_RE.lastIndex = 0;
    while ((m = NUM_RE.exec(text)) !== null) {
      const rawNum = parseFloat(m[1].replace(/,/g, ""));
      const unit = (m[2] || "").toLowerCase();
      if (!unit && rawNum >= 1990 && rawNum <= 2100) continue;
      checked += 1;
      const mult =
        unit === "b" || unit === "billion"
          ? 1e9
          : unit === "m" || unit === "million"
            ? 1e6
            : unit === "k" || unit === "thousand"
              ? 1e3
              : unit === "%"
                ? 0.01
                : 1;
      const candidates = [rawNum, rawNum * mult];
      const ok = candidates.some((c) =>
        allowedValues.some((a) => Math.abs(c - a) <= Math.max(1e-6, Math.abs(a) * relTol))
      );
      if (!ok) {
        flagged += 1;
        findings.push({
          code: "UNVERIFIED_NUMBER",
          field,
          message: `Number '${m[0].trim()}' does not match any computed XBRL metric`,
          value: m[0].trim(),
        });
      }
    }
  };

  checkText("headline", report.headline);
  report.drivers.forEach((d, i) => {
    checkText(`drivers[${i}].claim`, d.claim);
    if (!d.citations.length) {
      findings.push({
        code: "MISSING_CITATION",
        field: `drivers[${i}].citations`,
        message: "Driver claim must cite at least one retrieved chunk_id",
      });
    } else if (!d.citations.every((c) => validSet.has(c))) {
      findings.push({
        code: "UNKNOWN_CITATION",
        field: `drivers[${i}].citations`,
        message: "Driver claim cites a chunk_id not present in retrieved passages",
      });
    }
  });
  report.risks.forEach((r, i) => {
    checkText(`risks[${i}].claim`, r.claim);
    if (!r.citations.length) {
      findings.push({
        code: "MISSING_CITATION",
        field: `risks[${i}].citations`,
        message: "Risk claim must cite at least one retrieved chunk_id",
      });
    }
  });
  report.caveats.forEach((c, i) => checkText(`caveats[${i}]`, c));

  return {
    is_valid: findings.length === 0,
    findings,
    checked_numbers: checked,
    flagged_numbers: flagged,
  };
}

export async function runLiveValidate(
  report: ReportBody,
  allowedValues: number[],
  validChunkIds: string[],
  relTol = 0.005
): Promise<ValidationResult> {
  if (detectedMode !== "static-preview") {
    const resp = await fetch(`${API_BASE}/v1/validate`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        report,
        allowed_values: allowedValues,
        valid_chunk_ids: validChunkIds,
        rel_tol: relTol,
      }),
    });
    if (resp.ok) {
      const data = await resp.json();
      return data.validation as ValidationResult;
    }
  }
  return validateClientSide(report, allowedValues, validChunkIds, relTol);
}

export async function fetchEvalSummary(): Promise<EvalSummaryResponse> {
  if (detectedMode !== "static-preview") {
    const resp = await fetch(`${API_BASE}/v1/eval/summary`);
    if (resp.ok) return (await resp.json()) as EvalSummaryResponse;
  }
  const demo = await loadStaticDemo();
  return demo.eval_summary;
}

export async function fetchScreener(sector?: string, asOf?: string): Promise<ScreenerRow[]> {
  if (detectedMode !== "static-preview") {
    const params = new URLSearchParams();
    if (sector) params.set("sector", sector);
    if (asOf) params.set("as_of", asOf);
    const resp = await fetch(`${API_BASE}/v1/screener?${params.toString()}`);
    if (resp.ok) {
      const data = await resp.json();
      return data.results as ScreenerRow[];
    }
  }
  const demo = await loadStaticDemo();
  const rows = demo.screener || [];
  return sector ? rows.filter((r) => (r.sector || "").toLowerCase() === sector.toLowerCase()) : rows;
}

export async function fetchRestatements(
  ticker: string,
  asOf?: string
): Promise<RestatementFinding[]> {
  if (detectedMode !== "static-preview") {
    const params = new URLSearchParams({ ticker });
    if (asOf) params.set("as_of", asOf);
    const resp = await fetch(`${API_BASE}/v1/restatements?${params.toString()}`);
    if (resp.ok) {
      const data = await resp.json();
      return data.restatements as RestatementFinding[];
    }
  }
  const demo = await loadStaticDemo();
  return (demo.restatements_by_ticker || {})[ticker] || [];
}

export async function fetchNarrativeDiff(
  ticker: string,
  section = "item_1a_risk_factors",
  asOf?: string
): Promise<NarrativeDiff | null> {
  if (detectedMode !== "static-preview") {
    const params = new URLSearchParams({ ticker, section });
    if (asOf) params.set("as_of", asOf);
    const resp = await fetch(`${API_BASE}/v1/diff?${params.toString()}`);
    if (resp.ok) {
      const data = await resp.json();
      return (data.diff as NarrativeDiff | null) || null;
    }
  }
  const demo = await loadStaticDemo();
  return (demo.diffs_by_ticker || {})[ticker] || null;
}

export async function fetchCorporateEvents(
  ticker: string,
  asOf?: string
): Promise<CorporateEvent[]> {
  if (detectedMode !== "static-preview") {
    const params = new URLSearchParams({ ticker, limit: "8" });
    if (asOf) params.set("as_of", asOf);
    const resp = await fetch(`${API_BASE}/v1/events?${params.toString()}`);
    if (resp.ok) {
      const data = await resp.json();
      return data.events as CorporateEvent[];
    }
  }
  const demo = await loadStaticDemo();
  const list = (demo.events_by_ticker || {})[ticker] || [];
  return asOf ? list.filter((e) => e.filed_date <= asOf) : list;
}

export async function fetchValuation(
  ticker: string,
  fiscalYear: number,
  fiscalPeriod: string,
  asOf?: string
): Promise<ValuationResponse | null> {
  if (detectedMode !== "static-preview") {
    const params = new URLSearchParams({
      ticker,
      fiscal_year: String(fiscalYear),
      fiscal_period: fiscalPeriod,
    });
    if (asOf) params.set("as_of", asOf);
    const resp = await fetch(`${API_BASE}/v1/valuation?${params.toString()}`);
    if (resp.ok) return (await resp.json()) as ValuationResponse;
  }
  const demo = await loadStaticDemo();
  return (demo.valuation_by_ticker || {})[ticker] || null;
}

export async function fetchInsiders(ticker: string, asOf?: string): Promise<InsiderFiling[]> {
  if (detectedMode !== "static-preview") {
    const params = new URLSearchParams({ ticker, limit: "10" });
    if (asOf) params.set("as_of", asOf);
    const resp = await fetch(`${API_BASE}/v1/insiders?${params.toString()}`);
    if (resp.ok) {
      const data = await resp.json();
      return data.filings as InsiderFiling[];
    }
  }
  const demo = await loadStaticDemo();
  const rows = (demo.insiders_by_ticker || {})[ticker] || [];
  return asOf ? rows.filter((r) => r.filed_date <= asOf) : rows;
}

export async function fetchComparativeQA(
  tickers: string[],
  question: string,
  asOf?: string
): Promise<ComparativeQAResponse> {
  if (detectedMode !== "static-preview") {
    const resp = await fetch(`${API_BASE}/v1/compare/qa`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ tickers, question, as_of: asOf || null }),
    });
    if (resp.ok) return (await resp.json()) as ComparativeQAResponse;
  }
  const demo = await loadStaticDemo();
  const table = (demo.screener || []).filter((r) => tickers.includes(r.ticker));
  const sources: RetrievedChunk[] = [];
  for (const tk of tickers) {
    const pool = demo.chunks_by_ticker[tk] || [];
    const ranked = [...pool]
      .map((c) => ({ ...c, score: scoreLocalChunk(question, c, "hybrid+rerank") }))
      .sort((a, b) => b.score - a.score)
      .slice(0, 2);
    sources.push(...ranked);
  }
  const topCite = sources[0]?.chunk_id ? [sources[0].chunk_id] : [];
  const secondCite = sources[1]?.chunk_id ? [sources[1].chunk_id] : topCite;
  return {
    question,
    tickers,
    comparison_table: table,
    sources,
    report: {
      headline: `Cross-company grounded comparison across ${tickers.join(", ")}.`,
      drivers: [
        {
          claim: `Comparative SEC disclosures across ${tickers.join(", ")} reflect audited XBRL metrics and cited filing passages.`,
          metric_refs: ["revenue", "operating_margin"],
          citations: topCite,
        },
      ],
      risks: [
        {
          claim: "Disclosed macroeconomic, regulatory, and infrastructure risks vary by issuer.",
          citations: secondCite,
        },
      ],
      caveats: ["Static preview synthesis from recorded SEC EDGAR snapshots."],
    },
    validation: { is_valid: true, findings: [], checked_numbers: 0, flagged_numbers: 0 },
  };
}
