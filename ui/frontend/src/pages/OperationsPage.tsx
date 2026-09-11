import React, { useState } from 'react';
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
} from 'lucide-react';
import { JobRecord, OperationSpec, ScheduledOperation } from '../types';
import { ConfirmModal } from '../components/ConfirmModal';
import { formatTimestamp } from '../time';

interface OperationsPageProps {
  specs: OperationSpec[];
  jobs: JobRecord[];
  scheduled: ScheduledOperation[];
  activeProfile: string;
  timezone?: string;
  onRunOperation: (key: string, confirmed: boolean) => Promise<void>;
  onViewJobLogs: (jobId: string) => void;
  isRunningAny: boolean;
}

function getSpecSystemdUnit(key: string, profileId: string): string {
  if (key === 'realtime') return `mbi-${profileId}-realtime.service`;
  if (key.includes('run') || key === 'status') return `mbi-${profileId}.service`;
  return `mbi-${profileId}.service`;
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
  if (trigger === 'systemd') return 'Systemd';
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
  isRunningAny,
}) => {
  const [selectedArea, setSelectedArea] = useState<'all' | 'operations' | 'maintenance'>('all');
  const [pendingConfirmSpec, setPendingConfirmSpec] = useState<OperationSpec | null>(null);
  const [isExecuting, setIsExecuting] = useState(false);

  const filteredSpecs = specs.filter((s) => {
    if (selectedArea === 'all') return true;
    return s.area === selectedArea;
  });

  const handleTriggerClick = (spec: OperationSpec) => {
    if (!activeProfile) {
      alert('Hãy chọn profile trước khi thao tác');
      return;
    }
    if (spec.confirmation_required) {
      setPendingConfirmSpec(spec);
    } else {
      execute(spec.key, false);
    }
  };

  const execute = async (key: string, confirmed: boolean) => {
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
          <span className="px-2 py-0.5 rounded text-[11px] font-semibold uppercase tracking-wider bg-purple-500/10 text-purple-400 border border-purple-500/20">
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
    <div className="space-y-8">
      {!activeProfile && (
        <div className="p-4 rounded-xl bg-amber-500/10 border border-amber-500/30 text-amber-300 text-xs flex items-center space-x-2">
          <AlertTriangle className="w-4 h-4 shrink-0" />
          <span>Hãy chọn một profile từ thanh điều hướng trên cùng trước khi thao tác kích hoạt các tiến trình.</span>
        </div>
      )}

      {/* Header & Area Filter */}
      <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-4">
        <div>
          <h2 className="text-xl font-bold text-white tracking-wide">
            Vận Hành & Quản Lý Tiến Trình (Operations & Jobs)
          </h2>
          <p className="text-xs text-slate-400 mt-1">
            Kích hoạt các thao tác an toàn theo quy trình MBI. Mọi tác vụ chạy ngầm độc lập và lưu vết trong SQLite.
          </p>
        </div>

        <div className="flex items-center bg-slate-900 border border-slate-800 rounded-lg p-1 self-start">
          <button
            onClick={() => setSelectedArea('all')}
            className={`px-3 py-1.5 rounded-md text-xs font-medium transition ${
              selectedArea === 'all'
                ? 'bg-sky-600 text-white shadow-sm'
                : 'text-slate-400 hover:text-slate-200'
            }`}
          >
            Tất cả ({specs.length})
          </button>
          <button
            onClick={() => setSelectedArea('operations')}
            className={`px-3 py-1.5 rounded-md text-xs font-medium transition ${
              selectedArea === 'operations'
                ? 'bg-sky-600 text-white shadow-sm'
                : 'text-slate-400 hover:text-slate-200'
            }`}
          >
            Vận hành chính
          </button>
          <button
            onClick={() => setSelectedArea('maintenance')}
            className={`px-3 py-1.5 rounded-md text-xs font-medium transition ${
              selectedArea === 'maintenance'
                ? 'bg-sky-600 text-white shadow-sm'
                : 'text-slate-400 hover:text-slate-200'
            }`}
          >
            Bảo trì & Kiểm thử
          </button>
        </div>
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
      {scheduled.length > 0 && (
        <div className="rounded-xl border border-sky-500/20 bg-sky-500/5 p-4 text-xs text-slate-300">
          <span className="font-semibold text-sky-300">Sẽ chạy theo systemd: </span>
          {scheduled.map((item) => `${item.unit} — ${item.next_run}`).join(' · ')}
        </div>
      )}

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
                        <span className="inline-flex items-center space-x-1 px-2 py-0.5 rounded-full text-[11px] font-semibold bg-sky-500/10 text-sky-400 border border-sky-500/20 animate-pulse">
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

      {/* Confirmation Modal */}
      <ConfirmModal
        isOpen={Boolean(pendingConfirmSpec)}
        onClose={() => setPendingConfirmSpec(null)}
        onConfirm={() => {
          if (pendingConfirmSpec) {
            execute(pendingConfirmSpec.key, true);
          }
        }}
        title={`Xác nhận kích hoạt: ${pendingConfirmSpec?.label}`}
        message={`Thao tác này có mức độ rủi ro '${pendingConfirmSpec?.risk}'. ${pendingConfirmSpec?.impact}`}
        profileId={activeProfile}
        systemdUnit={pendingConfirmSpec ? getSpecSystemdUnit(pendingConfirmSpec.key, activeProfile) : undefined}
        sideEffects={pendingConfirmSpec ? getSpecSideEffects(pendingConfirmSpec, activeProfile) : []}
        confirmText="Đồng ý thực thi"
        confirmVariant={pendingConfirmSpec?.risk === 'checkpoint-change' ? 'warning' : 'primary'}
        isLoading={isExecuting}
      />
    </div>
  );
};
