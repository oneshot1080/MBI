import React, { useEffect, useState, useRef } from 'react';
import { IncidentWorkflowPanel } from '../components/IncidentWorkflowPanel';
import {
  Search,
  AlertOctagon,
  ExternalLink,
  ShieldAlert,
  Bug,
  Tag,
  Calendar,
  Layers,
  Info,
  ChevronLeft,
  ChevronRight,
  GitMerge,
  Split,
  X,
  Loader2,
} from 'lucide-react';
import { api } from '../api';
import { IncidentPage, IncidentQuery } from '../types';
import { formatTimestamp, profileDayStart } from '../time';

interface IncidentsPageProps {
  page: IncidentPage;
  activeProfile: string;
  timezone?: string;
  onLoad: (query: IncidentQuery) => void;
  isLoading?: boolean;
}

export const IncidentsPage: React.FC<IncidentsPageProps> = ({
  page,
  activeProfile,
  timezone,
  onLoad,
  isLoading = false,
}) => {
  const [searchTerm, setSearchTerm] = useState('');
  const [severityFilter, setSeverityFilter] = useState('all');
  const [from, setFrom] = useState('');
  const [to, setTo] = useState('');
  const [sort, setSort] = useState<'severity' | 'latest'>('severity');
  const [cursorHistory, setCursorHistory] = useState<string[]>([]);

  // Merge & Split state
  const [selectedIncidents, setSelectedIncidents] = useState<string[]>([]);
  const [mergeModalOpen, setMergeModalOpen] = useState(false);
  const [canonicalId, setCanonicalId] = useState('');
  const [detailModalIncident, setDetailModalIncident] = useState<import('../types').IncidentDetail | null>(null);
  const [splitSelectedObs, setSplitSelectedObs] = useState<number[]>([]);
  const [isProcessing, setIsProcessing] = useState(false);
  const [operationPreview, setOperationPreview] = useState<import('../types').IncidentOperationPreview | null>(null);
  const [operationReason, setOperationReason] = useState('');
  const [unreadOnly, setUnreadOnly] = useState(false);

  const isFirstRender = useRef(true);
  useEffect(() => {
    if (isFirstRender.current) {
      isFirstRender.current = false;
      return;
    }
    const timer = setTimeout(() => {
      setCursorHistory([]);
      onLoad(query());
    }, 350);
    return () => clearTimeout(timer);
  }, [searchTerm]);

  useEffect(() => { setOperationPreview(null); }, [canonicalId, selectedIncidents, splitSelectedObs, activeProfile]);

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
        setOperationPreview(await api.incidentWorkflow(activeProfile, 'merge/preview', { canonical_id: canonicalId, merge_ids: mergeIds }));
        return;
      }
      if (!operationReason.trim()) return;
      await api.incidentWorkflow(activeProfile, 'merge', { ...operationPreview.args, version: operationPreview.version, reason: operationReason });
      setMergeModalOpen(false);
      setSelectedIncidents([]);
      onLoad(query());
    } catch (err: any) {
      alert('Lỗi gộp sự cố: ' + (err?.message || err));
    } finally {
      setIsProcessing(false);
    }
  };

  const handleSplit = async () => {
    if (!detailModalIncident || splitSelectedObs.length === 0) return;
    setIsProcessing(true);
    try {
      if (!operationPreview || operationPreview.kind !== 'split') {
        setOperationPreview(await api.incidentWorkflow(activeProfile, 'split/preview', { incident_id: detailModalIncident.incident_id, observation_ids: splitSelectedObs }));
        return;
      }
      if (!operationReason.trim()) return;
      await api.incidentWorkflow(activeProfile, 'split', { ...operationPreview.args, version: operationPreview.version, reason: operationReason });
      setDetailModalIncident(null);
      setSplitSelectedObs([]);
      onLoad(query());
    } catch (err: any) {
      alert('Lỗi tách sự cố: ' + (err?.message || err));
    } finally {
      setIsProcessing(false);
    }
  };

  const query = (cursor?: string): IncidentQuery => ({
    search: searchTerm || undefined,
    severity: severityFilter === 'all' ? undefined : severityFilter,
    from: from ? new Date(from).toISOString() : undefined,
    to: to ? new Date(to).toISOString() : undefined,
    sort,
    cursor,
    unread: unreadOnly || undefined,
  });

  const applyFilters = () => {
    setCursorHistory([]);
    onLoad(query());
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
    onLoad({ ...query(), from: start.toISOString(), to: now.toISOString() });
  };

  const showLatest = () => {
    setSort('latest');
    setCursorHistory([]);
    onLoad({ ...query(), sort: 'latest' });
  };

  const previousPage = () => {
    const history = cursorHistory.slice(0, -1);
    setCursorHistory(history);
    onLoad(query(history[history.length - 1]));
  };

  const getSeverityBadge = (sev: string) => {
    const s = sev.toLowerCase();
    if (s.includes('critical') || s.includes('nghiêm trọng')) {
      return (
        <span className="px-2.5 py-0.5 rounded-full text-xs font-bold uppercase tracking-wider bg-rose-500/10 text-rose-400 border border-rose-500/30">
          Critical
        </span>
      );
    }
    if (s.includes('high') || s.includes('cao')) {
      return (
        <span className="px-2.5 py-0.5 rounded-full text-xs font-bold uppercase tracking-wider bg-amber-500/10 text-amber-400 border border-amber-500/30">
          High
        </span>
      );
    }
    if (s.includes('medium') || s.includes('trung bình')) {
      return (
        <span className="px-2.5 py-0.5 rounded-full text-xs font-bold uppercase tracking-wider bg-sky-500/10 text-sky-400 border border-sky-500/30">
          Medium
        </span>
      );
    }
    if (s === 'unknown') {
      return (
        <span className="px-2.5 py-0.5 rounded-full text-xs font-bold uppercase tracking-wider bg-slate-700/50 text-slate-300 border border-slate-600/30">
          Chưa xác định
        </span>
      );
    }
    return (
      <span className="px-2.5 py-0.5 rounded-full text-xs font-bold uppercase tracking-wider bg-slate-700/50 text-slate-300 border border-slate-600/30">
        {sev}
      </span>
    );
  };

  const previewContent = operationPreview && <div className="border border-amber-700 rounded p-3 space-y-2 text-xs text-amber-200">
    <p>Phạm vi: {operationPreview.incident_ids.join(', ')} · Tin: {operationPreview.observations.join(', ')}</p>
    <p>{Object.entries(operationPreview.counts).map(([table, count]) => `${table}: ${count}`).join(' · ')}</p>
    <p>Checkpoint/outbox được giữ; không gửi tin. Dữ liệu đổi sau preview sẽ yêu cầu tải lại.</p>
    <label>Lý do thao tác <input className="bg-slate-800 rounded p-2 w-full mt-1" value={operationReason} onChange={e => setOperationReason(e.target.value)} /></label>
  </div>;
  return (
    <div className="space-y-6">
      {/* Header and Controls */}
      <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-4">
        <div>
          <div className="flex items-center space-x-2">
            <h2 className="text-xl font-bold text-white tracking-wide">
              Dòng Sự Kiện & Tình Báo (Incidents Feed)
            </h2>
            <span className="px-2 py-0.5 rounded text-xs font-semibold uppercase bg-sky-500/20 text-sky-400 border border-sky-500/30">
              {activeProfile.toUpperCase()}
            </span>
          </div>
          <p className="text-xs text-slate-400 mt-1">
            Tổng hợp các sự cố an ninh trích xuất tự động từ tin nhắn nguồn Telegram.
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-3">
          {/* Search Bar */}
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
              className="bg-slate-900 border border-slate-800 rounded-lg pl-9 pr-8 py-1.5 text-xs text-slate-200 placeholder:text-slate-500 focus:outline-none focus:border-sky-500 w-64"
            />
            {searchTerm && (
              <button
                type="button"
                onClick={() => {
                  setSearchTerm('');
                  setCursorHistory([]);
                  onLoad({
                    search: undefined,
                    severity: severityFilter === 'all' ? undefined : severityFilter,
                    from: from ? new Date(from).toISOString() : undefined,
                    to: to ? new Date(to).toISOString() : undefined,
                    sort,
                    unread: unreadOnly || undefined,
                  });
                }}
                className="absolute right-2.5 top-1/2 -translate-y-1/2 text-slate-400 hover:text-slate-200"
                title="Xóa tìm kiếm"
              >
                <X className="w-3.5 h-3.5" />
              </button>
            )}
          </div>

          {/* Severity Filter */}
          <div className="flex items-center bg-slate-900 border border-slate-800 rounded-lg p-1">
            {['all', 'critical', 'high', 'medium', 'low'].map((s) => (
              <button
                key={s}
                onClick={() => setSeverityFilter(s)}
                className={`px-2.5 py-1 rounded text-xs font-medium capitalize transition ${
                  severityFilter === s
                    ? 'bg-sky-600 text-white shadow-sm'
                    : 'text-slate-400 hover:text-slate-200'
                }`}
              >
                {s}
              </button>
            ))}
          </div>
          <input type="datetime-local" value={from} onChange={(e) => setFrom(e.target.value)} className="bg-slate-900 border border-slate-800 rounded-lg px-2.5 py-1.5 text-xs text-slate-200" aria-label="Từ thời điểm" />
          <input type="datetime-local" value={to} onChange={(e) => setTo(e.target.value)} className="bg-slate-900 border border-slate-800 rounded-lg px-2.5 py-1.5 text-xs text-slate-200" aria-label="Đến thời điểm" />
          <button onClick={showToday} className="rounded-lg border border-slate-700 px-3 py-1.5 text-xs font-semibold text-slate-200 hover:border-sky-500 hover:text-sky-300">Hôm nay</button>
          <button onClick={showLatest} className={`rounded-lg border px-3 py-1.5 text-xs font-semibold ${sort === 'latest' ? 'border-sky-500 bg-sky-500/10 text-sky-300' : 'border-slate-700 text-slate-200 hover:border-sky-500 hover:text-sky-300'}`}>Mới nhất</button>
          <button onClick={applyFilters} disabled={isLoading} className="rounded-lg bg-sky-600 px-3 py-1.5 text-xs font-semibold text-white hover:bg-sky-500 disabled:opacity-50 flex items-center space-x-1.5">
            {isLoading && <Loader2 className="w-3 h-3 animate-spin" />}
            <span>Áp dụng</span>
          </button>
        </div>
      </div>

      {/* Incidents List */}
      {isLoading ? (
        <div className="bg-slate-900/40 border border-slate-800/80 rounded-xl p-12 text-center text-slate-400 flex flex-col items-center justify-center space-y-3">
          <Loader2 className="w-7 h-7 text-sky-400 animate-spin" />
          <p className="text-sm">Đang tải dữ liệu...</p>
        </div>
      ) : page.incidents.length === 0 ? (
        <div className="bg-slate-900/40 border border-slate-800/80 rounded-xl p-12 text-center text-slate-500 space-y-2">
          <Info className="w-8 h-8 mx-auto text-slate-600" />
          <p className="text-sm">Không tìm thấy sự kiện nào phù hợp với bộ lọc.</p>
        </div>
      ) : (
        <div className="space-y-4">
          {page.incidents.map((card) => (
            <div
              key={card.incident_id}
              className="bg-slate-900/70 border border-slate-800 rounded-xl p-5 hover:border-slate-700 transition space-y-3.5 shadow-sm"
            >
              {/* Card Top Row */}
              <div className="flex flex-wrap items-center justify-between gap-2">
                <div className="flex items-center space-x-3">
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
                    className="w-4 h-4 rounded border-slate-700 bg-slate-950 text-sky-600 focus:ring-sky-500 cursor-pointer"
                    title="Chọn để gộp sự cố"
                  />
                  {getSeverityBadge(card.severity)}
                  <span className="text-sm font-bold text-white tracking-wide">
                    {card.legacy_rule_trace_missing ? (
                      <span className="text-xs text-amber-400 font-normal">
                        Dữ liệu lịch sử chưa có rule trace
                      </span>
                    ) : (
                      <span>Rules matched: {card.matched_rules.map((rule) => rule.id).join(', ') || 'Chưa có dữ liệu rule'}</span>
                    )}
                  </span>
                  <span className="text-xs font-mono text-slate-400">
                    ID: {card.incident_id}
                    {card.unread && <span className="ml-2 text-sky-300">● Cập nhật chưa xem</span>}
                  </span>
                  <span className="inline-flex items-center gap-1 text-xs text-slate-400">
                    <Layers className="h-3.5 w-3.5" /> {card.observation_count} tin nguồn
                  </span>
                </div>

                <div className="flex items-center space-x-3 text-xs text-slate-400">
                  <button
                    onClick={async () => {
                      try {
                        const detail = await api.getIncidentDetail(activeProfile, card.incident_id);
                        setDetailModalIncident(detail);
                        setSplitSelectedObs([]);
                        if (detail.read_state) {
                          await api.incidentWorkflow(activeProfile, `${encodeURIComponent(detail.incident_id)}/read`, { sequence: detail.read_state.sequence });
                          onLoad(query());
                        }
                      } catch (err: any) {
                        alert('Không thể tải chi tiết: ' + (err?.message || err));
                      }
                    }}
                    className="px-2.5 py-1 rounded bg-slate-800 hover:bg-slate-700 text-slate-300 border border-slate-700 transition flex items-center gap-1 font-medium"
                    title="Xem chi tiết các tin nguồn & tách sự cố"
                  >
                    <Split className="w-3 h-3 text-sky-400" />
                    <span>Chi tiết / Tách</span>
                  </button>
                  <div className="flex items-center space-x-1 font-mono">
                    <Calendar className="w-3.5 h-3.5" />
                    <span>{formatTimestamp(card.last_seen_at, timezone)}</span>
                  </div>
                  {card.source_url && (
                    <a
                      href={card.source_url}
                      target="_blank"
                      rel="noopener noreferrer"
                      className="px-2 py-1 rounded bg-sky-500/10 hover:bg-sky-500/20 text-sky-400 border border-sky-500/20 transition flex items-center space-x-1"
                    >
                      <span>Tin gốc #{card.source_message_id}</span>
                      <ExternalLink className="w-3 h-3" />
                    </a>
                  )}
                </div>
              </div>

              {/* Summary */}
              {card.summary && (
                <p className="text-xs text-slate-300 leading-relaxed bg-slate-950/40 p-3 rounded-lg border border-slate-800/60">
                  {card.summary}
                </p>
              )}

              {/* Tags Row */}
              <div className="flex flex-wrap items-center gap-2 pt-1">
                {activeProfile === 'sni' && card.profile_data ? (
                  <>
                    {card.profile_data.service && (
                      <span className="px-2 py-0.5 rounded text-xs bg-indigo-500/10 text-indigo-300 border border-indigo-500/20 font-sans">
                        Dịch vụ: {card.profile_data.service}
                      </span>
                    )}
                    {card.profile_data.symptom && (
                      <span className="px-2 py-0.5 rounded text-xs bg-sky-500/10 text-sky-300 border border-sky-500/20 font-sans">
                        Triệu chứng: {card.profile_data.symptom}
                      </span>
                    )}
                    {card.profile_data.scope && (
                      <span className="px-2 py-0.5 rounded text-xs bg-purple-500/10 text-purple-300 border border-purple-500/20 font-sans">
                        Phạm vi: {card.profile_data.scope}
                      </span>
                    )}
                    {card.profile_data.reporter && (
                      <span className="px-2 py-0.5 rounded text-xs bg-slate-500/10 text-slate-300 border border-slate-500/20 font-sans">
                        Nguồn phản ánh: {card.profile_data.reporter}
                      </span>
                    )}
                  </>
                ) : (
                  <>
                    {card.threat_actor && (
                      <span className="px-2 py-0.5 rounded text-xs bg-rose-500/10 text-rose-300 border border-rose-500/20 font-medium flex items-center space-x-1">
                        <ShieldAlert className="w-3 h-3" />
                        <span>Actor: {card.threat_actor}</span>
                      </span>
                    )}

                    {card.malware?.map((m) => (
                      <span
                        key={m}
                        className="px-2 py-0.5 rounded text-xs bg-purple-500/10 text-purple-300 border border-purple-500/20 font-medium flex items-center space-x-1"
                      >
                        <Bug className="w-3 h-3" />
                        <span>Malware: {m}</span>
                      </span>
                    ))}

                    {card.cves?.map((cve) => (
                      <span
                        key={cve}
                        className="px-2 py-0.5 rounded text-xs bg-amber-500/10 text-amber-300 border border-amber-500/20 font-mono font-semibold"
                      >
                        {cve}
                      </span>
                    ))}

                    {card.targets?.map((target) => (
                      <span
                        key={target}
                        className="px-2 py-0.5 rounded text-xs bg-sky-500/10 text-sky-300 border border-sky-500/20 font-sans"
                      >
                        Target: {target}
                      </span>
                    ))}

                    {card.affected_products?.map((prod) => (
                      <span
                        key={prod}
                        className="px-2 py-0.5 rounded text-xs bg-indigo-500/10 text-indigo-300 border border-indigo-500/20 font-sans"
                      >
                        Product: {prod}
                      </span>
                    ))}
                  </>
                )}
              </div>

              {/* Evidence / Facts List */}
              {card.evidence_summary && card.evidence_summary.length > 0 && (
                <div className="text-[11px] text-slate-400 pt-1 space-y-1">
                  <div className="font-semibold text-slate-400 uppercase tracking-wider text-[10px]">
                    Bằng chứng & Dữ kiện trích xuất:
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
            <div className="flex items-center justify-between pt-2 text-xs text-slate-400">
              <span>Hiển thị {page.incidents.length} / {page.total} incidents</span>
              <div className="flex gap-2">
                <button
                  onClick={previousPage}
                  disabled={cursorHistory.length === 0}
                  className="inline-flex items-center gap-1 rounded-md border border-slate-700 px-2 py-1.5 disabled:cursor-not-allowed disabled:opacity-40 hover:border-slate-500"
                >
                  <ChevronLeft className="h-3.5 w-3.5" /> Trước
                </button>
                <button
                  onClick={() => {
                    if (!page.next_cursor) return;
                    setCursorHistory((history) => [...history, page.next_cursor!]);
                    onLoad(query(page.next_cursor));
                  }}
                  disabled={!page.next_cursor}
                  className="inline-flex items-center gap-1 rounded-md border border-slate-700 px-2 py-1.5 disabled:cursor-not-allowed disabled:opacity-40 hover:border-slate-500"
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
        <div className="fixed bottom-6 left-1/2 -translate-x-1/2 bg-slate-900/95 border border-sky-500/40 shadow-2xl backdrop-blur rounded-2xl px-6 py-3 flex items-center gap-4 z-40">
          <div className="flex items-center gap-2">
            <GitMerge className="w-4 h-4 text-sky-400" />
            <span className="text-xs font-semibold text-slate-200">
              Đã chọn <span className="text-sky-400 font-bold">{selectedIncidents.length}</span> sự cố
            </span>
          </div>
          <button
            onClick={() => {
              setCanonicalId(selectedIncidents[0]);
              setMergeModalOpen(true);
            }}
            className="px-4 py-1.5 rounded-lg bg-sky-600 hover:bg-sky-500 text-white font-semibold text-xs transition shadow"
          >
            Gộp thành 1 sự cố (Merge)
          </button>
          <button
            onClick={() => setSelectedIncidents([])}
            className="px-3 py-1.5 rounded-lg border border-slate-700 hover:bg-slate-800 text-slate-400 text-xs transition"
          >
            Bỏ chọn
          </button>
        </div>
      )}

      <IncidentWorkflowPanel key={activeProfile} profile={activeProfile} onChanged={() => onLoad(query())} />
      <label className="flex items-center gap-2 text-sm text-slate-300"><input type="checkbox" checked={unreadOnly} onChange={e => { setUnreadOnly(e.target.checked); setCursorHistory([]); onLoad({ ...query(), unread: e.target.checked || undefined }); }} />Chỉ cập nhật chưa xem</label>
      {/* Merge Confirmation Modal */}
      {mergeModalOpen && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/70 p-4 backdrop-blur-sm">
          <div className="bg-slate-900 border border-slate-700 rounded-2xl max-w-lg w-full p-6 space-y-4 shadow-2xl">
            <div className="flex items-center justify-between">
              <div className="flex items-center gap-2">
                <GitMerge className="w-5 h-5 text-sky-400" />
                <h3 className="text-base font-bold text-white">Xác nhận Gộp Sự Cố (Merge)</h3>
              </div>
              <button onClick={() => setMergeModalOpen(false)} className="text-slate-400 hover:text-white">
                <X className="w-5 h-5" />
              </button>
            </div>
            <p className="text-xs text-slate-300">
              Hệ thống sẽ gom toàn bộ tin nguồn, dữ kiện và lịch sử cập nhật của các sự cố phụ vào sự cố chính được chọn dưới đây. Các sự cố phụ sau đó sẽ được dọn dẹp.
            </p>
            <div className="space-y-2">
              <label className="text-xs font-semibold text-slate-300">Chọn Sự Cố Đích (Canonical Incident ID):</label>
              <select
                value={canonicalId}
                onChange={(e) => setCanonicalId(e.target.value)}
                className="w-full bg-slate-950 border border-slate-700 rounded-lg px-3 py-2 text-xs text-slate-200 focus:outline-none focus:border-sky-500 font-mono"
              >
                {selectedIncidents.map((id) => (
                  <option key={id} value={id}>{id}</option>
                ))}
              </select>
            </div>
            <div className="bg-slate-950/60 p-3 rounded-lg border border-slate-800 text-xs text-slate-400 space-y-1">
              <div>Sự cố chính: <span className="font-mono text-sky-300 font-bold">{canonicalId}</span></div>
              <div>Các sự cố sẽ sáp nhập: <span className="font-mono text-slate-300">{selectedIncidents.filter((id) => id !== canonicalId).join(', ')}</span></div>
            </div>
            {operationPreview?.kind === 'merge' && previewContent}
            <div className="flex justify-end gap-3 pt-2">
              <button
                onClick={() => setMergeModalOpen(false)}
                disabled={isProcessing}
                className="px-4 py-2 rounded-lg border border-slate-700 text-xs font-semibold text-slate-300 hover:bg-slate-800"
              >
                Hủy
              </button>
              <button
                onClick={handleMerge}
                disabled={isProcessing}
                className="px-4 py-2 rounded-lg bg-sky-600 hover:bg-sky-500 text-xs font-semibold text-white transition disabled:opacity-50"
              >
                {isProcessing ? 'Đang xử lý...' : operationPreview?.kind === 'merge' ? 'Xác nhận Gộp' : 'Xem trước Gộp'}
              </button>
            </div>
          </div>
        </div>
      )}

      {/* Detail & Split Modal */}
      {detailModalIncident && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/70 p-4 backdrop-blur-sm">
          <div className="bg-slate-900 border border-slate-700 rounded-2xl max-w-2xl w-full max-h-[85vh] flex flex-col p-6 shadow-2xl space-y-4">
            <div className="flex items-center justify-between border-b border-slate-800 pb-3">
              <div className="space-y-1">
                <div className="flex items-center gap-2">
                  <Split className="w-5 h-5 text-sky-400" />
                  <h3 className="text-base font-bold text-white">Chi tiết & Tách Sự Cố</h3>
                </div>
                <div className="text-xs font-mono text-slate-400">ID: {detailModalIncident.incident_id}</div>
              </div>
              <button onClick={() => setDetailModalIncident(null)} className="text-slate-400 hover:text-white">
                <X className="w-5 h-5" />
              </button>
            </div>

            <div className="overflow-y-auto flex-1 space-y-4 pr-1">
              <section className="text-xs text-slate-300 space-y-1">
                <h4 className="font-semibold">Fact và lịch sử đính chính</h4>
                {(detailModalIncident.fact_history || detailModalIncident.current_facts).map((fact, index) => <p key={fact.fact_id || index}>{fact.type}: {fact.value} · {fact.claim_status || 'Không rõ'} · {fact.status || 'legacy'} · Nguồn: {(fact.evidence || []).join(', ') || 'Không rõ'}</p>)}
              </section>
              <div className="text-xs text-slate-300">
                Để tách các tin nguồn bị gom nhầm thành sự cố độc lập mới, hãy tích chọn các tin nguồn dưới đây và bấm <span className="font-semibold text-sky-400">"Tách thành sự cố mới"</span>.
              </div>

              <div className="space-y-2">
                <div className="text-xs font-bold text-slate-300 uppercase tracking-wider">
                  Danh sách tin nguồn ({detailModalIncident.observations?.length || 0}):
                </div>
                {detailModalIncident.observations?.map((obs) => (
                  <div
                    key={obs.message_id}
                    className={`p-3 rounded-lg border text-xs transition flex items-start gap-3 ${
                      splitSelectedObs.includes(obs.message_id)
                        ? 'bg-sky-950/40 border-sky-500/50'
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
                      className="w-4 h-4 rounded border-slate-700 bg-slate-900 text-sky-600 focus:ring-sky-500 mt-0.5 cursor-pointer"
                    />
                    <div className="flex-1 space-y-1">
                      <div className="flex items-center justify-between">
                        <span className="font-bold text-white font-mono">Tin nhắn #{obs.message_id}</span>
                        <span className="text-[10px] px-2 py-0.5 rounded bg-slate-800 text-slate-300 font-mono">
                          {obs.decision}
                          <span className="block text-slate-300">Lý do: {obs.reason_codes.join(', ') || 'Không có audit lịch sử'} · Rule: {obs.matched_rule_ids.join(', ') || 'Không rõ'}</span>
                          <span className="block text-slate-300">Điểm heuristic: {obs.identity_confidence ?? 'Không rõ'} · Candidate: {obs.candidate_ids.join(', ') || 'Không rõ'}</span>
                          <span className="block text-slate-300">Event: {obs.event_time || 'Không rõ'} · Published: {obs.published_at || 'Không rõ'} · Ingested: {obs.ingested_at || 'Không rõ'}</span>
                          {obs.identity_shadow?.mode && <span className="block text-amber-300">Shadow: {obs.identity_shadow.decision} · {obs.identity_shadow.reason} · {obs.identity_shadow.typed_identities?.map(i => `${i.type}:${i.value}`).join(', ')} (không đổi matching)</span>}
                        </span>
                      </div>
                      {obs.canonical_summary && (
                        <p className="text-slate-300">{obs.canonical_summary}</p>
                      )}
                      {obs.canonical_url && (
                        <a
                          href={obs.canonical_url}
                          target="_blank"
                          rel="noopener noreferrer"
                          className="inline-flex items-center gap-1 text-[11px] text-sky-400 hover:underline"
                        >
                          <span>{obs.canonical_url}</span>
                          <ExternalLink className="w-3 h-3" />
                        </a>
                      )}
                    </div>
                  </div>
                ))}
              </div>
            </div>

            {operationPreview?.kind === 'split' && previewContent}
            <div className="flex items-center justify-between border-t border-slate-800 pt-3">
              <span className="text-xs text-slate-400">
                Đã chọn <span className="font-bold text-sky-400">{splitSelectedObs.length}</span> / {detailModalIncident.observations?.length || 0} tin nguồn
              </span>
              <div className="flex gap-2">
                <button
                  onClick={() => setDetailModalIncident(null)}
                  disabled={isProcessing}
                  className="px-4 py-1.5 rounded-lg border border-slate-700 text-xs font-semibold text-slate-300 hover:bg-slate-800"
                >
                  Đóng
                </button>
                <button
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
                  {isProcessing ? 'Đang xử lý...' : operationPreview?.kind === 'split' ? 'Xác nhận Tách' : 'Xem trước Tách'}
                </button>
              </div>
            </div>
          </div>
        </div>
      )}
    </div>
  );
};
