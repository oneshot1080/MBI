import {
  AuthUser,
  LoginResponse,
  UserRecord,
  UserApiKey,
  ConfigFileInfo,
  DocItem,
  IncidentPage,
  IncidentQuery,
  JobRecord,
  ScheduledOperation,
  OperationSpec,
  Profile,
  ProfileInput,
  ProfileConfigData,
  ProfileDeletePreflight,
  ProfilePromptsData,
  ProfileMutationResult,
  ProfileStatusData,
  RuleEntry,
  RuleMutationResult,
  RulesData,
  ScrapedArticle,
  TelemetryData,
  OpsHealthData,
  OpsObservationItem,
  OpsDuplicateScanResult,
  OpsDryRunPreview,
  PluginInviteCode,
  PluginNotification,
  PluginNotificationsResponse,
  PluginOperatorUser,
  PluginRecord,
  PluginRun,
  requireProfileId,
} from './types';

const API_BASE = '/api';

async function fetchJson<T>(url: string, options?: RequestInit): Promise<T> {
  const res = await fetch(url, {
    credentials: 'include',
    headers: {
      'Content-Type': 'application/json',
      ...options?.headers,
    },
    ...options,
  });
  if (!res.ok) {
    let errorMsg = `HTTP ${res.status} ${res.statusText}`;
    try {
      const errData = await res.json();
      if (errData.error) errorMsg = errData.error;
    } catch {
      // ignore
    }
    throw new Error(errorMsg);
  }
  return res.json() as Promise<T>;
}

export const api = {
  async incidentWorkflow<T>(profileId: string, suffix: string, payload?: unknown): Promise<T> {
    const pid = requireProfileId(profileId);
    return fetchJson<T>(`${API_BASE}/profiles/${pid}/incidents/${suffix}`, payload === undefined ? {} : {
      method: 'POST', body: JSON.stringify(payload),
    });
  },
  async getRealtimeStatus(): Promise<import('./types').RealtimeStatus> {
    return fetchJson<import('./types').RealtimeStatus>(`${API_BASE}/realtime/status`);
  },
  async promoteObservation(profileId: string, messageId: number, customIncidentId?: string): Promise<{ status: string; incident_id: string; message_id: number }> {
    return this.incidentWorkflow(profileId, 'promote', { message_id: messageId, incident_id: customIncidentId });
  },
  async autoPromoteHighTier(profileId: string, hours = 72): Promise<{ status: string; total_high_tier_scanned: number; promoted_count: number; promoted: any[]; errors: any[] }> {
    return this.incidentWorkflow(profileId, 'auto-promote', { hours });
  },
  async dismissLegacyReviews(profileId: string, olderThanHours = 72, reason = 'Archived backlog > 72h'): Promise<{ status: string; dismissed_count: number; cutoff: string }> {
    return this.incidentWorkflow(profileId, 'dismiss-legacy', { older_than_hours: olderThanHours, reason });
  },
  async getUncertainRadar(): Promise<{ active: boolean; radar: Record<string, import('./types').UncertainRadarInfo> }> {
    return fetchJson(`${API_BASE}/realtime/uncertain-radar`);
  },
  async triggerUncertainRadarScan(profileId?: string): Promise<{ status: string; mode: string; profile_id: string; radar: Record<string, import('./types').UncertainRadarInfo> }> {
    return fetchJson(`${API_BASE}/realtime/uncertain-radar/scan`, {
      method: 'POST',
      body: JSON.stringify({ profile_id: profileId }),
    });
  },
  // Profiles
  async getProfiles(): Promise<Profile[]> {
    const data = await fetchJson<{ profiles: Profile[] }>(`${API_BASE}/profiles`);
    return data.profiles;
  },

  async getProfile(id: string): Promise<Profile> {
    const pid = requireProfileId(id);
    const data = await fetchJson<{ profile: Profile }>(`${API_BASE}/profiles/${pid}`);
    return data.profile;
  },

  async getProfileStatus(id: string): Promise<ProfileStatusData> {
    const pid = requireProfileId(id);
    return fetchJson<ProfileStatusData>(`${API_BASE}/profiles/${pid}/status`);
  },

  async getProfileDeletePreflight(id: string): Promise<ProfileDeletePreflight> {
    const pid = requireProfileId(id);
    return fetchJson<ProfileDeletePreflight>(`${API_BASE}/profiles/${pid}/delete-preflight`);
  },

  async createProfile(profile: ProfileInput): Promise<Profile> {
    const data = await fetchJson<{ profile: Profile }>(`${API_BASE}/profiles`, {
      method: 'POST',
      body: JSON.stringify(profile),
    });
    return data.profile;
  },

  async updateProfile(id: string, profile: Partial<Omit<ProfileInput, 'id'>>): Promise<Profile> {
    const pid = requireProfileId(id);
    const data = await fetchJson<{ profile: Profile }>(`${API_BASE}/profiles/${pid}`, {
      method: 'PUT',
      body: JSON.stringify(profile),
    });
    return data.profile;
  },

  async deleteProfile(id: string, actor = 'admin'): Promise<{ message: string; commit?: string }> {
    const pid = requireProfileId(id);
    return fetchJson<{ message: string }>(`${API_BASE}/profiles/${pid}`, {
      method: 'DELETE',
      body: JSON.stringify({ confirmed: true, actor }),
    });
  },

  // Profile-specific Config & Prompts
  async getProfileConfig(profileId: string): Promise<ProfileConfigData> {
    const pid = requireProfileId(profileId);
    return fetchJson<ProfileConfigData>(`${API_BASE}/profiles/${pid}/config`);
  },

  async updateProfileConfig(
    profileId: string,
    payload: {
      files?: Record<string, string>;
      filename?: string;
      content?: string;
      parameters?: Record<string, unknown>;
      component_values?: Record<string, string>;
      actor?: string;
    }
  ): Promise<ProfileMutationResult> {
    const pid = requireProfileId(profileId);
    return fetchJson<ProfileMutationResult>(
      `${API_BASE}/profiles/${pid}/config`,
      {
        method: 'PUT',
        body: JSON.stringify(payload),
      }
    );
  },

  async getProfilePrompts(profileId: string): Promise<ProfilePromptsData> {
    const pid = requireProfileId(profileId);
    return fetchJson<ProfilePromptsData>(`${API_BASE}/profiles/${pid}/prompts`);
  },

  async updateProfilePrompts(
    profileId: string,
    payload: { prompts?: Record<string, string>; name?: string; content?: string; actor?: string }
  ): Promise<ProfileMutationResult> {
    const pid = requireProfileId(profileId);
    return fetchJson<ProfileMutationResult>(
      `${API_BASE}/profiles/${pid}/prompts`,
      {
        method: 'PUT',
        body: JSON.stringify(payload),
      }
    );
  },

  // Telemetry
  async getTelemetry(profileId?: string): Promise<TelemetryData> {
    const query = profileId ? `?profile_id=${encodeURIComponent(profileId)}` : '';
    return fetchJson<TelemetryData>(`${API_BASE}/telemetry${query}`);
  },

  // Operations & Jobs
  async getOperationSpecs(profileId?: string): Promise<OperationSpec[]> {
    if (profileId) {
      const data = await fetchJson<{ profile_id: string; operations: OperationSpec[] }>(
        `${API_BASE}/profiles/${encodeURIComponent(profileId)}/operations`
      );
      return data.operations;
    }
    const data = await fetchJson<{ operations: OperationSpec[] }>(`${API_BASE}/operations/specs`);
    return data.operations;
  },

  async runOperation(key: string, profileId: string, confirmed: boolean = false): Promise<JobRecord> {
    const pid = requireProfileId(profileId);
    const data = await fetchJson<{ job: JobRecord }>(`${API_BASE}/profiles/${pid}/operations/run`, {
      method: 'POST',
      body: JSON.stringify({ key, confirmed }),
    });
    return data.job;
  },

  async getJobs(profileId?: string, limit: number = 30): Promise<JobRecord[]> {
    const params = new URLSearchParams();
    if (profileId) params.append('profile_id', profileId);
    params.append('limit', limit.toString());
    const data = await fetchJson<{ jobs: JobRecord[] }>(`${API_BASE}/operations/jobs?${params}`);
    return data.jobs;
  },

  async getScheduledOperations(profileId: string): Promise<ScheduledOperation[]> {
    const pid = requireProfileId(profileId);
    const data = await fetchJson<{ scheduled: ScheduledOperation[] }>(
      `${API_BASE}/profiles/${pid}/operations`
    );
    return data.scheduled;
  },

  async getJob(id: string): Promise<JobRecord> {
    const data = await fetchJson<{ job: JobRecord }>(`${API_BASE}/operations/jobs/${id}`);
    return data.job;
  },

  // Incidents
  async getIncidents(profileId: string, query: IncidentQuery = {}): Promise<IncidentPage> {
    const pid = requireProfileId(profileId);
    const params = new URLSearchParams();
    Object.entries(query).forEach(([key, value]) => {
      if (value) params.append(key, String(value));
    });
    return fetchJson<IncidentPage>(`${API_BASE}/profiles/${pid}/incidents?${params}`);
  },

  // Sent Telegram Messages
  async getSentMessages(
    profileId: string,
    query: import('./types').SentMessagesQuery = {}
  ): Promise<import('./types').SentTelegramMessagesResponse> {
    const pid = requireProfileId(profileId);
    const params = new URLSearchParams();
    if (query.q) params.set('q', query.q);
    if (query.kind && query.kind !== 'all') params.set('kind', query.kind);
    if (query.incident_id) params.set('incident_id', query.incident_id);
    if (query.content_filter && query.content_filter !== 'all') {
      params.set('content_filter', query.content_filter);
    }
    if (query.limit !== undefined) params.set('limit', String(query.limit));
    if (query.offset !== undefined) params.set('offset', String(query.offset));
    const qs = params.toString();
    return fetchJson<import('./types').SentTelegramMessagesResponse>(
      `${API_BASE}/profiles/${pid}/sent-messages${qs ? `?${qs}` : ''}`
    );
  },

  async getSentMessageDetail(
    profileId: string,
    recordId: number
  ): Promise<import('./types').SentTelegramMessageDetail> {
    const pid = requireProfileId(profileId);
    return fetchJson<import('./types').SentTelegramMessageDetail>(
      `${API_BASE}/profiles/${pid}/sent-messages/${recordId}`
    );
  },

  // Rules
  async getRules(profileId: string): Promise<RulesData> {
    const pid = requireProfileId(profileId);
    return fetchJson<RulesData>(`${API_BASE}/profiles/${pid}/rules`);
  },

  async getRawRules(profileId: string): Promise<{ raw_content: string }> {
    const pid = requireProfileId(profileId);
    return fetchJson<{ raw_content: string }>(`${API_BASE}/profiles/${pid}/rules/raw`);
  },

  async saveRawRules(profileId: string, raw_content: string): Promise<RuleMutationResult> {
    const pid = requireProfileId(profileId);
    return fetchJson<RuleMutationResult>(`${API_BASE}/profiles/${pid}/rules/raw`, {
      method: 'PUT',
      body: JSON.stringify({ raw_content }),
    });
  },

  async addRuleEntry(profileId: string, rule: Partial<RuleEntry>): Promise<RuleMutationResult> {
    const pid = requireProfileId(profileId);
    return fetchJson<RuleMutationResult>(`${API_BASE}/profiles/${pid}/rules/entry`, {
      method: 'POST',
      body: JSON.stringify(rule),
    });
  },

  async updateRuleEntry(profileId: string, ruleId: string, rule: Partial<RuleEntry>): Promise<RuleMutationResult> {
    const pid = requireProfileId(profileId);
    return fetchJson<RuleMutationResult>(`${API_BASE}/profiles/${pid}/rules/entry/${ruleId}`, {
      method: 'PUT',
      body: JSON.stringify(rule),
    });
  },

  async deleteRuleEntry(profileId: string, ruleId: string): Promise<RuleMutationResult> {
    const pid = requireProfileId(profileId);
    return fetchJson<RuleMutationResult>(`${API_BASE}/profiles/${pid}/rules/entry/${ruleId}`, {
      method: 'DELETE',
    });
  },

  async toggleRuleEntry(profileId: string, ruleId: string, enabled: boolean): Promise<RuleMutationResult> {
    const pid = requireProfileId(profileId);
    return fetchJson<RuleMutationResult>(`${API_BASE}/profiles/${pid}/rules/toggle`, {
      method: 'POST',
      body: JSON.stringify({ rule_id: ruleId, enabled }),
    });
  },

  async addCatalog(profileId: string, name: string, items: string[] = []): Promise<RuleMutationResult> {
    const pid = requireProfileId(profileId);
    return fetchJson<RuleMutationResult>(`${API_BASE}/profiles/${pid}/rules/catalog`, {
      method: 'POST',
      body: JSON.stringify({ name, items }),
    });
  },

  async updateCatalog(
    profileId: string,
    name: string,
    items: string[],
    newName?: string
  ): Promise<RuleMutationResult> {
    const pid = requireProfileId(profileId);
    return fetchJson<RuleMutationResult>(`${API_BASE}/profiles/${pid}/rules/catalog`, {
      method: 'PUT',
      body: JSON.stringify({ name, items, new_name: newName }),
    });
  },

  async deleteCatalog(profileId: string, name: string): Promise<RuleMutationResult> {
    const pid = requireProfileId(profileId);
    return fetchJson<RuleMutationResult>(
      `${API_BASE}/profiles/${pid}/rules/catalog/${encodeURIComponent(name)}`,
      {
        method: 'DELETE',
      }
    );
  },

  // Reports
  async scrapeContent(url?: string, text?: string): Promise<ScrapedArticle> {
    return fetchJson<ScrapedArticle>(`${API_BASE}/reports/scrape`, {
      method: 'POST',
      body: JSON.stringify({ url, text }),
    });
  },

  async getReports(profileId: string): Promise<any[]> {
    const pid = requireProfileId(profileId);
    const data = await fetchJson<{ profile_id: string; reports: any[] }>(`${API_BASE}/profiles/${pid}/reports`);
    return data.reports;
  },

  async draftReport(
    type: 'vulnerability' | 'malware',
    text: string,
    title?: string,
    url?: string,
    profileId?: string,
    sourceUrls?: string[],
    images?: any[]
  ): Promise<{ type: string; report: any }> {
    const pid = profileId ? requireProfileId(profileId) : undefined;
    return fetchJson<{ type: string; report: any }>(`${API_BASE}/reports/draft`, {
      method: 'POST',
      body: JSON.stringify({ type, text, title, url, profile_id: pid, source_urls: sourceUrls, images }),
    });
  },

  async draftCycleReport(
    body: {
      type: 'patch_tuesday' | 'fortinet_patch' | 'mongodb_patch' | 'vendor_patch';
      profile_id?: string;
      month_id?: string;
      deep_dive_ids?: string[];
      publish_date?: string;
      release_version?: string;
      report_code?: string;
      urls?: string[];
      extra_cves?: string[];
      text?: string;
      max_detailed?: number;
    }
  ): Promise<{ type: string; report: any }> {
    return fetchJson<{ type: string; report: any }>(`${API_BASE}/reports/draft`, {
      method: 'POST',
      body: JSON.stringify(body),
    });
  },

  async renderReport(
    type: 'vulnerability' | 'malware' | 'patch_tuesday' | 'fortinet_patch' | 'mongodb_patch' | 'vendor_patch',
    data: any
  ): Promise<Blob> {
    const res = await fetch(`${API_BASE}/reports/render`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ type, data }),
    });
    if (!res.ok) {
      throw new Error(`Failed to render report: HTTP ${res.status}`);
    }
    return res.blob();
  },

  async vtLookupIocs(body: {
    indicators?: string[];
    md5_list?: string[];
    sha1_list?: string[];
    sha256_list?: string[];
    domains_list?: string[];
    ips_list?: string[];
    package_names_list?: string[];
    is_android?: boolean;
    limit?: number;
  }): Promise<{
    md5_list: string[];
    sha1_list: string[];
    sha256_list: string[];
    domains_list: string[];
    ips_list: string[];
    package_names_list: string[];
    clean_package_names: string[];
    is_android_malware: boolean;
    vt_meta: Record<string, any>;
  }> {
    return fetchJson(`${API_BASE}/reports/vt-lookup`, {
      method: 'POST',
      body: JSON.stringify(body),
    });
  },

  // Config
  async getConfigFiles(profileId: string): Promise<ConfigFileInfo[]> {
    const pid = requireProfileId(profileId);
    const data = await fetchJson<{ profile_id: string; files: ConfigFileInfo[] }>(
      `${API_BASE}/config/files?profile_id=${encodeURIComponent(pid)}`
    );
    return data.files;
  },

  async getConfigFile(profileId: string, name: string): Promise<{ name: string; path: string; content: string; parsed_doc?: any }> {
    const pid = requireProfileId(profileId);
    return fetchJson<{ name: string; path: string; content: string; parsed_doc?: any }>(
      `${API_BASE}/config/file?profile_id=${encodeURIComponent(pid)}&name=${encodeURIComponent(name)}`
    );
  },

  async updateConfigFile(profileId: string, name: string, content?: string, parameters?: Record<string, any>): Promise<ProfileMutationResult> {
    const pid = requireProfileId(profileId);
    return fetchJson<ProfileMutationResult>(`${API_BASE}/config/file?profile_id=${encodeURIComponent(pid)}`, {
      method: 'PUT',
      body: JSON.stringify({ name, content, parameters }),
    });
  },

  // Docs
  async getDocsList(): Promise<DocItem[]> {
    const data = await fetchJson<{ docs: DocItem[] }>(`${API_BASE}/docs/list`);
    return data.docs;
  },

  async getDocFile(path: string): Promise<{ path: string; title: string; content: string }> {
    return fetchJson<{ path: string; title: string; content: string }>(
      `${API_BASE}/docs/file?path=${encodeURIComponent(path)}`
    );
  },

  // Incidents Management
  async getIncidentDetail(profileId: string, incidentId: string): Promise<import('./types').IncidentDetail> {
    const pid = requireProfileId(profileId);
    return fetchJson<import('./types').IncidentDetail>(`${API_BASE}/profiles/${pid}/incidents/${encodeURIComponent(incidentId)}`);
  },

  async mergeIncidents(profileId: string, canonicalId: string, mergeIds: string[]): Promise<any> {
    const pid = requireProfileId(profileId);
    return fetchJson<any>(`${API_BASE}/profiles/${pid}/incidents/merge`, {
      method: 'POST',
      body: JSON.stringify({ canonical_id: canonicalId, merge_ids: mergeIds }),
    });
  },

  // Agent Ops Administration
  async getOpsHealth(profileId: string): Promise<OpsHealthData> {
    const pid = requireProfileId(profileId);
    return fetchJson<OpsHealthData>(`${API_BASE}/profiles/${pid}/ops/health`);
  },

  async getOpsObservations(profileId: string, params?: { decision?: string; messageId?: number; limit?: number }): Promise<{ status: string; count: number; observations: OpsObservationItem[] }> {
    const pid = requireProfileId(profileId);
    const sp = new URLSearchParams();
    if (params?.decision) sp.append('decision', params.decision);
    if (params?.messageId) sp.append('message_id', params.messageId.toString());
    if (params?.limit) sp.append('limit', params.limit.toString());
    return fetchJson(`${API_BASE}/profiles/${pid}/ops/observations?${sp.toString()}`);
  },

  async scanOpsDuplicates(profileId: string, hours = 0, threshold = 0.72): Promise<OpsDuplicateScanResult> {
    const pid = requireProfileId(profileId);
    const sp = new URLSearchParams({ hours: hours.toString(), threshold: threshold.toString() });
    return fetchJson<OpsDuplicateScanResult>(`${API_BASE}/profiles/${pid}/ops/duplicates?${sp.toString()}`);
  },

  async mergeOpsIncidents(profileId: string, payload: { canonical_id: string; merge_ids: string[]; reason?: string; execute?: boolean }): Promise<OpsDryRunPreview> {
    const pid = requireProfileId(profileId);
    return fetchJson<OpsDryRunPreview>(`${API_BASE}/profiles/${pid}/ops/merge`, {
      method: 'POST',
      body: JSON.stringify(payload),
    });
  },

  async batchMergeOpsDuplicates(profileId: string, payload: { hours?: number; threshold?: number; execute?: boolean }): Promise<any> {
    const pid = requireProfileId(profileId);
    return fetchJson(`${API_BASE}/profiles/${pid}/ops/batch-merge-duplicates`, {
      method: 'POST',
      body: JSON.stringify(payload),
    });
  },

  async cleanOpsRoundup(profileId: string, payload: { incident_id: string; message_id?: number; reason?: string; execute?: boolean }): Promise<any> {
    const pid = requireProfileId(profileId);
    return fetchJson(`${API_BASE}/profiles/${pid}/ops/clean-roundup`, {
      method: 'POST',
      body: JSON.stringify(payload),
    });
  },

  async getOpsUncertain(profileId: string, hours = 0, limit = 20): Promise<{ status: string; count: number; candidates: any[] }> {
    const pid = requireProfileId(profileId);
    const sp = new URLSearchParams({ hours: hours.toString(), limit: limit.toString() });
    return fetchJson(`${API_BASE}/profiles/${pid}/ops/uncertain?${sp.toString()}`);
  },

  async promoteOpsObservation(profileId: string, payload: { message_id: number; incident_id?: string; execute?: boolean }): Promise<any> {
    const pid = requireProfileId(profileId);
    return fetchJson(`${API_BASE}/profiles/${pid}/ops/promote`, {
      method: 'POST',
      body: JSON.stringify(payload),
    });
  },

  async resetOpsCheckpoint(profileId: string, payload: { to?: string | number; execute?: boolean }): Promise<any> {
    const pid = requireProfileId(profileId);
    return fetchJson(`${API_BASE}/profiles/${pid}/ops/reset-checkpoint`, {
      method: 'POST',
      body: JSON.stringify(payload),
    });
  },

  async vacuumOpsDatabase(profileId: string, execute = false): Promise<any> {
    const pid = requireProfileId(profileId);
    return fetchJson(`${API_BASE}/profiles/${pid}/ops/vacuum`, {
      method: 'POST',
      body: JSON.stringify({ execute }),
    });
  },

  async publishOpsMorningDigest(profileId: string, payload: { hours?: number; days?: number; execute?: boolean }): Promise<any> {
    const pid = requireProfileId(profileId);
    return fetchJson(`${API_BASE}/profiles/${pid}/ops/morning-digest`, {
      method: 'POST',
      body: JSON.stringify(payload),
    });
  },

  async publishOpsEveningDigest(profileId: string, payload: { hours?: number; days?: number; execute?: boolean }): Promise<any> {
    const pid = requireProfileId(profileId);
    return fetchJson(`${API_BASE}/profiles/${pid}/ops/evening-digest`, {
      method: 'POST',
      body: JSON.stringify(payload),
    });
  },

  async testOpsAlert(profileId: string, payload: { incident_id: string; type?: string; reply_to?: number; execute?: boolean }): Promise<any> {
    const pid = requireProfileId(profileId);
    return fetchJson(`${API_BASE}/profiles/${pid}/ops/test-alert`, {
      method: 'POST',
      body: JSON.stringify(payload),
    });
  },

  async splitIncident(profileId: string, incidentId: string, observationIds: number[], newIncidentId?: string): Promise<any> {
    const pid = requireProfileId(profileId);
    return fetchJson<any>(`${API_BASE}/profiles/${pid}/incidents/split`, {
      method: 'POST',
      body: JSON.stringify({ incident_id: incidentId, observation_ids: observationIds, new_incident_id: newIncidentId }),
    });
  },

  // Authentication & Session
  async login(username: string, password: string): Promise<LoginResponse> {
    return fetchJson<LoginResponse>(`${API_BASE}/auth/login`, {
      method: 'POST',
      body: JSON.stringify({ username, password }),
    });
  },

  async logout(): Promise<{ status: string; message: string }> {
    return fetchJson<{ status: string; message: string }>(`${API_BASE}/auth/logout`, {
      method: 'POST',
    });
  },

  async getMe(): Promise<{ user: AuthUser }> {
    return fetchJson<{ user: AuthUser }>(`${API_BASE}/auth/me`);
  },

  async changePassword(old_password: string, new_password: string): Promise<{ status: string; message: string }> {
    return fetchJson<{ status: string; message: string }>(`${API_BASE}/auth/change-password`, {
      method: 'POST',
      body: JSON.stringify({ old_password, new_password }),
    });
  },

  // User Management (Admin Only)
  async getUsers(): Promise<{ users: UserRecord[] }> {
    return fetchJson<{ users: UserRecord[] }>(`${API_BASE}/auth/users`);
  },

  async createUser(username: string, password: string, role: string): Promise<{ status: string; user: UserRecord }> {
    return fetchJson<{ status: string; user: UserRecord }>(`${API_BASE}/auth/users`, {
      method: 'POST',
      body: JSON.stringify({ username, password, role }),
    });
  },

  async updateUserRole(userId: number, role: string): Promise<{ status: string; message: string }> {
    return fetchJson<{ status: string; message: string }>(`${API_BASE}/auth/users/${userId}/role`, {
      method: 'PUT',
      body: JSON.stringify({ role }),
    });
  },

  async updateUserStatus(userId: number, isActive: boolean): Promise<{ status: string; message: string }> {
    return fetchJson<{ status: string; message: string }>(`${API_BASE}/auth/users/${userId}/status`, {
      method: 'PUT',
      body: JSON.stringify({ is_active: isActive }),
    });
  },

  async adminResetPassword(userId: number, newPassword: string): Promise<{ status: string; message: string }> {
    return fetchJson<{ status: string; message: string }>(`${API_BASE}/auth/users/${userId}/reset-password`, {
      method: 'POST',
      body: JSON.stringify({ new_password: newPassword }),
    });
  },

  async deleteUser(userId: number): Promise<{ status: string; message: string }> {
    return fetchJson<{ status: string; message: string }>(`${API_BASE}/auth/users/${userId}`, {
      method: 'DELETE',
    });
  },

  async getUserApiKeys(userId: number): Promise<{ api_keys: UserApiKey[] }> {
    return fetchJson<{ api_keys: UserApiKey[] }>(`${API_BASE}/auth/users/${userId}/api-keys`);
  },

  async createUserApiKey(userId: number, description?: string): Promise<{ status: string; api_key: string; description: string }> {
    return fetchJson<{ status: string; api_key: string; description: string }>(`${API_BASE}/auth/users/${userId}/api-keys`, {
      method: 'POST',
      body: JSON.stringify({ description: description || 'User API Key' }),
    });
  },

  async revokeApiKey(key: string): Promise<{ status: string; message: string }> {
    return fetchJson<{ status: string; message: string }>(`${API_BASE}/auth/api-keys/${encodeURIComponent(key)}`, {
      method: 'DELETE',
    });
  },

  // External Workflow Plugins
  async getPlugins(): Promise<{ plugins: PluginRecord[]; operators?: PluginOperatorUser[] }> {
    return fetchJson<{ plugins: PluginRecord[]; operators?: PluginOperatorUser[] }>(`${API_BASE}/plugins`);
  },

  async getPluginInvites(): Promise<{ invites: PluginInviteCode[]; operators?: PluginOperatorUser[] }> {
    return fetchJson<{ invites: PluginInviteCode[]; operators?: PluginOperatorUser[] }>(`${API_BASE}/plugins/invites`);
  },

  async createPluginInvites(count = 5, note = ''): Promise<{ invites: PluginInviteCode[] }> {
    return fetchJson(`${API_BASE}/plugins/invites`, {
      method: 'POST',
      body: JSON.stringify({ count, note }),
    });
  },

  async assignPluginInvite(code: string, userId: number | null): Promise<{ invite: PluginInviteCode }> {
    return fetchJson(`${API_BASE}/plugins/invites/${encodeURIComponent(code)}/assign`, {
      method: 'PUT',
      body: JSON.stringify({ user_id: userId }),
    });
  },

  async revokePluginInvite(code: string): Promise<{ invite: PluginInviteCode }> {
    return fetchJson(`${API_BASE}/plugins/invites/${encodeURIComponent(code)}`, {
      method: 'DELETE',
    });
  },

  async approvePlugin(registrationId: string, idempotencyKey?: string): Promise<{
    status: string;
    already_approved?: boolean;
    plugin: PluginRecord;
    credentials?: { username: string; role: string; mbi_api_key: string; invoke_secret: string };
  }> {
    const key = idempotencyKey || (typeof crypto !== 'undefined' && 'randomUUID' in crypto ? crypto.randomUUID() : `approve-${Date.now()}`);
    return fetchJson(`${API_BASE}/plugins/register/${encodeURIComponent(registrationId)}/approve`, {
      method: 'POST',
      headers: { 'Idempotency-Key': key },
      body: JSON.stringify({}),
    });
  },

  async rejectPlugin(registrationId: string): Promise<{ status: string; plugin: PluginRecord }> {
    return fetchJson(`${API_BASE}/plugins/register/${encodeURIComponent(registrationId)}/reject`, {
      method: 'POST',
      body: JSON.stringify({}),
    });
  },

  async updatePlugin(
    pluginId: string,
    payload: {
      enabled?: boolean;
      base_url?: string;
      config?: Record<string, unknown>;
      local_path?: string;
      local_command?: string;
      auto_start?: boolean;
      notify_policy?: Partial<{
        allow_notifications: boolean;
        allow_attachments: boolean;
        allow_pending_review: boolean;
        allowed_extensions: string[];
        max_per_minute: number;
        max_per_day: number;
        max_pending: number;
        max_storage_mb: number;
      }>;
    }
  ): Promise<{ plugin: PluginRecord }> {
    return fetchJson(`${API_BASE}/plugins/${encodeURIComponent(pluginId)}`, {
      method: 'PUT',
      body: JSON.stringify(payload),
    });
  },

  async refreshPlugin(pluginId: string): Promise<{ plugin: PluginRecord; health: string; manifest_refreshed: boolean }> {
    return fetchJson(`${API_BASE}/plugins/${encodeURIComponent(pluginId)}/refresh`, {
      method: 'POST',
      body: JSON.stringify({}),
    });
  },

  async startPlugin(pluginId: string): Promise<{
    plugin: PluginRecord;
    started: boolean;
    health: string;
    managed_running: boolean;
    managed_pid: number | null;
  }> {
    return fetchJson(`${API_BASE}/plugins/${encodeURIComponent(pluginId)}/start`, {
      method: 'POST',
      body: JSON.stringify({}),
    });
  },

  async stopPlugin(pluginId: string): Promise<{ plugin: PluginRecord; stopped: boolean }> {
    return fetchJson(`${API_BASE}/plugins/${encodeURIComponent(pluginId)}/stop`, {
      method: 'POST',
      body: JSON.stringify({}),
    });
  },

  async deletePlugin(pluginId: string): Promise<{ status: string; plugin_id: string }> {
    return fetchJson(`${API_BASE}/plugins/${encodeURIComponent(pluginId)}`, {
      method: 'DELETE',
    });
  },

  async getPluginAssignments(pluginId: string): Promise<{
    plugin_id: string;
    assigned_user_ids: number[];
    operators: PluginOperatorUser[];
  }> {
    return fetchJson(`${API_BASE}/plugins/${encodeURIComponent(pluginId)}/assignments`);
  },

  async setPluginAssignments(pluginId: string, userIds: number[]): Promise<{
    plugin_id: string;
    assigned_user_ids: number[];
  }> {
    return fetchJson(`${API_BASE}/plugins/${encodeURIComponent(pluginId)}/assignments`, {
      method: 'PUT',
      body: JSON.stringify({ user_ids: userIds }),
    });
  },

  async runPluginAction(
    pluginId: string,
    actionId: string,
    payload: { profile_id?: string; inputs?: Record<string, unknown>; context?: Record<string, unknown> },
    idempotencyKey?: string
  ): Promise<{ run: PluginRun }> {
    const key = idempotencyKey || (typeof crypto !== 'undefined' && 'randomUUID' in crypto ? crypto.randomUUID() : `run-${Date.now()}`);
    return fetchJson(`${API_BASE}/plugins/${encodeURIComponent(pluginId)}/actions/${encodeURIComponent(actionId)}/run`, {
      method: 'POST',
      headers: { 'Idempotency-Key': key },
      body: JSON.stringify(payload),
    });
  },

  async getPluginRuns(pluginId: string, limit = 30): Promise<{ runs: PluginRun[] }> {
    return fetchJson(`${API_BASE}/plugins/${encodeURIComponent(pluginId)}/runs?limit=${limit}`);
  },

  async getPluginRun(runId: string): Promise<{ run: PluginRun }> {
    return fetchJson(`${API_BASE}/plugins/runs/${encodeURIComponent(runId)}`);
  },

  downloadPluginArtifactUrl(runId: string): string {
    return `${API_BASE}/plugins/runs/${encodeURIComponent(runId)}/download`;
  },

  async listPluginNotifications(params?: {
    unreadOnly?: boolean;
    reviewStatus?: string;
    pluginId?: string;
    limit?: number;
  }): Promise<PluginNotificationsResponse> {
    const sp = new URLSearchParams();
    if (params?.unreadOnly) sp.set('unread_only', 'true');
    if (params?.reviewStatus) sp.set('review_status', params.reviewStatus);
    if (params?.pluginId) sp.set('plugin_id', params.pluginId);
    if (params?.limit) sp.set('limit', String(params.limit));
    const qs = sp.toString();
    return fetchJson<PluginNotificationsResponse>(
      `${API_BASE}/plugins/notifications${qs ? `?${qs}` : ''}`
    );
  },

  async markPluginNotificationRead(notificationId: string): Promise<{ status: string; notification_id: string }> {
    return fetchJson(`${API_BASE}/plugins/notifications/${encodeURIComponent(notificationId)}/read`, {
      method: 'POST',
      body: JSON.stringify({}),
    });
  },

  async markAllPluginNotificationsRead(): Promise<{ status: string; marked: number }> {
    return fetchJson(`${API_BASE}/plugins/notifications/read-all`, {
      method: 'POST',
      body: JSON.stringify({}),
    });
  },

  downloadPluginNotificationArtifactUrl(notificationId: string): string {
    return `${API_BASE}/plugins/notifications/${encodeURIComponent(notificationId)}/download`;
  },

  async approvePluginNotificationTelegram(
    notificationId: string,
    caption?: string
  ): Promise<{ notification: PluginNotification; telegram_message_id: number }> {
    return fetchJson(
      `${API_BASE}/plugins/notifications/${encodeURIComponent(notificationId)}/approve-telegram`,
      {
        method: 'POST',
        body: JSON.stringify(caption !== undefined ? { caption } : {}),
      }
    );
  },

  async rejectPluginNotification(
    notificationId: string,
    note?: string
  ): Promise<{ notification: PluginNotification }> {
    return fetchJson(
      `${API_BASE}/plugins/notifications/${encodeURIComponent(notificationId)}/reject`,
      {
        method: 'POST',
        body: JSON.stringify(note ? { note } : {}),
      }
    );
  },
};