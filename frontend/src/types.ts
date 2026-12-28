export interface PeriodOption {
  fiscal_year: number;
  fiscal_period: string;
  has_chunks: boolean;
}

export interface CompanySummary {
  ticker: string;
  cik: string;
  sector: string | null;
  fiscal_year_end_month: number | null;
  periods: PeriodOption[];
  fact_count: number;
  chunk_count: number;
}

export interface MetricValue {
  value: number | null;
  unit: string;
  period: string;
  source_tag: string | null;
  accession: string | null;
  filed_date: string | null;
  derived: boolean;
  reason_code: string | null;
}

export interface MetricsResponse {
  ticker: string;
  cik: string;
  fiscal_year: number;
  fiscal_period: string;
  period: string;
  as_of: string | null;
  backend?: string;
  metrics: Record<string, MetricValue>;
  disclaimer?: string;
}

export interface CompareDelta {
  unit: string;
  current: number | null;
  baseline: number | null;
  abs_change: number | null;
  pct_change: number | null;
  restated: boolean;
}

export interface CompareResponse {
  ticker: string;
  cik: string;
  backend: string;
  current: MetricsResponse;
  baseline: MetricsResponse;
  deltas: Record<string, CompareDelta>;
}

export interface RetrievedChunk {
  chunk_id: string;
  ticker: string;
  cik: string;
  form: string;
  fiscal_year: number;
  fiscal_period: string;
  section: string;
  filed_date: string;
  accession: string;
  source_url: string;
  is_table: boolean;
  content: string;
  score: number;
  stage: string;
}

export interface AblationSearchResponse {
  backend: string;
  query: string;
  ticker: string;
  modes: Record<string, RetrievedChunk[]>;
}

export interface DriverClaim {
  claim: string;
  metric_refs: string[];
  citations: string[];
  unverified?: boolean;
}

export interface RiskClaim {
  claim: string;
  citations: string[];
  unverified?: boolean;
}

export interface ReportBody {
  headline: string;
  drivers: DriverClaim[];
  risks: RiskClaim[];
  caveats: string[];
}

export interface ValidationFinding {
  code: string;
  field: string;
  message: string;
  value?: string | null;
}

export interface ValidationResult {
  is_valid: boolean;
  findings: ValidationFinding[];
  checked_numbers: number;
  flagged_numbers: number;
}

export interface ReportResponse {
  ticker: string;
  cik: string;
  period: string;
  as_of: string | null;
  backend?: string;
  notable_metrics: string[];
  report: ReportBody;
  validation: ValidationResult;
  metrics: Record<string, MetricValue>;
  sources: RetrievedChunk[];
  metadata: {
    provider: string;
    model: string;
    input_tokens: number;
    output_tokens: number;
    estimated_cost_usd: number;
    timings_ms: Record<string, number>;
  };
  disclaimer: string;
}

export interface AblationRow {
  mode: string;
  items_evaluated: number;
  numeric_accuracy: number | null;
  recall_at_k: number | null;
  mrr: number | null;
  citation_precision: number | null;
  citation_recall: number | null;
  claim_faithfulness: number | null;
  validator_catch_rate: number | null;
}

export interface EvalSummaryResponse {
  baseline: Record<string, unknown>;
  ablations: AblationRow[];
  golden_breakdown: {
    verified_total: number;
    unverified_total: number;
    by_type: Record<string, number>;
    by_ticker?: Record<string, number>;
  };
}

export type BackendMode = "postgres" | "snapshot" | "static-preview";

export interface CorporateEvent {
  ticker: string;
  cik: string;
  form: string;
  accession: string;
  filed_date: string;
  report_date: string | null;
  items: string[];
  item_descriptions: string[];
  primary_document: string;
  source_url: string;
}

export interface RestatementFinding {
  ticker: string;
  tag: string;
  unit: string;
  start_date: string | null;
  end_date: string;
  original_value: number;
  restated_value: number;
  abs_delta: number;
  pct_delta: number | null;
  original_filed: string;
  restated_filed: string;
  original_accession: string;
  restated_accession: string;
}

export interface NarrativeDiff {
  ticker: string;
  section: string;
  current_period: string;
  baseline_period: string;
  similarity_ratio: number;
  drift_score: number;
  added_sentences: string[];
  removed_sentences: string[];
  unchanged_count: number;
}

export interface ScreenerRow {
  ticker: string;
  cik: string;
  sector: string | null;
  period: string;
  revenue: number | null;
  revenue_yoy: number | null;
  operating_margin: number | null;
  net_margin: number | null;
  free_cash_flow: number | null;
  diluted_eps: number | null;
}

export interface PriceBar {
  date: string;
  open: number;
  high: number;
  low: number;
  close: number;
  volume: number;
}

export interface ValuationResponse {
  ticker: string;
  period: string;
  as_of: string | null;
  price_date: string | null;
  close_price: number | null;
  shares_used: number | null;
  shares_source: string | null;
  market_cap: number | null;
  enterprise_value: number | null;
  pe_ratio: number | null;
  price_to_sales: number | null;
  ev_to_revenue: number | null;
  ev_to_operating_income: number | null;
  fcf_yield: number | null;
  price_source?: string;
  filing_reaction: {
    filing_date: string | null;
    t0_date?: string | null;
    t0_close: number | null;
    t1_ret: number | null;
    t5_ret: number | null;
    t20_ret: number | null;
  };
  recent_bars: PriceBar[];
}

export interface InsiderFiling {
  ticker: string;
  cik: string;
  form: string;
  accession: string;
  filed_date: string;
  transaction_date: string | null;
  primary_document: string;
  source_url: string;
}

export interface ComparativeQAResponse {
  question: string;
  tickers: string[];
  report: ReportBody;
  validation: ValidationResult;
  comparison_table: Array<{
    ticker: string;
    period: string;
    revenue: number | null;
    revenue_yoy: number | null;
    operating_margin: number | null;
    net_margin: number | null;
    free_cash_flow: number | null;
    diluted_eps: number | null;
  }>;
  sources: RetrievedChunk[];
}
