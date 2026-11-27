import React, { useState, useEffect, useCallback } from 'react';
import {
  Play,
  Terminal,
  AlertTriangle,
  CheckCircle2,
  Clock,
  Eye,
  Layers,
  Database,
  RefreshCw,
  GitMerge,
  Trash2,
  Search,
  Send,
  X,
  FileText,
  AlertCircle,
  ShieldCheck,
  Sparkles,
  Wrench,
} from 'lucide-react';
import {
  JobRecord,
  OperationSpec,
  ScheduledOperation,
  OpsHealthData,
  OpsDuplicateScanResult,
} from '../types';
import { ConfirmModal } from '../components/ConfirmModal';
import { Modal } from '../components/Modal';
import { useToast } from '../lib/ToastContext';
import { formatTimestamp } from '../time';
import { api } from '../api';

interface OperationsPageProps {
  specs: OperationSpec[];
  jobs: JobRecord[];
  scheduled: ScheduledOperation[];
  activeProfile: string;
  timezone?: string;
  onRunOperation: (key: string, confirmed: boolean) => Promise<void>;
  onViewJobLogs: (jobId: string) => void;
  onNavigateReview?: () => void;
  isRunningAny: boolean;
}

type OpsTab = 'system' | 'publishing' | 'cleanup';

function getJobTriggerLabel(job: JobRecord): string {
  const trigger = String(job.metadata?.trigger || 'manual');
  if (trigger === 'realtime') return 'Realtime';
  if (trigger === 'systemd') return 'Scheduler';
  if (trigger === 'cli') return 'CLI';
  return 'Manual';
}

export const OperationsPage: React.FC<OperationsPageProps> = ({
  specs,
  jobs,
  activeProfile,
  timezone,
  onRunOperation,
  onViewJobLogs,
  onNavigateReview,
}) => {
  const toast = useToast();
  const [activeTab, setActiveTab] = useState<OpsTab>('system');
  const [isExecutingOp, setIsExecutingOp] = useState(false);

  // Generic confirmation modal
  const [pendingConfirm, setPendingConfirm] = useState<{
    title: string;
    message: string;
    targetUnit?: string;
    sideEffects?: string[];
    confirmText: string;
    variant: 'danger' | 'warning' | 'primary';
    run: () => Promise<void>;
  } | null>(null);

  // Recent incidents autocomplete for Roundup & Test Alert
  const [recentIncidentHints, setRecentIncidentHints] = useState<{ id: string; summary: string }[]>([]);

  // System & DB Health State
  const [healthData, setHealthData] = useState<OpsHealthData | null>(null);
  const [isLoadingHealth, setIsLoadingHealth] = useState(false);

  // Duplicates State
  const [duplicatesResult, setDuplicatesResult] = useState<OpsDuplicateScanResult | null>(null);
  const [isScanningDuplicates, setIsScanningDuplicates] = useState(false);
  const [scanHours, setScanHours] = useState<number>(0);
  const [scanThreshold, setScanThreshold] = useState<number>(0.72);

  // Clean Roundup State
  const [roundupIncidentId, setRoundupIncidentId] = useState('');
  const [roundupMessageId, setRoundupMessageId] = useState('');
  const [roundupReason, setRoundupReason] = useState('aggregate_roundup_report');
  const [isProcessingRoundup, setIsProcessingRoundup] = useState(false);

  // Publishing State
  const [digestHours, setDigestHours] = useState<number>(0);
  const [eveningDigestHours, setEveningDigestHours] = useState<number>(0);
  const [alertIncidentId, setAlertIncidentId] = useState('');
  const [alertType, setAlertType] = useState<'new' | 'update'>('new');
  const [isProcessingPublish, setIsProcessingPublish] = useState(false);

  // Result Modal & Error Banner
  const [opsResultModal, setOpsResultModal] = useState<{
    title: string;
    isDryRun: boolean;
    data: any;
  } | null>(null);
  const [opsErrorMessage, setOpsErrorMessage] = useState<string | null>(null);

  const hasSpec = (key: string) => specs.length === 0 || specs.some((s) => s.key === key);

  const loadHealth = useCallback(async () => {
    if (!activeProfile) return;
    try {
      setIsLoadingHealth(true);
      setOpsErrorMessage(null);
      const data = await api.getOpsHealth(activeProfile);
      setHealthData(data);
    } catch (err: any) {
      setOpsErrorMessage(err.message || 'Lỗi khi tải thông tin sức khỏe hệ thống');
    } finally {
      setIsLoadingHealth(false);
    }
  }, [activeProfile]);

  useEffect(() => {
    if (!activeProfile) return;
    setDuplicatesResult(null);
    void loadHealth();
    api
      .getIncidents(activeProfile, { sort: 'latest' })
      .then((res) =>
        setRecentIncidentHints(
          (res.incidents || []).slice(0, 25).map((inc) => ({
            id: inc.incident_id,
            summary: inc.summary || inc.cves?.[0] || inc.threat_actor || '',
          }))
        )
      )
      .catch(() => {});
  }, [activeProfile, loadHealth]);

  const triggerCliOp = async (key: string, confirmed: boolean) => {
    if (!activeProfile) {
      toast.warning('Hãy chọn profile trước khi thao tác.');
      return;
    }
    try {
      setIsExecutingOp(true);
      setOpsErrorMessage(null);
      await onRunOperation(key, confirmed);
    } finally {
      setIsExecutingOp(false);
    }
  };

  // System Maintenance Handlers
  const handleVacuum = async (execute: boolean) => {
    if (!activeProfile) return;
    try {
      setOpsErrorMessage(null);
      const res = await api.vacuumOpsDatabase(activeProfile, execute);
      setOpsResultModal({
        title: execute ? 'Kết quả tối ưu CSDL (VACUUM)' : 'Xem trước tối ưu CSDL (Dry-run)',
        isDryRun: !execute,
        data: res,
      });
      if (execute) void loadHealth();
    } catch (err: any) {
      setOpsErrorMessage(err.message || 'Lỗi khi tối ưu CSDL');
    }
  };

  const handleResetCheckpoint = async (to: string | number, execute: boolean) => {
    if (!activeProfile) return;
    try {
      setOpsErrorMessage(null);
      const res = await api.resetOpsCheckpoint(activeProfile, { to, execute });
      setOpsResultModal({
        title: execute ? 'Kết quả đồng bộ checkpoint' : 'Xem trước đồng bộ checkpoint (Dry-run)',
        isDryRun: !execute,
        data: res,
      });
      if (execute) void loadHealth();
    } catch (err: any) {
      setOpsErrorMessage(err.message || 'Lỗi khi đồng bộ checkpoint');
    }
  };

  // Publishing Handlers
  const handleMorningDigest = async (execute: boolean) => {
    if (!activeProfile) return;
    try {
      setIsProcessingPublish(true);
      setOpsErrorMessage(null);
      const res = await api.publishOpsMorningDigest(activeProfile, { hours: digestHours, execute });
      setOpsResultModal({
        title: execute ? 'Kết quả phát hành bản tin 08:00' : 'Xem trước bản tin 08:00 (Dry-run)',
        isDryRun: !execute,
        data: res,
      });
    } catch (err: any) {
      setOpsErrorMessage(err.message || 'Lỗi khi xử lý bản tin sáng');
    } finally {
      setIsProcessingPublish(false);
    }
  };

  const handleEveningDigest = async (execute: boolean) => {
    if (!activeProfile) return;
    try {
      setIsProcessingPublish(true);
      setOpsErrorMessage(null);
      const res = await api.publishOpsEveningDigest(activeProfile, { hours: eveningDigestHours, execute });
      setOpsResultModal({
        title: execute ? 'Kết quả phát hành bản tin 18:00' : 'Xem trước bản tin 18:00 (Dry-run)',
        isDryRun: !execute,
        data: res,
      });
    } catch (err: any) {
      setOpsErrorMessage(err.message || 'Lỗi khi xử lý bản tin cuối ngày');
    } finally {
      setIsProcessingPublish(false);
    }
  };

  const handleTestAlert = async (execute: boolean) => {
    if (!activeProfile || !alertIncidentId.trim()) {
      toast.warning('Vui lòng chọn hoặc nhập Mã sự cố cần thử nghiệm cảnh báo.');
      return;
    }
    try {
      setIsProcessingPublish(true);
      setOpsErrorMessage(null);
      const res = await api.testOpsAlert(activeProfile, {
        incident_id: alertIncidentId.trim(),
        type: alertType,
        execute,
      });
      setOpsResultModal({
        title: execute ? 'Kết quả phát hành cảnh báo' : 'Xem trước cảnh báo sự cố (Dry-run)',
        isDryRun: !execute,
        data: res,
      });
    } catch (err: any) {
      setOpsErrorMessage(err.message || 'Lỗi khi thử nghiệm cảnh báo');
    } finally {
      setIsProcessingPublish(false);
    }
  };

  // Cleanup Handlers (Duplicates + Clean Roundup)
  const handleScanDuplicates = async () => {
    if (!activeProfile) return;
    try {
      setIsScanningDuplicates(true);
      setOpsErrorMessage(null);
      const res = await api.scanOpsDuplicates(activeProfile, scanHours, scanThreshold);
      setDuplicatesResult(res);
    } catch (err: any) {
      setOpsErrorMessage(err.message || 'Lỗi khi quét sự cố trùng lặp');
    } finally {
      setIsScanningDuplicates(false);
    }
  };

  const handleMerge = async (canonicalId: string, mergeIds: string[], execute: boolean) => {
    if (!activeProfile) return;
    try {
      setOpsErrorMessage(null);
      const res = await api.mergeOpsIncidents(activeProfile, {
        canonical_id: canonicalId,
        merge_ids: mergeIds,
        execute,
      });
      setOpsResultModal({
        title: execute ? 'Kết quả thực thi gộp sự cố' : 'Xem trước gộp sự cố (Dry-run)',
        isDryRun: !execute,
        data: res,
      });
      if (execute) {
        void handleScanDuplicates();
        void loadHealth();
      }
    } catch (err: any) {
      setOpsErrorMessage(err.message || 'Lỗi khi gộp sự cố');
    }
  };

  const handleBatchMerge = async (execute: boolean) => {
    if (!activeProfile) return;
    try {
      setOpsErrorMessage(null);
      const res = await api.batchMergeOpsDuplicates(activeProfile, {
        hours: scanHours,
        threshold: scanThreshold,
        execute,
      });
      setOpsResultModal({
        title: execute ? 'Kết quả gộp hàng loạt cụm sự cố' : 'Xem trước gộp hàng loạt (Dry-run)',
        isDryRun: !execute,
        data: res,
      });
      if (execute) {
        void handleScanDuplicates();
        void loadHealth();
      }
    } catch (err: any) {
      setOpsErrorMessage(err.message || 'Lỗi khi gộp hàng loạt');
    }
  };

  const handleCleanRoundup = async (execute: boolean) => {
    if (!activeProfile || !roundupIncidentId.trim()) {
      toast.warning('Vui lòng chọn hoặc nhập Mã sự cố tổng hợp cần hủy bỏ.');
      return;
    }
    try {
      setIsProcessingRoundup(true);
      setOpsErrorMessage(null);
      const res = await api.cleanOpsRoundup(activeProfile, {
        incident_id: roundupIncidentId.trim(),
        message_id: roundupMessageId.trim() ? parseInt(roundupMessageId.trim(), 10) : undefined,
        reason: roundupReason.trim() || 'aggregate_roundup_report',
        execute,
      });
      setOpsResultModal({
        title: execute ? 'Kết quả hủy bỏ báo cáo tổng hợp' : 'Xem trước hủy báo cáo tổng hợp (Dry-run)',
        isDryRun: !execute,
        data: res,
      });
      if (execute) {
        setRoundupIncidentId('');
        setRoundupMessageId('');
        void loadHealth();
      }
    } catch (err: any) {
      setOpsErrorMessage(err.message || 'Lỗi khi xử lý báo cáo tổng hợp');
    } finally {
      setIsProcessingRoundup(false);
    }
  };

  const recentJobs = jobs.slice(0, 12);

  return (
    <div className="space-y-6">
      {!activeProfile && (
        <div className="p-4 rounded-xl bg-amber-500/10 border border-amber-500/30 text-amber-300 text-xs flex items-center space-x-2">
          <AlertTriangle className="w-4 h-4 shrink-0" />
          <span>Hãy chọn một profile từ thanh điều hướng trên cùng trước khi thao tác vận hành.</span>
        </div>
      )}

      {/* Header + Unified 3-Tab Switcher */}
      <div className="flex flex-col lg:flex-row lg:items-center justify-between gap-4 border-b border-slate-800 pb-4">
        <div>
          <h2 className="text-xl font-bold text-white tracking-wide flex items-center space-x-2.5">
            <span>Vận Hành &amp; Bảo Trì Hệ Thống</span>
            {activeProfile && (
              <span className="text-xs px-2.5 py-0.5 rounded-full font-mono bg-sky-500/10 text-sky-400 border border-sky-500/30">
                {activeProfile.toUpperCase()}
              </span>
            )}
          </h2>
          <p className="text-xs text-slate-400 mt-1">
            Kiểm soát sức khỏe CSDL, phát hành bản tin Telegram và dọn dẹp sự cố trùng lặp.
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <div className="flex items-center bg-slate-900 border border-slate-800 rounded-xl p-1 shadow-inner">
            <button
              type="button"
              onClick={() => setActiveTab('system')}
              className={`px-3.5 py-2 rounded-lg text-xs font-semibold transition flex items-center space-x-1.5 ${
                activeTab === 'system'
                  ? 'bg-sky-600 text-white shadow-sm'
                  : 'text-slate-400 hover:text-slate-200'
              }`}
            >
              <Database className="w-3.5 h-3.5" />
              <span>Hệ thống &amp; CSDL</span>
            </button>
            <button
              type="button"
              onClick={() => setActiveTab('publishing')}
              className={`px-3.5 py-2 rounded-lg text-xs font-semibold transition flex items-center space-x-1.5 ${
                activeTab === 'publishing'
                  ? 'bg-emerald-600 text-white shadow-sm'
                  : 'text-slate-400 hover:text-slate-200'
              }`}
            >
              <Send className="w-3.5 h-3.5" />
              <span>Phát hành Telegram</span>
            </button>
            <button
              type="button"
              onClick={() => {
                setActiveTab('cleanup');
                if (!duplicatesResult) void handleScanDuplicates();
              }}
              className={`px-3.5 py-2 rounded-lg text-xs font-semibold transition flex items-center space-x-1.5 ${
                activeTab === 'cleanup'
                  ? 'bg-amber-600 text-white shadow-sm'
                  : 'text-slate-400 hover:text-slate-200'
              }`}
            >
              <Wrench className="w-3.5 h-3.5" />
              <span>Dọn dẹp sự cố</span>
            </button>
          </div>

          {onNavigateReview && (
            <button
              type="button"
              onClick={onNavigateReview}
              className="px-3 py-2 rounded-xl text-xs font-medium bg-slate-900 hover:bg-slate-800 text-slate-300 border border-slate-800 transition flex items-center space-x-1.5"
              title="Rà soát các bản tin chưa chắc chắn tại trang Rà soát"
            >
              <Sparkles className="w-3.5 h-3.5 text-amber-400" />
              <span>Hàng đợi Rà soát</span>
            </button>
          )}
        </div>
      </div>

      {opsErrorMessage && (
        <div className="p-3.5 rounded-xl bg-rose-500/10 border border-rose-500/30 text-rose-300 text-xs flex items-center justify-between">
          <div className="flex items-center space-x-2">
            <AlertCircle className="w-4 h-4 shrink-0 text-rose-400" />
            <span>{opsErrorMessage}</span>
          </div>
          <button type="button" onClick={() => setOpsErrorMessage(null)} className="text-rose-400 hover:text-rose-200">
            <X className="w-4 h-4" />
          </button>
        </div>
      )}

      {/* TAB 1: SYSTEM & DATABASE */}
      {activeTab === 'system' && (
        <div className="space-y-6">
          <div className="flex items-center justify-between">
            <h3 className="text-xs font-bold uppercase tracking-wider text-slate-300">
              Sức khỏe CSDL &amp; Checkpoint
            </h3>
            <button
              type="button"
              onClick={loadHealth}
              disabled={isLoadingHealth || !activeProfile}
              className="px-3 py-1.5 rounded-lg text-xs font-semibold bg-slate-800 hover:bg-slate-700 text-slate-200 border border-slate-700 transition flex items-center space-x-1.5 disabled:opacity-50"
            >
              <RefreshCw className={`w-3.5 h-3.5 ${isLoadingHealth ? 'animate-spin text-sky-400' : ''}`} />
              <span>Làm mới</span>
            </button>
          </div>

          {healthData && (
            <div className="grid grid-cols-1 md:grid-cols-3 gap-4">
              <div className="bg-slate-900/70 border border-slate-800 rounded-xl p-4 space-y-2">
                <div className="flex items-center justify-between text-slate-400">
                  <span className="text-xs font-medium uppercase tracking-wider">Cơ sở dữ liệu SQLite</span>
                  <Database className="w-4 h-4 text-sky-400" />
                </div>
                <div className="text-2xl font-bold font-mono text-white">
                  {healthData.database.size_mb ?? 0} <span className="text-xs text-slate-400 font-sans">MB</span>
                </div>
                <div className="text-xs text-slate-400 flex items-center justify-between pt-1 border-t border-slate-800/80">
                  <span className="truncate max-w-[220px]" title={healthData.database.path}>
                    {healthData.database.path}
                  </span>
                  <span className="font-mono text-emerald-400 uppercase font-semibold shrink-0 ml-2">
                    {healthData.database.journal_mode || 'WAL'}
                  </span>
                </div>
              </div>

              <div className="bg-slate-900/70 border border-slate-800 rounded-xl p-4 space-y-2">
                <div className="flex items-center justify-between text-slate-400">
                  <span className="text-xs font-medium uppercase tracking-wider">Độ trễ Checkpoint</span>
                  <Clock className="w-4 h-4 text-amber-400" />
                </div>
                <div className="text-2xl font-bold font-mono">
                  {healthData.pipeline.lag_messages === 0 ? (
                    <span className="text-emerald-400 flex items-center space-x-1.5">
                      <CheckCircle2 className="w-5 h-5 inline" />
                      <span>Kịp thời (0 tin)</span>
                    </span>
                  ) : (
                    <span className="text-amber-400">
                      {healthData.pipeline.lag_messages}{' '}
                      <span className="text-xs font-sans text-slate-400">tin chưa xử lý</span>
                    </span>
                  )}
                </div>
                <div className="text-xs text-slate-400 flex items-center justify-between pt-1 border-t border-slate-800/80 font-mono">
                  <span>Last: #{healthData.pipeline.last_processed_message_id || 0}</span>
                  <span>Max: #{healthData.pipeline.max_observed_message_id || 0}</span>
                </div>
              </div>

              <div className="bg-slate-900/70 border border-slate-800 rounded-xl p-4 space-y-2">
                <div className="flex items-center justify-between text-slate-400">
                  <span className="text-xs font-medium uppercase tracking-wider">Bản ghi nghiệp vụ</span>
                  <Layers className="w-4 h-4 text-sky-400" />
                </div>
                <div className="text-2xl font-bold font-mono text-white">
                  {healthData.database.table_counts?.incidents ?? 0}{' '}
                  <span className="text-xs text-slate-400 font-sans">sự cố</span>
                </div>
                <div className="text-xs text-slate-400 flex items-center justify-between pt-1 border-t border-slate-800/80 font-mono">
                  <span>{healthData.database.table_counts?.observations ?? 0} quan sát</span>
                  <span>{healthData.database.table_counts?.runs ?? 0} phiên chạy</span>
                </div>
              </div>
            </div>
          )}

          {/* Core Pipeline & DB Maintenance Actions */}
          <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
            {/* Validate Config */}
            {hasSpec('validate') && (
              <div className="bg-slate-900/70 border border-slate-800 rounded-xl p-5 flex flex-col justify-between">
                <div>
                  <div className="flex items-center justify-between gap-2">
                    <h4 className="font-semibold text-slate-100 text-sm flex items-center space-x-2">
                      <ShieldCheck className="w-4 h-4 text-emerald-400" />
                      <span>Kiểm tra cấu hình &amp; sẵn sàng</span>
                    </h4>
                    <span className="px-2 py-0.5 rounded text-[10px] font-semibold uppercase bg-emerald-500/10 text-emerald-400 border border-emerald-500/20">
                      Read-only
                    </span>
                  </div>
                  <p className="text-xs text-slate-400 mt-1.5">
                    Xác thực bundle cấu hình (`settings.toml`, `models.toml`, `rules.toml`) và kết nối provider cho profile hiện tại.
                  </p>
                </div>
                <div className="mt-4 pt-3 border-t border-slate-800/70 flex items-center justify-end">
                  <button
                    type="button"
                    disabled={!activeProfile || isExecutingOp}
                    onClick={() => void triggerCliOp('validate', false)}
                    className="px-3.5 py-1.5 rounded-lg text-xs font-semibold bg-sky-600 hover:bg-sky-500 text-white transition disabled:opacity-50 flex items-center space-x-1.5"
                  >
                    <Play className="w-3.5 h-3.5 fill-current" />
                    <span>Chạy Validate</span>
                  </button>
                </div>
              </div>
            )}

            {/* Manual Batch Run */}
            {(hasSpec('run') || hasSpec('run-dry')) && (
              <div className="bg-slate-900/70 border border-slate-800 rounded-xl p-5 flex flex-col justify-between">
                <div>
                  <div className="flex items-center justify-between gap-2">
                    <h4 className="font-semibold text-slate-100 text-sm flex items-center space-x-2">
                      <Terminal className="w-4 h-4 text-sky-400" />
                      <span>Quét &amp; phân tích thủ công (Batch Run)</span>
                    </h4>
                    <span className="px-2 py-0.5 rounded text-[10px] font-semibold uppercase bg-amber-500/10 text-amber-400 border border-amber-500/20">
                      Checkpoint
                    </span>
                  </div>
                  <p className="text-xs text-slate-400 mt-1.5">
                    Chạy 1 lượt quét tin mới theo lô (hữu ích cho profile không bật realtime; profile đang chạy realtime có thể đang giữ lock).
                  </p>
                </div>
                <div className="mt-4 pt-3 border-t border-slate-800/70 flex items-center justify-end space-x-2">
                  {hasSpec('run-dry') && (
                    <button
                      type="button"
                      disabled={!activeProfile || isExecutingOp}
                      onClick={() => void triggerCliOp('run-dry', false)}
                      className="px-3 py-1.5 rounded-lg text-xs font-medium bg-slate-800 hover:bg-slate-700 text-slate-200 transition disabled:opacity-50"
                    >
                      Chạy thử (Dry-run)
                    </button>
                  )}
                  {hasSpec('run') && (
                    <button
                      type="button"
                      disabled={!activeProfile || isExecutingOp}
                      onClick={() =>
                        setPendingConfirm({
                          title: `Chạy quét thủ công cho '${activeProfile}'?`,
                          message: 'Hệ thống sẽ phân tích các tin mới, có thể gửi cảnh báo Telegram và dịch chuyển checkpoint.',
                          targetUnit: `run (${activeProfile})`,
                          confirmText: 'Chạy quét ngay',
                          variant: 'warning',
                          run: () => triggerCliOp('run', true),
                        })
                      }
                      className="px-3.5 py-1.5 rounded-lg text-xs font-semibold bg-sky-600 hover:bg-sky-500 text-white transition disabled:opacity-50 flex items-center space-x-1.5"
                    >
                      <Play className="w-3.5 h-3.5 fill-current" />
                      <span>Chạy quét ngay</span>
                    </button>
                  )}
                </div>
              </div>
            )}

            {/* Sync Checkpoint */}
            <div className="bg-slate-900/70 border border-slate-800 rounded-xl p-5 flex flex-col justify-between">
              <div>
                <h4 className="font-semibold text-slate-100 text-sm">Đồng bộ điểm Checkpoint</h4>
                <p className="text-xs text-slate-400 mt-1.5">
                  Đẩy `last_processed_message_id` về tin mới nhất đã quan sát để bỏ qua backlog cũ hoặc xóa lag tồn đọng.
                </p>
              </div>
              <div className="mt-4 pt-3 border-t border-slate-800/70 flex items-center justify-end space-x-2">
                <button
                  type="button"
                  disabled={!activeProfile}
                  onClick={() => void handleResetCheckpoint('latest', false)}
                  className="px-3 py-1.5 rounded-lg text-xs font-medium bg-slate-800 hover:bg-slate-700 text-slate-200 transition disabled:opacity-50"
                >
                  Xem trước (Dry-run)
                </button>
                <button
                  type="button"
                  disabled={!activeProfile}
                  onClick={() =>
                    setPendingConfirm({
                      title: 'Đồng bộ Checkpoint về tin mới nhất?',
                      message: 'Cập nhật checkpoint message_id về bản ghi mới nhất trong observations để xóa bỏ độ trễ tồn đọng.',
                      targetUnit: 'checkpoint.last_processed_message_id',
                      confirmText: 'Thực thi đồng bộ',
                      variant: 'warning',
                      run: () => handleResetCheckpoint('latest', true),
                    })
                  }
                  className="px-3.5 py-1.5 rounded-lg text-xs font-semibold bg-amber-600 hover:bg-amber-500 text-white transition disabled:opacity-50"
                >
                  Đồng bộ Checkpoint
                </button>
              </div>
            </div>

            {/* SQLite Vacuum */}
            <div className="bg-slate-900/70 border border-slate-800 rounded-xl p-5 flex flex-col justify-between">
              <div>
                <h4 className="font-semibold text-slate-100 text-sm">Tối ưu &amp; thu gọn CSDL (VACUUM)</h4>
                <p className="text-xs text-slate-400 mt-1.5">
                  Chạy `PRAGMA optimize` và `VACUUM` để giải phóng dung lượng đĩa và tái lập chỉ mục SQLite.
                </p>
              </div>
              <div className="mt-4 pt-3 border-t border-slate-800/70 flex items-center justify-end space-x-2">
                <button
                  type="button"
                  disabled={!activeProfile}
                  onClick={() => void handleVacuum(false)}
                  className="px-3 py-1.5 rounded-lg text-xs font-medium bg-slate-800 hover:bg-slate-700 text-slate-200 transition disabled:opacity-50"
                >
                  Xem trước (Dry-run)
                </button>
                <button
                  type="button"
                  disabled={!activeProfile}
                  onClick={() =>
                    setPendingConfirm({
                      title: 'Chạy VACUUM tối ưu CSDL?',
                      message: 'Hệ thống sẽ chạy PRAGMA optimize và VACUUM để thu gọn dung lượng đĩa và tái lập chỉ mục SQLite.',
                      targetUnit: 'state.sqlite (VACUUM)',
                      confirmText: 'Thực thi VACUUM',
                      variant: 'warning',
                      run: () => handleVacuum(true),
                    })
                  }
                  className="px-3.5 py-1.5 rounded-lg text-xs font-semibold bg-emerald-600 hover:bg-emerald-500 text-white transition disabled:opacity-50"
                >
                  Thực thi VACUUM
                </button>
              </div>
            </div>
          </div>

          {/* Compact Recent Jobs History */}
          <div className="bg-slate-900/70 border border-slate-800 rounded-xl overflow-hidden">
            <div className="px-4 py-3 border-b border-slate-800 flex items-center justify-between">
              <div className="flex items-center space-x-2">
                <Terminal className="w-4 h-4 text-sky-400" />
                <h3 className="text-xs font-bold text-slate-100 uppercase tracking-wider">
                  Lịch sử tác vụ gần đây
                </h3>
              </div>
              <span className="text-xs text-slate-400 font-mono">
                {recentJobs.length}/{jobs.length} lượt
              </span>
            </div>
            <div className="overflow-x-auto">
              <table className="w-full text-left text-xs">
                <thead className="bg-slate-950/60 uppercase text-slate-400 border-b border-slate-800 font-semibold">
                  <tr>
                    <th className="px-4 py-2.5">Tác vụ</th>
                    <th className="px-4 py-2.5">Kênh</th>
                    <th className="px-4 py-2.5">Nguồn</th>
                    <th className="px-4 py-2.5">Trạng thái</th>
                    <th className="px-4 py-2.5">Bắt đầu</th>
                    <th className="px-4 py-2.5 text-right">Log</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-800/60 font-mono">
                  {recentJobs.length === 0 ? (
                    <tr>
                      <td colSpan={6} className="px-4 py-6 text-center text-slate-500 font-sans">
                        Chưa có tác vụ nào được ghi nhận.
                      </td>
                    </tr>
                  ) : (
                    recentJobs.map((job) => (
                      <tr key={job.id} className="hover:bg-slate-800/30 transition">
                        <td className="px-4 py-2.5 font-sans font-medium text-slate-200">{job.operation_name}</td>
                        <td className="px-4 py-2.5 uppercase font-bold text-sky-400">{job.profile_id}</td>
                        <td className="px-4 py-2.5 text-slate-300 font-sans">{getJobTriggerLabel(job)}</td>
                        <td className="px-4 py-2.5 font-sans">
                          {job.status === 'succeeded' ? (
                            <span className="inline-flex items-center space-x-1 px-2 py-0.5 rounded-full text-[11px] font-semibold bg-emerald-500/10 text-emerald-400 border border-emerald-500/20">
                              <CheckCircle2 className="w-3 h-3" />
                              <span>Thành công</span>
                            </span>
                          ) : job.status === 'failed' ? (
                            <span className="inline-flex items-center space-x-1 px-2 py-0.5 rounded-full text-[11px] font-semibold bg-rose-500/10 text-rose-400 border border-rose-500/20">
                              <AlertTriangle className="w-3 h-3" />
                              <span>Lỗi ({job.exit_code ?? 1})</span>
                            </span>
                          ) : job.status === 'running' ? (
                            <span className="inline-flex items-center space-x-1 px-2 py-0.5 rounded-full text-[11px] font-semibold bg-sky-500/10 text-sky-400 border border-sky-500/20">
                              <Clock className="w-3 h-3 animate-spin" />
                              <span>Đang chạy</span>
                            </span>
                          ) : (
                            <span className="inline-flex items-center space-x-1 px-2 py-0.5 rounded-full text-[11px] font-semibold bg-slate-500/10 text-slate-300 border border-slate-500/20">
                              <span>{job.status}</span>
                            </span>
                          )}
                        </td>
                        <td className="px-4 py-2.5 text-slate-400">{formatTimestamp(job.started_at, timezone)}</td>
                        <td className="px-4 py-2.5 text-right font-sans">
                          <button
                            type="button"
                            onClick={() => onViewJobLogs(job.id)}
                            className="px-2.5 py-1 rounded text-xs font-medium text-slate-300 hover:text-white bg-slate-800 hover:bg-slate-700 transition inline-flex items-center space-x-1"
                          >
                            <Eye className="w-3 h-3" />
                            <span>Xem</span>
                          </button>
                        </td>
                      </tr>
                    ))
                  )}
                </tbody>
              </table>
            </div>
          </div>
        </div>
      )}

      {/* TAB 2: TELEGRAM PUBLISHING */}
      {activeTab === 'publishing' && (
        <div className="space-y-6">
          <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-3">
            <div>
              <h3 className="text-sm font-bold text-white uppercase tracking-wider">
                Bản tin tổng hợp (08:00 &amp; 18:00) &amp; Cảnh báo Telegram
              </h3>
              <p className="text-xs text-slate-400 mt-0.5">
                Xem trước hoặc phát hành thủ công bản tin định kỳ, thử nghiệm cảnh báo sự cố và kiểm tra kết nối Bot Telegram.
              </p>
            </div>
            {hasSpec('probe-delivery') && (
              <button
                type="button"
                disabled={!activeProfile || isExecutingOp}
                onClick={() =>
                  setPendingConfirm({
                    title: `Gửi tin kiểm tra kết nối Bot Telegram (${activeProfile})?`,
                    message: 'Hệ thống sẽ gửi một thông điệp probe ngắn tới kênh đích Telegram để xác nhận Bot Token & Chat ID đang hoạt động.',
                    targetUnit: `probe-delivery (${activeProfile})`,
                    confirmText: 'Gửi tin kiểm tra',
                    variant: 'primary',
                    run: () => triggerCliOp('probe-delivery', false),
                  })
                }
                className="self-start sm:self-auto px-3.5 py-2 rounded-lg text-xs font-semibold bg-slate-800 hover:bg-slate-700 text-sky-300 border border-slate-700 transition flex items-center space-x-1.5 disabled:opacity-50"
              >
                <Send className="w-3.5 h-3.5" />
                <span>Test kết nối Bot Telegram</span>
              </button>
            )}
          </div>

          <div className="grid grid-cols-1 lg:grid-cols-3 gap-5">
            {/* Morning Digest */}
            <div className="bg-slate-900/70 border border-slate-800 rounded-xl p-5 flex flex-col justify-between space-y-4">
              <div className="space-y-3">
                <div className="flex items-center space-x-2">
                  <FileText className="w-4 h-4 text-sky-400" />
                  <h4 className="text-xs font-bold text-slate-200 uppercase tracking-wider">
                    Bản tin tổng hợp 08:00
                  </h4>
                </div>
                <p className="text-xs text-slate-400">
                  Tổng hợp lỗ hổng &amp; mã độc theo khung giờ sáng và định dạng HTML gửi Telegram.
                </p>
                <div>
                  <label className="block text-xs font-medium text-slate-300 mb-1">
                    Khung giờ (giờ) <span className="text-slate-500">(0 = 18h hôm qua → 08h nay)</span>
                  </label>
                  <input
                    type="number"
                    min="0"
                    value={digestHours}
                    onChange={(e) => setDigestHours(parseInt(e.target.value, 10) || 0)}
                    className="w-full px-3 py-2 bg-slate-950 border border-slate-800 rounded-lg text-xs font-mono text-white focus:border-sky-500 outline-none"
                  />
                </div>
              </div>
              <div className="pt-2 flex items-center space-x-2">
                <button
                  type="button"
                  onClick={() => void handleMorningDigest(false)}
                  disabled={isProcessingPublish || !activeProfile}
                  className="px-3 py-2 rounded-lg text-xs font-medium bg-slate-800 hover:bg-slate-700 text-slate-200 transition disabled:opacity-50"
                >
                  Xem trước
                </button>
                <button
                  type="button"
                  onClick={() =>
                    setPendingConfirm({
                      title: 'Phát hành bản tin 08:00 qua Telegram?',
                      message: 'Hệ thống sẽ tổng hợp các sự cố mới và gửi trực tiếp tới kênh Telegram đã cấu hình.',
                      targetUnit: `Morning Digest (${activeProfile})`,
                      confirmText: 'Phát hành ngay',
                      variant: 'primary',
                      run: () => handleMorningDigest(true),
                    })
                  }
                  disabled={isProcessingPublish || !activeProfile}
                  className="flex-1 px-3 py-2 rounded-lg text-xs font-semibold bg-sky-600 hover:bg-sky-500 text-white transition flex items-center justify-center space-x-1.5 disabled:opacity-50"
                >
                  <Send className="w-3.5 h-3.5" />
                  <span>Phát hành</span>
                </button>
              </div>
            </div>

            {/* Evening Digest */}
            <div className="bg-slate-900/70 border border-slate-800 rounded-xl p-5 flex flex-col justify-between space-y-4">
              <div className="space-y-3">
                <div className="flex items-center space-x-2">
                  <FileText className="w-4 h-4 text-indigo-400" />
                  <h4 className="text-xs font-bold text-slate-200 uppercase tracking-wider">
                    Bản tin cuối ngày 18:00
                  </h4>
                </div>
                <p className="text-xs text-slate-400">
                  Tổng hợp các sự cố phát sinh trong ca ngày (08:00 – 18:00) gửi Telegram.
                </p>
                <div>
                  <label className="block text-xs font-medium text-slate-300 mb-1">
                    Khung giờ (giờ) <span className="text-slate-500">(0 = 08h → 18h hôm nay)</span>
                  </label>
                  <input
                    type="number"
                    min="0"
                    value={eveningDigestHours}
                    onChange={(e) => setEveningDigestHours(parseInt(e.target.value, 10) || 0)}
                    className="w-full px-3 py-2 bg-slate-950 border border-slate-800 rounded-lg text-xs font-mono text-white focus:border-indigo-500 outline-none"
                  />
                </div>
              </div>
              <div className="pt-2 flex items-center space-x-2">
                <button
                  type="button"
                  onClick={() => void handleEveningDigest(false)}
                  disabled={isProcessingPublish || !activeProfile}
                  className="px-3 py-2 rounded-lg text-xs font-medium bg-slate-800 hover:bg-slate-700 text-slate-200 transition disabled:opacity-50"
                >
                  Xem trước
                </button>
                <button
                  type="button"
                  onClick={() =>
                    setPendingConfirm({
                      title: 'Phát hành bản tin cuối ngày 18:00 qua Telegram?',
                      message: 'Hệ thống sẽ tổng hợp các sự cố trong ca ngày và gửi trực tiếp tới kênh Telegram đã cấu hình.',
                      targetUnit: `Evening Digest (${activeProfile})`,
                      confirmText: 'Phát hành ngay',
                      variant: 'primary',
                      run: () => handleEveningDigest(true),
                    })
                  }
                  disabled={isProcessingPublish || !activeProfile}
                  className="flex-1 px-3 py-2 rounded-lg text-xs font-semibold bg-sky-600 hover:bg-sky-500 text-white transition flex items-center justify-center space-x-1.5 disabled:opacity-50"
                >
                  <Send className="w-3.5 h-3.5" />
                  <span>Phát hành</span>
                </button>
              </div>
            </div>

            {/* Test Alert */}
            <div className="bg-slate-900/70 border border-slate-800 rounded-xl p-5 flex flex-col justify-between space-y-4">
              <div className="space-y-3">
                <div className="flex items-center space-x-2">
                  <AlertTriangle className="w-4 h-4 text-amber-400" />
                  <h4 className="text-xs font-bold text-slate-200 uppercase tracking-wider">
                    Gửi cảnh báo sự cố (Flash / Update)
                  </h4>
                </div>
                <div>
                  <label className="block text-xs font-medium text-slate-300 mb-1">
                    Mã sự cố (Incident ID) <span className="text-rose-400">*</span>
                  </label>
                  <input
                    type="text"
                    list="mbi-ops-incident-hints"
                    placeholder="Chọn hoặc nhập mã sự cố (vd: inc-072500)"
                    value={alertIncidentId}
                    onChange={(e) => setAlertIncidentId(e.target.value)}
                    className="w-full px-3 py-2 bg-slate-950 border border-slate-800 rounded-lg text-xs font-mono text-white focus:outline-none focus:ring-2 focus:ring-sky-500"
                  />
                </div>
                <div>
                  <label className="block text-xs font-medium text-slate-300 mb-1">Loại cảnh báo</label>
                  <select
                    value={alertType}
                    onChange={(e) => setAlertType(e.target.value as 'new' | 'update')}
                    className="w-full px-3 py-2 bg-slate-950 border border-slate-800 rounded-lg text-xs text-white focus:border-amber-500 outline-none"
                  >
                    <option value="new">Cảnh báo sự cố mới (Emergency Flash)</option>
                    <option value="update">Cập nhật biến động sự cố (Delta Update)</option>
                  </select>
                </div>
              </div>
              <div className="pt-2 flex items-center space-x-2">
                <button
                  type="button"
                  onClick={() => void handleTestAlert(false)}
                  disabled={isProcessingPublish || !alertIncidentId.trim()}
                  className="px-3 py-2 rounded-lg text-xs font-medium bg-slate-800 hover:bg-slate-700 text-slate-200 transition disabled:opacity-50"
                >
                  Xem trước
                </button>
                <button
                  type="button"
                  onClick={() =>
                    setPendingConfirm({
                      title: `Gửi cảnh báo Telegram cho sự cố '${alertIncidentId}'?`,
                      message: 'Tin cảnh báo sẽ được phát hành ngay lập tức tới kênh đích Telegram của profile hiện tại.',
                      targetUnit: alertIncidentId,
                      confirmText: 'Gửi cảnh báo ngay',
                      variant: 'warning',
                      run: () => handleTestAlert(true),
                    })
                  }
                  disabled={isProcessingPublish || !alertIncidentId.trim()}
                  className="flex-1 px-3 py-2 rounded-lg text-xs font-semibold bg-amber-600 hover:bg-amber-500 text-white transition flex items-center justify-center space-x-1.5 disabled:opacity-50"
                >
                  <Send className="w-3.5 h-3.5" />
                  <span>Gửi cảnh báo</span>
                </button>
              </div>
            </div>
          </div>
        </div>
      )}

      {/* TAB 3: INCIDENT CLEANUP (DUPLICATES + CLEAN ROUNDUP) */}
      {activeTab === 'cleanup' && (
        <div className="space-y-8">
          {/* Section 1: Duplicate Incident Radar */}
          <div className="space-y-4">
            <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-3">
              <div>
                <h3 className="text-sm font-bold text-white uppercase tracking-wider">
                  Quét &amp; Gộp Sự Cố Trùng Lặp
                </h3>
                <p className="text-xs text-slate-400 mt-0.5">
                  Tự động phát hiện các sự cố bị tách trùng qua mã CVE hoặc tương đồng ngữ nghĩa TF-IDF và gộp an toàn (có snapshot SQLite).
                </p>
              </div>
              <div className="flex flex-wrap items-center gap-2">
                {duplicatesResult && duplicatesResult.eligible_merge_plans.length > 0 && (
                  <>
                    <button
                      type="button"
                      onClick={() => void handleBatchMerge(false)}
                      className="px-3 py-1.5 rounded-lg text-xs font-semibold bg-sky-500/15 hover:bg-sky-500/25 text-sky-300 border border-sky-500/40 transition"
                    >
                      Xem trước gộp hàng loạt ({duplicatesResult.eligible_merge_plans.length} cụm)
                    </button>
                    <button
                      type="button"
                      onClick={() =>
                        setPendingConfirm({
                          title: `Gộp hàng loạt ${duplicatesResult.eligible_merge_plans.length} cụm sự cố?`,
                          message: 'Hệ thống sẽ gộp toàn bộ các cụm trùng lặp hợp lệ và tự động tạo bản sao lưu snapshot SQLite trước khi ghi.',
                          targetUnit: `${duplicatesResult.eligible_merge_plans.length} cụm incidents`,
                          confirmText: 'Thực thi gộp hàng loạt',
                          variant: 'warning',
                          run: () => handleBatchMerge(true),
                        })
                      }
                      className="px-3.5 py-1.5 rounded-lg text-xs font-semibold bg-sky-600 hover:bg-sky-500 text-white transition flex items-center space-x-1.5"
                    >
                      <GitMerge className="w-3.5 h-3.5" />
                      <span>Gộp hàng loạt</span>
                    </button>
                  </>
                )}
                <button
                  type="button"
                  onClick={() => void handleScanDuplicates()}
                  disabled={isScanningDuplicates || !activeProfile}
                  className="px-3.5 py-1.5 rounded-lg text-xs font-semibold bg-amber-600 hover:bg-amber-500 text-white transition flex items-center space-x-1.5 disabled:opacity-50"
                >
                  <Search className={`w-3.5 h-3.5 ${isScanningDuplicates ? 'animate-spin' : ''}`} />
                  <span>Quét sự cố trùng</span>
                </button>
              </div>
            </div>

            {/* Duplicate scan filters */}
            <div className="bg-slate-900/60 border border-slate-800 rounded-xl p-3.5 flex flex-wrap items-center gap-6 text-xs text-slate-300">
              <div className="flex items-center space-x-2">
                <span className="text-slate-400 font-medium">Khung thời gian (giờ):</span>
                <input
                  type="number"
                  min="0"
                  max="8760"
                  value={scanHours}
                  onChange={(e) => setScanHours(parseInt(e.target.value, 10) || 0)}
                  className="w-20 px-2 py-1 bg-slate-950 border border-slate-800 rounded font-mono text-white text-center focus:border-sky-500 outline-none"
                />
                <span className="text-[11px] text-slate-500 font-mono">(0 = toàn bộ)</span>
              </div>
              <div className="flex items-center space-x-2">
                <span className="text-slate-400 font-medium">Ngưỡng TF-IDF:</span>
                <input
                  type="number"
                  step="0.05"
                  min="0.3"
                  max="1.0"
                  value={scanThreshold}
                  onChange={(e) => setScanThreshold(parseFloat(e.target.value) || 0.72)}
                  className="w-20 px-2 py-1 bg-slate-950 border border-slate-800 rounded font-mono text-white text-center focus:border-sky-500 outline-none"
                />
                <span className="text-[11px] text-slate-500 font-mono">(mặc định 0.72)</span>
              </div>
            </div>

            {duplicatesResult && (
              <div className="space-y-3">
                <div className="flex items-center justify-between text-xs text-slate-400 px-1">
                  <span>
                    Đã quét {duplicatesResult.scanned_incidents} sự cố · Tìm thấy{' '}
                    <strong className="text-white">{duplicatesResult.duplicate_clusters_count}</strong> nhóm trùng
                  </span>
                  <span className="font-mono text-sky-400 tabular-nums">
                    {duplicatesResult.eligible_merge_plans.length} cụm đủ điều kiện gộp
                  </span>
                </div>

                {duplicatesResult.clusters.length === 0 ? (
                  <div className="p-6 text-center text-xs text-slate-500 bg-slate-900/40 border border-slate-800 rounded-xl">
                    Không phát hiện cụm sự cố trùng lặp nào với thiết lập hiện tại.
                  </div>
                ) : (
                  <div className="space-y-2.5">
                    {duplicatesResult.clusters.map((cluster, idx) => (
                      <div
                        key={idx}
                        className="bg-slate-900/70 border border-slate-800 rounded-xl p-4 flex flex-col md:flex-row md:items-center justify-between gap-4 hover:border-slate-700 transition"
                      >
                        <div className="space-y-1 max-w-3xl">
                          <div className="flex flex-wrap items-center gap-2">
                            {cluster.type === 'cve_overlap' ? (
                              <span className="px-2 py-0.5 rounded text-[11px] font-bold bg-amber-500/10 text-amber-400 border border-amber-500/20">
                                Trùng CVE ({cluster.cve})
                              </span>
                            ) : (
                              <span className="px-2 py-0.5 rounded text-[11px] font-bold bg-sky-500/10 text-sky-400 border border-sky-500/20">
                                Tương đồng ({Math.round(cluster.score * 100)}%)
                              </span>
                            )}
                            <span className="font-mono text-xs text-sky-400 font-bold">{cluster.canonical_id}</span>
                            <span className="text-xs text-slate-500">← gộp từ</span>
                            <span className="font-mono text-xs text-rose-400">{cluster.merge_ids.join(', ')}</span>
                          </div>
                          <p className="text-xs text-slate-300">{cluster.reason}</p>
                          <div className="text-[11px] text-slate-400 font-mono truncate">
                            Danh tính: {cluster.canonical_identities.join('; ')}
                          </div>
                        </div>

                        <div className="flex items-center space-x-2 shrink-0">
                          <button
                            type="button"
                            onClick={() => void handleMerge(cluster.canonical_id, cluster.merge_ids, false)}
                            className="px-3 py-1.5 rounded-lg text-xs font-medium bg-slate-800 hover:bg-slate-700 text-slate-300 transition"
                          >
                            Xem trước
                          </button>
                          <button
                            type="button"
                            onClick={() =>
                              setPendingConfirm({
                                title: `Gộp ${cluster.merge_ids.length} sự cố vào ${cluster.canonical_id}?`,
                                message: 'Các tin nguồn và sự kiện sẽ được chuyển về sự cố chính, kèm bản sao lưu tự động.',
                                targetUnit: `${cluster.merge_ids.join(', ')} -> ${cluster.canonical_id}`,
                                confirmText: 'Thực thi gộp',
                                variant: 'warning',
                                run: () => handleMerge(cluster.canonical_id, cluster.merge_ids, true),
                              })
                            }
                            className="px-3 py-1.5 rounded-lg text-xs font-semibold bg-sky-600 hover:bg-sky-500 text-white transition flex items-center space-x-1"
                          >
                            <GitMerge className="w-3.5 h-3.5" />
                            <span>Gộp</span>
                          </button>
                        </div>
                      </div>
                    ))}
                  </div>
                )}
              </div>
            )}
          </div>

          {/* Section 2: Clean Roundup */}
          <div className="pt-6 border-t border-slate-800 space-y-4">
            <div>
              <h3 className="text-sm font-bold text-white uppercase tracking-wider">
                Hủy Báo Cáo Tổng Hợp Phân Loại Nhầm (Clean Roundup)
              </h3>
              <p className="text-xs text-slate-400 mt-0.5">
                Xóa sự cố bị tạo nhầm từ bản tin điểm tin / recap tuần và chuyển các quan sát liên quan sang trạng thái `excluded`.
              </p>
            </div>

            <div className="bg-slate-900/70 border border-slate-800 rounded-xl p-5 space-y-4">
              <div className="grid grid-cols-1 md:grid-cols-3 gap-4">
                <div>
                  <label className="block text-xs font-medium text-slate-300 mb-1">
                    Mã sự cố (Incident ID) <span className="text-rose-400">*</span>
                  </label>
                  <input
                    type="text"
                    list="mbi-ops-incident-hints"
                    placeholder="Chọn hoặc nhập mã sự cố (vd: inc-072500)"
                    value={roundupIncidentId}
                    onChange={(e) => setRoundupIncidentId(e.target.value)}
                    className="w-full px-3 py-2 bg-slate-950 border border-slate-800 rounded-lg text-xs font-mono text-white placeholder-slate-500 focus:outline-none focus:ring-2 focus:ring-sky-500"
                  />
                </div>
                <div>
                  <label className="block text-xs font-medium text-slate-300 mb-1">
                    Mã tin nhắn gốc <span className="text-slate-500">(tùy chọn)</span>
                  </label>
                  <input
                    type="number"
                    placeholder="vd: 1234"
                    value={roundupMessageId}
                    onChange={(e) => setRoundupMessageId(e.target.value)}
                    className="w-full px-3 py-2 bg-slate-950 border border-slate-800 rounded-lg text-xs font-mono text-white placeholder-slate-600 focus:border-rose-500 outline-none"
                  />
                </div>
                <div>
                  <label className="block text-xs font-medium text-slate-300 mb-1">Lý do loại trừ</label>
                  <input
                    type="text"
                    value={roundupReason}
                    onChange={(e) => setRoundupReason(e.target.value)}
                    className="w-full px-3 py-2 bg-slate-950 border border-slate-800 rounded-lg text-xs font-mono text-white focus:border-rose-500 outline-none"
                  />
                </div>
              </div>

              <div className="flex items-center space-x-2.5">
                <button
                  type="button"
                  onClick={() => void handleCleanRoundup(false)}
                  disabled={isProcessingRoundup || !roundupIncidentId.trim()}
                  className="px-3.5 py-2 rounded-lg text-xs font-medium bg-slate-800 hover:bg-slate-700 text-slate-200 transition disabled:opacity-50"
                >
                  Xem trước (Dry-run)
                </button>
                <button
                  type="button"
                  onClick={() =>
                    setPendingConfirm({
                      title: `Xóa sự cố tổng hợp '${roundupIncidentId}'?`,
                      message: 'Sự cố bị nhận diện nhầm sẽ bị xóa và các tin liên quan sẽ chuyển sang trạng thái excluded kèm bản sao lưu snapshot tự động.',
                      targetUnit: roundupIncidentId,
                      confirmText: 'Xác nhận xóa & loại trừ',
                      variant: 'danger',
                      run: () => handleCleanRoundup(true),
                    })
                  }
                  disabled={isProcessingRoundup || !roundupIncidentId.trim()}
                  className="px-3.5 py-2 rounded-lg text-xs font-semibold bg-rose-600 hover:bg-rose-500 text-white transition flex items-center space-x-1.5 disabled:opacity-50"
                >
                  <Trash2 className="w-3.5 h-3.5" />
                  <span>Thực thi xóa &amp; loại trừ</span>
                </button>
              </div>
            </div>
          </div>
        </div>
      )}

      {/* Incident ID autocomplete datalist */}
      <datalist id="mbi-ops-incident-hints">
        {recentIncidentHints.map((inc) => (
          <option key={inc.id} value={inc.id}>
            {inc.summary.slice(0, 80)}
          </option>
        ))}
      </datalist>

      {/* Shared Confirmation Modal */}
      <ConfirmModal
        isOpen={Boolean(pendingConfirm)}
        onClose={() => setPendingConfirm(null)}
        onConfirm={() => {
          const action = pendingConfirm;
          setPendingConfirm(null);
          if (action) void action.run();
        }}
        title={pendingConfirm?.title || 'Xác nhận thao tác'}
        message={pendingConfirm?.message || ''}
        profileId={activeProfile}
        targetUnit={pendingConfirm?.targetUnit}
        sideEffects={pendingConfirm?.sideEffects}
        confirmText={pendingConfirm?.confirmText || 'Xác nhận'}
        confirmVariant={pendingConfirm?.variant || 'warning'}
        isLoading={isExecutingOp}
      />

      {/* Result Modal */}
      <Modal
        isOpen={opsResultModal !== null}
        onClose={() => setOpsResultModal(null)}
        title={opsResultModal?.title || 'Kết quả thao tác'}
        maxWidthClass="max-w-2xl"
        icon={
          opsResultModal?.isDryRun ? (
            <span className="px-2 py-0.5 rounded text-[11px] font-bold bg-amber-500/15 text-amber-300 border border-amber-500/30">
              XEM TRƯỚC
            </span>
          ) : (
            <span className="px-2 py-0.5 rounded text-[11px] font-bold bg-emerald-500/15 text-emerald-300 border border-emerald-500/30">
              HOÀN TẤT
            </span>
          )
        }
        footer={
          <button
            type="button"
            onClick={() => setOpsResultModal(null)}
            className="px-4 py-1.5 rounded-lg text-xs font-semibold bg-slate-800 hover:bg-slate-700 text-slate-200 transition"
          >
            Đóng
          </button>
        }
      >
        {opsResultModal && (
          <div className="text-xs text-slate-300 space-y-3">
            {opsResultModal.data?.backup_created && (
              <div className="p-3 rounded-lg bg-emerald-500/10 border border-emerald-500/20 text-emerald-300">
                <strong>Bản sao lưu an toàn:</strong>{' '}
                <span className="font-mono">{opsResultModal.data.backup_created}</span>
              </div>
            )}

            <div className="grid grid-cols-1 sm:grid-cols-2 gap-2.5">
              {Object.entries(opsResultModal.data || {})
                .filter(([, val]) => typeof val === 'string' || typeof val === 'number' || typeof val === 'boolean')
                .slice(0, 10)
                .map(([key, val]) => (
                  <div
                    key={key}
                    className="p-2.5 rounded-lg bg-slate-950/70 border border-slate-800 flex items-center justify-between gap-2"
                  >
                    <span className="text-slate-400 font-mono truncate">{key}</span>
                    <span
                      className="text-slate-100 font-semibold font-mono truncate max-w-[180px]"
                      title={String(val)}
                    >
                      {String(val)}
                    </span>
                  </div>
                ))}
            </div>

            <details className="rounded-lg border border-slate-800 bg-slate-950/70">
              <summary className="px-3 py-2 cursor-pointer text-xs font-medium text-slate-300 hover:text-white select-none">
                Xem chi tiết JSON kỹ thuật
              </summary>
              <pre className="p-3 border-t border-slate-800 overflow-x-auto text-[11px] leading-relaxed text-slate-200 font-mono">
                {JSON.stringify(opsResultModal.data, null, 2)}
              </pre>
            </details>
          </div>
        )}
      </Modal>
    </div>
  );
};
