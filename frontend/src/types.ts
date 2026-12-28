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
