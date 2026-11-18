import React, { useEffect, useState } from 'react';
import {
  ChevronDown,
  ChevronUp,
  Zap,
  Archive,
  RefreshCw,
  AlertTriangle,
  CheckCircle2,
  ExternalLink,
  ShieldAlert,
  Database,
  Filter,
  RotateCcw,
} from 'lucide-react';
import { api } from '../api';
import { IncidentReviewItem } from '../types';

type Queue = {
  items: IncidentReviewItem[];
  total: number;
  high_tier_total?: number;
  next_cursor: number | null;
};

type Operation = {
  operation_id: string;
  kind: string;
  reason: string;
  created_at: string;
  undone_at: string | null;
};

export function IncidentWorkflowPanel({ profile, onChanged }: { profile: string; onChanged: () => void }) {
  const [isExpanded, setIsExpanded] = useState(false);
  const [queue, setQueue] = useState<Queue>({ items: [], total: 0, high_tier_total: 0, next_cursor: null });
  const [operations, setOperations] = useState<Operation[]>([]);
  const [tierFilter, setTierFilter] = useState<'HIGH' | 'ALL'>('HIGH');
  const [hoursFilter, setHoursFilter] = useState<'72' | 'all'>('72');
  const [reasonFilter, setReasonFilter] = useState('');
  const [actionReason, setActionReason] = useState('');
  const [error, setError] = useState('');
  const [message, setMessage] = useState('');
  const [busy, setBusy] = useState(false);
  const [undo, setUndo] = useState<Operation | null>(null);

  const load = async (cursor = 0) => {
    try {
      const params = new URLSearchParams();
      if (cursor > 0) params.set('cursor', String(cursor));
      if (reasonFilter) params.set('reason', reasonFilter);
      if (tierFilter === 'HIGH') params.set('tier', 'HIGH');
      if (hoursFilter === '72') params.set('hours', '72');
      params.set('order', 'desc');

      const data = await api.incidentWorkflow<Queue>(profile, `review?${params.toString()}`);
      setQueue(data);
      const history = await api.incidentWorkflow<{ operations: Operation[] }>(profile, 'operations');
      setOperations(history.operations || []);
      setError('');
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    }
  };

  useEffect(() => {
    void load();
  }, [profile, tierFilter, hoursFilter, reasonFilter]);

  const handleAutoPromote = async () => {
    const hoursNum = hoursFilter === '72' ? 72 : 168;
    if (!window.confirm(`⚡ Xác nhận tự động duyệt các tin quan trọng (CVE/Malware) trong ${hoursNum}h qua thành Incident?`)) return;
    setBusy(true);
    setMessage('');
    setError('');
    try {
      const res = await api.autoPromoteHighTier(profile, hoursNum);
      if (res.promoted_count > 0) {
        setMessage(`🎉 Đã tự động duyệt thành công ${res.promoted_count} tin quan trọng thành Incident!`);
      } else {
        setMessage(`ℹ️ Không có tin quan trọng nào mới cần duyệt trong ${hoursNum}h qua.`);
      }
      await load();
      onChanged();
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setBusy(false);
    }
  };

  const handleDismissLegacy = async () => {
    if (!window.confirm('🧹 Xác nhận lưu trữ toàn bộ tin tồn đọng cũ hơn 72 giờ? Thao tác này sẽ dọn dẹp danh sách rà soát.')) return;
    setBusy(true);
    setMessage('');
    setError('');
    try {
      const res = await api.dismissLegacyReviews(profile, 72, 'Operator archived legacy backlog');
      setMessage(`🧹 Đã lưu trữ ${res.dismissed_count} tin tồn đọng cũ vào mục đã rà soát.`);
      await load();
      onChanged();
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setBusy(false);
    }
  };

  const handlePromoteSingle = async (item: IncidentReviewItem) => {
    if (!window.confirm(`Xác nhận duyệt Observation #${item.message_id} thành Incident?`)) return;
    setBusy(true);
    setMessage('');
    setError('');
    try {
      const res = await api.promoteObservation(profile, item.message_id);
      setMessage(`Đã duyệt #${item.message_id} thành incident ${res.incident_id} thành công!`);
      await load();
      onChanged();
    } catch (e: any) {
      setError(e?.message || String(e));
    } finally {
      setBusy(false);
    }
  };

  const handleAct = async (suffix: string, payload: { action: string; reason?: string; version: string; incident_id?: string }) => {
    setBusy(true);
    setMessage('');
    setError('');
    const effectiveReason = (actionReason.trim() || payload.reason || 'Duyệt bởi operator').trim();
    try {
      await api.incidentWorkflow(profile, suffix, { ...payload, reason: effectiveReason });
      setUndo(null);
      await load();
      onChanged();
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setBusy(false);
    }
  };

  const handleBackup = async () => {
    setBusy(true);
    try {
      const result = await api.incidentWorkflow<{ path: string; restore_verified: boolean }>(profile, 'backup', {});
      setMessage(`Backup đã kiểm tra restore thành công: ${result.path}`);
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="rounded-xl border border-slate-700 bg-slate-900 overflow-hidden shadow-sm">
      {/* Header Bar */}
      <div
        className="flex items-center justify-between p-4 cursor-pointer hover:bg-slate-800/60 transition-colors select-none"
        onClick={() => setIsExpanded(!isExpanded)}
      >
        <div className="flex items-center gap-3">
          <ShieldAlert className="w-5 h-5 text-amber-400 shrink-0" />
          <div>
            <div className="font-semibold text-slate-100 flex items-center gap-2">
              <span>Hàng đợi rà soát Sự cố & Thao tác Registry</span>
              {queue.high_tier_total !== undefined && queue.high_tier_total > 0 && (
                <span className="px-2 py-0.5 rounded-full text-xs font-medium bg-rose-500/20 text-rose-300 border border-rose-500/40">
                  🔥 {queue.high_tier_total} tin trọng yếu
                </span>
              )}
              <span className="px-2 py-0.5 rounded-full text-xs bg-slate-800 text-slate-400 border border-slate-700">
                {queue.total} tin đang chờ
              </span>
            </div>
            <p className="text-xs text-slate-400 mt-0.5">
              Tự động hóa phân loại, duyệt tin quan trọng (CVE/Malware) và dọn dẹp hàng đợi
            </p>
          </div>
        </div>
        <div className="flex items-center gap-2 text-slate-400">
          <button
            type="button"
            className="p-1 rounded hover:bg-slate-700 text-slate-300"
            aria-label={isExpanded ? 'Thu gọn' : 'Mở rộng'}
          >
            {isExpanded ? <ChevronUp size={20} /> : <ChevronDown size={20} />}
          </button>
        </div>
      </div>

      {/* Expanded Content */}
      {isExpanded && (
        <div className="p-4 pt-0 border-t border-slate-800 space-y-4">
          {error && (
            <div role="alert" className="flex items-center gap-2 p-3 bg-rose-950/40 border border-rose-800/60 text-rose-200 text-sm rounded-lg">
              <AlertTriangle className="w-4 h-4 text-rose-400 shrink-0" />
              <span>{error}</span>
            </div>
          )}
          {message && (
            <div role="status" className="flex items-center gap-2 p-3 bg-emerald-950/40 border border-emerald-800/60 text-emerald-200 text-sm rounded-lg">
              <CheckCircle2 className="w-4 h-4 text-emerald-400 shrink-0" />
              <span className="break-all">{message}</span>
            </div>
          )}

          {/* Action Toolbar */}
          <div className="flex flex-wrap items-center justify-between gap-3 bg-slate-800/40 p-3 rounded-lg border border-slate-800">
            {/* Filter controls */}
            <div className="flex flex-wrap items-center gap-2 text-xs">
              <div className="flex items-center rounded-lg bg-slate-900 border border-slate-700 p-0.5">
                <button
                  type="button"
                  className={`px-3 py-1 rounded font-medium transition-colors ${
                    tierFilter === 'HIGH' ? 'bg-rose-600 text-white shadow-sm' : 'text-slate-400 hover:text-slate-200'
                  }`}
                  onClick={() => setTierFilter('HIGH')}
                >
                  🔥 Chỉ tin quan trọng (HIGH)
                </button>
                <button
                  type="button"
                  className={`px-3 py-1 rounded font-medium transition-colors ${
                    tierFilter === 'ALL' ? 'bg-slate-700 text-slate-100 shadow-sm' : 'text-slate-400 hover:text-slate-200'
                  }`}
                  onClick={() => setTierFilter('ALL')}
                >
                  Toàn bộ
                </button>
              </div>

              <div className="flex items-center rounded-lg bg-slate-900 border border-slate-700 p-0.5">
                <button
                  type="button"
                  className={`px-2.5 py-1 rounded transition-colors ${
                    hoursFilter === '72' ? 'bg-slate-700 text-slate-200 font-medium' : 'text-slate-400 hover:text-slate-200'
                  }`}
                  onClick={() => setHoursFilter('72')}
                >
                  72 giờ gần đây
                </button>
                <button
                  type="button"
                  className={`px-2.5 py-1 rounded transition-colors ${
                    hoursFilter === 'all' ? 'bg-slate-700 text-slate-200 font-medium' : 'text-slate-400 hover:text-slate-200'
                  }`}
                  onClick={() => setHoursFilter('all')}
                >
                  Tất cả thời gian
                </button>
              </div>

              <select
                value={reasonFilter}
                onChange={e => setReasonFilter(e.target.value)}
                className="bg-slate-900 border border-slate-700 rounded px-2 py-1 text-slate-300"
              >
                <option value="">Lý do: Tất cả</option>
                <option value="uncertain">Mơ hồ (uncertain)</option>
                <option value="multiple_candidates">Nhiều candidate</option>
                <option value="missing_identity">Thiếu identity</option>
                <option value="unknown_fact">Fact chưa rõ</option>
                <option value="invalid_audit">Audit lỗi</option>
              </select>
            </div>

            {/* Quick Automation Actions */}
            <div className="flex flex-wrap items-center gap-2">
              <button
                type="button"
                disabled={busy}
                onClick={handleAutoPromote}
                className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg text-xs font-semibold bg-emerald-600 hover:bg-emerald-500 text-white shadow-sm transition-colors disabled:opacity-50 cursor-pointer"
                title="Tự động quét và duyệt toàn bộ các tin có CVE/Malware thành Incident"
              >
                <Zap size={14} />
                <span>⚡ Tự động duyệt tin HIGH</span>
              </button>

              <button
                type="button"
                disabled={busy}
                onClick={handleDismissLegacy}
                className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg text-xs font-medium bg-slate-800 hover:bg-slate-700 border border-slate-600 text-slate-200 transition-colors disabled:opacity-50 cursor-pointer"
                title="Lưu trữ các tin backlog cũ hơn 72 giờ để dọn dẹp hàng đợi"
              >
                <Archive size={14} />
                <span>🧹 Lưu trữ tin cũ (&gt; 72h)</span>
              </button>

              <button
                type="button"
                disabled={busy}
                onClick={handleBackup}
                className="inline-flex items-center gap-1.5 px-2.5 py-1.5 rounded-lg text-xs font-medium bg-slate-800 hover:bg-slate-700 border border-slate-700 text-slate-300 transition-colors disabled:opacity-50"
                title="Sao lưu database local"
              >
                <Database size={13} />
                <span>Backup</span>
              </button>

              <button
                type="button"
                disabled={busy}
                onClick={() => void load()}
                className="p-1.5 rounded-lg bg-slate-800 hover:bg-slate-700 border border-slate-700 text-slate-300 transition-colors disabled:opacity-50"
                title="Làm mới hàng đợi"
              >
                <RefreshCw size={14} className={busy ? 'animate-spin' : ''} />
              </button>
            </div>
          </div>

          {/* Observations List */}
          <div className="space-y-2.5">
            {queue.items.length === 0 ? (
              <div className="text-center py-8 text-slate-400 bg-slate-800/20 border border-dashed border-slate-800 rounded-lg">
                <CheckCircle2 className="w-8 h-8 text-emerald-500/60 mx-auto mb-2" />
                <p className="font-medium text-slate-300">Không có tin nào cần rà soát trong bộ lọc hiện tại</p>
                <p className="text-xs text-slate-500 mt-1">Hàng đợi đã sạch hoặc tất cả tin trọng yếu đã được duyệt tự động.</p>
              </div>
            ) : (
              queue.items.map(item => {
                const isHigh = item.tier === 'HIGH';
                const cves = (item.features as any)?.identifiers || item.audit?.extracted_cves || [];
                const malwareList = (item.features as any)?.malware || [];
                const auditReasons = Array.isArray(item.audit?.reason_codes)
                  ? item.audit.reason_codes.map(code => String(code).trim()).filter(Boolean)
                  : [];
                const combinedReasons = Array.from(
                  new Set(
                    [...item.reasons, ...auditReasons]
                      .map(r => String(r).trim())
                      .filter(r => r && r !== item.decision)
                  )
                );

                return (
                  <div
                    key={item.message_id}
                    className={`border rounded-lg p-3 space-y-2.5 transition-colors ${
                      isHigh
                        ? 'border-rose-900/60 bg-rose-950/10 hover:border-rose-700/60'
                        : 'border-slate-800 bg-slate-800/40 hover:border-slate-700'
                    }`}
                  >
                    {/* Item Header */}
                    <div className="flex flex-wrap items-center gap-2 justify-between">
                      <div className="flex flex-wrap items-center gap-2">
                        {isHigh ? (
                          <span className="px-2 py-0.5 rounded text-xs font-semibold bg-rose-500/20 text-rose-300 border border-rose-500/40">
                            🔥 QUAN TRỌNG
                          </span>
                        ) : (
                          <span className="px-1.5 py-0.5 rounded text-xs bg-slate-800 text-slate-400 border border-slate-700">
                            THÔNG THƯỜNG
                          </span>
                        )}
                        <span className="font-mono text-xs text-slate-400">#{item.message_id}</span>
                        <span className="px-1.5 py-0.5 rounded text-xs bg-slate-900 text-slate-300 border border-slate-700 font-mono">
                          {item.decision}
                        </span>
                        {combinedReasons.map(r => (
                          <span key={r} className="px-1.5 py-0.5 rounded text-xs bg-amber-500/10 text-amber-300 border border-amber-500/30">
                            {r}
                          </span>
                        ))}
                      </div>
                      {item.published_at && (
                        <span className="text-xs text-slate-400">
                          {new Date(item.published_at).toLocaleString('vi-VN')}
                        </span>
                      )}
                    </div>

                    {/* CVE / Malware Tags */}
                    {(cves.length > 0 || malwareList.length > 0) && (
                      <div className="flex flex-wrap items-center gap-1.5">
                        {cves.map((cve: string) => (
                          <span key={cve} className="px-2 py-0.5 rounded text-xs font-mono font-medium bg-red-950 text-red-200 border border-red-800">
                            {cve}
                          </span>
                        ))}
                        {malwareList.map((m: string) => (
                          <span key={m} className="px-2 py-0.5 rounded text-xs font-mono font-medium bg-purple-950 text-purple-200 border border-purple-800">
                            {m}
                          </span>
                        ))}
                      </div>
                    )}

                    {/* Summary */}
                    <div className="text-sm text-slate-200 leading-snug">
                      {item.summary || item.audit?.canonical_summary || (item.features as any)?.facts?.[0]?.evidence?.[0] || (item.features as any)?.facts?.[0]?.value || (item.features as any)?.impact?.[0] || 'Chưa có thông tin tóm tắt'}
                    </div>

                    {/* Source link & Action buttons */}
                    <div className="flex flex-wrap items-center justify-between gap-2 pt-1 border-t border-slate-800/60">
                      <div>
                        {item.audit.canonical_url ? (
                          <a
                            href={item.audit.canonical_url}
                            target="_blank"
                            rel="noopener noreferrer"
                            className="inline-flex items-center gap-1 text-xs text-sky-400 hover:text-sky-300 underline"
                          >
                            <ExternalLink size={12} />
                            <span>Xem bài viết nguồn</span>
                          </a>
                        ) : (
                          <span className="text-xs text-slate-500 italic">Không có link nguồn</span>
                        )}
                      </div>

                      <div className="flex flex-wrap items-center gap-2">
                        <button
                          type="button"
                          className="px-2.5 py-1 rounded text-xs font-semibold bg-emerald-600 hover:bg-emerald-500 text-white shadow-sm transition-colors disabled:opacity-50 cursor-pointer"
                          disabled={busy}
                          onClick={() => handlePromoteSingle(item)}
                          title="Chuyển ngay tin này thành Incident chính thức"
                        >
                          ⚡ Duyệt nhanh (Promote)
                        </button>

                        <button
                          type="button"
                          className="px-2.5 py-1 rounded text-xs font-medium bg-slate-800 hover:bg-slate-700 border border-slate-700 text-slate-300 transition-colors disabled:opacity-50 cursor-pointer"
                          disabled={busy}
                          onClick={() => handleAct(`review/${item.message_id}`, { action: 'create', reason: 'Verified by operator', version: item.version })}
                        >
                          Tạo Incident
                        </button>

                        <button
                          type="button"
                          className="px-2.5 py-1 rounded text-xs font-medium bg-slate-800 hover:bg-slate-700 border border-slate-700 text-slate-400 transition-colors disabled:opacity-50 cursor-pointer"
                          disabled={busy}
                          onClick={() => handleAct(`review/${item.message_id}`, { action: 'ignore', reason: 'Dismissed by operator', version: item.version })}
                        >
                          Bỏ qua
                        </button>

                        {(item.audit.candidate_ids || []).map(cid => (
                          <button
                            key={cid}
                            type="button"
                            className="px-2.5 py-1 rounded text-xs font-medium bg-sky-900/60 hover:bg-sky-800/80 border border-sky-700 text-sky-200 transition-colors disabled:opacity-50 cursor-pointer"
                            disabled={busy}
                            onClick={() => handleAct(`review/${item.message_id}`, { action: 'link', reason: 'Linked by operator', version: item.version, incident_id: cid })}
                          >
                            Gắn vào {cid}
                          </button>
                        ))}
                      </div>
                    </div>
                  </div>
                );
              })
            )}

            {/* Pagination */}
            {queue.next_cursor && (
              <div className="text-center pt-2">
                <button
                  type="button"
                  disabled={busy}
                  onClick={() => void load(queue.next_cursor!)}
                  className="px-4 py-1.5 rounded-lg text-xs font-medium bg-slate-800 hover:bg-slate-700 border border-slate-700 text-sky-400 transition-colors disabled:opacity-50"
                >
                  Tải thêm trang tiếp theo...
                </button>
              </div>
            )}
          </div>

          {/* Recent Operations Log & Undo */}
          {operations.length > 0 && (
            <div className="pt-3 border-t border-slate-800 space-y-2">
              <h4 className="text-xs font-semibold text-slate-300 flex items-center gap-1.5">
                <RotateCcw size={13} className="text-slate-400" />
                <span>Nhật ký thao tác gần đây ({operations.length})</span>
              </h4>
              <div className="space-y-1.5 max-h-36 overflow-y-auto pr-1">
                {operations.slice(0, 5).map(op => (
                  <div key={op.operation_id} className="text-xs text-slate-400 bg-slate-800/30 p-2 rounded border border-slate-800 flex items-center justify-between">
                    <span>
                      <strong className="text-slate-300 uppercase">{op.kind}</strong>: {op.reason} ({new Date(op.created_at).toLocaleTimeString('vi-VN')})
                    </span>
                    {op.undone_at ? (
                      <span className="text-slate-500 italic">Đã hoàn tác</span>
                    ) : (
                      <button
                        type="button"
                        disabled={busy}
                        onClick={() => setUndo(op)}
                        className="text-sky-400 hover:text-sky-300 underline font-medium"
                      >
                        Hoàn tác
                      </button>
                    )}
                  </div>
                ))}
              </div>
            </div>
          )}

          {/* Undo confirmation banner */}
          {undo && (
            <div role="alert" className="border border-amber-600 bg-amber-950/40 p-3 rounded-lg text-xs text-amber-200 flex items-center justify-between gap-3">
              <div>
                <strong>Xác nhận hoàn tác {undo.kind}?</strong> Lý do: {undo.reason}. Sẽ khôi phục các hàng bị tác động.
              </div>
              <div className="flex items-center gap-2 shrink-0">
                <button
                  type="button"
                  disabled={busy}
                  className="px-2.5 py-1 rounded bg-amber-600 hover:bg-amber-500 text-white font-medium transition-colors"
                  onClick={() => void handleAct(`operations/${undo.operation_id}/undo`, { action: 'undo', reason: 'User requested undo', version: '' })}
                >
                  Xác nhận
                </button>
                <button
                  type="button"
                  onClick={() => setUndo(null)}
                  className="px-2 py-1 text-slate-400 hover:text-slate-200"
                >
                  Hủy
                </button>
              </div>
            </div>
          )}
        </div>
      )}
    </div>
  );
}
