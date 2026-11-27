import React, { useEffect, useState, useRef, useCallback } from 'react';
import { Modal } from '../components/Modal';
import { useToast } from '../lib/ToastContext';
import {
  Search,
  ExternalLink,
  ShieldAlert,
  Bug,
  Calendar,
  Layers,
  Info,
  ChevronLeft,
  ChevronRight,
  GitMerge,
  Split,
  History,
  Send,
  ArrowUpDown,
  X,
  Loader2,
} from 'lucide-react';
import { api } from '../api';
import {
  IncidentCard,
  IncidentDetail,
  IncidentHistoryEntry,
  IncidentOperationPreview,
  IncidentPage,
  IncidentQuery,
} from '../types';
import { formatTimestamp, profileDayStart } from '../time';

interface IncidentsPageProps {
  page: IncidentPage;
  activeProfile: string;
  timezone?: string;
  onLoad: (query: IncidentQuery) => void;
  isLoading?: boolean;
}

const SEVERITY_OPTIONS = [
  { id: 'all', label: 'Tất cả' },
  { id: 'critical', label: 'Nghiêm trọng' },
  { id: 'high', label: 'Cao' },
  { id: 'medium', label: 'Trung bình' },
  { id: 'low', label: 'Thấp' },
];

export const IncidentsPage: React.FC<IncidentsPageProps> = ({
  page,
  activeProfile,
  timezone,
  onLoad,
  isLoading = false,
}) => {
  const toast = useToast();
  const [searchTerm, setSearchTerm] = useState('');
  const [severityFilter, setSeverityFilter] = useState('all');
  const [from, setFrom] = useState('');
  const [to, setTo] = useState('');
  const [sort, setSort] = useState<'severity' | 'latest'>('latest');
  const [unreadOnly, setUnreadOnly] = useState(false);
  const [cursorHistory, setCursorHistory] = useState<string[]>([]);

  // Merge & Split state
  const [selectedIncidents, setSelectedIncidents] = useState<string[]>([]);
  const [mergeModalOpen, setMergeModalOpen] = useState(false);
  const [canonicalId, setCanonicalId] = useState('');
  const [detailModalIncident, setDetailModalIncident] = useState<IncidentDetail | null>(null);
  const [detailTab, setDetailTab] = useState<'history' | 'sources'>('history');
  const [historyFilter, setHistoryFilter] = useState<'all' | 'ingest' | 'telegram' | 'ops'>('all');
  const [historyAscending, setHistoryAscending] = useState(true);
  const [loadingDetailId, setLoadingDetailId] = useState<string | null>(null);
  const [splitSelectedObs, setSplitSelectedObs] = useState<number[]>([]);
  const [isProcessing, setIsProcessing] = useState(false);
  const [operationPreview, setOperationPreview] = useState<IncidentOperationPreview | null>(null);
  const [operationReason, setOperationReason] = useState('');

  const buildQuery = useCallback(
    (overrides: Partial<IncidentQuery> & { cursor?: string } = {}): IncidentQuery => ({
      search: (overrides.search !== undefined ? overrides.search : searchTerm) || undefined,
      severity:
        (overrides.severity !== undefined ? overrides.severity : severityFilter) === 'all'
          ? undefined
          : overrides.severity !== undefined
          ? overrides.severity
          : severityFilter,
      from: overrides.from !== undefined ? overrides.from : from ? new Date(from).toISOString() : undefined,
      to: overrides.to !== undefined ? overrides.to : to ? new Date(to).toISOString() : undefined,
      sort: overrides.sort !== undefined ? overrides.sort : sort,
      cursor: overrides.cursor,
      unread:
        overrides.unread !== undefined ? overrides.unread || undefined : unreadOnly || undefined,
    }),
    [searchTerm, severityFilter, from, to, sort, unreadOnly]
  );

  const isFirstRender = useRef(true);
  useEffect(() => {
    if (isFirstRender.current) {
      isFirstRender.current = false;
      return;
    }
    const timer = window.setTimeout(() => {
      setCursorHistory([]);
      onLoad(buildQuery({ search: searchTerm }));
    }, 350);
    return () => window.clearTimeout(timer);
  }, [searchTerm]);

  useEffect(() => {
    setOperationPreview(null);
  }, [canonicalId, selectedIncidents, splitSelectedObs, activeProfile]);

  useEffect(() => {
    setCursorHistory([]);
    setSelectedIncidents([]);
  }, [activeProfile]);

  const handleMerge = async () => {
    if (!canonicalId || selectedIncidents.length < 2) return;
    setIsProcessing(true);
    try {
      const mergeIds = selectedIncidents.filter((id) => id !== canonicalId);
      if (!operationPreview || operationPreview.kind !== 'merge') {
        setOperationPreview(
          await api.incidentWorkflow(activeProfile, 'merge/preview', {
            canonical_id: canonicalId,
            merge_ids: mergeIds,
          })
        );
        return;
      }
      if (!operationReason.trim()) {
        toast.warning('Vui lòng nhập lý do thao tác trước khi xác nhận gộp.');
        return;
      }
      await api.incidentWorkflow(activeProfile, 'merge', {
        ...operationPreview.args,
        version: operationPreview.version,
        reason: operationReason,
      });
      toast.success(`Đã gộp ${mergeIds.length} sự cố vào ${canonicalId}.`);
      setMergeModalOpen(false);
      setOperationReason('');
      setSelectedIncidents([]);
      onLoad(buildQuery());
    } catch (err: any) {
      toast.error('Lỗi gộp sự cố: ' + (err?.message || err));
    } finally {
      setIsProcessing(false);
    }
  };

  const handleSplit = async () => {
    if (!detailModalIncident || splitSelectedObs.length === 0) return;
    setIsProcessing(true);
    try {
      if (!operationPreview || operationPreview.kind !== 'split') {
        setOperationPreview(
          await api.incidentWorkflow(activeProfile, 'split/preview', {
            incident_id: detailModalIncident.incident_id,
            observation_ids: splitSelectedObs,
          })
        );
        return;
      }
      if (!operationReason.trim()) {
        toast.warning('Vui lòng nhập lý do thao tác trước khi xác nhận tách.');
        return;
      }
      await api.incidentWorkflow(activeProfile, 'split', {
        ...operationPreview.args,
        version: operationPreview.version,
        reason: operationReason,
      });
      toast.success(`Đã tách ${splitSelectedObs.length} tin nguồn khỏi ${detailModalIncident.incident_id}.`);
      setDetailModalIncident(null);
      setOperationReason('');
      setSplitSelectedObs([]);
      onLoad(buildQuery());
    } catch (err: any) {
      toast.error('Lỗi tách sự cố: ' + (err?.message || err));
    } finally {
      setIsProcessing(false);
    }
  };

  const applyFilters = () => {
    setCursorHistory([]);
    onLoad(buildQuery());
  };

  const showToday = () => {
    const now = new Date();
    const start = profileDayStart(now, timezone);
    const formatLocal = (value: Date) => {
      const pad = (part: number) => String(part).padStart(2, '0');
      return `${value.getFullYear()}-${pad(value.getMonth() + 1)}-${pad(value.getDate())}T${pad(value.getHours())}:${pad(value.getMinutes())}`;
    };
    setFrom(formatLocal(start));
    setTo(formatLocal(now));
    setCursorHistory([]);
    onLoad(buildQuery({ from: start.toISOString(), to: now.toISOString() }));
  };

  const toggleLatestSort = () => {
    const nextSort = sort === 'latest' ? 'severity' : 'latest';
    setSort(nextSort);
    setCursorHistory([]);
    onLoad(buildQuery({ sort: nextSort }));
  };

  const handleSeveritySelect = (sev: string) => {
    setSeverityFilter(sev);
    setCursorHistory([]);
    onLoad(buildQuery({ severity: sev === 'all' ? undefined : sev }));
  };

  const handleUnreadToggle = (checked: boolean) => {
    setUnreadOnly(checked);
    setCursorHistory([]);
    onLoad(buildQuery({ unread: checked }));
  };

  const openIncidentModal = async (card: IncidentCard, targetTab: 'history' | 'sources') => {
    setLoadingDetailId(card.incident_id);
    setOperationPreview(null);
    try {
      const detail = await api.getIncidentDetail(activeProfile, card.incident_id);
      setDetailTab(targetTab);
      setHistoryFilter('all');
      setDetailModalIncident(detail);
      setSplitSelectedObs([]);
      if (detail.read_state) {
        await api.incidentWorkflow(
          activeProfile,
          `${encodeURIComponent(detail.incident_id)}/read`,
          { sequence: detail.read_state.sequence }
        );
        onLoad(buildQuery());
      }
    } catch (err: any) {
      toast.error('Không thể tải chi tiết: ' + (err?.message || err));
    } finally {
      setLoadingDetailId(null);
    }
  };

  const previousPage = () => {
    const history = cursorHistory.slice(0, -1);
    setCursorHistory(history);
    onLoad(buildQuery({ cursor: history[history.length - 1] }));
  };

  const getSeverityBadge = (sev: string) => {
    const s = sev.toLowerCase();
    if (s.includes('critical') || s.includes('nghiêm trọng')) {
      return (
        <span className="px-2.5 py-0.5 rounded-full text-xs font-semibold uppercase tracking-wide bg-rose-500/15 text-rose-300 border border-rose-500/30">
          Nghiêm trọng
        </span>
      );
    }
    if (s.includes('high') || s.includes('cao')) {
      return (
        <span className="px-2.5 py-0.5 rounded-full text-xs font-semibold uppercase tracking-wide bg-amber-500/15 text-amber-300 border border-amber-500/30">
          Cao
        </span>
      );
    }
    if (s.includes('medium') || s.includes('trung bình')) {
      return (
        <span className="px-2.5 py-0.5 rounded-full text-xs font-semibold uppercase tracking-wide bg-sky-500/15 text-sky-300 border border-sky-500/30">
          Trung bình
        </span>
      );
    }
    if (s === 'unknown') {
      return (
        <span className="px-2.5 py-0.5 rounded-full text-xs font-semibold uppercase tracking-wide bg-slate-800 text-slate-300 border border-slate-700">
          Chưa xác định
        </span>
      );
    }
    return (
      <span className="px-2.5 py-0.5 rounded-full text-xs font-semibold uppercase tracking-wide bg-slate-800 text-slate-300 border border-slate-700">
        {sev}
      </span>
    );
  };

  const previewContent = operationPreview && (
    <div className="border border-amber-500/40 bg-amber-950/20 rounded-xl p-3.5 space-y-2 text-xs text-amber-200">
      <p className="font-medium">
        Phạm vi tác động: {operationPreview.incident_ids.join(', ')} • Tin nguồn: {operationPreview.observations.join(', ')}
      </p>
      <p className="font-mono text-amber-300">
        {Object.entries(operationPreview.counts)
          .map(([table, count]) => `${table}: ${count}`)
          .join(' · ')}
      </p>
      <p className="text-slate-300">
        Checkpoint và outbox giữ nguyên, không gửi tin Telegram. Nếu dữ liệu thay đổi sau xem trước, bạn sẽ cần tải lại.
      </p>
      <label className="block pt-1">
        <span className="text-slate-200 font-semibold">Lý do thao tác *</span>
        <input
          className="bg-slate-950 border border-slate-700 rounded-lg p-2 w-full mt-1 text-slate-100 focus:outline-none focus:ring-2 focus:ring-sky-500"
          placeholder="Ví dụ: Gộp các tin trùng cùng chiến dịch..."
          value={operationReason}
          onChange={(e) => setOperationReason(e.target.value)}
        />
      </label>
    </div>
  );

  return (
    <div className="space-y-6">
      {/* Header + Top-level View Switcher */}
      <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-4">
        <div>
          <div className="flex items-center space-x-2">
            <h2 className="text-xl font-bold text-white tracking-tight flex items-center gap-2">
              <Layers className="w-5 h-5 text-sky-400" />
              <span>Danh Sách Sự Cố</span>
            </h2>
            <span className="px-2 py-0.5 rounded text-xs font-semibold uppercase bg-sky-500/15 text-sky-300 border border-sky-500/30">
              {activeProfile.toUpperCase()}
            </span>
            <span className="px-2 py-0.5 rounded text-xs font-semibold tabular-nums bg-slate-800 text-slate-200 border border-slate-700">
              {page.total} sự cố
            </span>
          </div>
          <p className="text-xs text-slate-400 mt-1">
            Theo dõi, lọc và quản lý hợp nhất hoặc tách các sự cố bảo mật đã được xác nhận.
          </p>
        </div>
      </div>

      {/* Filter Bar */}
      <div className="bg-slate-900 border border-slate-800 rounded-xl p-3.5 space-y-3">
            <div className="flex flex-wrap items-center justify-between gap-3">
              {/* Search + Unread toggle */}
              <div className="flex flex-wrap items-center gap-3">
                <div className="relative">
                  <Search className="w-4 h-4 absolute left-3 top-1/2 -translate-y-1/2 text-slate-400" />
                  <input
                    type="text"
                    placeholder="Tìm CVE, mục tiêu, mã độc..."
                    value={searchTerm}
                    onChange={(e) => setSearchTerm(e.target.value)}
                    onKeyDown={(e) => {
                      if (e.key === 'Enter') applyFilters();
                    }}
                    className="bg-slate-950 border border-slate-800 rounded-lg pl-9 pr-8 py-2 text-xs text-slate-100 placeholder:text-slate-400 focus:outline-none focus:ring-2 focus:ring-sky-500 w-64"
                  />
                  {searchTerm && (
                    <button
                      type="button"
                      onClick={() => {
                        setSearchTerm('');
                        setCursorHistory([]);
                        onLoad(buildQuery({ search: '' }));
                      }}
                      className="absolute right-2.5 top-1/2 -translate-y-1/2 text-slate-400 hover:text-slate-200"
                      aria-label="Xóa tìm kiếm"
                    >
                      <X className="w-3.5 h-3.5" />
                    </button>
                  )}
                </div>

                <label className="inline-flex items-center gap-2 px-3 py-2 rounded-lg bg-slate-950 border border-slate-800 text-xs font-medium text-slate-200 cursor-pointer hover:border-slate-700">
                  <input
                    type="checkbox"
                    checked={unreadOnly}
                    onChange={(e) => handleUnreadToggle(e.target.checked)}
                    className="w-4 h-4 rounded border-slate-700 bg-slate-900 text-sky-600 focus:ring-sky-500"
                  />
                  <span>Chỉ cập nhật chưa xem</span>
                </label>
              </div>

              {/* Severity Filter Pills */}
              <div className="flex flex-wrap items-center bg-slate-950 border border-slate-800 rounded-lg p-1 gap-0.5">
                {SEVERITY_OPTIONS.map((opt) => (
                  <button
                    type="button"
                    key={opt.id}
                    onClick={() => handleSeveritySelect(opt.id)}
                    className={`px-2.5 py-1 rounded text-xs font-medium transition focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-sky-500 ${
                      severityFilter === opt.id
                        ? 'bg-sky-600 text-white'
                        : 'text-slate-300 hover:text-white'
                    }`}
                  >
                    {opt.label}
                  </button>
                ))}
              </div>
            </div>

            {/* Time Range + Sort */}
            <div className="flex flex-wrap items-center gap-2.5 pt-2 border-t border-slate-800/80">
              <input
                type="datetime-local"
                value={from}
                onChange={(e) => setFrom(e.target.value)}
                className="bg-slate-950 border border-slate-800 rounded-lg px-2.5 py-1.5 text-xs text-slate-200 focus:outline-none focus:ring-2 focus:ring-sky-500"
                aria-label="Từ thời điểm"
              />
              <span className="text-xs text-slate-400">đến</span>
              <input
                type="datetime-local"
                value={to}
                onChange={(e) => setTo(e.target.value)}
                className="bg-slate-950 border border-slate-800 rounded-lg px-2.5 py-1.5 text-xs text-slate-200 focus:outline-none focus:ring-2 focus:ring-sky-500"
                aria-label="Đến thời điểm"
              />
              <button
                type="button"
                onClick={showToday}
                className="rounded-lg border border-slate-700 bg-slate-800/70 px-3 py-1.5 text-xs font-semibold text-slate-200 hover:border-sky-500 hover:text-sky-300 transition"
              >
                Hôm nay
              </button>
              <button
                type="button"
                onClick={toggleLatestSort}
                className={`rounded-lg border px-3 py-1.5 text-xs font-semibold transition ${
                  sort === 'latest'
                    ? 'border-sky-500 bg-sky-500/15 text-sky-300'
                    : 'border-slate-700 bg-slate-800/70 text-slate-200 hover:border-sky-500'
                }`}
              >
                Sắp xếp: {sort === 'latest' ? 'Mới nhất' : 'Mức độ'}
              </button>
              <button
                type="button"
                onClick={applyFilters}
                disabled={isLoading}
                className="rounded-lg bg-sky-600 px-3.5 py-1.5 text-xs font-semibold text-white hover:bg-sky-500 disabled:opacity-50 flex items-center space-x-1.5 transition"
              >
                {isLoading && <Loader2 className="w-3 h-3 animate-spin" />}
                <span>Áp dụng</span>
              </button>
            </div>
          </div>

          {/* Incidents List */}
          {isLoading ? (
            <div className="space-y-3" aria-busy="true" aria-label="Đang tải danh sách sự cố">
              {[1, 2, 3].map((idx) => (
                <div key={idx} className="h-32 rounded-xl bg-slate-900 border border-slate-800 animate-pulse" />
              ))}
            </div>
          ) : page.incidents.length === 0 ? (
            <div className="bg-slate-900/50 border border-slate-800 rounded-xl p-12 text-center text-slate-400 space-y-2">
              <Info className="w-8 h-8 mx-auto text-slate-400" />
              <p className="text-sm font-medium text-slate-300">Không tìm thấy sự cố nào phù hợp với bộ lọc.</p>
              <p className="text-xs text-slate-400">Hãy thử xóa từ khóa tìm kiếm, mở rộng khoảng thời gian hoặc kiểm tra Hàng đợi rà soát.</p>
            </div>
          ) : (
            <div className="space-y-4">
              {page.incidents.map((card) => (
                <div
                  key={card.incident_id}
                  className="bg-slate-900 border border-slate-800 rounded-xl p-5 hover:border-slate-700 transition space-y-3.5"
                >
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <div className="flex flex-wrap items-center gap-2.5">
                      <input
                        type="checkbox"
                        checked={selectedIncidents.includes(card.incident_id)}
                        onChange={(e) => {
                          if (e.target.checked) {
                            setSelectedIncidents((prev) => [...prev, card.incident_id]);
                          } else {
                            setSelectedIncidents((prev) => prev.filter((id) => id !== card.incident_id));
                          }
                        }}
                        aria-label={`Chọn sự cố ${card.incident_id} để gộp`}
                        className="w-4 h-4 rounded border-slate-700 bg-slate-950 text-sky-600 focus:ring-sky-500 cursor-pointer"
                      />
                      {getSeverityBadge(card.severity)}
                      <span className="text-xs font-mono text-slate-300 tabular-nums">
                        {card.incident_id}
                        {card.unread && <span className="ml-2 text-sky-300 font-sans font-semibold">● Chưa xem</span>}
                      </span>
                      <span className="inline-flex items-center gap-1 text-xs text-slate-400 tabular-nums">
                        <Layers className="h-3.5 w-3.5" /> {card.observation_count} tin nguồn
                      </span>
                      {card.revision_count > 0 && (
                        <span className="inline-flex items-center gap-1 text-xs text-emerald-300/90 tabular-nums">
                          <History className="h-3.5 w-3.5" /> {card.revision_count} cập nhật
                        </span>
                      )}
                      <span className="text-xs text-slate-400">
                        {card.legacy_rule_trace_missing
                          ? 'Dữ liệu lịch sử chưa có rule trace'
                          : `Rules: ${card.matched_rules.map((rule) => rule.id).join(', ') || 'Chưa rõ'}`}
                      </span>
                    </div>

                    <div className="flex items-center flex-wrap gap-2 text-xs text-slate-400">
                      <button
                        type="button"
                        disabled={loadingDetailId === card.incident_id}
                        onClick={() => openIncidentModal(card, 'history')}
                        className="px-2.5 py-1.5 rounded-lg bg-emerald-500/15 hover:bg-emerald-500/25 text-emerald-300 border border-emerald-500/30 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-emerald-500 transition flex items-center gap-1.5 font-medium disabled:opacity-50"
                        title="Xem dòng thời gian lịch sử ghi nhận & cập nhật thông tin"
                      >
                        {loadingDetailId === card.incident_id ? (
                          <Loader2 className="w-3.5 h-3.5 animate-spin" />
                        ) : (
                          <History className="w-3.5 h-3.5" />
                        )}
                        <span>Lịch sử</span>
                      </button>
                      <button
                        type="button"
                        disabled={loadingDetailId === card.incident_id}
                        onClick={() => openIncidentModal(card, 'sources')}
                        className="px-2.5 py-1.5 rounded-lg bg-slate-800 hover:bg-slate-700 text-slate-200 border border-slate-700 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-sky-500 transition flex items-center gap-1.5 font-medium disabled:opacity-50"
                        title="Xem chi tiết các tin nguồn & tách sự cố"
                      >
                        {loadingDetailId === card.incident_id ? (
                          <Loader2 className="w-3.5 h-3.5 text-sky-400 animate-spin" />
                        ) : (
                          <Split className="w-3.5 h-3.5 text-sky-400" />
                        )}
                        <span>Chi tiết / Tách</span>
                      </button>
                      <div className="flex items-center space-x-1 font-mono tabular-nums">
                        <Calendar className="w-3.5 h-3.5" />
                        <span>{formatTimestamp(card.last_seen_at, timezone)}</span>
                      </div>
                      {card.source_url && (
                        <a
                          href={card.source_url}
                          target="_blank"
                          rel="noopener noreferrer"
                          className="px-2.5 py-1.5 rounded-lg bg-sky-500/10 hover:bg-sky-500/20 text-sky-300 border border-sky-500/30 transition flex items-center space-x-1"
                        >
                          <span>Tin gốc #{card.source_message_id}</span>
                          <ExternalLink className="w-3 h-3" />
                        </a>
                      )}
                    </div>
                  </div>

                  {card.summary && (
                    <p className="text-sm text-slate-200 leading-relaxed bg-slate-950/60 p-3.5 rounded-lg border border-slate-800">
                      {card.summary}
                    </p>
                  )}

                  <div className="flex flex-wrap items-center gap-2">
                    {activeProfile === 'sni' && card.profile_data ? (
                      <>
                        {card.profile_data.service && (
                          <span className="px-2 py-0.5 rounded text-xs bg-sky-500/10 text-sky-300 border border-sky-500/20">
                            Dịch vụ: {card.profile_data.service}
                          </span>
                        )}
                        {card.profile_data.symptom && (
                          <span className="px-2 py-0.5 rounded text-xs bg-amber-500/10 text-amber-300 border border-amber-500/20">
                            Triệu chứng: {card.profile_data.symptom}
                          </span>
                        )}
                        {card.profile_data.scope && (
                          <span className="px-2 py-0.5 rounded text-xs bg-slate-800 text-slate-300 border border-slate-700">
                            Phạm vi: {card.profile_data.scope}
                          </span>
                        )}
                        {card.profile_data.reporter && (
                          <span className="px-2 py-0.5 rounded text-xs bg-slate-800 text-slate-300 border border-slate-700">
                            Nguồn phản ánh: {card.profile_data.reporter}
                          </span>
                        )}
                      </>
                    ) : (
                      <>
                        {card.threat_actor && (
                          <span className="px-2 py-0.5 rounded text-xs bg-rose-500/10 text-rose-300 border border-rose-500/25 font-medium flex items-center space-x-1">
                            <ShieldAlert className="w-3 h-3" />
                            <span>Tác nhân: {card.threat_actor}</span>
                          </span>
                        )}
                        {card.malware?.map((m) => (
                          <span
                            key={m}
                            className="px-2 py-0.5 rounded text-xs bg-rose-500/10 text-rose-300 border border-rose-500/25 font-medium flex items-center space-x-1"
                          >
                            <Bug className="w-3 h-3" />
                            <span>Mã độc: {m}</span>
                          </span>
                        ))}
                        {card.cves?.map((cve) => (
                          <span
                            key={cve}
                            className="px-2 py-0.5 rounded text-xs bg-amber-500/10 text-amber-300 border border-amber-500/25 font-mono font-semibold"
                          >
                            {cve}
                          </span>
                        ))}
                        {card.targets?.map((target) => (
                          <span
                            key={target}
                            className="px-2 py-0.5 rounded text-xs bg-sky-500/10 text-sky-300 border border-sky-500/25"
                          >
                            Mục tiêu: {target}
                          </span>
                        ))}
                        {card.affected_products?.map((prod) => (
                          <span
                            key={prod}
                            className="px-2 py-0.5 rounded text-xs bg-slate-800 text-slate-200 border border-slate-700"
                          >
                            Sản phẩm: {prod}
                          </span>
                        ))}
                      </>
                    )}
                  </div>

                  {card.evidence_summary && card.evidence_summary.length > 0 && (
                    <div className="text-xs text-slate-400 pt-1 space-y-1">
                      <div className="font-semibold text-slate-300 uppercase tracking-wider text-[11px]">
                        Bằng chứng trích xuất:
                      </div>
                      <ul className="list-disc list-inside space-y-0.5 pl-1 text-slate-400">
                        {card.evidence_summary.map((fact, idx) => (
                          <li key={idx} className="truncate">
                            {fact}
                          </li>
                        ))}
                      </ul>
                    </div>
                  )}
                </div>
              ))}

              {page.total > 0 && (
                <div className="flex items-center justify-between pt-2 text-xs text-slate-400 tabular-nums">
                  <span>
                    Hiển thị {page.incidents.length} / {page.total} sự cố
                  </span>
                  <div className="flex gap-2">
                    <button
                      type="button"
                      onClick={previousPage}
                      disabled={cursorHistory.length === 0}
                      className="inline-flex items-center gap-1 rounded-lg border border-slate-700 px-3 py-1.5 disabled:cursor-not-allowed disabled:opacity-40 hover:border-slate-500 text-slate-200"
                    >
                      <ChevronLeft className="h-3.5 w-3.5" /> Trước
                    </button>
                    <button
                      type="button"
                      onClick={() => {
                        if (!page.next_cursor) return;
                        setCursorHistory((history) => [...history, page.next_cursor!]);
                        onLoad(buildQuery({ cursor: page.next_cursor }));
                      }}
                      disabled={!page.next_cursor}
                      className="inline-flex items-center gap-1 rounded-lg border border-slate-700 px-3 py-1.5 disabled:cursor-not-allowed disabled:opacity-40 hover:border-slate-500 text-slate-200"
                    >
                      Sau <ChevronRight className="h-3.5 w-3.5" />
                    </button>
                  </div>
                </div>
              )}
            </div>
          )}

          {/* Floating Merge Action Bar */}
          {selectedIncidents.length >= 2 && (
            <div className="fixed bottom-6 left-1/2 -translate-x-1/2 bg-slate-900 border border-sky-500/40 shadow-2xl rounded-2xl px-6 py-3 flex items-center gap-4 z-40">
              <div className="flex items-center gap-2">
                <GitMerge className="w-4 h-4 text-sky-400" />
                <span className="text-xs font-semibold text-slate-200 tabular-nums">
                  Đã chọn <span className="text-sky-400 font-bold">{selectedIncidents.length}</span> sự cố
                </span>
              </div>
              <button
                type="button"
                onClick={() => {
                  setCanonicalId(selectedIncidents[0]);
                  setMergeModalOpen(true);
                }}
                className="px-4 py-1.5 rounded-lg bg-sky-600 hover:bg-sky-500 text-white font-semibold text-xs transition"
              >
                Gộp thành 1 sự cố
              </button>
              <button
                type="button"
                onClick={() => setSelectedIncidents([])}
                className="px-3 py-1.5 rounded-lg border border-slate-700 hover:bg-slate-800 text-slate-300 text-xs transition"
              >
                Bỏ chọn
              </button>
            </div>
          )}

      {/* Merge Modal */}
      <Modal
        isOpen={mergeModalOpen}
        onClose={() => setMergeModalOpen(false)}
        disableClose={isProcessing}
        title="Gộp sự cố trùng lặp"
        icon={<GitMerge className="w-5 h-5 text-sky-400" />}
        maxWidthClass="max-w-lg"
        footer={
          <>
            <button
              type="button"
              onClick={() => setMergeModalOpen(false)}
              disabled={isProcessing}
              className="px-4 py-2 rounded-lg border border-slate-700 text-xs font-semibold text-slate-300 hover:bg-slate-800"
            >
              Hủy
            </button>
            <button
              type="button"
              onClick={handleMerge}
              disabled={isProcessing}
              className="px-4 py-2 rounded-lg bg-sky-600 hover:bg-sky-500 text-xs font-semibold text-white transition disabled:opacity-50"
            >
              {isProcessing
                ? 'Đang xử lý...'
                : operationPreview?.kind === 'merge'
                ? 'Xác nhận gộp'
                : 'Xem trước kết quả gộp'}
            </button>
          </>
        }
      >
        <div className="space-y-4">
          <p className="text-xs text-slate-300 leading-relaxed">
            Hệ thống sẽ gom toàn bộ tin nguồn, dữ kiện và lịch sử cập nhật của các sự cố phụ vào sự cố chính được chọn bên dưới.
          </p>
          <div className="space-y-1.5">
            <label htmlFor="mbi-merge-canonical" className="text-xs font-semibold text-slate-200 block">
              Chọn sự cố chính giữ lại:
            </label>
            <select
              id="mbi-merge-canonical"
              value={canonicalId}
              onChange={(e) => setCanonicalId(e.target.value)}
              className="w-full bg-slate-950 border border-slate-700 rounded-lg px-3 py-2 text-xs text-slate-100 focus:outline-none focus:ring-2 focus:ring-sky-500"
            >
              {selectedIncidents.map((id) => {
                const matched = page.incidents.find((c) => c.incident_id === id);
                const summarySnippet = matched?.summary ? ` — ${matched.summary.slice(0, 75)}` : '';
                return (
                  <option key={id} value={id}>
                    {id}
                    {summarySnippet}
                  </option>
                );
              })}
            </select>
          </div>
          <div className="bg-slate-950/70 p-3 rounded-lg border border-slate-800 text-xs text-slate-300 space-y-1">
            <div>
              Sự cố giữ lại: <span className="font-mono text-sky-300 font-bold">{canonicalId}</span>
            </div>
            <div>
              Sẽ sáp nhập vào:{' '}
              <span className="font-mono text-slate-200">
                {selectedIncidents.filter((id) => id !== canonicalId).join(', ')}
              </span>
            </div>
          </div>
          {operationPreview?.kind === 'merge' && previewContent}
        </div>
      </Modal>

      {/* Detail, Recording History & Split Modal */}
      <Modal
        isOpen={detailModalIncident !== null}
        onClose={() => setDetailModalIncident(null)}
        disableClose={isProcessing}
        title={detailTab === 'history' ? 'Lịch sử ghi nhận Sự cố' : 'Chi tiết & Tách Sự cố'}
        subtitle={detailModalIncident ? `ID: ${detailModalIncident.incident_id}` : undefined}
        icon={
          detailTab === 'history' ? (
            <History className="w-5 h-5 text-emerald-400" />
          ) : (
            <Split className="w-5 h-5 text-sky-400" />
          )
        }
        maxWidthClass="max-w-3xl"
        bodyClassName="p-5 overflow-y-auto flex-1 space-y-4"
        footer={
          detailModalIncident && (
            <div className="w-full flex items-center justify-between gap-3">
              <span className="text-xs text-slate-400 tabular-nums">
                {detailTab === 'history'
                  ? `Tổng ${(detailModalIncident.history_entries || []).length} mốc sự kiện`
                  : `Đã chọn ${splitSelectedObs.length} / ${detailModalIncident.observations?.length || 0} tin nguồn`}
              </span>
              <div className="flex gap-2">
                <button
                  type="button"
                  onClick={() => setDetailModalIncident(null)}
                  disabled={isProcessing}
                  className="px-4 py-1.5 rounded-lg border border-slate-700 text-xs font-semibold text-slate-300 hover:bg-slate-800"
                >
                  Đóng
                </button>
                {detailTab === 'sources' && (
                  <button
                    type="button"
                    onClick={handleSplit}
                    disabled={
                      isProcessing ||
                      splitSelectedObs.length === 0 ||
                      splitSelectedObs.length === (detailModalIncident.observations?.length || 0)
                    }
                    className="px-4 py-1.5 rounded-lg bg-sky-600 hover:bg-sky-500 text-xs font-semibold text-white transition disabled:opacity-40"
                    title={
                      splitSelectedObs.length === (detailModalIncident.observations?.length || 0)
                        ? 'Không thể tách tất cả tin nguồn khỏi sự cố'
                        : ''
                    }
                  >
                    {isProcessing
                      ? 'Đang xử lý...'
                      : operationPreview?.kind === 'split'
                      ? 'Xác nhận tách'
                      : 'Xem trước tách'}
                  </button>
                )}
              </div>
            </div>
          )
        }
      >
        {detailModalIncident && (
          <>
            <div className="flex flex-wrap items-center justify-between gap-2 border-b border-slate-800 pb-3">
              <div className="inline-flex rounded-xl bg-slate-950 border border-slate-800 p-1">
                <button
                  type="button"
                  onClick={() => setDetailTab('history')}
                  className={`px-3 py-1.5 rounded-lg text-xs font-medium flex items-center gap-1.5 transition ${
                    detailTab === 'history'
                      ? 'bg-emerald-600 text-white'
                      : 'text-slate-300 hover:text-white'
                  }`}
                >
                  <History className="w-3.5 h-3.5" />
                  <span>Lịch sử ghi nhận ({(detailModalIncident.history_entries || []).length})</span>
                </button>
                <button
                  type="button"
                  onClick={() => setDetailTab('sources')}
                  className={`px-3 py-1.5 rounded-lg text-xs font-medium flex items-center gap-1.5 transition ${
                    detailTab === 'sources'
                      ? 'bg-sky-600 text-white'
                      : 'text-slate-300 hover:text-white'
                  }`}
                >
                  <Split className="w-3.5 h-3.5" />
                  <span>Tin nguồn & Tách sự cố ({detailModalIncident.observations?.length || 0})</span>
                </button>
              </div>
            </div>

            {detailTab === 'history' ? (
              (() => {
                const rawEntries: IncidentHistoryEntry[] = detailModalIncident.history_entries || [];
                const filteredEntries = rawEntries.filter((entry) => {
                  if (historyFilter === 'ingest') {
                    return ['initial', 'update', 'confirmation', 'duplicate', 'observation'].includes(
                      entry.event_type
                    );
                  }
                  if (historyFilter === 'telegram') return entry.event_type === 'alert_sent';
                  if (historyFilter === 'ops') return entry.event_type === 'operation';
                  return true;
                });
                const orderedEntries = historyAscending
                  ? filteredEntries
                  : [...filteredEntries].reverse();

                const badgeStyle = (eventType: IncidentHistoryEntry['event_type']) => {
                  switch (eventType) {
                    case 'initial':
                      return {
                        dot: 'bg-sky-400 ring-sky-400/25',
                        badge: 'bg-sky-500/15 text-sky-300 border-sky-500/30',
                      };
                    case 'update':
                      return {
                        dot: 'bg-emerald-400 ring-emerald-400/25',
                        badge: 'bg-emerald-500/15 text-emerald-300 border-emerald-500/30',
                      };
                    case 'confirmation':
                      return {
                        dot: 'bg-teal-400 ring-teal-400/25',
                        badge: 'bg-teal-500/15 text-teal-300 border-teal-500/30',
                      };
                    case 'alert_sent':
                      return {
                        dot: 'bg-indigo-400 ring-indigo-400/25',
                        badge: 'bg-indigo-500/15 text-indigo-300 border-indigo-500/30',
                      };
                    case 'operation':
                      return {
                        dot: 'bg-amber-400 ring-amber-400/25',
                        badge: 'bg-amber-500/15 text-amber-300 border-amber-500/30',
                      };
                    default:
                      return {
                        dot: 'bg-slate-400 ring-slate-400/25',
                        badge: 'bg-slate-800 text-slate-300 border-slate-700',
                      };
                  }
                };

                return (
                  <div className="space-y-4">
                    <div className="grid grid-cols-2 sm:grid-cols-5 gap-2.5 text-xs">
                      <div className="p-2.5 rounded-xl bg-slate-950/70 border border-slate-800">
                        <div className="text-[11px] text-slate-400">Ghi nhận đầu tiên</div>
                        <div className="font-mono text-slate-200 mt-0.5 tabular-nums">
                          {formatTimestamp(detailModalIncident.first_seen_at, timezone)}
                        </div>
                      </div>
                      <div className="p-2.5 rounded-xl bg-slate-950/70 border border-slate-800">
                        <div className="text-[11px] text-slate-400">Cập nhật gần nhất</div>
                        <div className="font-mono text-slate-200 mt-0.5 tabular-nums">
                          {formatTimestamp(detailModalIncident.last_seen_at, timezone)}
                        </div>
                      </div>
                      <div className="p-2.5 rounded-xl bg-slate-950/70 border border-slate-800">
                        <div className="text-[11px] text-slate-400">Tin nguồn</div>
                        <div className="font-bold text-sky-300 mt-0.5 tabular-nums">
                          {detailModalIncident.observations?.length || 0}
                        </div>
                      </div>
                      <div className="p-2.5 rounded-xl bg-slate-950/70 border border-slate-800">
                        <div className="text-[11px] text-slate-400">Bổ sung delta</div>
                        <div className="font-bold text-emerald-300 mt-0.5 tabular-nums">
                          {detailModalIncident.revisions?.length || 0}
                        </div>
                      </div>
                      <div className="p-2.5 rounded-xl bg-slate-950/70 border border-slate-800">
                        <div className="text-[11px] text-slate-400">Đã gửi Telegram</div>
                        <div className="font-bold text-indigo-300 mt-0.5 tabular-nums">
                          {(detailModalIncident.sent_alerts || []).length}
                        </div>
                      </div>
                    </div>

                    <div className="flex flex-wrap items-center justify-between gap-2 text-xs">
                      <div className="flex flex-wrap gap-1.5">
                        {(
                          [
                            ['all', 'Tất cả'],
                            ['ingest', 'Tin ghi nhận'],
                            ['telegram', 'Đã gửi Telegram'],
                            ['ops', 'Thao tác'],
                          ] as const
                        ).map(([fid, label]) => (
                          <button
                            key={fid}
                            type="button"
                            onClick={() => setHistoryFilter(fid)}
                            className={`px-2.5 py-1 rounded-lg border text-xs transition ${
                              historyFilter === fid
                                ? 'bg-sky-500/20 text-sky-300 border-sky-500/40 font-semibold'
                                : 'bg-slate-950 text-slate-300 border-slate-800 hover:border-slate-700'
                            }`}
                          >
                            {label}
                          </button>
                        ))}
                      </div>
                      <button
                        type="button"
                        onClick={() => setHistoryAscending((prev) => !prev)}
                        className="inline-flex items-center gap-1.5 px-2.5 py-1 rounded-lg border border-slate-800 bg-slate-950 text-slate-300 hover:border-slate-700 transition"
                      >
                        <ArrowUpDown className="w-3.5 h-3.5 text-slate-400" />
                        <span>{historyAscending ? 'Cũ nhất trước' : 'Mới nhất trước'}</span>
                      </button>
                    </div>

                    {orderedEntries.length === 0 ? (
                      <div className="p-8 text-center rounded-xl border border-slate-800 bg-slate-950/60 text-xs text-slate-400">
                        Không có mốc lịch sử nào thuộc nhóm đang lọc.
                      </div>
                    ) : (
                      <div className="relative pl-5 space-y-3 before:content-[''] before:absolute before:left-[7px] before:top-2 before:bottom-2 before:w-px before:bg-slate-800">
                        {orderedEntries.map((entry) => {
                          const style = badgeStyle(entry.event_type);
                          return (
                            <div key={entry.id} className="relative">
                              <span
                                className={`absolute -left-5 top-3 w-3.5 h-3.5 rounded-full ring-4 ${style.dot}`}
                              />
                              <div className="p-3.5 rounded-xl bg-slate-950/70 border border-slate-800 space-y-2 text-xs">
                                <div className="flex flex-wrap items-center justify-between gap-2">
                                  <div className="flex flex-wrap items-center gap-2">
                                    <span
                                      className={`px-2 py-0.5 rounded-md border font-semibold text-[11px] ${style.badge}`}
                                    >
                                      {entry.title}
                                    </span>
                                    {entry.message_id != null &&
                                      (entry.source_url ? (
                                        <a
                                          href={entry.source_url}
                                          target="_blank"
                                          rel="noopener noreferrer"
                                          className="inline-flex items-center gap-1 font-mono text-sky-400 hover:underline"
                                        >
                                          <span>Tin #{entry.message_id}</span>
                                          <ExternalLink className="w-3 h-3" />
                                        </a>
                                      ) : (
                                        <span className="font-mono text-slate-300">
                                          Tin #{entry.message_id}
                                        </span>
                                      ))}
                                    {entry.telegram_message_id != null && (
                                      <span className="inline-flex items-center gap-1 font-mono text-indigo-300">
                                        <Send className="w-3 h-3" />
                                        <span>Telegram #{entry.telegram_message_id}</span>
                                        {entry.reply_to_message_id != null && (
                                          <span className="text-slate-400">
                                            (reply #{entry.reply_to_message_id})
                                          </span>
                                        )}
                                      </span>
                                    )}
                                    {entry.actor && (
                                      <span className="text-amber-300 font-mono">
                                        bởi {entry.actor}
                                      </span>
                                    )}
                                  </div>
                                  <span className="font-mono text-[11px] text-slate-400 tabular-nums">
                                    {entry.timestamp ? formatTimestamp(entry.timestamp, timezone) : 'Chưa rõ'}
                                  </span>
                                </div>

                                {entry.matched_rule_ids && entry.matched_rule_ids.length > 0 && (
                                  <div className="flex flex-wrap gap-1">
                                    {entry.matched_rule_ids.map((rid) => (
                                      <span
                                        key={rid}
                                        className="px-1.5 py-0.5 rounded bg-slate-900 border border-slate-800 font-mono text-[10px] text-slate-300"
                                      >
                                        {rid}
                                      </span>
                                    ))}
                                  </div>
                                )}

                                {entry.summary && (
                                  <p className="text-slate-200 whitespace-pre-line leading-relaxed">
                                    {entry.summary}
                                  </p>
                                )}

                                {entry.added_facts && entry.added_facts.length > 0 && (
                                  <div className="rounded-lg bg-emerald-950/25 border border-emerald-500/25 p-2.5 space-y-1">
                                    <div className="text-[11px] font-semibold text-emerald-300 uppercase tracking-wider">
                                      Thông tin mới ghi nhận
                                    </div>
                                    <ul className="space-y-1 text-slate-200">
                                      {entry.added_facts.map((fact, fIdx) => (
                                        <li key={fact.fact_id || fIdx} className="leading-relaxed">
                                          <span className="font-mono text-emerald-300">
                                            {fact.type}
                                          </span>
                                          : {fact.value}
                                        </li>
                                      ))}
                                    </ul>
                                  </div>
                                )}

                                {entry.raw_text && (
                                  <details className="rounded-lg border border-slate-800 bg-slate-900/60 p-2 text-xs">
                                    <summary className="cursor-pointer select-none font-medium text-sky-300 hover:text-sky-200">
                                      Xem nội dung tin gốc
                                    </summary>
                                    <pre className="mt-2 whitespace-pre-wrap break-words font-sans text-slate-300 leading-relaxed max-h-48 overflow-y-auto">
                                      {entry.raw_text}
                                    </pre>
                                  </details>
                                )}
                              </div>
                            </div>
                          );
                        })}
                      </div>
                    )}
                  </div>
                );
              })()
            ) : (
              <>
                <section className="text-xs text-slate-300 space-y-1.5 bg-slate-950/60 border border-slate-800 rounded-xl p-3.5">
                  <h4 className="font-semibold text-slate-100">Dữ kiện & Lịch sử đính chính</h4>
                  {(detailModalIncident.fact_history || detailModalIncident.current_facts).map((fact, index) => (
                    <p key={fact.fact_id || index} className="leading-relaxed">
                      <span className="font-mono text-sky-300">{fact.type}</span>: {fact.value} ·{' '}
                      {fact.claim_status || 'Chưa rõ'} · {fact.status || 'legacy'} · Nguồn:{' '}
                      {(fact.evidence || []).join(', ') || 'Chưa rõ'}
                    </p>
                  ))}
                </section>

                <div className="text-xs text-slate-300">
                  Chọn các tin nguồn bị gom nhầm dưới đây và bấm{' '}
                  <span className="font-semibold text-sky-400">&quot;Xem trước tách&quot;</span> để tách thành sự cố độc lập.
                </div>

                <div className="space-y-2.5">
                  <div className="text-xs font-bold text-slate-300 uppercase tracking-wider">
                    Danh sách tin nguồn ({detailModalIncident.observations?.length || 0}):
                  </div>
                  {detailModalIncident.observations?.map((obs) => (
                    <div
                      key={obs.message_id}
                      className={`p-3.5 rounded-xl border text-xs transition flex items-start gap-3 ${
                        splitSelectedObs.includes(obs.message_id)
                          ? 'bg-sky-950/30 border-sky-500/50'
                          : 'bg-slate-950/60 border-slate-800 hover:border-slate-700'
                      }`}
                    >
                      <input
                        type="checkbox"
                        checked={splitSelectedObs.includes(obs.message_id)}
                        onChange={(e) => {
                          if (e.target.checked) {
                            setSplitSelectedObs([...splitSelectedObs, obs.message_id]);
                          } else {
                            setSplitSelectedObs(splitSelectedObs.filter((id) => id !== obs.message_id));
                          }
                        }}
                        aria-label={`Chọn tin nguồn #${obs.message_id} để tách`}
                        className="w-4 h-4 rounded border-slate-700 bg-slate-900 text-sky-600 focus:ring-sky-500 mt-0.5 cursor-pointer"
                      />
                      <div className="flex-1 space-y-2 min-w-0">
                        <div className="flex flex-wrap items-center justify-between gap-2">
                          <span className="font-bold text-white font-mono">Tin nhắn #{obs.message_id}</span>
                          <span className="px-2 py-0.5 rounded bg-slate-800 text-slate-200 font-mono text-[11px]">
                            {obs.decision}
                          </span>
                        </div>

                        <div className="grid grid-cols-1 sm:grid-cols-2 gap-1.5 text-[11px] text-slate-300 bg-slate-900/80 border border-slate-800 rounded-lg p-2 font-mono">
                          <div>Lý do: {obs.reason_codes.join(', ') || 'Không có audit lịch sử'}</div>
                          <div>Rule: {obs.matched_rule_ids.join(', ') || 'Chưa rõ'}</div>
                          <div>Độ tin cậy: {obs.identity_confidence ?? 'Chưa rõ'}</div>
                          <div>Ứng viên: {obs.candidate_ids.join(', ') || 'Không có'}</div>
                          {obs.identity_shadow?.mode && (
                            <div className="sm:col-span-2 text-amber-300">
                              Shadow: {obs.identity_shadow.decision} · {obs.identity_shadow.reason} ·{' '}
                              {obs.identity_shadow.typed_identities?.map((i) => `${i.type}:${i.value}`).join(', ')}
                            </div>
                          )}
                        </div>

                        {obs.canonical_summary && (
                          <p className="text-slate-200 leading-relaxed">{obs.canonical_summary}</p>
                        )}
                        {obs.raw_text && (
                          <details className="rounded-lg border border-slate-800 bg-slate-950/60 p-2.5 text-xs">
                            <summary className="cursor-pointer select-none font-medium text-sky-300 hover:text-sky-200">
                              Xem nội dung tin gốc đã đọc
                            </summary>
                            <pre className="mt-2 whitespace-pre-wrap break-words font-sans text-slate-300 leading-relaxed max-h-60 overflow-y-auto">
                              {obs.raw_text}
                            </pre>
                          </details>
                        )}
                        {obs.canonical_url && (
                          <a
                            href={obs.canonical_url}
                            target="_blank"
                            rel="noopener noreferrer"
                            className="inline-flex items-center gap-1 text-xs text-sky-400 hover:underline break-all"
                          >
                            <span>{obs.canonical_url}</span>
                            <ExternalLink className="w-3 h-3 shrink-0" />
                          </a>
                        )}
                      </div>
                    </div>
                  ))}
                </div>

                {operationPreview?.kind === 'split' && previewContent}
              </>
            )}
          </>
        )}
      </Modal>
    </div>
  );
};
