export interface AuthUser {
  id: number;
  username: string;
  role: 'admin' | 'operator' | 'viewer' | 'plugin';
}

export interface UserRecord {
  id: number;
  username: string;
  role: 'admin' | 'operator' | 'viewer' | 'plugin';
  is_active: number;
  created_at: string;
  updated_at: string;
}

export interface UserApiKey {
  key: string;
  description: string;
  is_active: number;
  created_at: string;
}

export interface LoginResponse {
  status: string;
  message: string;
  user: AuthUser;
}

export interface UncertainCandidate {
  message_id: number;
  tier: 'HIGH' | 'MEDIUM';
  confidence: number;
  identifiers: string[];
  products: string[];
  malware: string[];
  reasons: string[];
  published_at: string;
  summary: string;
  canonical_url?: string | null;
  promote_command?: string;
}

export interface UncertainRadarInfo {
  profile_id: string;
  last_run_at: string;
  next_run_at?: string | null;
  interval_seconds?: number;
  mode?: string;
  candidates_count: number;
  high_tier_count: number;
  candidates: UncertainCandidate[];
}

export interface RealtimeStatus {
  active: boolean;
  workers: Record<string, {
    status: string; error: string | null; reason: string;
    last_error_at: string | null; retry_at: string | null;
  }>;
  uncertain_radar?: Record<string, UncertainRadarInfo>;
}

export interface IncidentFact { type: string; value: string; claim_status?: string; evidence?: string[]; fact_id?: string; supersedes?: string; retracts?: string; status?: string }
export interface IncidentObservation {
  message_id: number; decision: string; canonical_url: string | null; canonical_summary: string | null;
  raw_text?: string | null;
  features: Record<string, unknown>; reason_codes: string[]; candidate_ids: string[];
  identity_confidence: number | null; material_fact_types: string[]; matched_rule_ids: string[];
  event_time: string | null; published_at: string | null; ingested_at: string | null;
  identity_shadow?: { mode?: string; reason?: string; decision?: string; typed_identities?: { type: string; value: string }[] };
}
export interface IncidentSentAlert {
  id: number;
  telegram_message_id: number;
  reply_to_message_id?: number | null;
  message_kind?: string | null;
  title?: string | null;
  content_html?: string | null;
  plain_text?: string | null;
  status?: string | null;
  sent_at?: string | null;
}

export interface IncidentOperationRecord {
  operation_id: string;
  kind: string;
  args?: Record<string, unknown>;
  reason?: string | null;
  actor?: string | null;
  created_at?: string | null;
  undone_at?: string | null;
}

export interface IncidentHistoryEntry {
  id: string;
  timestamp: string | null;
  event_type: 'initial' | 'update' | 'confirmation' | 'duplicate' | 'alert_sent' | 'operation' | 'observation';
  title: string;
  summary?: string | null;
  message_id?: number | null;
  source_url?: string | null;
  source_role?: string | null;
  matched_rule_ids?: string[];
  decision?: string | null;
  added_facts?: IncidentFact[];
  raw_text?: string | null;
  revision_id?: string | null;
  telegram_message_id?: number | null;
  reply_to_message_id?: number | null;
  status?: string | null;
  actor?: string | null;
  undone_at?: string | null;
}

export interface IncidentDetail {
  incident_id: string; first_seen_at: string; last_seen_at: string;
  identity_keys: string[]; current_facts: IncidentFact[]; observations: IncidentObservation[];
  revisions: { revision_id: string; observed_at: string; material_facts: IncidentFact[]; source_message_id: number }[];
  sources: { message_id: number; canonical_url: string | null; source_role: string }[];
  timeline: Record<string, unknown>[];
  fact_history?: IncidentFact[];
  sent_alerts?: IncidentSentAlert[];
  operations?: IncidentOperationRecord[];
  history_entries?: IncidentHistoryEntry[];
  read_state?: { sequence: number; read_sequence: number; unread: boolean };
}

export interface IncidentOperationPreview {
  kind: string; args: Record<string, unknown>; version: string;
  counts: Record<string, number>; incident_ids: string[]; observations: number[]; warning: string;
}
export interface IncidentReviewItem {
  message_id: number;
  incident_id: string | null;
  decision: string;
  reasons: string[];
  audit: {
    candidate_ids?: string[];
    canonical_url?: string;
    canonical_summary?: string;
    published_at?: string;
    extracted_cves?: string[];
    decision_kind?: string;
    reason_codes?: string[];
  };
  features: Record<string, unknown>;
  version: string;
  tier?: 'HIGH' | 'MEDIUM';
  summary?: string;
  raw_text?: string | null;
  published_at?: string | null;
}

export interface ProfileRuntimeStatus {
  service_mode?: string;
  systemd_units?: string[];
  systemd_managed?: string[];
  database_path?: string | null;
  database?: string | null;
  work_directory?: string | null;
  reports_directory?: string | null;
  secrets_state?: Record<string, string>;
  metrics?: ProfileMetrics;
}

export interface ProfileSummary {
  id: string;
  name: string;
  domain: string;
  enabled: boolean;
  runtime: ProfileRuntimeStatus;
}

export function requireProfileId(profileId?: string): string {
  if (!profileId) throw new Error("Hãy chọn profile trước khi thao tác");
  return profileId;
}

export interface Profile {
  id: string;
  name: string;
  domain: string;
  description: string;
  enabled: boolean;
  config_version: number;
  status: string;
  config_state?: 'enabled' | 'disabled';
  runtime_state?: 'active' | 'inactive' | 'unknown';
  deployment_state?: 'applied' | 'pending' | 'unknown';
  mode?: 'triggered' | 'realtime' | 'unknown';
  timezone?: string;
  active_days?: string[];
  schedule?: ProfileSchedule;
  source?: ProfileEndpoint;
  destination?: ProfileEndpoint;
  analyzer?: ProfileAnalyzer;
  source_channel?: string;
  destination_chat?: string;
  ruleset_file?: string;
  config_file?: string;
  extract_prompt?: string;
  synthesize_prompt?: string;
  commit?: string;
  bundle_hash?: string;
  metrics?: ProfileMetrics;
  runtime?: ProfileRuntimeStatus;
  files?: string[];
}

export interface ProfileSchedule {
  trigger_schedule_type?: 'structured' | 'raw_calendar' | 'unknown';
  trigger_interval_minutes?: number | null;
  trigger_active_start?: string | null;
  trigger_active_end?: string | null;
  realtime_active_start?: string | null;
  realtime_active_end?: string | null;
  overnight_report_at?: string | null;
  morning_report_at?: string | null;
  dispatch_policy?: 'immediate' | 'micro_batch' | null;
  micro_batch_interval_minutes?: number | null;
}

export interface ProfileEndpoint {
  type?: string;
  channel?: string;
  chat?: string | number;
}

export interface ProfileAnalyzer {
  vendor?: string;
  model?: string;
}

export interface ProfileInput {
  id?: string;
  name: string;
  domain: string;
  description: string;
  enabled: boolean;
  actor?: string;
}

export interface ProfileStatusData {
  profile_id: string;
  name: string;
  status: string;
  config_state: 'enabled' | 'disabled';
  runtime_state: 'active' | 'inactive' | 'unknown';
  deployment_state: 'applied' | 'pending' | 'unknown';
  metrics?: ProfileMetrics;
}

export interface ProfileDeletePreflight {
  profile_id: string;
  exists: boolean;
  active_units: string[];
  enabled_units: string[];
  units: { name: string; active: string; enabled: string }[];
  backup_directory: string;
  retained_paths: string[];
  warning: string;
}

export interface ProfileMetrics {
  rules_count?: number;
  critical_rules?: number;
  high_rules?: number;
  enabled_rules?: number;
  catalogs_count?: number;
  checkpoint?: string;
  checkpoint_time?: string;
  extract_prompt_exists?: boolean;
  synthesize_prompt_exists?: boolean;
  config_file_exists?: boolean;
  effective_source_channel?: string;
  effective_destination_chat?: string;
}

export interface RunTelemetry {
  codex_invocations: number;
  analysis_attempts: number;
  prompt_bytes: number;
  input_bytes: number;
  rules_bytes: number;
  schema_bytes: number;
  bytes_out: number;
  duration_ms: number;
}

export interface LastRunSummary {
  run_id: string;
  status: string;
  started_at: string;
  completed_at: string;
  chunk_count: number;
  telemetry?: Partial<RunTelemetry>;
}

export interface TelemetryData {
  active_profile: string;
  profile_metrics: ProfileMetrics;
  source_status: string;
  vendor_status: string;
  database_status: string;
  total_incidents: number;
  last_run?: LastRunSummary | null;
  profiles_summary: {
    id: string;
    name: string;
    domain: string;
    status: string;
    checkpoint?: string;
    checkpoint_time?: string;
    rules_count?: number;
    enabled_rules?: number;
  }[];
}

export interface OperationSpec {
  key: string;
  label: string;
  impact: string;
  risk: 'read-only' | 'external-delivery' | 'checkpoint-change' | 'local-artifact';
  confirmation_required: boolean;
  area: 'operations' | 'maintenance';
  executor: 'cli' | 'script';
  target_unit?: string;
  side_effects?: string[];
}

export interface ProfileConfigFile {
  name: string;
  content: string;
  exists: boolean;
  size: number;
  metadata?: {
    title?: string;
    description?: string;
    docs?: Record<string, string>;
  };
  component_values?: Record<string, string>;
  component_options?: Record<string, string[]>;
  form_schema?: ConfigFormSchema;
}

export interface ConfigParameter {
  key: string;
  label: string;
  description: string;
  value: unknown;
  control_type: 'select' | 'boolean' | 'integer' | 'number' | 'time' | 'string_list' | 'number_list' | 'string';
  required: boolean;
  options: string[];
}

export interface ConfigFormSchema {
  title: string;
  summary: string;
  parameters: ConfigParameter[];
}

export interface ProfileConfigData {
  profile_id: string;
  bundle_hash: string;
  files: ProfileConfigFile[];
  secrets: Record<string, string>;
}

export interface ProfilePromptsData {
  profile_id: string;
  prompts: Record<string, string>;
}

export interface ProfileMutationResult {
  profile_id: string;
  commit: string;
  bundle_hash: string;
  deployment_state: 'pending' | 'applied' | 'failed' | 'unknown';
  message: string;
}

export interface JobRecord {
  id: string;
  profile_id: string;
  operation_key: string;
  operation_name: string;
  status: 'pending' | 'running' | 'succeeded' | 'failed' | 'interrupted';
  started_at: string;
  completed_at: string | null;
  exit_code: number | null;
  log_output: string;
  error_message: string | null;
  metadata?: Record<string, any>;
}

export interface ScheduledOperation {
  unit: string;
  state: string;
  next_run: string;
}

export interface IncidentCard {
  unread?: boolean;
  change_sequence?: number;
  incident_id: string;
  matched_rules: { id: string; description: string; priority: string }[];
  severity: string;
  first_seen_at: string;
  last_seen_at: string;
  observation_count: number;
  revision_count: number;
  threat_actor: string | null;
  malware?: string[];
  targets: string[];
  cves: string[];
  affected_products: string[];
  evidence_summary: string[];
  source_message_id: number | null;
  source_url: string | null;
  summary: string;
  legacy_rule_trace_missing?: boolean;
  profile_data?: Record<string, any> | null;
}

export interface IncidentQuery {
  unread?: boolean;
  search?: string;
  severity?: string;
  from?: string;
  to?: string;
  sort?: 'severity' | 'latest';
  cursor?: string;
}

export interface IncidentPage {
  incidents: IncidentCard[];
  total: number;
  next_cursor: string | null;
}

export interface ProfileField {
  key: string;
  label: string;
  allowed_values: string[];
  dedup_identity: boolean;
  material_fact: boolean;
}

export interface RuleEntry {
  id: string;
  priority: string;
  description: string;
  enabled: boolean;
  criteria?: Record<string, any>;
  dedup?: { enabled: boolean; ttl_hours: number | 'unlimited'; identity_fields: string[]; material_fact_types: string[]; authoritative_sources: string[] };
  admission?: Record<string, string[]>;
}

export interface RuleFieldSchema {
  key: string;
  label: string;
  kind: 'number' | 'boolean' | 'catalog' | 'catalogs' | 'lines' | 'text';
  required: boolean;
  help: string;
}

export interface RuleSchema {
  required: string[];
  optional: string[];
  fields: RuleFieldSchema[];
}

export interface RuleMutationResult {
  profile_id: string;
  message: string;
  commit: string;
  bundle_hash: string;
  deployment_state: 'pending' | 'applied' | 'failed' | 'unknown';
  rule_id?: string;
  catalog_name?: string;
}

export interface RulesData {
  warnings?: { rule_id: string; code: string; message: string }[];
  profile_id: string;
  file_path: string;
  rules: RuleEntry[];
  catalogs: Record<string, string[]>;
  priorities: string[];
  rule_schema: RuleSchema;
  profile_fields?: ProfileField[];
}

export interface ScrapedArticle {
  url: string;
  title: string;
  raw_text: string;
  error?: string;
  /** 'reader' khi trang gốc chặn bot và phải lấy qua nguồn dự phòng đọc-trang. */
  fetched_via?: 'direct' | 'reader';
  paragraphs: string[];
  images: {
    url: string;
    local_path: string;
    alt_text: string;
    width: number;
    height: number;
  }[];
}

export interface ConfigFileInfo {
  name: string;
  path: string;
  exists: boolean;
  size: number;
  title: string;
  summary: string;
}

export interface OpsHealthData {
  status: 'ok' | 'degraded';
  profile: string;
  timestamp: string;
  database: {
    path: string;
    exists: boolean;
    size_bytes?: number;
    size_mb?: number;
    journal_mode?: string;
    table_counts?: Record<string, number>;
    error?: string;
  };
  pipeline: {
    max_observed_message_id?: number;
    last_processed_message_id?: number;
    checkpoint_updated_at?: string | null;
    lag_messages?: number;
    is_up_to_date?: boolean;
  };
  tools: {
    api_analyzer?: boolean;
  };
}

export interface OpsObservationItem {
  message_id: number;
  incident_id: string | null;
  decision: string;
  reason_codes: string[];
  summary: string;
}

export interface OpsDuplicateCluster {
  type: 'cve_overlap' | 'semantic_similarity';
  cve?: string | null;
  canonical_id: string;
  merge_ids: string[];
  canonical_identities: string[];
  merge_identities: string[][];
  score: number;
  reason: string;
}

export interface OpsEligibleMergePlan {
  canonical: string;
  merges: string[];
  cves: string[];
  identities: string[];
  member_count: number;
}

export interface OpsDuplicateScanResult {
  status: string;
  profile: string;
  scanned_incidents: number;
  duplicate_clusters_count: number;
  clusters: OpsDuplicateCluster[];
  eligible_merge_plans: OpsEligibleMergePlan[];
}

export interface OpsDryRunPreview {
  mode?: string;
  status?: string;
  profile?: string;
  canonical_id?: string;
  merge_ids?: string[];
  canonical_identities?: string[];
  merge_identities?: Record<string, string[]>;
  reason?: string;
  backup_created?: string;
  details?: any;
  [key: string]: any;
}

export interface DocItem {
  id: string;
  path: string;
  title: string;
  category: string;
}

export interface SentTelegramMessage {
  id: number;
  chat_id: string;
  telegram_message_id: number;
  reply_to_message_id: number | null;
  message_kind: string;
  incident_id: string | null;
  title: string;
  content_preview: string;
  has_content: boolean;
  attachment_filename: string | null;
  has_attachment: boolean;
  status: string;
  error_detail: string | null;
  sent_at: string;
}

export interface SentTelegramMessageDetail extends Omit<SentTelegramMessage, 'content_preview'> {
  profile_id: string;
  destination_chat: string;
  content_html: string;
  content_plain: string;
  attachment_content: string | null;
}

export interface SentTelegramMessagesStats {
  total_all: number;
  with_content: number;
  metadata_only: number;
  by_kind: Record<string, number>;
  latest_sent_at: string | null;
}

export interface SentTelegramMessagesResponse {
  profile_id: string;
  destination_chat: string | null;
  messages: SentTelegramMessage[];
  total: number;
  limit: number;
  offset: number;
  stats: SentTelegramMessagesStats;
}

export interface SentMessagesQuery {
  q?: string;
  kind?: string;
  incident_id?: string;
  content_filter?: 'all' | 'with_content' | 'metadata_only';
  limit?: number;
  offset?: number;
}

// External Workflow Plugins
export interface PluginFieldSchema {
  key: string;
  label?: string;
  type?: 'string' | 'number' | 'integer' | 'boolean' | 'select' | 'secret' | 'textarea';
  required?: boolean;
  default?: unknown;
  options?: string[];
  description?: string;
  secret?: boolean;
}

export interface PluginRowActionSpec {
  action_id: string;
  label?: string;
  param_map?: Record<string, string>;
  prompt_options?: boolean;
}

export interface PluginActionSpec {
  id: string;
  label: string;
  description?: string;
  scope?: 'global' | 'incident';
  mode?: 'sync' | 'async';
  output_type?: 'table' | 'markdown' | 'json' | 'file';
  input_schema?: PluginFieldSchema[];
  row_action?: PluginRowActionSpec;
  row_actions?: PluginRowActionSpec[];
}

export interface PluginManifest {
  protocol_version?: string;
  plugin_id?: string;
  name?: string;
  version?: string;
  description?: string;
  config_schema?: PluginFieldSchema[];
  actions?: PluginActionSpec[];
}

export interface PluginTableOutput {
  columns: { key: string; label?: string }[];
  rows: Record<string, unknown>[];
  row_action?: PluginRowActionSpec;
  row_actions?: PluginRowActionSpec[];
}

export interface PluginRun {
  run_id: string;
  plugin_id: string;
  action_id: string;
  profile_id: string;
  triggered_by: string;
  mode: 'sync' | 'async';
  status: 'running' | 'accepted' | 'succeeded' | 'failed';
  inputs: Record<string, unknown>;
  output_type: 'table' | 'markdown' | 'json' | 'file' | null;
  output_data: unknown;
  summary: string | null;
  error_message: string | null;
  artifact_filename: string | null;
  started_at: string;
  completed_at: string | null;
}

export interface PluginOperatorUser {
  id: number;
  username: string;
  role: string;
  is_active: boolean;
}

export interface PluginInviteCode {
  code: string;
  status: 'active' | 'used' | 'revoked';
  created_by: string;
  created_at: string;
  assigned_user_id: number | null;
  assigned_username?: string | null;
  assigned_by: string | null;
  assigned_at: string | null;
  used_by_plugin_id: string | null;
  used_at: string | null;
  note: string;
}

export interface PluginNotifyPolicy {
  allow_notifications: boolean;
  allow_attachments: boolean;
  allow_pending_review: boolean;
  allowed_extensions: string[];
  max_per_minute: number;
  max_per_day: number;
  max_pending: number;
  max_storage_mb: number;
}

export interface PluginNotifyUsage {
  pending_count: number;
  last_24h_count: number;
  storage_bytes: number;
}

export interface PluginRecord {
  plugin_id: string;
  registration_id: string;
  name: string;
  description: string;
  version: string;
  base_url: string;
  status: 'pending' | 'approved' | 'rejected';
  enabled: boolean;
  health_status: string;
  last_health_check_at: string | null;
  service_user_id: number | null;
  manifest: PluginManifest;
  config: Record<string, unknown>;
  assigned_user_ids: number[];
  claimed: boolean;
  local_path?: string;
  local_command?: string;
  auto_start?: boolean;
  notify_policy?: PluginNotifyPolicy;
  notify_usage?: PluginNotifyUsage;
  managed_running?: boolean;
  managed_pid?: number | null;
  created_at: string;
  updated_at: string;
}

export interface PluginNotification {
  notification_id: string;
  plugin_id: string;
  plugin_name: string;
  event_type: string;
  dedupe_key: string | null;
  severity: 'info' | 'warning' | 'high' | 'critical';
  title: string;
  message: string;
  metadata: Record<string, unknown>;
  artifact_filename: string | null;
  artifact_content_type: string;
  has_artifact: boolean;
  review_status: 'none' | 'pending' | 'approved' | 'rejected';
  reviewed_by: string | null;
  reviewed_at: string | null;
  review_note: string;
  telegram_message_id: number | null;
  is_read: boolean;
  created_at: string;
}

export interface PluginNotificationsResponse {
  notifications: PluginNotification[];
  unread_count: number;
  pending_review_count: number;
}
