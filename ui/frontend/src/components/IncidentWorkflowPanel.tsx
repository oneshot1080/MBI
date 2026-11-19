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
  RotateCcw,
  Trash2,
  Loader2,
  GitMerge,
} from 'lucide-react';
import { api } from '../api';
import { IncidentDetail, IncidentReviewItem } from '../types';
import { ConfirmModal } from './ConfirmModal';
import { Modal } from './Modal';
import { useToast } from '../lib/ToastContext';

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

const REVIEW_REASON_LABELS: Record<string, string> = {
  uncertain: 'Cần rà soát',
  missing_identity: 'Thiếu định danh',
  unknown_fact: 'Fact chưa rõ loại',
  multiple_candidates: 'Nhiều ứng viên trùng',
  no_rule_match: 'Chưa khớp quy tắc',
  below_duplicate_threshold: 'Dưới ngưỡng trùng lặp',
  dedup_disabled: 'Rule tắt dedup',
  ambiguous_identity: 'Định danh mơ hồ',
  no_candidate: 'Chưa có ứng viên gộp',
  invalid_audit: 'Audit chưa chuẩn',
};

const REVIEW_REASON_FILTER_OPTIONS: Array<{ value: string; label: string }> = [
  { value: 'missing_identity', label: REVIEW_REASON_LABELS.missing_identity },
  { value: 'unknown_fact', label: REVIEW_REASON_LABELS.unknown_fact },
  { value: 'multiple_candidates', label: REVIEW_REASON_LABELS.multiple_candidates },
  { value: 'no_rule_match', label: REVIEW_REASON_LABELS.no_rule_match },
  { value: 'below_duplicate_threshold', label: REVIEW_REASON_LABELS.below_duplicate_threshold },
  { value: 'uncertain', label: REVIEW_REASON_LABELS.uncertain },
  { value: 'invalid_audit', label: REVIEW_REASON_LABELS.invalid_audit },
];

function normalizeReasonCode(code: string): string {
  const trimmed = code.trim();
  if (trimmed === 'unknown_fact_type') return 'unknown_fact';
  return trimmed;
}

interface IncidentWorkflowPanelProps {
  profile: string;
  onChanged: () => void;
  embeddedAsTab?: boolean;
  onQueueCountChange?: (total: number) => void;
}

export function IncidentWorkflowPanel({
  profile,
  onChanged,
  embeddedAsTab = false,
  onQueueCountChange,
}: IncidentWorkflowPanelProps) {
  const toast = useToast();
  const [isExpanded, setIsExpanded] = useState(embeddedAsTab);
  const [queue, setQueue] = useState<Queue>({ items: [], total: 0, high_tier_total: 0, next_cursor: null });
  const [operations, setOperations] = useState<Operation[]>([]);
  const [hoursFilter, setHoursFilter] = useState<'72' | 'all'>('72');
  const [reasonFilter, setReasonFilter] = useState('');
  const [selectedIds, setSelectedIds] = useState<number[]>([]);
  const [error, setError] = useState('');
  const [message, setMessage] = useState('');
  const [busy, setBusy] = useState(false);
  const [undo, setUndo] = useState<Operation | null>(null);
  const [confirmKind, setConfirmKind] = useState<'auto_promote' | 'dismiss_legacy' | null>(null);
  const [linkTarget, setLinkTarget] = useState<{ item: IncidentReviewItem; incidentId: string } | null>(null);
  const [linkDetail, setLinkDetail] = useState<IncidentDetail | null>(null);
  const [linkDetailLoading, setLinkDetailLoading] = useState(false);
  const [linkDetailError, setLinkDetailError] = useState('');
  const [linkReason, setLinkReason] = useState('Linked by operator');

  const getReviewItemSummary = (item: IncidentReviewItem): string =>
    item.summary ||
    item.audit?.canonical_summary ||
    (item.features as any)?.summary ||
    (item.features as any)?.facts?.[0]?.evidence?.[0] ||
    (item.features as any)?.facts?.[0]?.value ||
    (item.features as any)?.impact?.[0] ||
    'Chưa có thông tin tóm tắt';

  const openLinkPreview = async (item: IncidentReviewItem, incidentId: string) => {
    setLinkTarget({ item, incidentId });
    setLinkDetail(null);
    setLinkDetailError('');
    setLinkReason('Linked by operator');
    setLinkDetailLoading(true);
    try {
      const detail = await api.getIncidentDetail(profile, incidentId);
      setLinkDetail(detail);
    } catch (e) {
      setLinkDetailError(e instanceof Error ? e.message : String(e));
    } finally {
      setLinkDetailLoading(false);
    }
  };

  const confirmLinkToIncident = async () => {
    if (!linkTarget) return;
    const { item } = linkTarget;
    const targetIncidentId = linkDetail?.incident_id || linkTarget.incidentId;
    setBusy(true);
    setMessage('');
    setError('');
    try {
      const res = await api.incidentWorkflow<{
        incident_id?: string;
        telegram_alert?: { sent?: boolean; skipped?: boolean; error?: string };
      }>(profile, `review/${item.message_id}`, {
        action: 'link',
        reason: linkReason.trim() || 'Linked by operator',
        version: item.version,
        incident_id: targetIncidentId,
      });
      const tg = res?.telegram_alert;
      const tgNote = tg?.sent
        ? ' và đã gửi cập nhật tới Telegram.'
        : tg?.error
          ? ` (chưa gửi được Telegram: ${tg.error}).`
          : '.';
      const successMsg = `Đã gắn bản tin #${item.message_id} vào sự cố ${targetIncidentId}${tgNote}`;
      setLinkTarget(null);
      setLinkDetail(null);
      setMessage(successMsg);
      if (tg?.error) toast.warning(successMsg);
      else toast.success(successMsg);
      setUndo(null);
      await load();
      onChanged();
    } catch (e) {
      const msg = e instanceof Error ? e.message : String(e);
      setError(msg);
      toast.error(msg);
    } finally {
      setBusy(false);
    }
  };

  useEffect(() => {
    if (embeddedAsTab) setIsExpanded(true);
  }, [embeddedAsTab]);

  const load = async (cursor = 0) => {
    try {
      const params = new URLSearchParams();
      if (cursor > 0) params.set('cursor', String(cursor));
      if (reasonFilter) params.set('reason', reasonFilter);
      if (hoursFilter === '72') params.set('hours', '72');
      params.set('order', 'desc');

      const data = await api.incidentWorkflow<Queue>(profile, `review?${params.toString()}`);
      setQueue(data);
      onQueueCountChange?.(data.total || 0);
      setSelectedIds([]);
      const history = await api.incidentWorkflow<{ operations: Operation[] }>(profile, 'operations');
      setOperations(history.operations || []);
      setError('');
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    }
  };

  useEffect(() => {
    void load();
  }, [profile, hoursFilter, reasonFilter]);

  const executeAutoPromote = async () => {
    const hoursNum = hoursFilter === '72' ? 72 : 168;
    setBusy(true);
    setMessage('');
    setError('');
    try {
      const res: any = await api.autoPromoteHighTier(profile, hoursNum);
      if (res.promoted_count > 0) {
        const tg = res.telegram_alerts;
        const tgNote =
          tg && typeof tg.sent_count === 'number'
            ? tg.failed_count > 0
              ? ` (đã gửi ${tg.sent_count} tin Telegram, lỗi ${tg.failed_count}).`
              : ` và đã gửi ${tg.sent_count} cảnh báo tới Telegram.`
            : '.';
        const msg = `Đã tự động duyệt ${res.promoted_count} tin quan trọng thành sự cố chính thức${tgNote}`;
        setMessage(msg);
        if (tg?.failed_count > 0) toast.warning(msg);
        else toast.success(msg);
      } else {
        setMessage(`Không có tin quan trọng nào mới cần duyệt trong ${hoursNum} giờ qua.`);
      }
      await load();
      onChanged();
    } catch (e) {
      const msg = e instanceof Error ? e.message : String(e);
      setError(msg);
      toast.error(msg);
    } finally {
      setBusy(false);
      setConfirmKind(null);
    }
  };

  const executeDismissLegacy = async () => {
    setBusy(true);
    setMessage('');
    setError('');
    try {
      const res = await api.dismissLegacyReviews(profile, 72, 'Operator archived legacy backlog');
      const msg = `Đã lưu trữ ${res.dismissed_count} tin tồn đọng cũ (> 72 giờ).`;
      setMessage(msg);
      toast.success(msg);
      await load();
      onChanged();
    } catch (e) {
      const msg = e instanceof Error ? e.message : String(e);
      setError(msg);
      toast.error(msg);
    } finally {
      setBusy(false);
      setConfirmKind(null);
    }
  };

  const handlePromoteSingle = async (item: IncidentReviewItem) => {
    setBusy(true);
    setMessage('');
    setError('');
    try {
      const res: any = await api.promoteObservation(profile, item.message_id);
      const tg = res?.telegram_alert;
      const tgNote = tg?.sent
        ? ' và đã gửi cảnh báo tới Telegram.'
        : tg?.error
          ? ` (chưa gửi được Telegram: ${tg.error}).`
          : '.';
      const msg = `Đã chuyển bản tin #${item.message_id} thành sự cố ${res.incident_id}${tgNote}`;
      setMessage(msg);
      if (tg?.error) toast.warning(msg);
      else toast.success(msg);
      await load();
      onChanged();
    } catch (e: any) {
      const msg = e?.message || String(e);
      setError(msg);
      toast.error(msg);
    } finally {
      setBusy(false);
    }
  };

  const handleBatchIgnore = async () => {
    if (selectedIds.length === 0) return;
    setBusy(true);
    setMessage('');
    setError('');
    try {
      const selectedItems = queue.items.filter((it) => selectedIds.includes(it.message_id));
      for (const item of selectedItems) {
        await api.incidentWorkflow(profile, `review/${item.message_id}`, {
          action: 'ignore',
          reason: 'Batch dismissed by operator',
          version: item.version,
        });
      }
      const msg = `Đã bỏ qua ${selectedItems.length} bản tin đã chọn.`;
      setMessage(msg);
      toast.success(msg);
      await load();
      onChanged();
    } catch (e) {
      const msg = e instanceof Error ? e.message : String(e);
      setError(msg);
      toast.error(msg);
    } finally {
      setBusy(false);
    }
  };

  const handleAct = async (
    suffix: string,
    payload: { action: string; reason?: string; version: string; incident_id?: string }
  ) => {
    setBusy(true);
    setMessage('');
    setError('');
    const effectiveReason = (payload.reason || 'Duyệt bởi operator').trim();
    try {
      const res = await api.incidentWorkflow<{
        incident_id?: string;
        telegram_alert?: { sent?: boolean; skipped?: boolean; error?: string };
      }>(profile, suffix, { ...payload, reason: effectiveReason });
      if (payload.action === 'create' && res?.incident_id) {
        const tg = res.telegram_alert;
        const tgNote = tg?.sent
          ? ' và đã gửi cảnh báo tới Telegram.'
          : tg?.error
            ? ` (chưa gửi được Telegram: ${tg.error}).`
            : '.';
        const msg = `Đã tạo sự cố mới ${res.incident_id}${tgNote}`;
        setMessage(msg);
        if (tg?.error) toast.warning(msg);
        else toast.success(msg);
      }
      setUndo(null);
      await load();
      onChanged();
    } catch (e) {
      const msg = e instanceof Error ? e.message : String(e);
      setError(msg);
      toast.error(msg);
    } finally {
      setBusy(false);
    }
  };

  const handleBackup = async () => {
    setBusy(true);
    try {
      const result = await api.incidentWorkflow<{ path: string; restore_verified: boolean }>(profile, 'backup', {});
      const msg = `Đã sao lưu CSDL thành công: ${result.path}`;
      setMessage(msg);
      toast.success(msg);
    } catch (e) {
      const msg = e instanceof Error ? e.message : String(e);
      setError(msg);
      toast.error(msg);
    } finally {
      setBusy(false);
    }
  };

  const toggleSelectAll = (checked: boolean) => {
    if (checked) {
      setSelectedIds(queue.items.map((item) => item.message_id));
    } else {
      setSelectedIds([]);
    }
  };

  const allSelected = queue.items.length > 0 && selectedIds.length === queue.items.length;

  const content = (
    <div className={embeddedAsTab ? 'space-y-4' : 'p-4 pt-3 border-t border-slate-800 space-y-4'}>
      {error && (
        <div role="alert" className="flex items-center gap-2 p-3 bg-rose-500/10 border border-rose-500/30 text-rose-200 text-sm rounded-lg">
          <AlertTriangle className="w-4 h-4 text-rose-400 shrink-0" />
          <span>{error}</span>
        </div>
      )}
      {message && (
        <div role="status" className="flex items-center gap-2 p-3 bg-emerald-500/10 border border-emerald-500/30 text-emerald-200 text-sm rounded-lg">
          <CheckCircle2 className="w-4 h-4 text-emerald-400 shrink-0" />
          <span className="break-all">{message}</span>
        </div>
      )}

      {/* Action Toolbar */}
      <div className="flex flex-wrap items-center justify-between gap-3 bg-slate-900 border border-slate-800 p-3.5 rounded-xl">
        <div className="flex flex-wrap items-center gap-2 text-xs">
          <div className="flex items-center rounded-lg bg-slate-950 border border-slate-800 p-0.5">
            <button
              type="button"
              className={`px-2.5 py-1.5 rounded transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-sky-500 ${
                hoursFilter === '72' ? 'bg-slate-800 text-white font-medium' : 'text-slate-400 hover:text-slate-200'
              }`}
              onClick={() => setHoursFilter('72')}
            >
              72 giờ gần đây
            </button>
            <button
              type="button"
              className={`px-2.5 py-1.5 rounded transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-sky-500 ${
                hoursFilter === 'all' ? 'bg-slate-800 text-white font-medium' : 'text-slate-400 hover:text-slate-200'
              }`}
              onClick={() => setHoursFilter('all')}
            >
              Tất cả thời gian
            </button>
          </div>

          <select
            value={reasonFilter}
            onChange={(e) => setReasonFilter(e.target.value)}
            aria-label="Lọc theo lý do"
            className="bg-slate-950 border border-slate-800 rounded-lg px-2.5 py-1.5 text-slate-200 focus:outline-none focus:ring-2 focus-visible:ring-sky-500"
          >
            <option value="">Lý do: Tất cả</option>
            {REVIEW_REASON_FILTER_OPTIONS.map((opt) => (
              <option key={opt.value} value={opt.value}>
                {opt.label}
              </option>
            ))}
          </select>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          {selectedIds.length > 0 && (
            <button
              type="button"
              disabled={busy}
              onClick={handleBatchIgnore}
              className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg text-xs font-semibold bg-amber-600 hover:bg-amber-500 text-white transition disabled:opacity-50"
            >
              <Trash2 size={14} />
              <span>Bỏ qua đã chọn ({selectedIds.length})</span>
            </button>
          )}

          <button
            type="button"
            disabled={busy}
            onClick={() => setConfirmKind('auto_promote')}
            className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg text-xs font-semibold bg-emerald-600 hover:bg-emerald-500 text-white focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-emerald-400 transition disabled:opacity-50"
          >
            <Zap size={14} />
            <span>Tự động duyệt tin HIGH</span>
          </button>

          <button
            type="button"
            disabled={busy}
            onClick={() => setConfirmKind('dismiss_legacy')}
            className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg text-xs font-medium bg-slate-800 hover:bg-slate-700 border border-slate-700 text-slate-200 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-sky-500 transition disabled:opacity-50"
          >
            <Archive size={14} />
            <span>Lưu trữ tồn đọng (&gt;72h)</span>
          </button>

          <button
            type="button"
            disabled={busy}
            onClick={handleBackup}
            className="inline-flex items-center gap-1.5 px-2.5 py-1.5 rounded-lg text-xs font-medium bg-slate-800 hover:bg-slate-700 border border-slate-700 text-slate-200 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-sky-500 transition disabled:opacity-50"
            title="Sao lưu CSDL local"
          >
            <Database size={13} />
            <span>Sao lưu</span>
          </button>

          <button
            type="button"
            disabled={busy}
            onClick={() => void load()}
            aria-label="Làm mới hàng đợi"
            className="p-1.5 rounded-lg bg-slate-800 hover:bg-slate-700 border border-slate-700 text-slate-200 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-sky-500 transition disabled:opacity-50"
            title="Làm mới hàng đợi"
          >
            <RefreshCw size={14} className={busy ? 'animate-spin' : ''} />
          </button>
        </div>
      </div>

      {/* Batch select header */}
      {queue.items.length > 0 && (
        <div className="flex items-center justify-between px-1 text-xs text-slate-400">
          <label className="inline-flex items-center gap-2 cursor-pointer text-slate-300">
            <input
              type="checkbox"
              checked={allSelected}
              onChange={(e) => toggleSelectAll(e.target.checked)}
              className="w-4 h-4 rounded border-slate-700 bg-slate-950 text-sky-600 focus:ring-sky-500"
            />
            <span>Chọn tất cả trang này ({queue.items.length} tin)</span>
          </label>
          <span className="tabular-nums">Tổng hàng đợi: {queue.total} bản tin</span>
        </div>
      )}

      {/* Observations List */}
      <div className="space-y-3">
        {queue.items.length === 0 ? (
          <div className="text-center py-10 text-slate-400 bg-slate-900/50 border border-dashed border-slate-800 rounded-xl">
            <CheckCircle2 className="w-8 h-8 text-emerald-400/70 mx-auto mb-2" />
            <p className="font-medium text-slate-200">Không có bản tin nào cần rà soát trong bộ lọc hiện tại</p>
            <p className="text-xs text-slate-400 mt-1">Hàng đợi đã sạch hoặc bạn có thể chuyển sang bộ lọc Toàn bộ để kiểm tra thêm.</p>
          </div>
        ) : (
          queue.items.map((item) => {
            const isHigh = item.tier === 'HIGH';
            const cves = (item.features as any)?.identifiers || item.audit?.extracted_cves || [];
            const malwareList = (item.features as any)?.malware || [];
            const auditReasons = Array.isArray(item.audit?.reason_codes)
              ? item.audit.reason_codes.map((code) => normalizeReasonCode(String(code))).filter(Boolean)
              : [];
            const combinedReasons = Array.from(
              new Set(
                [...item.reasons.map(normalizeReasonCode), ...auditReasons].filter(
                  (r) => r && r !== item.decision
                )
              )
            );
            const displayReasons = combinedReasons.length > 0 ? combinedReasons : ['uncertain'];
            const checked = selectedIds.includes(item.message_id);

            return (
              <div
                key={item.message_id}
                className={`border rounded-xl p-4 space-y-2.5 transition-colors ${
                  isHigh
                    ? 'border-rose-500/35 bg-slate-900 hover:border-rose-500/55'
                    : 'border-slate-800 bg-slate-900 hover:border-slate-700'
                }`}
              >
                <div className="flex flex-wrap items-center gap-2 justify-between">
                  <div className="flex flex-wrap items-center gap-2">
                    <input
                      type="checkbox"
                      checked={checked}
                      onChange={(e) => {
                        if (e.target.checked) {
                          setSelectedIds((prev) => [...prev, item.message_id]);
                        } else {
                          setSelectedIds((prev) => prev.filter((id) => id !== item.message_id));
                        }
                      }}
                      aria-label={`Chọn bản tin #${item.message_id}`}
                      className="w-4 h-4 rounded border-slate-700 bg-slate-950 text-sky-600 focus:ring-sky-500 cursor-pointer"
                    />
                    {isHigh ? (
                      <span className="px-2 py-0.5 rounded text-xs font-semibold bg-rose-500/20 text-rose-300 border border-rose-500/40">
                        MỨC CAO
                      </span>
                    ) : (
                      <span className="px-2 py-0.5 rounded text-xs bg-slate-800 text-slate-300 border border-slate-700">
                        THÔNG THƯỜNG
                      </span>
                    )}
                    <span className="font-mono text-xs text-slate-300 tabular-nums">#{item.message_id}</span>
                    {displayReasons.map((r) => {
                      const isActiveFilter = reasonFilter === r;
                      return (
                        <button
                          key={r}
                          type="button"
                          onClick={() => setReasonFilter(isActiveFilter ? '' : r)}
                          title={`Lọc theo: ${REVIEW_REASON_LABELS[r] || r} (${r})`}
                          className={`px-2 py-0.5 rounded text-xs border transition focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-sky-500 ${
                            isActiveFilter
                              ? 'bg-amber-500/25 text-amber-200 border-amber-400 font-semibold'
                              : 'bg-amber-500/10 text-amber-300 border-amber-500/30 hover:bg-amber-500/20'
                          }`}
                        >
                          {REVIEW_REASON_LABELS[r] || r}
                        </button>
                      );
                    })}
                  </div>
                  {item.published_at && (
                    <span className="text-xs text-slate-400 tabular-nums">
                      {new Date(item.published_at).toLocaleString('vi-VN')}
                    </span>
                  )}
                </div>

                {(cves.length > 0 || malwareList.length > 0) && (
                  <div className="flex flex-wrap items-center gap-1.5">
                    {cves.map((cve: string) => (
                      <span key={cve} className="px-2 py-0.5 rounded text-xs font-mono font-medium bg-amber-500/10 text-amber-300 border border-amber-500/30">
                        {cve}
                      </span>
                    ))}
                    {malwareList.map((m: string) => (
                      <span key={m} className="px-2 py-0.5 rounded text-xs font-mono font-medium bg-rose-500/10 text-rose-300 border border-rose-500/30">
                        {m}
                      </span>
                    ))}
                  </div>
                )}

                <div className="text-sm text-slate-200 leading-relaxed">
                  {getReviewItemSummary(item)}
                </div>

                {item.raw_text && (
                  <details className="rounded-lg border border-slate-800 bg-slate-950/60 p-2.5 text-xs">
                    <summary className="cursor-pointer select-none font-medium text-sky-300 hover:text-sky-200">
                      Xem nội dung tin gốc đã đọc
                    </summary>
                    <pre className="mt-2 whitespace-pre-wrap break-words font-sans text-slate-300 leading-relaxed max-h-60 overflow-y-auto">
                      {item.raw_text}
                    </pre>
                  </details>
                )}

                <div className="flex flex-wrap items-center justify-between gap-2 pt-2 border-t border-slate-800">
                  <div>
                    {item.audit.canonical_url ? (
                      <a
                        href={item.audit.canonical_url}
                        target="_blank"
                        rel="noopener noreferrer"
                        className="inline-flex items-center gap-1 text-xs text-sky-400 hover:text-sky-300 underline underline-offset-2"
                      >
                        <ExternalLink size={12} />
                        <span>Xem bài viết nguồn</span>
                      </a>
                    ) : (
                      <span className="text-xs text-slate-400">Không có link nguồn</span>
                    )}
                  </div>

                  <div className="flex flex-wrap items-center gap-2">
                    <button
                      type="button"
                      className="inline-flex items-center gap-1 px-3 py-1.5 rounded-lg text-xs font-semibold bg-emerald-600 hover:bg-emerald-500 text-white focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-emerald-400 transition disabled:opacity-50"
                      disabled={busy}
                      onClick={() => handlePromoteSingle(item)}
                      title="Chuyển ngay tin này thành Incident chính thức"
                    >
                      <Zap size={13} />
                      <span>Duyệt thành sự cố</span>
                    </button>

                    <button
                      type="button"
                      className="px-2.5 py-1.5 rounded-lg text-xs font-medium bg-slate-800 hover:bg-slate-700 border border-slate-700 text-slate-200 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-sky-500 transition disabled:opacity-50"
                      disabled={busy}
                      onClick={() =>
                        handleAct(`review/${item.message_id}`, {
                          action: 'create',
                          reason: 'Verified by operator',
                          version: item.version,
                        })
                      }
                    >
                      Tạo thủ công
                    </button>

                    <button
                      type="button"
                      className="px-2.5 py-1.5 rounded-lg text-xs font-medium bg-slate-800 hover:bg-slate-700 border border-slate-700 text-slate-300 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-sky-500 transition disabled:opacity-50"
                      disabled={busy}
                      onClick={() =>
                        handleAct(`review/${item.message_id}`, {
                          action: 'ignore',
                          reason: 'Dismissed by operator',
                          version: item.version,
                        })
                      }
                    >
                      Bỏ qua
                    </button>

                    {(item.audit.candidate_ids || []).map((cid) => (
                      <button
                        key={cid}
                        type="button"
                        className="px-2.5 py-1.5 rounded-lg text-xs font-medium bg-sky-600/20 hover:bg-sky-600/30 border border-sky-500/40 text-sky-200 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-sky-500 transition disabled:opacity-50"
                        disabled={busy}
                        onClick={() => void openLinkPreview(item, cid)}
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

        {queue.next_cursor && (
          <div className="text-center pt-2">
            <button
              type="button"
              disabled={busy}
              onClick={() => void load(queue.next_cursor!)}
              className="px-4 py-2 rounded-lg text-xs font-medium bg-slate-800 hover:bg-slate-700 border border-slate-700 text-sky-300 transition disabled:opacity-50"
            >
              Tải thêm trang tiếp theo...
            </button>
          </div>
        )}
      </div>

      {/* Recent Operations Log & Undo */}
      {operations.length > 0 && (
        <div className="pt-4 border-t border-slate-800 space-y-2">
          <h4 className="text-xs font-semibold text-slate-300 flex items-center gap-1.5">
            <RotateCcw size={13} className="text-slate-400" />
            <span>Nhật ký thao tác gần đây ({operations.length})</span>
          </h4>
          <div className="space-y-1.5 max-h-40 overflow-y-auto pr-1">
            {operations.slice(0, 5).map((op) => (
              <div
                key={op.operation_id}
                className="text-xs text-slate-300 bg-slate-900 p-2.5 rounded-lg border border-slate-800 flex items-center justify-between gap-2"
              >
                <span>
                  <strong className="text-slate-100 uppercase">{op.kind}</strong>: {op.reason} (
                  {new Date(op.created_at).toLocaleTimeString('vi-VN')})
                </span>
                {op.undone_at ? (
                  <span className="text-slate-400 italic">Đã hoàn tác</span>
                ) : (
                  <button
                    type="button"
                    disabled={busy}
                    onClick={() => setUndo(op)}
                    className="text-sky-400 hover:text-sky-300 underline font-medium shrink-0"
                  >
                    Hoàn tác
                  </button>
                )}
              </div>
            ))}
          </div>
        </div>
      )}

      {undo && (
        <div role="alert" className="border border-amber-500/40 bg-amber-950/30 p-3 rounded-xl text-xs text-amber-200 flex items-center justify-between gap-3">
          <div>
            <strong>Xác nhận hoàn tác {undo.kind}?</strong> Lý do: {undo.reason}. Hệ thống sẽ khôi phục trạng thái trước đó.
          </div>
          <div className="flex items-center gap-2 shrink-0">
            <button
              type="button"
              disabled={busy}
              className="px-3 py-1.5 rounded-lg bg-amber-600 hover:bg-amber-500 text-white font-semibold transition"
              onClick={() =>
                void handleAct(`operations/${undo.operation_id}/undo`, {
                  action: 'undo',
                  reason: 'User requested undo',
                  version: '',
                })
              }
            >
              Xác nhận
            </button>
            <button
              type="button"
              onClick={() => setUndo(null)}
              className="px-2.5 py-1.5 text-slate-300 hover:text-white"
            >
              Hủy
            </button>
          </div>
        </div>
      )}

      <Modal
        isOpen={Boolean(linkTarget)}
        onClose={() => {
          if (busy) return;
          setLinkTarget(null);
          setLinkDetail(null);
          setLinkDetailError('');
        }}
        disableClose={busy}
        title={linkTarget ? `Xác nhận gắn vào sự cố ${linkTarget.incidentId}` : ''}
        subtitle={
          linkTarget
            ? `Kiểm tra chi tiết sự cố đích trước khi gắn bản tin #${linkTarget.item.message_id} (profile ${profile.toUpperCase()})`
            : undefined
        }
        icon={<GitMerge className="w-5 h-5 text-sky-400" />}
        maxWidthClass="max-w-2xl"
        footer={
          <div className="flex items-center justify-end gap-2">
            <button
              type="button"
              disabled={busy}
              onClick={() => {
                setLinkTarget(null);
                setLinkDetail(null);
                setLinkDetailError('');
              }}
              className="px-3.5 py-2 rounded-lg border border-slate-700 hover:bg-slate-800 text-xs font-semibold text-slate-300 transition"
            >
              Hủy
            </button>
            <button
              type="button"
              disabled={busy || linkDetailLoading || !linkDetail}
              onClick={() => void confirmLinkToIncident()}
              className="inline-flex items-center gap-1.5 px-4 py-2 rounded-lg bg-sky-700 hover:bg-sky-600 disabled:opacity-50 text-white text-xs font-semibold transition focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-sky-400"
            >
              {busy ? <Loader2 className="w-3.5 h-3.5 animate-spin" /> : <GitMerge className="w-3.5 h-3.5" />}
              <span>{busy ? 'Đang gắn...' : `Xác nhận gộp vào ${linkDetail?.incident_id || linkTarget?.incidentId || ''}`}</span>
            </button>
          </div>
        }
      >
        {linkTarget && (
          <div className="space-y-4 text-xs">
            {/* Bản tin đang chờ rà soát */}
            <div className="rounded-lg border border-amber-500/30 bg-amber-950/15 p-3.5 space-y-1.5">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <span className="font-semibold text-amber-200">
                  Bản tin đang rà soát (#{linkTarget.item.message_id})
                </span>
                {linkTarget.item.published_at && (
                  <span className="text-[11px] text-slate-400 tabular-nums">
                    {new Date(linkTarget.item.published_at).toLocaleString('vi-VN')}
                  </span>
                )}
              </div>
              <p className="text-slate-200 leading-relaxed">
                {getReviewItemSummary(linkTarget.item)}
              </p>
              {(linkTarget.item.audit.extracted_cves || []).length > 0 && (
                <div className="flex flex-wrap gap-1 pt-1">
                  {linkTarget.item.audit.extracted_cves!.map((cve) => (
                    <span
                      key={cve}
                      className="px-1.5 py-0.5 rounded bg-rose-500/15 text-rose-300 border border-rose-500/30 font-mono text-[11px]"
                    >
                      {cve}
                    </span>
                  ))}
                </div>
              )}
              {linkTarget.item.audit.canonical_url && (
                <a
                  href={linkTarget.item.audit.canonical_url}
                  target="_blank"
                  rel="noopener noreferrer"
                  className="inline-flex items-center gap-1 text-sky-400 hover:text-sky-300 underline pt-0.5"
                >
                  <ExternalLink size={11} />
                  <span>Xem nguồn bản tin</span>
                </a>
              )}
            </div>

            {/* Chi tiết sự cố đích */}
            <div className="rounded-lg border border-slate-800 bg-slate-950/60 p-4 space-y-3">
              <div className="flex items-center justify-between border-b border-slate-800 pb-2">
                <span className="font-semibold text-sky-300 flex flex-wrap items-center gap-1.5">
                  <Database className="w-3.5 h-3.5" />
                  <span>Chi tiết sự cố đích: {linkDetail?.incident_id || linkTarget.incidentId}</span>
                  {linkDetail && linkDetail.incident_id !== linkTarget.incidentId && (
                    <span className="px-1.5 py-0.5 rounded bg-sky-500/15 text-sky-200 border border-sky-500/30 text-[11px] font-normal">
                      đã gộp từ {linkTarget.incidentId}
                    </span>
                  )}
                </span>
                {linkDetail && (
                  <span className="text-[11px] text-slate-400 tabular-nums">
                    {linkDetail.observations.length} quan sát · Cập nhật{' '}
                    {new Date(linkDetail.last_seen_at).toLocaleString('vi-VN')}
                  </span>
                )}
              </div>

              {linkDetailLoading && (
                <div className="py-8 flex items-center justify-center gap-2 text-slate-300">
                  <Loader2 className="w-4 h-4 animate-spin text-sky-400" />
                  <span>Đang tải chi tiết sự cố {linkTarget.incidentId}...</span>
                </div>
              )}

              {!linkDetailLoading && linkDetailError && (
                <div role="alert" className="rounded-lg border border-rose-500/30 bg-rose-500/10 p-3 text-rose-200 flex items-center justify-between gap-3">
                  <span>Không tải được chi tiết sự cố: {linkDetailError}</span>
                  <button
                    type="button"
                    onClick={() => void openLinkPreview(linkTarget.item, linkTarget.incidentId)}
                    className="px-2.5 py-1 rounded bg-rose-600 hover:bg-rose-500 text-white font-semibold shrink-0"
                  >
                    Thử lại
                  </button>
                </div>
              )}

              {!linkDetailLoading && linkDetail && (
                <div className="space-y-3">
                  {linkDetail.identity_keys.length > 0 && (
                    <div className="space-y-1">
                      <div className="text-[11px] uppercase tracking-wider text-slate-400 font-semibold">
                        Định danh sự cố
                      </div>
                      <div className="flex flex-wrap gap-1.5">
                        {linkDetail.identity_keys.map((key) => (
                          <span
                            key={key}
                            className="px-2 py-0.5 rounded bg-slate-900 border border-slate-700 font-mono text-[11px] text-slate-200"
                          >
                            {key}
                          </span>
                        ))}
                      </div>
                    </div>
                  )}

                  {linkDetail.current_facts.length > 0 && (
                    <div className="space-y-1.5">
                      <div className="text-[11px] uppercase tracking-wider text-slate-400 font-semibold">
                        Thực thể & dữ kiện hiện có ({linkDetail.current_facts.length})
                      </div>
                      <div className="grid grid-cols-1 sm:grid-cols-2 gap-1.5">
                        {linkDetail.current_facts.slice(0, 8).map((fact, idx) => (
                          <div
                            key={`${fact.type}-${fact.value}-${idx}`}
                            className="rounded border border-slate-800 bg-slate-900/70 px-2.5 py-1.5 flex items-start justify-between gap-2"
                          >
                            <span className="text-slate-400 font-mono text-[11px] shrink-0">
                              {fact.type}:
                            </span>
                            <span className="text-slate-100 text-right break-words">
                              {fact.value}
                            </span>
                          </div>
                        ))}
                      </div>
                    </div>
                  )}

                  {linkDetail.observations.length > 0 && (
                    <div className="space-y-1.5">
                      <div className="text-[11px] uppercase tracking-wider text-slate-400 font-semibold">
                        Bản tin đã ghi nhận trong sự cố ({linkDetail.observations.length})
                      </div>
                      <div className="space-y-1.5 max-h-48 overflow-y-auto pr-1">
                        {linkDetail.observations.slice(0, 5).map((obs) => (
                          <div
                            key={obs.message_id}
                            className="rounded border border-slate-800 bg-slate-900/60 p-2.5 space-y-1"
                          >
                            <div className="flex flex-wrap items-center justify-between gap-2 text-[11px] text-slate-400">
                              <span className="font-mono text-sky-300">#{obs.message_id}</span>
                              <span>
                                {obs.published_at || obs.event_time || obs.ingested_at
                                  ? new Date(
                                      (obs.published_at || obs.event_time || obs.ingested_at) as string
                                    ).toLocaleString('vi-VN')
                                  : 'Chưa rõ thời gian'}
                              </span>
                            </div>
                            <p className="text-slate-200 leading-relaxed">
                              {obs.canonical_summary || '(Không có bản tóm tắt)'}
                            </p>
                            {obs.canonical_url && (
                              <a
                                href={obs.canonical_url}
                                target="_blank"
                                rel="noopener noreferrer"
                                className="inline-flex items-center gap-1 text-[11px] text-sky-400 hover:text-sky-300 underline"
                              >
                                <ExternalLink size={10} />
                                <span>Nguồn #{obs.message_id}</span>
                              </a>
                            )}
                          </div>
                        ))}
                      </div>
                    </div>
                  )}
                </div>
              )}
            </div>

            <div>
              <label htmlFor="mbi-link-reason-input" className="block text-slate-300 font-medium mb-1">
                Lý do gắn vào sự cố này
              </label>
              <input
                id="mbi-link-reason-input"
                type="text"
                value={linkReason}
                onChange={(e) => setLinkReason(e.target.value)}
                disabled={busy}
                placeholder="Linked by operator"
                className="w-full rounded-lg border border-slate-800 bg-slate-950 px-3 py-2 text-xs text-slate-200 outline-none focus:border-sky-500"
              />
            </div>
          </div>
        )}
      </Modal>

      <ConfirmModal
        isOpen={confirmKind !== null}
        onClose={() => setConfirmKind(null)}
        onConfirm={() => {
          if (confirmKind === 'auto_promote') void executeAutoPromote();
          if (confirmKind === 'dismiss_legacy') void executeDismissLegacy();
        }}
        title={
          confirmKind === 'auto_promote'
            ? 'Tự động duyệt bản tin mức cao'
            : 'Lưu trữ bản tin tồn đọng cũ (> 72 giờ)'
        }
        message={
          confirmKind === 'auto_promote'
            ? `Hệ thống sẽ tự động duyệt toàn bộ bản tin có định danh CVE/Malware mức HIGH trong ${hoursFilter === '72' ? 72 : 168} giờ qua thành sự cố chính thức.`
            : 'Các bản tin tồn đọng cũ hơn 72 giờ chưa xử lý sẽ được đánh dấu lưu trữ để làm sạch hàng đợi rà soát.'
        }
        profileId={profile}
        targetUnit="observation_reviews / incidents"
        confirmText={confirmKind === 'auto_promote' ? 'Chạy tự động duyệt' : 'Lưu trữ tồn đọng'}
        confirmVariant={confirmKind === 'auto_promote' ? 'primary' : 'warning'}
        isLoading={busy}
      />
    </div>
  );

  if (embeddedAsTab) {
    return content;
  }

  return (
    <div className="rounded-xl border border-slate-800 bg-slate-900 overflow-hidden">
      <button
        type="button"
        aria-expanded={isExpanded}
        onClick={() => setIsExpanded(!isExpanded)}
        className="w-full flex items-center justify-between p-4 text-left hover:bg-slate-800/50 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-sky-500 transition-colors"
      >
        <div className="flex items-center gap-3">
          <ShieldAlert className="w-5 h-5 text-amber-400 shrink-0" />
          <div>
            <div className="font-semibold text-slate-100 flex flex-wrap items-center gap-2">
              <span>Hàng đợi rà soát Sự cố</span>
              {queue.high_tier_total !== undefined && queue.high_tier_total > 0 && (
                <span className="px-2 py-0.5 rounded-full text-xs font-medium bg-rose-500/20 text-rose-300 border border-rose-500/40 tabular-nums">
                  {queue.high_tier_total} tin mức cao
                </span>
              )}
              <span className="px-2 py-0.5 rounded-full text-xs bg-slate-800 text-slate-300 border border-slate-700 tabular-nums">
                {queue.total} tin đang chờ
              </span>
            </div>
            <p className="text-xs text-slate-400 mt-0.5">
              Duyệt tin nghi ngờ, gộp/liên kết thủ công hoặc dọn hàng đợi tồn đọng
            </p>
          </div>
        </div>
        <span className="p-1 text-slate-300">
          {isExpanded ? <ChevronUp size={20} /> : <ChevronDown size={20} />}
        </span>
      </button>

      {isExpanded && content}
    </div>
  );
}
