import React, { useState, useEffect } from 'react';
import {
  Play,
  Terminal,
  AlertTriangle,
  CheckCircle2,
  Clock,
  Eye,
  Shield,
  Layers,
  Wrench,
  Database,
  RefreshCw,
  GitMerge,
  Trash2,
  Sparkles,
  Search,
  Activity,
  Send,
  Check,
  X,
  Sliders,
  FileText,
  AlertCircle,
  HelpCircle,
} from 'lucide-react';
import {
  JobRecord,
  OperationSpec,
  ScheduledOperation,
  OpsHealthData,
  OpsDuplicateScanResult,
  OpsDuplicateCluster,
  OpsEligibleMergePlan,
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
  onNavigateIncidents?: (view: 'feed' | 'review') => void;
  isRunningAny: boolean;
}

function getSpecExecutionTarget(key: string, profileId: string): string {
  return `${key} (${profileId})`;
}

function getSpecSideEffects(spec: OperationSpec, profileId: string): string[] {
  const effects: string[] = [spec.impact];
  if (spec.risk === 'checkpoint-change') {
    effects.push(`Thay đổi hoặc dịch chuyển checkpoint xử lý của profile '${profileId}'.`);
  }
  if (spec.risk === 'external-delivery') {
    effects.push(`Gửi bản tin cảnh báo ra kênh Telegram cấu hình của profile '${profileId}'.`);
  }
  if (spec.risk === 'local-artifact') {
    effects.push(`Ghi file báo cáo hoặc log cục bộ trong thư mục state của profile '${profileId}'.`);
  }
  return effects;
}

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
  scheduled,
  activeProfile,
  timezone,
  onRunOperation,
  onViewJobLogs,
  onNavigateIncidents,
  isRunningAny,
}) => {
  const toast = useToast();
  // Navigation view switcher
  const [viewMode, setViewMode] = useState<'standard' | 'admin_ops'>('standard');

  // Standard Operations State
  const [selectedArea, setSelectedArea] = useState<'all' | 'operations' | 'maintenance'>('all');
  const [pendingConfirmSpec, setPendingConfirmSpec] = useState<OperationSpec | null>(null);
  const [isExecuting, setIsExecuting] = useState(false);

  // Generic Admin Ops confirmation modal
  const [pendingAdminConfirm, setPendingAdminConfirm] = useState<{
    title: string;
    message: string;
    targetUnit?: string;
    sideEffects?: string[];
    confirmText: string;
    variant: 'danger' | 'warning' | 'primary';
    run: () => Promise<void>;
  } | null>(null);
  const [recentIncidentHints, setRecentIncidentHints] = useState<{ id: string; summary: string }[]>([]);

  // Admin Ops State
  const [healthData, setHealthData] = useState<OpsHealthData | null>(null);
  const [isLoadingHealth, setIsLoadingHealth] = useState<boolean>(false);
  const [adminOpsTab, setAdminOpsTab] = useState<'health' | 'duplicates' | 'roundup' | 'uncertain' | 'publishing'>('health');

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

  // Uncertain Radar State
  const [uncertainHours, setUncertainHours] = useState<number>(0);
  const [uncertainCandidates, setUncertainCandidates] = useState<any[]>([]);
  const [isScanningUncertain, setIsScanningUncertain] = useState(false);

  // Publishing State
  const [digestHours, setDigestHours] = useState<number>(0);
  const [eveningDigestHours, setEveningDigestHours] = useState<number>(0);
  const [alertIncidentId, setAlertIncidentId] = useState('');
  const [alertType, setAlertType] = useState<'new' | 'update'>('new');
  const [isProcessingPublish, setIsProcessingPublish] = useState(false);

  // Result Modal State
  const [opsResultModal, setOpsResultModal] = useState<{
    title: string;
    isDryRun: boolean;
    data: any;
  } | null>(null);
  const [opsErrorMessage, setOpsErrorMessage] = useState<string | null>(null);

  // Load Health Data
  const loadHealth = async () => {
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
  };

  useEffect(() => {
    if (activeProfile && viewMode === 'admin_ops') {
      loadHealth();
    }
  }, [activeProfile, viewMode]);

  // Handle Scanning Duplicates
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

  // Handle Merge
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
        handleScanDuplicates();
        loadHealth();
      }
    } catch (err: any) {
      setOpsErrorMessage(err.message || 'Lỗi khi gộp sự cố');
    }
  };

  // Handle Batch Merge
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
        handleScanDuplicates();
        loadHealth();
      }
    } catch (err: any) {
      setOpsErrorMessage(err.message || 'Lỗi khi gộp hàng loạt');
    }
  };

  // Handle Clean Roundup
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
        title: execute ? 'Kết quả huỷ bỏ báo cáo tổng hợp' : 'Xem trước huỷ báo cáo tổng hợp (Dry-run)',
        isDryRun: !execute,
        data: res,
      });
      if (execute) {
        setRoundupIncidentId('');
        loadHealth();
      }
    } catch (err: any) {
      setOpsErrorMessage(err.message || 'Lỗi khi xử lý báo cáo tổng hợp');
    } finally {
      setIsProcessingRoundup(false);
    }
  };

  // Handle Scan Uncertain Observations
  const handleScanUncertain = async () => {
    if (!activeProfile) return;
    try {
      setIsScanningUncertain(true);
      setOpsErrorMessage(null);
      const res = await api.getOpsUncertain(activeProfile, uncertainHours, 30);
      setUncertainCandidates(res.candidates || []);
    } catch (err: any) {
      setOpsErrorMessage(err.message || 'Lỗi khi quét tin nhắn chưa chắc chắn');
    } finally {
      setIsScanningUncertain(false);
    }
  };

  // Handle Promote Observation
  const handlePromoteObservation = async (messageId: number, customIncidentId?: string, execute = false) => {
    if (!activeProfile) return;
    try {
      setOpsErrorMessage(null);
      const res = await api.promoteOpsObservation(activeProfile, {
        message_id: messageId,
        incident_id: customIncidentId,
        execute,
      });
      setOpsResultModal({
        title: execute ? 'Kết quả nâng cấp quan sát thành sự cố' : 'Xem trước nâng cấp quan sát (Dry-run)',
        isDryRun: !execute,
        data: res,
      });
      if (execute) {
        handleScanUncertain();
        loadHealth();
      }
    } catch (err: any) {
      setOpsErrorMessage(err.message || 'Lỗi khi nâng cấp quan sát');
    }
  };

  // Handle Vacuum
  const handleVacuum = async (execute: boolean) => {
    if (!activeProfile) return;
    try {
      setOpsErrorMessage(null);
      const res = await api.vacuumOpsDatabase(activeProfile, execute);
      setOpsResultModal({
        title: execute ? 'Kết quả thu dọn & tối ưu CSDL' : 'Xem trước thu dọn CSDL (Dry-run)',
        isDryRun: !execute,
        data: res,
      });
      if (execute) loadHealth();
    } catch (err: any) {
      setOpsErrorMessage(err.message || 'Lỗi khi tối ưu CSDL');
    }
  };

  // Handle Reset Checkpoint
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
      if (execute) loadHealth();
    } catch (err: any) {
      setOpsErrorMessage(err.message || 'Lỗi khi đồng bộ checkpoint');
    }
  };

  // Handle Morning Digest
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
      setOpsErrorMessage(err.message || 'Lỗi khi xử lý bản tin');
    } finally {
      setIsProcessingPublish(false);
    }
  };

  // Handle Evening Digest
  const handleEveningDigest = async (execute: boolean) => {
    if (!activeProfile) return;
    try {
      setIsProcessingPublish(true);
      setOpsErrorMessage(null);
      const res = await api.publishOpsEveningDigest(activeProfile, { hours: eveningDigestHours, execute });
      setOpsResultModal({
        title: execute ? 'Kết quả phát hành bản tin cuối ngày 18:00' : 'Xem trước bản tin cuối ngày 18:00 (Dry-run)',
        isDryRun: !execute,
        data: res,
      });
    } catch (err: any) {
      setOpsErrorMessage(err.message || 'Lỗi khi xử lý bản tin cuối ngày');
    } finally {
      setIsProcessingPublish(false);
    }
  };

  // Handle Test Alert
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

  // Standard Trigger click
  const filteredSpecs = specs.filter((s) => {
    if (selectedArea === 'all') return true;
    return s.area === selectedArea;
  });

  const handleTriggerClick = (spec: OperationSpec) => {
    if (!activeProfile) {
      toast.warning('Hãy chọn profile trước khi thao tác.');
      return;
    }
    if (spec.confirmation_required) {
      setPendingConfirmSpec(spec);
    } else {
      executeStandard(spec.key, false);
    }
  };

  const executeStandard = async (key: string, confirmed: boolean) => {
    if (!activeProfile) return;
    try {
      setIsExecuting(true);
      await onRunOperation(key, confirmed);
    } finally {
      setIsExecuting(false);
      setPendingConfirmSpec(null);
    }
  };

  const getRiskBadge = (risk: string) => {
    switch (risk) {
      case 'read-only':
        return (
          <span className="px-2 py-0.5 rounded text-[11px] font-semibold uppercase tracking-wider bg-emerald-500/10 text-emerald-400 border border-emerald-500/20">
            Read Only
          </span>
        );
      case 'checkpoint-change':
        return (
          <span className="px-2 py-0.5 rounded text-[11px] font-semibold uppercase tracking-wider bg-amber-500/10 text-amber-400 border border-amber-500/20">
            Checkpoint Change
          </span>
        );
      case 'external-delivery':
        return (
          <span className="px-2 py-0.5 rounded text-[11px] font-semibold uppercase tracking-wider bg-sky-500/10 text-sky-400 border border-sky-500/20">
            External Delivery
          </span>
        );
      case 'local-artifact':
        return (
          <span className="px-2 py-0.5 rounded text-[11px] font-semibold uppercase tracking-wider bg-slate-700/50 text-sky-300 border border-sky-500/20">
            Local Artifact
          </span>
        );
      default:
        return (
          <span className="px-2 py-0.5 rounded text-[11px] font-semibold uppercase tracking-wider bg-slate-700/50 text-slate-300">
            {risk}
          </span>
        );
    }
  };

  return (
    <div className="space-y-6">
      {!activeProfile && (
        <div className="p-4 rounded-xl bg-amber-500/10 border border-amber-500/30 text-amber-300 text-xs flex items-center space-x-2">
          <AlertTriangle className="w-4 h-4 shrink-0" />
          <span>Hãy chọn một profile từ thanh điều hướng trên cùng trước khi thao tác kích hoạt các tiến trình.</span>
        </div>
      )}

      {/* Top Level Mode Switcher */}
      <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-4 border-b border-slate-800 pb-4">
        <div>
          <h2 className="text-xl font-bold text-white tracking-wide flex items-center space-x-2.5">
            <span>Trung Tâm Vận Hành & Quản Trị Hệ Thống</span>
            <span className="text-xs px-2.5 py-0.5 rounded-full font-mono bg-sky-500/10 text-sky-400 border border-sky-500/30">
              {activeProfile.toUpperCase()}
            </span>
          </h2>
          <p className="text-xs text-slate-400 mt-1">
            Điều phối các tác vụ pipeline, kiểm soát sức khỏe CSDL, tra soát phân loại sai và bảo trì domain an toàn.
          </p>
        </div>

        <div className="flex items-center bg-slate-900 border border-slate-800 rounded-xl p-1 shadow-inner self-start">
          <button
            onClick={() => setViewMode('standard')}
            className={`px-4 py-2 rounded-lg text-xs font-semibold transition flex items-center space-x-2 ${
              viewMode === 'standard'
                ? 'bg-sky-600 text-white shadow-md'
                : 'text-slate-400 hover:text-slate-200'
            }`}
          >
            <Terminal className="w-3.5 h-3.5" />
            <span>Quy Trình & Tác Vụ Chuẩn</span>
          </button>
          <button
            type="button"
            onClick={() => {
              setViewMode('admin_ops');
              if (!healthData) loadHealth();
              if (activeProfile && recentIncidentHints.length === 0) {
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
              }
            }}
            className={`px-4 py-2 rounded-lg text-xs font-semibold transition flex items-center space-x-2 ${
              viewMode === 'admin_ops'
                ? 'bg-sky-600 text-white shadow-sm'
                : 'text-slate-300 hover:text-white'
            }`}
          >
            <Wrench className="w-3.5 h-3.5" />
            <span>Quản trị CSDL & Phát hành</span>
          </button>
        </div>
      </div>

      {opsErrorMessage && (
        <div className="p-3.5 rounded-xl bg-rose-500/10 border border-rose-500/30 text-rose-300 text-xs flex items-center justify-between">
          <div className="flex items-center space-x-2">
            <AlertCircle className="w-4 h-4 shrink-0 text-rose-400" />
            <span>{opsErrorMessage}</span>
          </div>
          <button onClick={() => setOpsErrorMessage(null)} className="text-rose-400 hover:text-rose-200">
            <X className="w-4 h-4" />
          </button>
        </div>
      )}

      {/* VIEW MODE 1: STANDARD OPERATIONS & JOBS */}
      {viewMode === 'standard' && (
        <div className="space-y-6">
          {/* Header & Area Filter */}
          <div className="flex items-center justify-between">
            <span className="text-xs font-semibold uppercase tracking-wider text-slate-400">
              Danh mục các tác vụ độc lập
            </span>
            {specs.some((s) => s.area === 'maintenance') && (
              <div className="flex items-center bg-slate-900 border border-slate-800 rounded-lg p-1">
                <button
                  onClick={() => setSelectedArea('all')}
                  className={`px-3 py-1 rounded-md text-xs font-medium transition ${
                    selectedArea === 'all'
                      ? 'bg-sky-600 text-white shadow-sm'
                      : 'text-slate-400 hover:text-slate-200'
                  }`}
                >
                  Tất cả ({specs.length})
                </button>
                <button
                  onClick={() => setSelectedArea('operations')}
                  className={`px-3 py-1 rounded-md text-xs font-medium transition ${
                    selectedArea === 'operations'
                      ? 'bg-sky-600 text-white shadow-sm'
                      : 'text-slate-400 hover:text-slate-200'
                  }`}
                >
                  Vận hành chính
                </button>
                <button
                  onClick={() => setSelectedArea('maintenance')}
                  className={`px-3 py-1 rounded-md text-xs font-medium transition ${
                    selectedArea === 'maintenance'
                      ? 'bg-sky-600 text-white shadow-sm'
                      : 'text-slate-400 hover:text-slate-200'
                  }`}
                >
                  Bảo trì & Kiểm thử
                </button>
              </div>
            )}
          </div>

          {/* Operations Grid */}
          <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-4">
            {filteredSpecs.map((spec) => (
              <div
                key={spec.key}
                className="bg-slate-900/70 border border-slate-800 rounded-xl p-5 flex flex-col justify-between hover:border-slate-700 transition shadow-sm"
              >
                <div className="space-y-3">
                  <div className="flex items-start justify-between gap-2">
                    <h3 className="font-bold text-slate-100 text-sm tracking-wide">
                      {spec.label}
                    </h3>
                    {getRiskBadge(spec.risk)}
                  </div>
                  <p className="text-xs text-slate-400 leading-relaxed min-h-[36px]">
                    {spec.impact}
                  </p>
                </div>

                <div className="mt-5 pt-3 border-t border-slate-800/80 flex items-center justify-between">
                  <div className="text-[11px] font-mono text-slate-400">
                    {spec.executor === 'cli' ? 'CLI Command' : 'Script Runner'}
                  </div>
                  <button
                    onClick={() => handleTriggerClick(spec)}
                    disabled={!activeProfile || isExecuting}
                    className="px-3.5 py-1.5 rounded-lg text-xs font-semibold bg-sky-600 hover:bg-sky-500 disabled:opacity-50 disabled:cursor-not-allowed active:scale-95 text-white transition shadow-sm flex items-center space-x-1.5"
                  >
                    <Play className="w-3.5 h-3.5 fill-current" />
                    <span>Kích hoạt</span>
                  </button>
                </div>
              </div>
            ))}
          </div>

          {/* Persistent Jobs History Section */}
          <div className="bg-slate-900/70 border border-slate-800 rounded-xl overflow-hidden shadow-sm">
            <div className="p-4 border-b border-slate-800 flex items-center justify-between">
              <div className="flex items-center space-x-2">
                <Terminal className="w-4 h-4 text-sky-400" />
                <h3 className="text-sm font-bold text-slate-100 uppercase tracking-wider">
                  Lịch Sử Tiến Trình Lưu Trữ (Persistent Job Store)
                </h3>
              </div>
              <span className="text-xs text-slate-400 font-mono">
                {jobs.length} tác vụ được ghi nhận
              </span>
            </div>

            <div className="overflow-x-auto">
              <table className="w-full text-left text-sm">
                <thead className="bg-slate-950/60 text-xs uppercase text-slate-400 border-b border-slate-800 font-semibold">
                  <tr>
                    <th className="px-5 py-3">Tác Vụ</th>
                    <th className="px-5 py-3">Kênh</th>
                    <th className="px-5 py-3">Nguồn</th>
                    <th className="px-5 py-3">Trạng Thái</th>
                    <th className="px-5 py-3">Bắt Đầu</th>
                    <th className="px-5 py-3">Thời Gian Hoàn Tất</th>
                    <th className="px-5 py-3 text-right">Nhật Ký</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-800/60 text-xs font-mono">
                  {jobs.length === 0 ? (
                    <tr>
                      <td colSpan={7} className="px-5 py-8 text-center text-slate-500 font-sans">
                        Chưa có tác vụ nào được kích hoạt.
                      </td>
                    </tr>
                  ) : (
                    jobs.map((job) => (
                      <tr key={job.id} className="hover:bg-slate-800/30 transition">
                        <td className="px-5 py-3.5 font-sans font-medium text-slate-200">
                          {job.operation_name}
                        </td>
                        <td className="px-5 py-3.5 uppercase font-bold text-sky-400">
                          {job.profile_id}
                        </td>
                        <td className="px-5 py-3.5 text-slate-300 font-sans">
                          {getJobTriggerLabel(job)}
                        </td>
                        <td className="px-5 py-3.5 font-sans">
                          {job.status === 'succeeded' ? (
                            <span className="inline-flex items-center space-x-1 px-2 py-0.5 rounded-full text-[11px] font-semibold bg-emerald-500/10 text-emerald-400 border border-emerald-500/20">
                              <CheckCircle2 className="w-3 h-3" />
                              <span>Thành công</span>
                            </span>
                          ) : job.status === 'failed' ? (
                            <span className="inline-flex items-center space-x-1 px-2 py-0.5 rounded-full text-[11px] font-semibold bg-rose-500/10 text-rose-400 border border-rose-500/20">
                              <AlertTriangle className="w-3 h-3" />
                              <span>Thất bại ({job.exit_code ?? 1})</span>
                            </span>
                          ) : job.status === 'running' ? (
                            <span className="inline-flex items-center space-x-1 px-2 py-0.5 rounded-full text-[11px] font-semibold bg-sky-500/10 text-sky-400 border border-sky-500/20">
                              <Clock className="w-3 h-3 animate-spin" />
                              <span>Đang chạy...</span>
                            </span>
                          ) : job.status === 'interrupted' ? (
                            <span className="inline-flex items-center space-x-1 px-2 py-0.5 rounded-full text-[11px] font-semibold bg-slate-500/10 text-slate-300 border border-slate-500/20">
                              <AlertTriangle className="w-3 h-3" />
                              <span>Bị gián đoạn</span>
                            </span>
                          ) : (
                            <span className="inline-flex items-center space-x-1 px-2 py-0.5 rounded-full text-[11px] font-semibold bg-amber-500/10 text-amber-400 border border-amber-500/20">
                              <Clock className="w-3 h-3" />
                              <span>Chờ</span>
                            </span>
                          )}
                        </td>
                        <td className="px-5 py-3.5 text-slate-400">
                          {formatTimestamp(job.started_at, timezone)}
                        </td>
                        <td className="px-5 py-3.5 text-slate-400">
                          {job.completed_at ? formatTimestamp(job.completed_at, timezone) : '—'}
                        </td>
                        <td className="px-5 py-3.5 text-right font-sans">
                          <button
                            onClick={() => onViewJobLogs(job.id)}
                            className="px-2.5 py-1 rounded text-xs font-medium text-slate-300 hover:text-white bg-slate-800 hover:bg-slate-700 transition inline-flex items-center space-x-1"
                          >
                            <Eye className="w-3 h-3" />
                            <span>Xem log</span>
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

      {/* VIEW MODE 2: ADMIN AGENT OPS SUITE */}
      {viewMode === 'admin_ops' && (
        <div className="space-y-6">
          {/* Sub Navigation Bar for Admin Ops */}
          <div className="flex flex-wrap items-center gap-2 bg-slate-900/80 p-2 rounded-xl border border-slate-800">
            <button
              onClick={() => setAdminOpsTab('health')}
              className={`px-3.5 py-1.5 rounded-lg text-xs font-semibold transition flex items-center space-x-2 ${
                adminOpsTab === 'health'
                  ? 'bg-sky-600 text-white shadow-sm'
                  : 'text-slate-400 hover:text-slate-200'
              }`}
            >
              <Database className="w-3.5 h-3.5" />
              <span>Sức Khỏe CSDL & Lag</span>
            </button>
            <button
              onClick={() => {
                setAdminOpsTab('duplicates');
                if (!duplicatesResult) handleScanDuplicates();
              }}
              className={`px-3.5 py-1.5 rounded-lg text-xs font-semibold transition flex items-center space-x-2 ${
                adminOpsTab === 'duplicates'
                  ? 'bg-sky-600 text-white shadow-sm'
                  : 'text-slate-400 hover:text-slate-200'
              }`}
            >
              <GitMerge className="w-3.5 h-3.5" />
              <span>Quét & Gộp Sự Cố Trùng</span>
            </button>
            <button
              onClick={() => setAdminOpsTab('roundup')}
              className={`px-3.5 py-1.5 rounded-lg text-xs font-semibold transition flex items-center space-x-2 ${
                adminOpsTab === 'roundup'
                  ? 'bg-rose-600 text-white shadow-sm'
                  : 'text-slate-400 hover:text-slate-200'
              }`}
            >
              <Trash2 className="w-3.5 h-3.5" />
              <span>Xử Lý Báo Cáo Tổng Hợp</span>
            </button>
            <button
              onClick={() => {
                setAdminOpsTab('uncertain');
                if (uncertainCandidates.length === 0) handleScanUncertain();
              }}
              className={`px-3.5 py-1.5 rounded-lg text-xs font-semibold transition flex items-center space-x-2 ${
                adminOpsTab === 'uncertain'
                  ? 'bg-amber-600 text-white shadow-sm'
                  : 'text-slate-400 hover:text-slate-200'
              }`}
            >
              <Sparkles className="w-3.5 h-3.5" />
              <span>Radar Quan Sát & Nâng Cấp</span>
            </button>
            <button
              onClick={() => setAdminOpsTab('publishing')}
              className={`px-3.5 py-1.5 rounded-lg text-xs font-semibold transition flex items-center space-x-2 ${
                adminOpsTab === 'publishing'
                  ? 'bg-emerald-600 text-white shadow-sm'
                  : 'text-slate-400 hover:text-slate-200'
              }`}
            >
              <Send className="w-3.5 h-3.5" />
              <span>Bản Tin & Cảnh Báo</span>
            </button>
          </div>

          {/* TAB 1: HEALTH & PIPELINE LAG */}
          {adminOpsTab === 'health' && (
            <div className="space-y-6">
              <div className="flex items-center justify-between">
                <div>
                  <h3 className="text-sm font-bold text-white uppercase tracking-wider">
                    Sức Khỏe CSDL, Độ Trễ Checkpoint & Công Cụ AI
                  </h3>
                  <p className="text-xs text-slate-400 mt-0.5">
                    Đo lường dung lượng file SQLite, số lượng bản ghi thực tế và độ trễ checkpoint xử lý tin tức.
                  </p>
                </div>
                <div className="flex items-center space-x-2">
                  <button
                    onClick={() => handleResetCheckpoint('latest', false)}
                    className="px-3 py-1.5 rounded-lg text-xs font-semibold bg-slate-800 hover:bg-slate-700 text-slate-200 border border-slate-700 transition"
                  >
                    Xem trước Sync Checkpoint
                  </button>
                  <button
                    onClick={() => handleVacuum(false)}
                    className="px-3 py-1.5 rounded-lg text-xs font-semibold bg-slate-800 hover:bg-slate-700 text-slate-200 border border-slate-700 transition"
                  >
                    Xem trước Tối Ưu CSDL
                  </button>
                  <button
                    onClick={loadHealth}
                    disabled={isLoadingHealth}
                    className="px-3 py-1.5 rounded-lg text-xs font-semibold bg-sky-600 hover:bg-sky-500 text-white transition shadow-sm flex items-center space-x-1.5"
                  >
                    <RefreshCw className={`w-3.5 h-3.5 ${isLoadingHealth ? 'animate-spin' : ''}`} />
                    <span>Làm mới</span>
                  </button>
                </div>
              </div>

              {healthData && (
                <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-4 gap-4">
                  {/* Card 1: DB Status */}
                  <div className="bg-slate-900/70 border border-slate-800 rounded-xl p-4 space-y-2">
                    <div className="flex items-center justify-between text-slate-400">
                      <span className="text-xs font-medium uppercase tracking-wider">Cơ sở dữ liệu</span>
                      <Database className="w-4 h-4 text-sky-400" />
                    </div>
                    <div className="text-2xl font-bold font-mono text-white">
                      {healthData.database.size_mb ?? 0} <span className="text-xs text-slate-400 font-sans">MB</span>
                    </div>
                    <div className="text-xs text-slate-400 flex items-center justify-between pt-1 border-t border-slate-800/80">
                      <span>Journal mode:</span>
                      <span className="font-mono text-emerald-400 uppercase font-semibold">
                        {healthData.database.journal_mode || 'WAL'}
                      </span>
                    </div>
                  </div>

                  {/* Card 2: Pipeline Lag */}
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
                          {healthData.pipeline.lag_messages} <span className="text-xs font-sans text-slate-400">tin chưa xử lý</span>
                        </span>
                      )}
                    </div>
                    <div className="text-xs text-slate-400 flex items-center justify-between pt-1 border-t border-slate-800/80 font-mono">
                      <span>Last: #{healthData.pipeline.last_processed_message_id || 0}</span>
                      <span>Max: #{healthData.pipeline.max_observed_message_id || 0}</span>
                    </div>
                  </div>

                  {/* Card 3: Records Count */}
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

                  {/* Card 4: AI Tools */}
                  <div className="bg-slate-900/70 border border-slate-800 rounded-xl p-4 space-y-2">
                    <div className="flex items-center justify-between text-slate-400">
                      <span className="text-xs font-medium uppercase tracking-wider">Công cụ phân tích AI</span>
                      <Activity className="w-4 h-4 text-emerald-400" />
                    </div>
                    <div className="flex items-center space-x-2 pt-1">
                      <span className="px-2 py-0.5 rounded text-[11px] font-mono font-bold bg-emerald-500/10 text-emerald-400 border border-emerald-500/20">
                        API ANALYZER
                      </span>
                    </div>
                    <div className="text-xs text-slate-400 pt-1 border-t border-slate-800/80 truncate">
                      {healthData.database.path}
                    </div>
                  </div>
                </div>
              )}

              {/* Maintenance Actions Card */}
              <div className="bg-slate-900/70 border border-slate-800 rounded-xl p-5 space-y-4">
                <h4 className="text-xs font-bold uppercase tracking-wider text-slate-200">
                  Thao Tác Bảo Trì Trực Tiếp Trên Cơ Sở Dữ Liệu
                </h4>
                <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
                  <div className="bg-slate-950/60 border border-slate-800/80 rounded-lg p-4 flex flex-col justify-between">
                    <div>
                      <h5 className="font-semibold text-slate-100 text-xs">Tối Ưu & Thu Dọn Bộ Nhớ CSDL (Vacuum)</h5>
                      <p className="text-[11px] text-slate-400 mt-1">
                        Chạy lệnh PRAGMA optimize và VACUUM để giải phóng dung lượng đĩa từ các bản ghi đã xóa và tái cấu trúc chỉ mục.
                      </p>
                    </div>
                    <div className="mt-4 flex items-center space-x-2">
                      <button
                        onClick={() => handleVacuum(false)}
                        className="px-3 py-1.5 rounded-lg text-xs font-medium bg-slate-800 hover:bg-slate-700 text-slate-300 transition"
                      >
                        Xem trước (Dry-run)
                      </button>
                      <button
                        type="button"
                        onClick={() =>
                          setPendingAdminConfirm({
                            title: 'Chạy VACUUM tối ưu CSDL?',
                            message: 'Hệ thống sẽ chạy PRAGMA optimize và VACUUM để thu gọn dung lượng đĩa và tái lập chỉ mục SQLite. Quá trình có thể mất vài giây.',
                            targetUnit: 'state.sqlite (VACUUM)',
                            confirmText: 'Thực thi VACUUM',
                            variant: 'warning',
                            run: () => handleVacuum(true),
                          })
                        }
                        className="px-3 py-1.5 rounded-lg text-xs font-semibold bg-emerald-600 hover:bg-emerald-500 text-white transition shadow-sm"
                      >
                        Thực thi VACUUM
                      </button>
                    </div>
                  </div>

                  <div className="bg-slate-950/60 border border-slate-800/80 rounded-lg p-4 flex flex-col justify-between">
                    <div>
                      <h5 className="font-semibold text-slate-100 text-xs">Đồng Bộ Điểm Checkpoint Pipeline</h5>
                      <p className="text-[11px] text-slate-400 mt-1">
                        Cập nhật checkpoint message_id về tin mới nhất trong observations để xoá bỏ lag khi đã xử lý xong.
                      </p>
                    </div>
                    <div className="mt-4 flex items-center space-x-2">
                      <button
                        onClick={() => handleResetCheckpoint('latest', false)}
                        className="px-3 py-1.5 rounded-lg text-xs font-medium bg-slate-800 hover:bg-slate-700 text-slate-300 transition"
                      >
                        Xem trước (Dry-run)
                      </button>
                      <button
                        type="button"
                        onClick={() =>
                          setPendingAdminConfirm({
                            title: 'Đồng bộ Checkpoint về tin mới nhất?',
                            message: 'Cập nhật checkpoint message_id về bản ghi mới nhất trong observations để xóa bỏ độ trễ tồn đọng.',
                            targetUnit: 'checkpoint.last_processed_message_id',
                            confirmText: 'Thực thi đồng bộ',
                            variant: 'warning',
                            run: () => handleResetCheckpoint('latest', true),
                          })
                        }
                        className="px-3 py-1.5 rounded-lg text-xs font-semibold bg-amber-600 hover:bg-amber-500 text-white transition shadow-sm"
                      >
                        Thực thi Đồng Bộ
                      </button>
                    </div>
                  </div>
                </div>
              </div>
            </div>
          )}

          {/* TAB 2: DUPLICATES SCAN & SAFE MERGE */}
          {adminOpsTab === 'duplicates' && (
            <div className="space-y-6">
              <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-4">
                <div>
                  <h3 className="text-sm font-bold text-white uppercase tracking-wider">
                    Phát Hiện & Gộp Sự Cố Trùng Lặp (Duplicate Incident Radar)
                  </h3>
                  <p className="text-xs text-slate-400 mt-0.5">
                    Quét toàn bộ CSDL tìm các sự cố bị phân mảnh do nhà cung cấp tin phân loại sai qua trùng mã CVE hoặc tương đồng ngữ nghĩa TF-IDF.
                  </p>
                </div>
                <div className="flex items-center space-x-2">
                  {duplicatesResult && duplicatesResult.eligible_merge_plans.length > 0 && (
                    <button
                      type="button"
                      onClick={() => handleBatchMerge(false)}
                      className="px-3 py-1.5 rounded-lg text-xs font-semibold bg-sky-500/15 hover:bg-sky-500/25 text-sky-300 border border-sky-500/40 transition"
                    >
                      Xem trước gộp hàng loạt ({duplicatesResult.eligible_merge_plans.length} cụm)
                    </button>
                  )}
                  {duplicatesResult && duplicatesResult.eligible_merge_plans.length > 0 && (
                    <button
                      type="button"
                      onClick={() =>
                        setPendingAdminConfirm({
                          title: `Gộp hàng loạt ${duplicatesResult.eligible_merge_plans.length} cụm sự cố?`,
                          message: 'Hệ thống sẽ gộp toàn bộ các cụm trùng lặp hợp lệ và tự động tạo bản sao lưu snapshot SQLite trước khi ghi.',
                          targetUnit: `${duplicatesResult.eligible_merge_plans.length} cụm incidents`,
                          confirmText: 'Thực thi gộp hàng loạt',
                          variant: 'warning',
                          run: () => handleBatchMerge(true),
                        })
                      }
                      className="px-3.5 py-1.5 rounded-lg text-xs font-semibold bg-sky-600 hover:bg-sky-500 text-white transition shadow-sm flex items-center space-x-1.5"
                    >
                      <GitMerge className="w-3.5 h-3.5" />
                      <span>Thực thi gộp hàng loạt</span>
                    </button>
                  )}
                  <button
                    onClick={handleScanDuplicates}
                    disabled={isScanningDuplicates}
                    className="px-3.5 py-1.5 rounded-lg text-xs font-semibold bg-sky-600 hover:bg-sky-500 text-white transition shadow-sm flex items-center space-x-1.5"
                  >
                    <Search className={`w-3.5 h-3.5 ${isScanningDuplicates ? 'animate-spin' : ''}`} />
                    <span>Quét sự cố trùng</span>
                  </button>
                </div>
              </div>

              {/* Filters */}
              <div className="bg-slate-900/60 border border-slate-800 rounded-xl p-4 flex flex-wrap items-center gap-6 text-xs text-slate-300">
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
                  <span className="text-[11px] text-slate-500 font-mono">(0 = toàn bộ lịch sử)</span>
                </div>
                <div className="flex items-center space-x-2">
                  <span className="text-slate-400 font-medium">Ngưỡng tương đồng TF-IDF:</span>
                  <input
                    type="number"
                    step="0.05"
                    min="0.3"
                    max="1.0"
                    value={scanThreshold}
                    onChange={(e) => setScanThreshold(parseFloat(e.target.value) || 0.72)}
                    className="w-20 px-2 py-1 bg-slate-950 border border-slate-800 rounded font-mono text-white text-center focus:border-sky-500 outline-none"
                  />
                  <span className="text-[11px] text-slate-500 font-mono">(mặc định: 0.72)</span>
                </div>
              </div>

              {/* Duplicate Clusters List */}
              {duplicatesResult && (
                <div className="space-y-4">
                  <div className="flex items-center justify-between text-xs text-slate-400 px-1">
                    <span>
                      Đã quét {duplicatesResult.scanned_incidents} sự cố · Tìm thấy{' '}
                      <strong className="text-white">{duplicatesResult.duplicate_clusters_count}</strong> nhóm trùng lặp
                    </span>
                    <span className="font-mono text-sky-400 tabular-nums">
                      {duplicatesResult.eligible_merge_plans.length} cụm đủ điều kiện gộp
                    </span>
                  </div>

                  {duplicatesResult.clusters.length === 0 ? (
                    <div className="p-8 text-center text-slate-500 bg-slate-900/40 border border-slate-800 rounded-xl">
                      Không phát hiện cụm sự cố trùng lặp nào với thiết lập hiện tại.
                    </div>
                  ) : (
                    <div className="space-y-3">
                      {duplicatesResult.clusters.map((cluster, idx) => (
                        <div
                          key={idx}
                          className="bg-slate-900/70 border border-slate-800 rounded-xl p-4 flex flex-col md:flex-row md:items-center justify-between gap-4 hover:border-slate-700 transition"
                        >
                          <div className="space-y-1.5 max-w-3xl">
                            <div className="flex items-center space-x-2">
                              {cluster.type === 'cve_overlap' ? (
                                <span className="px-2 py-0.5 rounded text-[11px] font-bold bg-amber-500/10 text-amber-400 border border-amber-500/20">
                                  Trùng CVE ({cluster.cve})
                                </span>
                              ) : (
                                <span className="px-2 py-0.5 rounded text-[11px] font-bold bg-sky-500/10 text-sky-400 border border-sky-500/20">
                                  Tương đồng ({Math.round(cluster.score * 100)}%)
                                </span>
                              )}
                              <span className="font-mono text-xs text-sky-400 font-bold">
                                {cluster.canonical_id}
                              </span>
                              <span className="text-xs text-slate-500">← gộp từ</span>
                              <span className="font-mono text-xs text-rose-400">
                                {cluster.merge_ids.join(', ')}
                              </span>
                            </div>
                            <p className="text-xs text-slate-300 font-sans">
                              {cluster.reason}
                            </p>
                            <div className="text-[11px] text-slate-400 font-mono truncate">
                              Danh tính: {cluster.canonical_identities.join('; ')}
                            </div>
                          </div>

                          <div className="flex items-center space-x-2 shrink-0">
                            <button
                              onClick={() => handleMerge(cluster.canonical_id, cluster.merge_ids, false)}
                              className="px-3 py-1.5 rounded-lg text-xs font-medium bg-slate-800 hover:bg-slate-700 text-slate-300 transition"
                            >
                              Xem trước (Dry-run)
                            </button>
                            <button
                              type="button"
                              onClick={() =>
                                setPendingAdminConfirm({
                                  title: `Gộp ${cluster.merge_ids.length} sự cố vào ${cluster.canonical_id}?`,
                                  message: 'Các tin nguồn và sự kiện sẽ được chuyển về sự cố chính, kèm bản sao lưu tự động.',
                                  targetUnit: `${cluster.merge_ids.join(', ')} -> ${cluster.canonical_id}`,
                                  confirmText: 'Thực thi gộp',
                                  variant: 'warning',
                                  run: () => handleMerge(cluster.canonical_id, cluster.merge_ids, true),
                                })
                              }
                              className="px-3 py-1.5 rounded-lg text-xs font-semibold bg-sky-600 hover:bg-sky-500 text-white transition shadow-sm flex items-center space-x-1"
                            >
                              <GitMerge className="w-3.5 h-3.5" />
                              <span>Thực thi gộp</span>
                            </button>
                          </div>
                        </div>
                      ))}
                    </div>
                  )}
                </div>
              )}
            </div>
          )}

          {/* TAB 3: CLEAN ROUNDUP */}
          {adminOpsTab === 'roundup' && (
            <div className="space-y-6">
              <div>
                <h3 className="text-sm font-bold text-white uppercase tracking-wider">
                  Xử Lý & Huỷ Bỏ Báo Cáo Tổng Hợp Phân Loại Nhầm (Clean Roundup)
                </h3>
                <p className="text-xs text-slate-400 mt-0.5">
                  Xoá bỏ các bản tin điểm tin / recap tuần bị hệ thống nhận diện nhầm thành sự cố bảo mật độc lập, đồng thời chuyển trạng thái quan sát sang 'excluded' với lý do rõ ràng.
                </p>
              </div>

              <div className="bg-slate-900/70 border border-slate-800 rounded-xl p-5 space-y-4 max-w-2xl">
                <div>
                  <label className="block text-xs font-medium text-slate-300 mb-1">
                    Mã sự cố cần huỷ bỏ (Incident ID) <span className="text-rose-400">*</span>
                  </label>
                  <input
                    type="text"
                    list="mbi-ops-incident-hints"
                    placeholder="Chọn hoặc nhập mã sự cố (ví dụ: inc-072500)"
                    value={roundupIncidentId}
                    onChange={(e) => setRoundupIncidentId(e.target.value)}
                    className="w-full px-3 py-2 bg-slate-950 border border-slate-800 rounded-lg text-xs font-mono text-white placeholder-slate-500 focus:outline-none focus:ring-2 focus:ring-sky-500"
                  />
                </div>

                <div>
                  <label className="block text-xs font-medium text-slate-300 mb-1">
                    Mã tin nhắn gốc (Message ID) <span className="text-slate-500">(tuỳ chọn)</span>
                  </label>
                  <input
                    type="number"
                    placeholder="ví dụ: 1234"
                    value={roundupMessageId}
                    onChange={(e) => setRoundupMessageId(e.target.value)}
                    className="w-full px-3 py-2 bg-slate-950 border border-slate-800 rounded-lg text-xs font-mono text-white placeholder-slate-600 focus:border-rose-500 outline-none"
                  />
                </div>

                <div>
                  <label className="block text-xs font-medium text-slate-300 mb-1">
                    Lý do loại trừ (Exclusion Reason)
                  </label>
                  <input
                    type="text"
                    value={roundupReason}
                    onChange={(e) => setRoundupReason(e.target.value)}
                    className="w-full px-3 py-2 bg-slate-950 border border-slate-800 rounded-lg text-xs font-mono text-white placeholder-slate-600 focus:border-rose-500 outline-none"
                  />
                </div>

                <div className="pt-2 flex items-center space-x-3">
                  <button
                    onClick={() => handleCleanRoundup(false)}
                    disabled={isProcessingRoundup}
                    className="px-4 py-2 rounded-lg text-xs font-medium bg-slate-800 hover:bg-slate-700 text-slate-200 transition"
                  >
                    Xem trước loại bỏ (Dry-run)
                  </button>
                  <button
                    type="button"
                    onClick={() =>
                      setPendingAdminConfirm({
                        title: `Xóa sự cố tổng hợp '${roundupIncidentId}'?`,
                        message: 'Sự cố bị nhận diện nhầm sẽ bị xóa và các tin liên quan sẽ chuyển sang trạng thái excluded kèm bản sao lưu snapshot tự động.',
                        targetUnit: roundupIncidentId,
                        confirmText: 'Xác nhận xóa & loại trừ',
                        variant: 'danger',
                        run: () => handleCleanRoundup(true),
                      })
                    }
                    disabled={isProcessingRoundup || !roundupIncidentId.trim()}
                    className="px-4 py-2 rounded-lg text-xs font-semibold bg-rose-600 hover:bg-rose-500 text-white transition shadow-md flex items-center space-x-1.5 disabled:opacity-50"
                  >
                    <Trash2 className="w-3.5 h-3.5" />
                    <span>Thực thi xoá & loại trừ</span>
                  </button>
                </div>
              </div>
            </div>
          )}

          {/* TAB 4: UNCERTAIN OBSERVATIONS RADAR */}
          {adminOpsTab === 'uncertain' && (
            <div className="space-y-6">
              <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-4">
                <div>
                  <h3 className="text-sm font-bold text-white uppercase tracking-wider">
                    Radar Quan Sát Chưa Chắc Chắn & Nâng Cấp Sự Cố
                  </h3>
                  <p className="text-xs text-slate-400 mt-0.5">
                    Rà soát các bản tin chưa được ghép sự cố (decision = 'uncertain') có chứa mã định danh CVE hoặc thông tin sản phẩm có giá trị tình báo cao.
                  </p>
                </div>
                <div className="flex items-center space-x-2">
                  <input
                    type="number"
                    min="0"
                    placeholder="Giờ (0 = tất cả)"
                    value={uncertainHours}
                    onChange={(e) => setUncertainHours(parseInt(e.target.value, 10) || 0)}
                    className="w-24 px-2.5 py-1.5 bg-slate-950 border border-slate-800 rounded-lg font-mono text-xs text-white text-center"
                  />
                  <button
                    type="button"
                    onClick={handleScanUncertain}
                    disabled={isScanningUncertain}
                    className="px-3.5 py-1.5 rounded-lg text-xs font-semibold bg-amber-600 hover:bg-amber-500 text-white transition shadow-sm flex items-center space-x-1.5"
                  >
                    <Search className={`w-3.5 h-3.5 ${isScanningUncertain ? 'animate-spin' : ''}`} />
                    <span>Quét quan sát</span>
                  </button>
                  {onNavigateIncidents && (
                    <button
                      type="button"
                      onClick={() => onNavigateIncidents('review')}
                      className="px-3 py-1.5 rounded-lg text-xs font-semibold bg-sky-600 hover:bg-sky-500 text-white transition"
                    >
                      Mở Hàng đợi rà soát
                    </button>
                  )}
                </div>
              </div>

              {uncertainCandidates.length === 0 ? (
                <div className="p-8 text-center text-slate-500 bg-slate-900/40 border border-slate-800 rounded-xl">
                  Chưa có tin nhắn quan sát chưa chắc chắn nào được tìm thấy.
                </div>
              ) : (
                <div className="space-y-3">
                  {uncertainCandidates.map((cand, idx) => (
                    <div
                      key={idx}
                      className="bg-slate-900/70 border border-slate-800 rounded-xl p-4 flex flex-col md:flex-row md:items-start justify-between gap-4 hover:border-slate-700 transition"
                    >
                      <div className="space-y-2 max-w-3xl">
                        <div className="flex items-center space-x-2">
                          <span className="font-mono text-xs font-bold text-sky-400">
                            Message #{cand.message_id}
                          </span>
                          <span className="px-2 py-0.5 rounded text-[11px] font-bold bg-amber-500/10 text-amber-400 border border-amber-500/20">
                            Tier {cand.tier || 'HIGH'}
                          </span>
                          {cand.confidence && (
                            <span className="text-[11px] text-slate-400 font-mono">
                              Độ tin cậy: {cand.confidence}
                            </span>
                          )}
                        </div>
                        <p className="text-xs text-slate-300 font-sans leading-relaxed">
                          {cand.summary}
                        </p>
                        {cand.identifiers && cand.identifiers.length > 0 && (
                          <div className="flex flex-wrap gap-1.5 pt-1">
                            {cand.identifiers.map((ident: string, i: number) => (
                              <span key={i} className="px-2 py-0.5 rounded bg-slate-800 text-slate-300 text-[10px] font-mono">
                                {ident}
                              </span>
                            ))}
                          </div>
                        )}
                      </div>

                      <div className="flex items-center space-x-2 shrink-0 self-end md:self-center">
                        <button
                          onClick={() => handlePromoteObservation(cand.message_id, undefined, false)}
                          className="px-3 py-1.5 rounded-lg text-xs font-medium bg-slate-800 hover:bg-slate-700 text-slate-300 transition"
                        >
                          Xem trước (Dry-run)
                        </button>
                        <button
                          type="button"
                          onClick={() =>
                            setPendingAdminConfirm({
                              title: `Nâng cấp bản tin #${cand.message_id} thành sự cố?`,
                              message: 'Bản tin này sẽ được đưa vào danh sách sự cố chính thức.',
                              targetUnit: `Message #${cand.message_id}`,
                              confirmText: 'Nâng cấp sự cố',
                              variant: 'primary',
                              run: () => handlePromoteObservation(cand.message_id, undefined, true),
                            })
                          }
                          className="px-3.5 py-1.5 rounded-lg text-xs font-semibold bg-emerald-600 hover:bg-emerald-500 text-white transition shadow-sm flex items-center space-x-1"
                        >
                          <Sparkles className="w-3.5 h-3.5" />
                          <span>Nâng cấp sự cố</span>
                        </button>
                      </div>
                    </div>
                  ))}
                </div>
              )}
            </div>
          )}

          {/* TAB 5: PUBLISHING & TEST ALERTS */}
          {adminOpsTab === 'publishing' && (
            <div className="space-y-6">
              <div>
                <h3 className="text-sm font-bold text-white uppercase tracking-wider">
                  Bản Tin Tình Báo (08:00 & 18:00) & Thử Nghiệm Phát Hành Cảnh Báo
                </h3>
                <p className="text-xs text-slate-400 mt-0.5">
                  Biên soạn báo cáo điểm tin tổng hợp sáng/tối và gửi cảnh báo khẩn cấp hoặc cập nhật sự cố ra kênh phân phối Telegram.
                </p>
              </div>

              <div className="grid grid-cols-1 lg:grid-cols-3 gap-6">
                {/* Morning Digest Card */}
                <div className="bg-slate-900/70 border border-slate-800 rounded-xl p-5 space-y-4">
                  <div className="flex items-center space-x-2">
                    <FileText className="w-4 h-4 text-sky-400" />
                    <h4 className="text-xs font-bold text-slate-200 uppercase tracking-wider">
                      Biên Soạn Bản Tin Tổng Hợp 08:00 AM
                    </h4>
                  </div>
                  <p className="text-xs text-slate-400">
                    Thu thập các lỗ hổng bảo mật và chiến dịch mã độc trong khung giờ quy định, tự động định dạng bảng HTML gửi Telegram.
                  </p>
                  <div>
                    <label className="block text-xs font-medium text-slate-300 mb-1">
                      Khung giờ thu thập (giờ) <span className="text-slate-500">(0 = 18h hôm qua đến 08h hôm nay)</span>
                    </label>
                    <input
                      type="number"
                      min="0"
                      value={digestHours}
                      onChange={(e) => setDigestHours(parseInt(e.target.value, 10) || 0)}
                      className="w-full px-3 py-2 bg-slate-950 border border-slate-800 rounded-lg text-xs font-mono text-white focus:border-sky-500 outline-none"
                    />
                  </div>
                  <div className="pt-2 flex items-center space-x-3">
                    <button
                      onClick={() => handleMorningDigest(false)}
                      disabled={isProcessingPublish}
                      className="px-3.5 py-2 rounded-lg text-xs font-medium bg-slate-800 hover:bg-slate-700 text-slate-200 transition"
                    >
                      Xem trước bản tin (Dry-run)
                    </button>
                    <button
                      type="button"
                      onClick={() =>
                        setPendingAdminConfirm({
                          title: 'Phát hành bản tin 08:00 AM qua Telegram?',
                          message: 'Hệ thống sẽ tổng hợp các sự cố mới và gửi trực tiếp bản tin 08:00 AM tới kênh Telegram đã cấu hình.',
                          targetUnit: `Morning Digest (${activeProfile})`,
                          confirmText: 'Phát hành ngay',
                          variant: 'primary',
                          run: () => handleMorningDigest(true),
                        })
                      }
                      disabled={isProcessingPublish}
                      className="px-3.5 py-2 rounded-lg text-xs font-semibold bg-sky-600 hover:bg-sky-500 text-white transition shadow-sm flex items-center space-x-1.5"
                    >
                      <Send className="w-3.5 h-3.5" />
                      <span>Phát hành qua Telegram</span>
                    </button>
                  </div>
                </div>

                {/* Evening Digest Card */}
                <div className="bg-slate-900/70 border border-slate-800 rounded-xl p-5 space-y-4">
                  <div className="flex items-center space-x-2">
                    <FileText className="w-4 h-4 text-indigo-400" />
                    <h4 className="text-xs font-bold text-slate-200 uppercase tracking-wider">
                      Biên Soạn Bản Tin Cuối Ngày 18:00 PM
                    </h4>
                  </div>
                  <p className="text-xs text-slate-400">
                    Thu thập các lỗ hổng bảo mật và chiến dịch mã độc trong ca ngày (08h - 18h), tự động định dạng 2 bảng HTML gửi Telegram.
                  </p>
                  <div>
                    <label className="block text-xs font-medium text-slate-300 mb-1">
                      Khung giờ thu thập (giờ) <span className="text-slate-500">(0 = 08h sáng nay đến 18h chiều nay)</span>
                    </label>
                    <input
                      type="number"
                      min="0"
                      value={eveningDigestHours}
                      onChange={(e) => setEveningDigestHours(parseInt(e.target.value, 10) || 0)}
                      className="w-full px-3 py-2 bg-slate-950 border border-slate-800 rounded-lg text-xs font-mono text-white focus:border-indigo-500 outline-none"
                    />
                  </div>
                  <div className="pt-2 flex items-center space-x-3">
                    <button
                      onClick={() => handleEveningDigest(false)}
                      disabled={isProcessingPublish}
                      className="px-3.5 py-2 rounded-lg text-xs font-medium bg-slate-800 hover:bg-slate-700 text-slate-200 transition"
                    >
                      Xem trước bản tin (Dry-run)
                    </button>
                    <button
                      type="button"
                      onClick={() =>
                        setPendingAdminConfirm({
                          title: 'Phát hành bản tin cuối ngày 18:00 PM qua Telegram?',
                          message: 'Hệ thống sẽ tổng hợp các sự cố trong ca ngày và gửi trực tiếp tới kênh Telegram đã cấu hình.',
                          targetUnit: `Evening Digest (${activeProfile})`,
                          confirmText: 'Phát hành ngay',
                          variant: 'primary',
                          run: () => handleEveningDigest(true),
                        })
                      }
                      disabled={isProcessingPublish}
                      className="px-3.5 py-2 rounded-lg text-xs font-semibold bg-sky-600 hover:bg-sky-500 text-white transition shadow-sm flex items-center space-x-1.5"
                    >
                      <Send className="w-3.5 h-3.5" />
                      <span>Phát hành qua Telegram</span>
                    </button>
                  </div>
                </div>

                {/* Test Alert Card */}
                <div className="bg-slate-900/70 border border-slate-800 rounded-xl p-5 space-y-4">
                  <div className="flex items-center space-x-2">
                    <AlertTriangle className="w-4 h-4 text-amber-400" />
                    <h4 className="text-xs font-bold text-slate-200 uppercase tracking-wider">
                      Thử Nghiệm Cảnh Báo Realtime (Flash / Update)
                    </h4>
                  </div>
                  <p className="text-xs text-slate-400">
                    Mô phỏng hoặc phát hành trực tiếp tin cảnh báo khẩn cấp hoặc cập nhật biến động sự cố ra kênh chỉ định.
                  </p>
                  <div>
                    <label className="block text-xs font-medium text-slate-300 mb-1">
                      Mã sự cố cần thử nghiệm (Incident ID) <span className="text-rose-400">*</span>
                    </label>
                    <input
                      type="text"
                      list="mbi-ops-incident-hints"
                      placeholder="Chọn hoặc nhập mã sự cố (ví dụ: inc-072500)"
                      value={alertIncidentId}
                      onChange={(e) => setAlertIncidentId(e.target.value)}
                      className="w-full px-3 py-2 bg-slate-950 border border-slate-800 rounded-lg text-xs font-mono text-white focus:outline-none focus:ring-2 focus:ring-sky-500"
                    />
                  </div>
                  <div>
                    <label className="block text-xs font-medium text-slate-300 mb-1">
                      Loại cảnh báo
                    </label>
                    <select
                      value={alertType}
                      onChange={(e) => setAlertType(e.target.value as any)}
                      className="w-full px-3 py-2 bg-slate-950 border border-slate-800 rounded-lg text-xs text-white focus:border-amber-500 outline-none"
                    >
                      <option value="new">Cảnh báo sự cố mới (Emergency Flash)</option>
                      <option value="update">Cập nhật biến động sự cố (Delta Update)</option>
                    </select>
                  </div>
                  <div className="pt-2 flex items-center space-x-3">
                    <button
                      onClick={() => handleTestAlert(false)}
                      disabled={isProcessingPublish || !alertIncidentId.trim()}
                      className="px-3.5 py-2 rounded-lg text-xs font-medium bg-slate-800 hover:bg-slate-700 text-slate-200 transition disabled:opacity-50"
                    >
                      Xem trước cảnh báo (Dry-run)
                    </button>
                    <button
                      type="button"
                      onClick={() =>
                        setPendingAdminConfirm({
                          title: `Gửi cảnh báo Telegram cho sự cố '${alertIncidentId}'?`,
                          message: 'Tin cảnh báo sẽ được phát hành ngay lập tức tới kênh đích Telegram của profile hiện tại.',
                          targetUnit: alertIncidentId,
                          confirmText: 'Gửi cảnh báo ngay',
                          variant: 'warning',
                          run: () => handleTestAlert(true),
                        })
                      }
                      disabled={isProcessingPublish || !alertIncidentId.trim()}
                      className="px-3.5 py-2 rounded-lg text-xs font-semibold bg-amber-600 hover:bg-amber-500 text-white transition shadow-sm flex items-center space-x-1.5 disabled:opacity-50"
                    >
                      <Send className="w-3.5 h-3.5" />
                      <span>Gửi cảnh báo Telegram</span>
                    </button>
                  </div>
                </div>
              </div>
            </div>
          )}
        </div>
      )}

      {/* Confirmation Modal for Standard Specs */}
      <ConfirmModal
        isOpen={Boolean(pendingConfirmSpec)}
        onClose={() => setPendingConfirmSpec(null)}
        onConfirm={() => {
          if (pendingConfirmSpec) {
            executeStandard(pendingConfirmSpec.key, true);
          }
        }}
        title={`Xác nhận kích hoạt: ${pendingConfirmSpec?.label}`}
        message={`Thao tác này có mức độ rủi ro '${pendingConfirmSpec?.risk}'. ${pendingConfirmSpec?.impact}`}
        profileId={activeProfile}
        targetUnit={pendingConfirmSpec ? getSpecExecutionTarget(pendingConfirmSpec.key, activeProfile) : undefined}
        sideEffects={pendingConfirmSpec ? getSpecSideEffects(pendingConfirmSpec, activeProfile) : []}
        confirmText="Đồng ý thực thi"
        confirmVariant={pendingConfirmSpec?.risk === 'checkpoint-change' ? 'warning' : 'primary'}
        isLoading={isExecuting}
      />

      <datalist id="mbi-ops-incident-hints">
        {recentIncidentHints.map((inc) => (
          <option key={inc.id} value={inc.id}>
            {inc.summary.slice(0, 80)}
          </option>
        ))}
      </datalist>

      {/* Confirmation Modal for Admin Ops Actions */}
      <ConfirmModal
        isOpen={Boolean(pendingAdminConfirm)}
        onClose={() => setPendingAdminConfirm(null)}
        onConfirm={() => {
          const action = pendingAdminConfirm;
          setPendingAdminConfirm(null);
          if (action) void action.run();
        }}
        title={pendingAdminConfirm?.title || 'Xác nhận thao tác'}
        message={pendingAdminConfirm?.message || ''}
        profileId={activeProfile}
        targetUnit={pendingAdminConfirm?.targetUnit}
        sideEffects={pendingAdminConfirm?.sideEffects}
        confirmText={pendingAdminConfirm?.confirmText || 'Xác nhận'}
        confirmVariant={pendingAdminConfirm?.variant || 'warning'}
      />

      {/* Result Modal for Admin Ops Actions */}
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
                <strong>Bản sao lưu an toàn:</strong> <span className="font-mono">{opsResultModal.data.backup_created}</span>
              </div>
            )}

            <div className="grid grid-cols-1 sm:grid-cols-2 gap-2.5">
              {Object.entries(opsResultModal.data || {})
                .filter(([, val]) => typeof val === 'string' || typeof val === 'number' || typeof val === 'boolean')
                .slice(0, 10)
                .map(([key, val]) => (
                  <div key={key} className="p-2.5 rounded-lg bg-slate-950/70 border border-slate-800 flex items-center justify-between gap-2">
                    <span className="text-slate-400 font-mono truncate">{key}</span>
                    <span className="text-slate-100 font-semibold font-mono truncate max-w-[180px]" title={String(val)}>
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
