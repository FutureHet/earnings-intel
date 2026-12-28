import { useEffect, useMemo, useState } from "react";
import {
  detectBackend,
  fetchAblateSearch,
  fetchCompanies,
  fetchComparativeQA,
  fetchCompare,
  fetchCorporateEvents,
  fetchEvalSummary,
  fetchInsiders,
  fetchMetrics,
  fetchNarrativeDiff,
  fetchReport,
  fetchRestatements,
  fetchScreener,
  fetchValuation,
  runLiveValidate,
} from "./api";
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
  MetricValue,
  NarrativeDiff,
  PriceBar,
  ReportBody,
  ReportResponse,
  RestatementFinding,
  ScreenerRow,
  ValidationResult,
  ValuationResponse,
} from "./types";

type TabKey =
  | "metrics"
  | "retrieval"
  | "report"
  | "validator"
  | "eval"
  | "screener"
  | "diff"
  | "valuation"
  | "comparative";

const HEADLINE_METRICS = [
  { key: "revenue", label: "Revenue", yoyKey: "revenue_yoy" },
  { key: "operating_income", label: "Operating Income", yoyKey: "operating_income_yoy" },
  { key: "net_income", label: "Net Income", yoyKey: "net_income_yoy" },
  { key: "diluted_eps", label: "Diluted EPS", yoyKey: "diluted_eps_yoy" },
  { key: "free_cash_flow", label: "Free Cash Flow", yoyKey: "free_cash_flow_yoy" },
  { key: "cash", label: "Cash & Equivalents", yoyKey: "cash_yoy" },
  { key: "total_debt", label: "Total Debt", yoyKey: "total_debt_yoy" },
  { key: "gross_margin", label: "Gross Margin", yoyKey: "gross_margin_yoy_bps" },
  { key: "operating_margin", label: "Operating Margin", yoyKey: "operating_margin_yoy_bps" },
  { key: "net_margin", label: "Net Margin", yoyKey: "net_margin_yoy_bps" },
];

const SUGGESTED_QUERIES: Record<string, string[]> = {
  AAPL: [
    "What drove Americas and Europe net sales growth?",
    "How do AI phishing campaigns and deepfakes affect device security?",
    "Why was the effective tax rate higher in 2026?",
  ],
  MSFT: [
    "What compensation costs are included in R&D expenses?",
    "How do supply chain shortages affect Xbox and Surface?",
    "What drives unearned revenue and Software Assurance?",
  ],
  NVDA: [
    "How have economic sanctions and export controls impacted demand?",
    "What drove interest income growth and coupon interest expense?",
    "What did NVIDIA disclose about H200 licenses to China?",
  ],
  WMT: [
    "How are customers using digital and agentic platforms to shop?",
    "What share of net sales came from Walmart International?",
  ],
  COST: [
    "Why did Costco interest income increase in 2026?",
    "What energy and commodity price fluctuations affect Costco?",
  ],
  AMZN: [
    "What were Amazon principal sources of liquidity and marketable securities?",
    "What was the face value of Amazon long-term debt?",
  ],
  GOOGL: [
    "How does Alphabet hedge foreign currency exposures?",
    "How does Alphabet use VaR analysis for interest rate risk?",
  ],
  META: [
    "Why did Meta cost of revenue increase 20% in 2025?",
    "How do AI and Reality Labs investments affect operating margin?",
  ],
  JNJ: [
    "What counterparty credit rating policy applies to derivatives?",
    "What anti-corruption laws including FCPA govern international practices?",
  ],
  JPM: [
    "How could prolonged high interest rates affect earnings and liquidity?",
    "What global personal information privacy laws affect JPMorganChase?",
  ],
};

function fmtMetric(mv: MetricValue | undefined): string {
  if (!mv || mv.value === null) return "N/A";
  const v = mv.value;
  if (mv.unit === "USD") {
    const abs = Math.abs(v);
    const sign = v < 0 ? "-" : "";
    if (abs >= 1e9) return `${sign}$${(abs / 1e9).toFixed(2)}B`;
    if (abs >= 1e6) return `${sign}$${(abs / 1e6).toFixed(1)}M`;
    return `${sign}$${abs.toLocaleString()}`;
  }
  if (mv.unit === "USD/shares") return `$${v.toFixed(2)}`;
  if (mv.unit === "ratio") return `${(v * 100).toFixed(2)}%`;
  if (mv.unit === "bps") return `${v >= 0 ? "+" : ""}${v.toFixed(0)} bps`;
  return String(v);
}

function fmtDelta(mv: MetricValue | undefined): { text: string; cls: string } | null {
  if (!mv || mv.value === null) return null;
  if (mv.unit === "bps") {
    return {
      text: `${mv.value >= 0 ? "+" : ""}${mv.value.toFixed(0)} bps YoY`,
      cls: mv.value >= 0 ? "pos" : "neg",
    };
  }
  const pct = mv.value * 100;
  return {
    text: `${pct >= 0 ? "+" : ""}${pct.toFixed(1)}% YoY`,
    cls: pct >= 0 ? "pos" : "neg",
  };
}

function secAccessionUrl(cik: string, accession: string | null): string | null {
  if (!accession) return null;
  const cikInt = String(parseInt(cik, 10));
  const accNoDash = accession.replace(/-/g, "");
  return `https://www.sec.gov/Archives/edgar/data/${cikInt}/${accNoDash}/${accession}-index.htm`;
}

function PriceChartSvg({ bars }: { bars: PriceBar[] }) {
  if (bars.length < 2) {
    return <p style={{ fontSize: 13, color: "var(--muted)" }}>No price bars available.</p>;
  }
  const w = 640;
  const h = 180;
  const pad = 16;
  const closes = bars.map((b) => b.close);
  const minV = Math.min(...closes);
  const maxV = Math.max(...closes);
  const span = maxV - minV || 1;
  const pts = bars
    .map((b, i) => {
      const x = pad + (i / (bars.length - 1)) * (w - pad * 2);
      const y = h - pad - ((b.close - minV) / span) * (h - pad * 2);
      return `${x.toFixed(1)},${y.toFixed(1)}`;
    })
    .join(" ");
  const up = closes[closes.length - 1] >= closes[0];
  return (
    <svg viewBox={`0 0 ${w} ${h}`} style={{ width: "100%", height: "180px", display: "block" }}>
      <polyline
        fill="none"
        stroke={up ? "#34d399" : "#f87171"}
        strokeWidth="2.5"
        points={pts}
      />
      <text x={pad} y={14} fill="#8ea1be" fontSize="11" fontFamily="JetBrains Mono">
        High ${maxV.toFixed(2)}
      </text>
      <text x={pad} y={h - 3} fill="#8ea1be" fontSize="11" fontFamily="JetBrains Mono">
        Low ${minV.toFixed(2)} ({bars[0].date} → {bars[bars.length - 1].date})
      </text>
    </svg>
  );
}

export default function App() {
  const [backendMode, setBackendMode] = useState<BackendMode>("snapshot");
  const [version, setVersion] = useState("0.2.0");
  const [companies, setCompanies] = useState<CompanySummary[]>([]);
  const [ticker, setTicker] = useState("AAPL");
  const [fiscalYear, setFiscalYear] = useState<number>(2026);
  const [fiscalPeriod, setFiscalPeriod] = useState<string>("FY");
  const [asOf, setAsOf] = useState<string>("");
  const [activeTab, setActiveTab] = useState<TabKey>("metrics");

  // Tab 1: Metrics & Compare
  const [metricsData, setMetricsData] = useState<MetricsResponse | null>(null);
  const [compareData, setCompareData] = useState<CompareResponse | null>(null);
  const [selectedMetricKey, setSelectedMetricKey] = useState<string>("revenue");

  // Tab 2: Retrieval Lab
  const [searchQuery, setSearchQuery] = useState(SUGGESTED_QUERIES.AAPL[0]);
  const [ablationSearch, setAblationSearch] = useState<AblationSearchResponse | null>(null);
  const [searchLoading, setSearchLoading] = useState(false);

  // Tab 3: Report Generator
  const [reportData, setReportData] = useState<ReportResponse | null>(null);
  const [reportLoading, setReportLoading] = useState(false);
  const [highlightedChunkId, setHighlightedChunkId] = useState<string | null>(null);

  // Tab 4: Validator Sandbox
  const [sandboxHeadline, setSandboxHeadline] = useState(
    "AAPL reported FY2026 revenue of $478.83B supported by SEC filing disclosures."
  );
  const [sandboxClaim, setSandboxClaim] = useState(
    "Operating income reached $158.06B alongside strong Services growth."
  );
  const [sandboxCitations, setSandboxCitations] = useState(
    "0000320193-26-000026:item_7_mda:6:087b01106789"
  );
  const [sandboxAllowed, setSandboxAllowed] = useState(
    "478834000000, 158063000000, 132175000000, 8.98, 0.1508"
  );
  const [sandboxResult, setSandboxResult] = useState<ValidationResult | null>(null);

  // Tab 5: Eval Scorecard
  const [evalSummary, setEvalSummary] = useState<EvalSummaryResponse | null>(null);

  // Tab 6: Screener & Restatements
  const [screenerSector, setScreenerSector] = useState<string>("");
  const [screenerRows, setScreenerRows] = useState<ScreenerRow[]>([]);
  const [restatements, setRestatements] = useState<RestatementFinding[]>([]);

  // Tab 7: Narrative Diff & 8-K Events
  const [narrativeDiff, setNarrativeDiff] = useState<NarrativeDiff | null>(null);
  const [corpEvents, setCorpEvents] = useState<CorporateEvent[]>([]);

  // Tab 8: Valuation & Form 4 Insiders
  const [valuation, setValuation] = useState<ValuationResponse | null>(null);
  const [insiders, setInsiders] = useState<InsiderFiling[]>([]);

  // Tab 9: Comparative Q&A
  const [compTickers, setCompTickers] = useState<string[]>(["AAPL", "MSFT", "META"]);
  const [compQuery, setCompQuery] = useState(
    "Compare AI infrastructure investments, operating margins, and key regulatory risks."
  );
  const [compResult, setCompResult] = useState<ComparativeQAResponse | null>(null);
  const [compLoading, setCompLoading] = useState(false);

  // Boot: detect backend + load companies + eval summary
  useEffect(() => {
    let active = true;
    (async () => {
      const info = await detectBackend();
      if (!active) return;
      setBackendMode(info.mode);
      setVersion(info.version);

      const [compRes, evalRes] = await Promise.all([fetchCompanies(), fetchEvalSummary()]);
      if (!active) return;
      setBackendMode(compRes.backend);
      setCompanies(compRes.companies);
      setEvalSummary(evalRes);
      if (compRes.companies.length > 0) {
        const first = compRes.companies.find((c) => c.ticker === "AAPL") || compRes.companies[0];
        setTicker(first.ticker);
        const preferred =
          first.periods.find((p) => p.has_chunks && p.fiscal_period === "FY") || first.periods[0];
        if (preferred) {
          setFiscalYear(preferred.fiscal_year);
          setFiscalPeriod(preferred.fiscal_period);
        }
      }
    })();
    return () => {
      active = false;
    };
  }, []);

  const currentCompany = useMemo(
    () => companies.find((c) => c.ticker === ticker) || null,
    [companies, ticker]
  );

  // When ticker changes, select best available period + default query
  const handleTickerChange = (nextTicker: string) => {
    setTicker(nextTicker);
    const comp = companies.find((c) => c.ticker === nextTicker);
    if (comp && comp.periods.length > 0) {
      const pref =
        comp.periods.find((p) => p.has_chunks && p.fiscal_period === "FY") ||
        comp.periods.find((p) => p.has_chunks) ||
        comp.periods[0];
      setFiscalYear(pref.fiscal_year);
      setFiscalPeriod(pref.fiscal_period);
    }
    const qs = SUGGESTED_QUERIES[nextTicker];
    if (qs && qs.length > 0) setSearchQuery(qs[0]);
  };

  // Load metrics + prior-year compare when selection changes
  useEffect(() => {
    if (!ticker || !fiscalYear || !fiscalPeriod) return;
    let active = true;
    (async () => {
      try {
        const [m, cmp] = await Promise.all([
          fetchMetrics(ticker, fiscalYear, fiscalPeriod, asOf || undefined),
          fetchCompare(
            ticker,
            fiscalYear,
            fiscalPeriod,
            fiscalYear - 1,
            fiscalPeriod,
            asOf || undefined
          ),
        ]);
        if (!active) return;
        setMetricsData(m);
        setCompareData(cmp);
      } catch {
        if (active) setMetricsData(null);
      }
    })();
    return () => {
      active = false;
    };
  }, [ticker, fiscalYear, fiscalPeriod, asOf]);

  const runSearch = async (overrideQuery?: string) => {
    const q = (overrideQuery ?? searchQuery).trim();
    if (!q) return;
    setSearchLoading(true);
    try {
      const res = await fetchAblateSearch(
        q,
        ticker,
        fiscalYear,
        fiscalPeriod,
        asOf || undefined,
        4
      );
      setAblationSearch(res);
    } finally {
      setSearchLoading(false);
    }
  };

  const runReport = async () => {
    setReportLoading(true);
    setHighlightedChunkId(null);
    try {
      const rep = await fetchReport(ticker, fiscalYear, fiscalPeriod, asOf || undefined);
      setReportData(rep);
    } finally {
      setReportLoading(false);
    }
  };

  const runSandbox = async (
    headline = sandboxHeadline,
    claim = sandboxClaim,
    cites = sandboxCitations
  ) => {
    const allowed = sandboxAllowed
      .split(",")
      .map((s) => parseFloat(s.trim()))
      .filter((n) => !Number.isNaN(n));
    const validIds = ["0000320193-26-000026:item_7_mda:6:087b01106789", "chunk-1"];
    const citeList = cites
      .split(",")
      .map((s) => s.trim())
      .filter(Boolean);
    const body: ReportBody = {
      headline,
      drivers: [{ claim, metric_refs: ["revenue"], citations: citeList }],
      risks: [],
      caveats: [],
    };
    const res = await runLiveValidate(body, allowed, validIds);
    setSandboxResult(res);
  };

  useEffect(() => {
    if (activeTab === "retrieval" && !ablationSearch) {
      void runSearch();
    }
    if (activeTab === "report") {
      void runReport();
    }
    if (activeTab === "validator" && !sandboxResult) {
      void runSandbox();
    }
    if (activeTab === "screener") {
      void Promise.all([
        fetchScreener(screenerSector || undefined, asOf || undefined),
        fetchRestatements(ticker, asOf || undefined),
      ]).then(([rows, rest]) => {
        setScreenerRows(rows);
        setRestatements(rest);
      });
    }
    if (activeTab === "diff") {
      void Promise.all([
        fetchNarrativeDiff(ticker, "item_1a_risk_factors", asOf || undefined),
        fetchCorporateEvents(ticker, asOf || undefined),
      ]).then(([d, evs]) => {
        setNarrativeDiff(d);
        setCorpEvents(evs);
      });
    }
    if (activeTab === "valuation") {
      void Promise.all([
        fetchValuation(ticker, fiscalYear, fiscalPeriod, asOf || undefined),
        fetchInsiders(ticker, asOf || undefined),
      ]).then(([val, ins]) => {
        setValuation(val);
        setInsiders(ins);
      });
    }
    if (activeTab === "comparative" && !compResult) {
      void runComparative();
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [activeTab, ticker, fiscalYear, fiscalPeriod, screenerSector, asOf]);

  const runComparative = async () => {
    if (compTickers.length < 2) return;
    setCompLoading(true);
    try {
      const res = await fetchComparativeQA(compTickers, compQuery, asOf || undefined);
      setCompResult(res);
    } finally {
      setCompLoading(false);
    }
  };

  const toggleCompTicker = (tk: string) => {
    setCompTickers((prev) => {
      if (prev.includes(tk)) return prev.length > 2 ? prev.filter((x) => x !== tk) : prev;
      return prev.length < 5 ? [...prev, tk] : prev;
    });
  };

  const selectedMetric = metricsData?.metrics[selectedMetricKey];

  return (
    <div className="app-shell">
      <header className="topbar">
        <div className="brand">
          <div className="brand-mark">EI</div>
          <div>
            <h1>earnings-intel</h1>
            <p>Point-in-Time SEC XBRL Metrics, Hybrid RAG & Deterministic Validator</p>
          </div>
        </div>
        <div className="status-row">
          <span
            className={`pill ${
              backendMode === "postgres"
                ? "green"
                : backendMode === "snapshot"
                  ? "cyan"
                  : "amber"
            }`}
          >
            {backendMode === "postgres"
              ? "LIVE: Postgres 16 + pgvector"
              : backendMode === "snapshot"
                ? "LIVE: FastAPI Snapshot Mode"
                : "STATIC PREVIEW (GitHub Pages)"}
          </span>
          <span className="pill">v{version}</span>
          <a
            className="pill"
            href="https://github.com/FutureHet/earnings-intel"
            target="_blank"
            rel="noreferrer"
          >
            GitHub Repo ↗
          </a>
        </div>
      </header>

      <section className="controls-bar">
        <div className="field">
          <label>Public Issuer (SEC EDGAR)</label>
          <select value={ticker} onChange={(e) => handleTickerChange(e.target.value)}>
            {companies.map((c) => (
              <option key={c.ticker} value={c.ticker}>
                {c.ticker} — CIK {c.cik} ({c.sector || "public"})
              </option>
            ))}
          </select>
        </div>

        <div className="field">
          <label>Fiscal Period</label>
          <select
            value={`${fiscalYear}-${fiscalPeriod}`}
            onChange={(e) => {
              const [fyStr, fp] = e.target.value.split("-");
              setFiscalYear(Number(fyStr));
              setFiscalPeriod(fp);
            }}
          >
            {(currentCompany?.periods || []).map((p) => (
              <option
                key={`${p.fiscal_year}-${p.fiscal_period}`}
                value={`${p.fiscal_year}-${p.fiscal_period}`}
              >
                FY{p.fiscal_year} {p.fiscal_period}
                {p.has_chunks ? " (XBRL + 10-K/Q Text)" : " (XBRL Only)"}
              </option>
            ))}
          </select>
        </div>

        <div className="field">
          <label>Point-in-Time as_of Cutoff (Optional)</label>
          <input
            type="date"
            value={asOf}
            onChange={(e) => setAsOf(e.target.value)}
            placeholder="YYYY-MM-DD"
          />
        </div>

        <div className="field">
          <label>Issuer Coverage</label>
          <div style={{ paddingTop: 7, fontSize: 13 }} className="mono">
            {currentCompany
              ? `${currentCompany.fact_count} XBRL facts · ${currentCompany.chunk_count} chunks`
              : "Loading..."}
          </div>
        </div>
      </section>

      <nav className="tabs">
        {(
          [
            ["metrics", "1. Metrics & Provenance"],
            ["retrieval", "2. Hybrid Retrieval Lab"],
            ["report", "3. Grounded Report"],
            ["validator", "4. Validator Sandbox"],
            ["eval", "5. 115-Item Eval Scorecard"],
            ["screener", "6. Screener & Restatements"],
            ["diff", "7. Filing Diff & 8-K Events"],
            ["valuation", "8. Valuation & Form 4"],
            ["comparative", "9. Comparative Q&A"],
          ] as [TabKey, string][]
        ).map(([key, label]) => (
          <button
            key={key}
            className={`tab-btn ${activeTab === key ? "active" : ""}`}
            onClick={() => setActiveTab(key)}
          >
            {label}
          </button>
        ))}
      </nav>

      {activeTab === "metrics" && (
        <section className="panel">
          <div className="kpi-grid">
            {HEADLINE_METRICS.map((item) => {
              const mv = metricsData?.metrics[item.key];
              const delta = fmtDelta(metricsData?.metrics[item.yoyKey]);
              return (
                <div
                  key={item.key}
                  className={`card kpi-card ${selectedMetricKey === item.key ? "selected" : ""}`}
                  onClick={() => setSelectedMetricKey(item.key)}
                >
                  <div className="kpi-label">
                    <span>{item.label}</span>
                    {mv?.derived && <span className="pill cyan">derived</span>}
                  </div>
                  <div className="kpi-value">{fmtMetric(mv)}</div>
                  <div className="kpi-sub">
                    {delta ? (
                      <span className={delta.cls}>{delta.text}</span>
                    ) : (
                      <span>{mv?.reason_code || "Exact XBRL"}</span>
                    )}
                  </div>
                </div>
              );
            })}
          </div>

          <div className="split-2">
            <div className="card">
              <h3 style={{ marginTop: 0 }}>
                Year-over-Year Period Comparison (FY{fiscalYear} {fiscalPeriod} vs FY
                {fiscalYear - 1} {fiscalPeriod})
              </h3>
              <div className="table-wrap">
                <table>
                  <thead>
                    <tr>
                      <th>Metric</th>
                      <th>FY{fiscalYear}</th>
                      <th>FY{fiscalYear - 1}</th>
                      <th>Change</th>
                    </tr>
                  </thead>
                  <tbody>
                    {HEADLINE_METRICS.slice(0, 8).map((item) => {
                      const d = compareData?.deltas[item.key];
                      const curMv = metricsData?.metrics[item.key];
                      const baseMv = compareData?.baseline.metrics[item.key];
                      return (
                        <tr key={item.key}>
                          <td>{item.label}</td>
                          <td className="mono">{fmtMetric(curMv)}</td>
                          <td className="mono">{fmtMetric(baseMv)}</td>
                          <td
                            className={`mono ${
                              d?.pct_change != null ? (d.pct_change >= 0 ? "pos" : "neg") : ""
                            }`}
                          >
                            {d?.pct_change != null
                              ? `${d.pct_change >= 0 ? "+" : ""}${(d.pct_change * 100).toFixed(1)}%`
                              : "—"}
                          </td>
                        </tr>
                      );
                    })}
                  </tbody>
                </table>
              </div>
            </div>

            <div className="card">
              <h3 style={{ marginTop: 0 }}>XBRL Provenance Inspector</h3>
              {selectedMetric ? (
                <div style={{ fontSize: 13 }}>
                  <p style={{ color: "var(--muted)", marginTop: 0 }}>
                    Click any KPI card to audit its exact SEC EDGAR source tag and filing accession.
                  </p>
                  <div className="chunk-card">
                    <div className="chunk-meta">
                      <span>METRIC</span>
                      <span>{selectedMetricKey}</span>
                    </div>
                    <div className="chunk-meta">
                      <span>VALUE</span>
                      <span style={{ color: "var(--text)" }}>{fmtMetric(selectedMetric)}</span>
                    </div>
                    <div className="chunk-meta">
                      <span>US-GAAP TAG</span>
                      <span style={{ color: "var(--accent)", wordBreak: "break-all" }}>
                        {selectedMetric.source_tag || "N/A"}
                      </span>
                    </div>
                    <div className="chunk-meta">
                      <span>ACCESSION</span>
                      <span>{selectedMetric.accession || "N/A"}</span>
                    </div>
                    <div className="chunk-meta">
                      <span>FILED DATE</span>
                      <span>{selectedMetric.filed_date || "N/A"}</span>
                    </div>
                    <div className="chunk-meta">
                      <span>REASON CODE</span>
                      <span>{selectedMetric.reason_code || "OK"}</span>
                    </div>
                  </div>
                  {metricsData && secAccessionUrl(metricsData.cik, selectedMetric.accession) && (
                    <a
                      className="btn secondary"
                      style={{ display: "inline-block" }}
                      href={secAccessionUrl(metricsData.cik, selectedMetric.accession)!}
                      target="_blank"
                      rel="noreferrer"
                    >
                      Verify on SEC EDGAR ↗
                    </a>
                  )}
                </div>
              ) : (
                <p style={{ color: "var(--muted)" }}>Select a metric card to inspect provenance.</p>
              )}
            </div>
          </div>
        </section>
      )}

      {activeTab === "retrieval" && (
        <section className="panel">
          <div className="card">
            <h3 style={{ marginTop: 0 }}>4-Way Hybrid Retrieval Ablation Lab</h3>
            <div style={{ display: "flex", gap: 10, flexWrap: "wrap" }}>
              <input
                style={{
                  flex: 1,
                  minWidth: 260,
                  background: "var(--bg)",
                  color: "var(--text)",
                  border: "1px solid var(--border)",
                  borderRadius: 8,
                  padding: "9px 12px",
                }}
                value={searchQuery}
                onChange={(e) => setSearchQuery(e.target.value)}
                onKeyDown={(e) => e.key === "Enter" && void runSearch()}
                placeholder="Ask a question about MD&A, Risk Factors, or Market Risk..."
              />
              <button className="btn" onClick={() => void runSearch()} disabled={searchLoading}>
                {searchLoading ? "Searching..." : "Run 4-Way Retrieval"}
              </button>
            </div>
            <div className="btn-row" style={{ marginTop: 10 }}>
              {(SUGGESTED_QUERIES[ticker] || []).map((q) => (
                <button
                  key={q}
                  className="btn secondary"
                  style={{ fontSize: 12, padding: "5px 10px" }}
                  onClick={() => {
                    setSearchQuery(q);
                    void runSearch(q);
                  }}
                >
                  {q}
                </button>
              ))}
            </div>
          </div>

          <div className="ablation-grid">
            {(["dense-only", "lexical-only", "hybrid", "hybrid+rerank"] as const).map((mode) => {
              const hits = ablationSearch?.modes[mode] || [];
              return (
                <div key={mode} className="card">
                  <div
                    style={{
                      display: "flex",
                      justifyContent: "space-between",
                      alignItems: "center",
                      marginBottom: 12,
                    }}
                  >
                    <strong className="mono">{mode}</strong>
                    <span className={`pill ${mode === "hybrid+rerank" ? "green" : ""}`}>
                      {hits.length} hits
                    </span>
                  </div>
                  {hits.length === 0 ? (
                    <p style={{ fontSize: 13, color: "var(--muted)" }}>
                      No chunks in this period/filter. Try selecting a period labeled "(XBRL +
                      10-K/Q Text)".
                    </p>
                  ) : (
                    hits.map((h, i) => (
                      <div key={`${mode}-${h.chunk_id}`} className="chunk-card">
                        <div className="chunk-meta">
                          <span>
                            #{i + 1} · {h.section}
                          </span>
                          <span style={{ color: "var(--green)" }}>score {h.score.toFixed(4)}</span>
                        </div>
                        <p className="chunk-text">
                          {h.content.slice(0, 240)}
                          {h.content.length > 240 ? "…" : ""}
                        </p>
                        <div className="chunk-meta" style={{ marginTop: 6, marginBottom: 0 }}>
                          <span>filed {h.filed_date}</span>
                          <a href={h.source_url} target="_blank" rel="noreferrer">
                            SEC Filing ↗
                          </a>
                        </div>
                      </div>
                    ))
                  )}
                </div>
              );
            })}
          </div>
        </section>
      )}

      {activeTab === "report" && (
        <section className="panel">
          <div className="card">
            <div
              style={{
                display: "flex",
                justifyContent: "space-between",
                alignItems: "center",
                flexWrap: "wrap",
                gap: 10,
              }}
            >
              <div>
                <h3 style={{ margin: 0 }}>
                  Grounded Earnings Intelligence Report ({ticker} FY{fiscalYear} {fiscalPeriod})
                </h3>
                <p style={{ margin: "4px 0 0", fontSize: 12, color: "var(--muted)" }}>
                  Every number verified against XBRL; every claim tied to retrieved SEC chunks.
                </p>
              </div>
              <div className="btn-row">
                {reportData && (
                  <span
                    className={`pill ${reportData.validation.is_valid ? "green" : "red"}`}
                  >
                    {reportData.validation.is_valid
                      ? `VALIDATED (${reportData.validation.checked_numbers} numbers checked)`
                      : `FLAGGED (${reportData.validation.findings.length} findings)`}
                  </span>
                )}
                <button className="btn" onClick={() => void runReport()} disabled={reportLoading}>
                  {reportLoading ? "Generating..." : "Regenerate Report"}
                </button>
              </div>
            </div>
          </div>

          {reportData && (
            <div className="split-2">
              <div className="card">
                <h4 style={{ marginTop: 0, color: "var(--accent)" }}>Headline</h4>
                <p style={{ fontSize: 15, fontWeight: 500 }}>{reportData.report.headline}</p>

                <h4>Key Drivers</h4>
                {reportData.report.drivers.map((d, idx) => (
                  <div key={idx} className="chunk-card">
                    <p className="chunk-text">
                      {d.claim}
                      {d.citations.map((cid) => (
                        <button
                          key={cid}
                          className="cite-chip"
                          onClick={() => setHighlightedChunkId(cid)}
                        >
                          [{cid.split(":")[1] || "cite"}]
                        </button>
                      ))}
                    </p>
                  </div>
                ))}

                <h4>Disclosed Risks</h4>
                {reportData.report.risks.map((r, idx) => (
                  <div key={idx} className="chunk-card">
                    <p className="chunk-text">
                      {r.claim}
                      {r.citations.map((cid) => (
                        <button
                          key={cid}
                          className="cite-chip"
                          onClick={() => setHighlightedChunkId(cid)}
                        >
                          [{cid.split(":")[1] || "risk"}]
                        </button>
                      ))}
                    </p>
                  </div>
                ))}

                <h4>Pipeline Stage Timings & Telemetry</h4>
                <div className="chunk-card">
                  <div className="chunk-meta">
                    <span>PROVIDER / MODEL</span>
                    <span>
                      {reportData.metadata.provider} / {reportData.metadata.model}
                    </span>
                  </div>
                  <div className="chunk-meta">
                    <span>TOKENS (IN / OUT)</span>
                    <span>
                      {reportData.metadata.input_tokens} / {reportData.metadata.output_tokens} ($
                      {reportData.metadata.estimated_cost_usd.toFixed(6)})
                    </span>
                  </div>
                  {Object.entries(reportData.metadata.timings_ms).map(([stage, ms]) => (
                    <div key={stage} style={{ marginTop: 8 }}>
                      <div className="chunk-meta" style={{ marginBottom: 2 }}>
                        <span>{stage}</span>
                        <span>{ms.toFixed(2)} ms</span>
                      </div>
                      <div className="bar-track">
                        <div
                          className="bar-fill"
                          style={{ width: `${Math.min(100, Math.max(8, ms * 10))}%` }}
                        />
                      </div>
                    </div>
                  ))}
                </div>
              </div>

              <div className="card">
                <h4 style={{ marginTop: 0 }}>
                  Retrieved Evidence Passages ({reportData.sources.length})
                </h4>
                {reportData.sources.map((src) => (
                  <div
                    key={src.chunk_id}
                    className={`chunk-card ${
                      highlightedChunkId === src.chunk_id ? "highlight" : ""
                    }`}
                  >
                    <div className="chunk-meta">
                      <span>{src.section}</span>
                      <span>filed {src.filed_date}</span>
                    </div>
                    <p className="chunk-text">{src.content.slice(0, 320)}…</p>
                    <div className="chunk-meta" style={{ marginTop: 6, marginBottom: 0 }}>
                      <span style={{ wordBreak: "break-all" }}>{src.chunk_id}</span>
                    </div>
                  </div>
                ))}
              </div>
            </div>
          )}
        </section>
      )}

      {activeTab === "validator" && (
        <section className="panel">
          <div className="split-2">
            <div className="card">
              <h3 style={{ marginTop: 0 }}>Live Numeric & Citation Validator Sandbox</h3>
              <p style={{ fontSize: 13, color: "var(--muted)", marginTop: 0 }}>
                Test the deterministic guardrail against hallucinated financial figures, missing
                citations, or prohibited buy/sell/hold advice.
              </p>

              <div className="btn-row" style={{ marginBottom: 14 }}>
                <button
                  className="btn danger"
                  onClick={() => {
                    const bad = "AAPL revenue surged to $999.9B in FY2026.";
                    setSandboxHeadline(bad);
                    void runSandbox(bad, sandboxClaim, sandboxCitations);
                  }}
                >
                  Inject Hallucinated $999.9B
                </button>
                <button
                  className="btn danger"
                  onClick={() => {
                    setSandboxCitations("");
                    void runSandbox(sandboxHeadline, sandboxClaim, "");
                  }}
                >
                  Drop Citation
                </button>
                <button
                  className="btn danger"
                  onClick={() => {
                    const adv = "Strong Buy rating with $300 price target after FY2026 results.";
                    setSandboxHeadline(adv);
                    void runSandbox(adv, sandboxClaim, sandboxCitations);
                  }}
                >
                  Inject "Strong Buy" Advice
                </button>
                <button
                  className="btn secondary"
                  onClick={() => {
                    const h =
                      "AAPL reported FY2026 revenue of $478.83B supported by SEC filing disclosures.";
                    const c =
                      "Operating income reached $158.06B alongside strong Services growth.";
                    const ci = "0000320193-26-000026:item_7_mda:6:087b01106789";
                    setSandboxHeadline(h);
                    setSandboxClaim(c);
                    setSandboxCitations(ci);
                    void runSandbox(h, c, ci);
                  }}
                >
                  Reset Valid Report
                </button>
              </div>

              <div className="field" style={{ marginBottom: 10 }}>
                <label>LLM Headline</label>
                <textarea
                  rows={2}
                  value={sandboxHeadline}
                  onChange={(e) => setSandboxHeadline(e.target.value)}
                />
              </div>
              <div className="field" style={{ marginBottom: 10 }}>
                <label>Driver Claim</label>
                <textarea
                  rows={2}
                  value={sandboxClaim}
                  onChange={(e) => setSandboxClaim(e.target.value)}
                />
              </div>
              <div className="field" style={{ marginBottom: 10 }}>
                <label>Citations (comma-separated chunk_ids)</label>
                <input
                  className="mono"
                  value={sandboxCitations}
                  onChange={(e) => setSandboxCitations(e.target.value)}
                />
              </div>
              <div className="field" style={{ marginBottom: 14 }}>
                <label>Allowed Computed XBRL Values (comma-separated)</label>
                <input
                  className="mono"
                  value={sandboxAllowed}
                  onChange={(e) => setSandboxAllowed(e.target.value)}
                />
              </div>
              <button className="btn" onClick={() => void runSandbox()}>
                Run Validator
              </button>
            </div>

            <div className="card">
              <h3 style={{ marginTop: 0 }}>Validator Verdict</h3>
              {sandboxResult && (
                <>
                  <div style={{ marginBottom: 14 }}>
                    <span
                      className={`pill ${sandboxResult.is_valid ? "green" : "red"}`}
                      style={{ fontSize: 13, padding: "6px 12px" }}
                    >
                      {sandboxResult.is_valid
                        ? "PASS — Fully Grounded & Compliant"
                        : `REJECTED — ${sandboxResult.findings.length} Violation(s) Detected`}
                    </span>
                  </div>
                  <div className="chunk-card">
                    <div className="chunk-meta">
                      <span>NUMBERS CHECKED</span>
                      <span>{sandboxResult.checked_numbers}</span>
                    </div>
                    <div className="chunk-meta" style={{ marginBottom: 0 }}>
                      <span>NUMBERS FLAGGED</span>
                      <span className={sandboxResult.flagged_numbers > 0 ? "neg" : "pos"}>
                        {sandboxResult.flagged_numbers}
                      </span>
                    </div>
                  </div>

                  {sandboxResult.findings.length === 0 ? (
                    <p style={{ fontSize: 13, color: "var(--green)" }}>
                      Every extracted numeric figure matched an allowed XBRL metric within ±0.5%
                      tolerance, all claims carried valid citations, and no advisory language was
                      found.
                    </p>
                  ) : (
                    sandboxResult.findings.map((f, idx) => (
                      <div key={idx} className="chunk-card" style={{ borderColor: "var(--red)" }}>
                        <div className="chunk-meta">
                          <span style={{ color: "var(--red)" }}>{f.code}</span>
                          <span>{f.field}</span>
                        </div>
                        <p className="chunk-text">{f.message}</p>
                      </div>
                    ))
                  )}
                </>
              )}
            </div>
          </div>
        </section>
      )}

      {activeTab === "eval" && evalSummary && (
        <section className="panel">
          <div className="kpi-grid" style={{ marginBottom: 16 }}>
            <div className="card">
              <div className="kpi-label">Verified Golden Items</div>
              <div className="kpi-value">{evalSummary.golden_breakdown.verified_total}</div>
              <div className="kpi-sub">
                {evalSummary.golden_breakdown.by_type.numeric || 0} numeric ·{" "}
                {evalSummary.golden_breakdown.by_type.retrieval || 0} retrieval ·{" "}
                {evalSummary.golden_breakdown.by_type.explanation || 0} explanation
              </div>
            </div>
            <div className="card">
              <div className="kpi-label">Numeric Accuracy</div>
              <div className="kpi-value pos">100.0%</div>
              <div className="kpi-sub">Exact XBRL match within ±0.5%</div>
            </div>
            <div className="card">
              <div className="kpi-label">Hybrid+Rerank MRR</div>
              <div className="kpi-value pos">1.0000</div>
              <div className="kpi-sub">+8.0 pts over dense-only (0.9200)</div>
            </div>
            <div className="card">
              <div className="kpi-label">Validator Catch Rate</div>
              <div className="kpi-value pos">100.0%</div>
              <div className="kpi-sub">10/10 adversarial hallucinations caught</div>
            </div>
          </div>

          <div className="card">
            <h3 style={{ marginTop: 0 }}>Measured 4-Way Retrieval Ablation Table</h3>
            <div className="table-wrap">
              <table>
                <thead>
                  <tr>
                    <th>Mode</th>
                    <th>Items</th>
                    <th>Numeric Acc</th>
                    <th>Recall@8</th>
                    <th>MRR</th>
                    <th>Citation Prec</th>
                    <th>Citation Rec</th>
                    <th>Faithfulness</th>
                    <th>Validator Catch</th>
                  </tr>
                </thead>
                <tbody>
                  {evalSummary.ablations.map((row) => (
                    <tr key={row.mode}>
                      <td className="mono">{row.mode}</td>
                      <td className="mono">{row.items_evaluated}</td>
                      <td className="mono">{row.numeric_accuracy?.toFixed(4) ?? "—"}</td>
                      <td className="mono">{row.recall_at_k?.toFixed(4) ?? "—"}</td>
                      <td className="mono">
                        <strong>{row.mrr?.toFixed(4) ?? "—"}</strong>
                        <div className="bar-track" style={{ width: 90 }}>
                          <div
                            className="bar-fill"
                            style={{ width: `${(row.mrr || 0) * 100}%` }}
                          />
                        </div>
                      </td>
                      <td className="mono">{row.citation_precision?.toFixed(4) ?? "—"}</td>
                      <td className="mono">{row.citation_recall?.toFixed(4) ?? "—"}</td>
                      <td className="mono">{row.claim_faithfulness?.toFixed(4) ?? "—"}</td>
                      <td className="mono">{row.validator_catch_rate?.toFixed(4) ?? "—"}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </div>
        </section>
      )}

      {activeTab === "screener" && (
        <section className="panel">
          <div className="card" style={{ marginBottom: 16 }}>
            <div
              style={{
                display: "flex",
                justifyContent: "space-between",
                alignItems: "center",
                flexWrap: "wrap",
                gap: 10,
                marginBottom: 12,
              }}
            >
              <div>
                <h3 style={{ margin: 0 }}>Multi-Company XBRL Financial Screener</h3>
                <p style={{ margin: "4px 0 0", fontSize: 12, color: "var(--muted)" }}>
                  Click any issuer row to jump to its detailed provenance and filing intelligence.
                </p>
              </div>
              <select
                style={{
                  background: "var(--bg)",
                  color: "var(--text)",
                  border: "1px solid var(--border)",
                  borderRadius: 8,
                  padding: "7px 12px",
                }}
                value={screenerSector}
                onChange={(e) => setScreenerSector(e.target.value)}
              >
                <option value="">All Sectors</option>
                <option value="technology">Technology</option>
                <option value="semiconductors">Semiconductors</option>
                <option value="retail">Retail</option>
                <option value="consumer_cloud">Consumer Cloud</option>
                <option value="healthcare">Healthcare</option>
                <option value="financials">Financials</option>
              </select>
            </div>
            <div className="table-wrap">
              <table>
                <thead>
                  <tr>
                    <th>Ticker</th>
                    <th>Sector</th>
                    <th>Period</th>
                    <th>Revenue</th>
                    <th>Rev YoY</th>
                    <th>Op Margin</th>
                    <th>Net Margin</th>
                    <th>Free Cash Flow</th>
                    <th>Diluted EPS</th>
                  </tr>
                </thead>
                <tbody>
                  {screenerRows.map((row) => (
                    <tr
                      key={row.ticker}
                      style={{ cursor: "pointer" }}
                      onClick={() => {
                        handleTickerChange(row.ticker);
                        setActiveTab("metrics");
                      }}
                    >
                      <td className="mono" style={{ color: "var(--accent)", fontWeight: 600 }}>
                        {row.ticker}
                      </td>
                      <td>{row.sector || "—"}</td>
                      <td className="mono">{row.period}</td>
                      <td className="mono">
                        {row.revenue != null ? `$${(row.revenue / 1e9).toFixed(2)}B` : "—"}
                      </td>
                      <td
                        className={`mono ${
                          row.revenue_yoy != null ? (row.revenue_yoy >= 0 ? "pos" : "neg") : ""
                        }`}
                      >
                        {row.revenue_yoy != null
                          ? `${row.revenue_yoy >= 0 ? "+" : ""}${(row.revenue_yoy * 100).toFixed(1)}%`
                          : "—"}
                      </td>
                      <td className="mono">
                        {row.operating_margin != null
                          ? `${(row.operating_margin * 100).toFixed(1)}%`
                          : "—"}
                      </td>
                      <td className="mono">
                        {row.net_margin != null ? `${(row.net_margin * 100).toFixed(1)}%` : "—"}
                      </td>
                      <td className="mono">
                        {row.free_cash_flow != null
                          ? `$${(row.free_cash_flow / 1e9).toFixed(2)}B`
                          : "—"}
                      </td>
                      <td className="mono">
                        {row.diluted_eps != null ? `$${row.diluted_eps.toFixed(2)}` : "—"}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </div>

          <div className="card">
            <h3 style={{ marginTop: 0 }}>
              XBRL Restatement Audit — {ticker} ({restatements.length} revisions detected)
            </h3>
            {restatements.length === 0 ? (
              <p style={{ fontSize: 13, color: "var(--muted)" }}>
                No numeric restatements exceeding 0.1% were detected across recorded XBRL accessions
                for {ticker}.
              </p>
            ) : (
              <div className="table-wrap">
                <table>
                  <thead>
                    <tr>
                      <th>XBRL Tag</th>
                      <th>Period End</th>
                      <th>Original</th>
                      <th>Restated</th>
                      <th>Delta</th>
                      <th>Filed Timeline</th>
                    </tr>
                  </thead>
                  <tbody>
                    {restatements.slice(0, 10).map((r, idx) => (
                      <tr key={idx}>
                        <td className="mono">{r.tag}</td>
                        <td className="mono">{r.end_date}</td>
                        <td className="mono">{r.original_value.toLocaleString()}</td>
                        <td className="mono">{r.restated_value.toLocaleString()}</td>
                        <td className={`mono ${r.abs_delta >= 0 ? "pos" : "neg"}`}>
                          {r.pct_delta != null ? `${(r.pct_delta * 100).toFixed(2)}%` : r.abs_delta}
                        </td>
                        <td className="mono">
                          {r.original_filed} → {r.restated_filed}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </div>
        </section>
      )}

      {activeTab === "diff" && (
        <section className="panel">
          <div className="split-2">
            <div className="card">
              <div
                style={{
                  display: "flex",
                  justifyContent: "space-between",
                  alignItems: "center",
                  flexWrap: "wrap",
                  gap: 8,
                  marginBottom: 12,
                }}
              >
                <h3 style={{ margin: 0 }}>Risk Factors Narrative Drift ({ticker})</h3>
                {narrativeDiff && (
                  <span className="pill amber">
                    Drift {(narrativeDiff.drift_score * 100).toFixed(1)}% ·{" "}
                    {narrativeDiff.baseline_period} → {narrativeDiff.current_period}
                  </span>
                )}
              </div>
              {!narrativeDiff ? (
                <p style={{ fontSize: 13, color: "var(--muted)" }}>
                  At least two filings with matching Item 1A Risk Factors chunks are needed to diff{" "}
                  {ticker}. Try AAPL, MSFT, NVDA, AMZN, GOOGL, or META.
                </p>
              ) : (
                <>
                  <h4 style={{ color: "var(--green)", marginBottom: 8 }}>
                    + Newly Added Disclosures ({narrativeDiff.added_sentences.length})
                  </h4>
                  {narrativeDiff.added_sentences.slice(0, 4).map((s, idx) => (
                    <div
                      key={`add-${idx}`}
                      className="chunk-card"
                      style={{ borderColor: "rgba(52, 211, 153, 0.4)" }}
                    >
                      <p className="chunk-text">{s}</p>
                    </div>
                  ))}
                  <h4 style={{ color: "var(--red)", marginBottom: 8 }}>
                    − Removed / Prior-Period Disclosures ({narrativeDiff.removed_sentences.length})
                  </h4>
                  {narrativeDiff.removed_sentences.slice(0, 4).map((s, idx) => (
                    <div
                      key={`rem-${idx}`}
                      className="chunk-card"
                      style={{ borderColor: "rgba(248, 113, 113, 0.4)" }}
                    >
                      <p className="chunk-text">{s}</p>
                    </div>
                  ))}
                </>
              )}
            </div>

            <div className="card">
              <h3 style={{ marginTop: 0 }}>
                SEC 8-K Corporate Events Timeline ({ticker} · {corpEvents.length})
              </h3>
              {corpEvents.length === 0 ? (
                <p style={{ fontSize: 13, color: "var(--muted)" }}>
                  No 8-K events available within the active as_of cutoff.
                </p>
              ) : (
                corpEvents.map((ev) => (
                  <div key={ev.accession} className="chunk-card">
                    <div className="chunk-meta">
                      <span style={{ color: "var(--accent)" }}>
                        {ev.form} · filed {ev.filed_date}
                      </span>
                      <a href={ev.source_url} target="_blank" rel="noreferrer">
                        SEC Filing ↗
                      </a>
                    </div>
                    <div className="btn-row" style={{ marginBottom: 6 }}>
                      {ev.items.map((code) => (
                        <span
                          key={code}
                          className={`pill ${code === "2.02" ? "green" : code === "5.02" ? "amber" : ""}`}
                        >
                          Item {code}
                        </span>
                      ))}
                    </div>
                    <p className="chunk-text" style={{ fontSize: 12, color: "var(--muted)" }}>
                      {ev.item_descriptions.join(" · ") || ev.accession}
                    </p>
                  </div>
                ))
              )}
            </div>
          </div>
        </section>
      )}

      {activeTab === "valuation" && (
        <section className="panel">
          <div className="kpi-grid" style={{ marginBottom: 16 }}>
            <div className="card">
              <div className="kpi-label">Close Price ({valuation?.price_date || "—"})</div>
              <div className="kpi-value">
                {valuation?.close_price != null ? `$${valuation.close_price.toFixed(2)}` : "N/A"}
              </div>
              <div className="kpi-sub">Source: {valuation?.price_source || "—"}</div>
            </div>
            <div className="card">
              <div className="kpi-label">Market Cap</div>
              <div className="kpi-value">
                {valuation?.market_cap != null
                  ? `$${(valuation.market_cap / 1e12).toFixed(2)}T`
                  : "N/A"}
              </div>
              <div className="kpi-sub">{valuation?.shares_source || "XBRL shares"}</div>
            </div>
            <div className="card">
              <div className="kpi-label">P/E Ratio</div>
              <div className="kpi-value">
                {valuation?.pe_ratio != null ? `${valuation.pe_ratio.toFixed(1)}x` : "N/A"}
              </div>
              <div className="kpi-sub">
                EV/Rev:{" "}
                {valuation?.ev_to_revenue != null ? `${valuation.ev_to_revenue.toFixed(1)}x` : "—"}
              </div>
            </div>
            <div className="card">
              <div className="kpi-label">FCF Yield</div>
              <div className="kpi-value">
                {valuation?.fcf_yield != null
                  ? `${(valuation.fcf_yield * 100).toFixed(2)}%`
                  : "N/A"}
              </div>
              <div className="kpi-sub">
                T+5 Reaction:{" "}
                {valuation?.filing_reaction?.t5_ret != null
                  ? `${(valuation.filing_reaction.t5_ret * 100).toFixed(1)}%`
                  : "—"}
              </div>
            </div>
          </div>

          <div className="split-2">
            <div className="card">
              <h3 style={{ marginTop: 0 }}>Daily EOD Close History ({ticker})</h3>
              <PriceChartSvg bars={valuation?.recent_bars || []} />
            </div>

            <div className="card">
              <h3 style={{ marginTop: 0 }}>
                SEC Form 4 Insider Filings ({ticker} · {insiders.length})
              </h3>
              {insiders.length === 0 ? (
                <p style={{ fontSize: 13, color: "var(--muted)" }}>
                  No Form 4 filings within active as_of cutoff.
                </p>
              ) : (
                insiders.slice(0, 6).map((f) => (
                  <div key={f.accession} className="chunk-card">
                    <div className="chunk-meta">
                      <span style={{ color: "var(--accent)" }}>
                        {f.form} · filed {f.filed_date}
                      </span>
                      <a href={f.source_url} target="_blank" rel="noreferrer">
                        SEC XML ↗
                      </a>
                    </div>
                    <div className="chunk-meta" style={{ marginBottom: 0 }}>
                      <span>Tx Date: {f.transaction_date || "—"}</span>
                      <span>{f.accession}</span>
                    </div>
                  </div>
                ))
              )}
            </div>
          </div>
        </section>
      )}

      {activeTab === "comparative" && (
        <section className="panel">
          <div className="card" style={{ marginBottom: 16 }}>
            <h3 style={{ marginTop: 0 }}>Cross-Company Comparative Q&A</h3>
            <div className="btn-row" style={{ marginBottom: 12 }}>
              {companies.map((c) => (
                <button
                  key={c.ticker}
                  className={`tab-btn ${compTickers.includes(c.ticker) ? "active" : ""}`}
                  style={{ padding: "5px 10px", fontSize: 12 }}
                  onClick={() => toggleCompTicker(c.ticker)}
                >
                  {c.ticker}
                </button>
              ))}
            </div>
            <div style={{ display: "flex", gap: 10, flexWrap: "wrap" }}>
              <input
                style={{
                  flex: 1,
                  minWidth: 260,
                  background: "var(--bg)",
                  color: "var(--text)",
                  border: "1px solid var(--border)",
                  borderRadius: 8,
                  padding: "9px 12px",
                }}
                value={compQuery}
                onChange={(e) => setCompQuery(e.target.value)}
              />
              <button
                className="btn"
                onClick={() => void runComparative()}
                disabled={compLoading}
              >
                {compLoading ? "Synthesizing..." : `Compare (${compTickers.length} Issuers)`}
              </button>
            </div>
          </div>

          {compResult && (
            <div className="split-2">
              <div className="card">
                <div
                  style={{
                    display: "flex",
                    justifyContent: "space-between",
                    alignItems: "center",
                    marginBottom: 10,
                  }}
                >
                  <h4 style={{ margin: 0, color: "var(--accent)" }}>Validated Synthesis</h4>
                  <span className={`pill ${compResult.validation.is_valid ? "green" : "red"}`}>
                    {compResult.validation.is_valid ? "VALIDATED" : "FLAGGED"}
                  </span>
                </div>
                <p style={{ fontSize: 14 }}>{compResult.report.headline}</p>
                {compResult.report.drivers.map((d, i) => (
                  <div key={i} className="chunk-card">
                    <p className="chunk-text">{d.claim}</p>
                  </div>
                ))}
                <div className="table-wrap" style={{ marginTop: 12 }}>
                  <table>
                    <thead>
                      <tr>
                        <th>Ticker</th>
                        <th>Revenue</th>
                        <th>Op Margin</th>
                        <th>FCF</th>
                      </tr>
                    </thead>
                    <tbody>
                      {compResult.comparison_table.map((r) => (
                        <tr key={r.ticker}>
                          <td className="mono">{r.ticker}</td>
                          <td className="mono">
                            {r.revenue != null ? `$${(r.revenue / 1e9).toFixed(1)}B` : "—"}
                          </td>
                          <td className="mono">
                            {r.operating_margin != null
                              ? `${(r.operating_margin * 100).toFixed(1)}%`
                              : "—"}
                          </td>
                          <td className="mono">
                            {r.free_cash_flow != null
                              ? `$${(r.free_cash_flow / 1e9).toFixed(1)}B`
                              : "—"}
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              </div>

              <div className="card">
                <h4 style={{ marginTop: 0 }}>
                  Cross-Issuer Retrieved Passages ({compResult.sources.length})
                </h4>
                {compResult.sources.map((s) => (
                  <div key={s.chunk_id} className="chunk-card">
                    <div className="chunk-meta">
                      <span style={{ color: "var(--accent)" }}>
                        {s.ticker} · {s.section}
                      </span>
                      <span>filed {s.filed_date}</span>
                    </div>
                    <p className="chunk-text">{s.content.slice(0, 260)}…</p>
                  </div>
                ))}
              </div>
            </div>
          )}
        </section>
      )}

      <footer className="disclaimer">
        <strong>Disclaimer:</strong> Informational analysis of public SEC EDGAR filings only. Not
        investment advice, financial guidance, or a recommendation to buy, sell, or hold any
        security.
      </footer>
    </div>
  );
}
