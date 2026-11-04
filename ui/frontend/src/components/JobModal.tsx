import React, { useEffect, useState } from 'react';
import { X, CheckCircle2, AlertCircle, Clock, Copy, Check, Terminal } from 'lucide-react';
import { JobRecord } from '../types';
import { api } from '../api';
import { formatClock, formatTimestamp } from '../time';

interface JobModalProps {
  isOpen: boolean;
  onClose: () => void;
  jobId: string | null;
  onJobSelect?: (id: string) => void;
  profileId?: string;
  timezone?: string;
}

function getJobTriggerLabel(job: JobRecord): string {
  const trigger = String(job.metadata?.trigger || 'manual');
  if (trigger === 'realtime') return 'Realtime';
  if (trigger === 'systemd' || trigger === 'scheduler') return 'Scheduler';
  if (trigger === 'cli') return 'CLI';
  return 'Manual';
}

export const JobModal: React.FC<JobModalProps> = ({
  isOpen,
  onClose,
  jobId,
  profileId,
  timezone,
}) => {
  const [job, setJob] = useState<JobRecord | null>(null);
  const [jobsList, setJobsList] = useState<JobRecord[]>([]);
  const [selectedJobId, setSelectedJobId] = useState<string | null>(jobId);
  const [copied, setCopied] = useState(false);

  useEffect(() => {
    setSelectedJobId(jobId);
  }, [jobId]);

  // Load all jobs when opened
  useEffect(() => {
    if (!isOpen) return;
    const fetchJobs = async () => {
      try {
        const list = await api.getJobs(profileId, 100);
        setJobsList(list);
        if (!selectedJobId && list.length > 0) {
          setSelectedJobId(list[0].id);
        }
      } catch (err) {
        console.error('Failed to load jobs list', err);
      }
    };
    fetchJobs();
  }, [isOpen, profileId]);

  // Poll selected job if running
  useEffect(() => {
    if (!isOpen || !selectedJobId) return;

    let timer: any = null;
    const loadSelectedJob = async () => {
      try {
        const data = await api.getJob(selectedJobId);
        setJob(data);
        if (data.status === 'pending' || data.status === 'running') {
          timer = setTimeout(loadSelectedJob, 1500);
        }
      } catch (err) {
        console.error('Failed to poll job', err);
      }
    };

    loadSelectedJob();

    return () => {
      if (timer) clearTimeout(timer);
    };
  }, [isOpen, selectedJobId]);

  if (!isOpen) return null;

  const copyLogs = () => {
    if (job?.log_output) {
      navigator.clipboard.writeText(job.log_output);
      setCopied(true);
      setTimeout(() => setCopied(false), 2000);
    }
  };

  const getStatusBadge = (status: string) => {
    switch (status) {
      case 'succeeded':
        return (
          <span className="flex items-center space-x-1.5 px-2.5 py-1 rounded-full text-xs font-semibold bg-emerald-500/10 text-emerald-400 border border-emerald-500/30">
            <CheckCircle2 className="w-3.5 h-3.5" />
            <span>Thành công (0)</span>
          </span>
        );
      case 'failed':
        return (
          <span className="flex items-center space-x-1.5 px-2.5 py-1 rounded-full text-xs font-semibold bg-rose-500/10 text-rose-400 border border-rose-500/30">
            <AlertCircle className="w-3.5 h-3.5" />
            <span>Thất bại ({job?.exit_code ?? 1})</span>
          </span>
        );
      case 'running':
        return (
          <span className="flex items-center space-x-1.5 px-2.5 py-1 rounded-full text-xs font-semibold bg-sky-500/10 text-sky-400 border border-sky-500/30 animate-pulse">
            <Clock className="w-3.5 h-3.5 animate-spin" />
            <span>Đang thực thi...</span>
          </span>
        );
      default:
        return (
          <span className="flex items-center space-x-1.5 px-2.5 py-1 rounded-full text-xs font-semibold bg-amber-500/10 text-amber-400 border border-amber-500/30">
            <Clock className="w-3.5 h-3.5" />
            <span>Chờ thực thi</span>
          </span>
        );
    }
  };

  return (
    <div className="fixed inset-0 z-50 bg-black/70 backdrop-blur-sm flex items-center justify-center p-4">
      <div className="bg-slate-900 border border-slate-800 rounded-xl shadow-2xl w-full max-w-5xl h-[80vh] flex flex-col overflow-hidden animate-in fade-in zoom-in-95 duration-150">
        {/* Modal Header */}
        <div className="p-4 border-b border-slate-800 flex items-center justify-between bg-slate-950/50">
          <div className="flex items-center space-x-3">
            <Terminal className="w-5 h-5 text-sky-400" />
            <h3 className="font-semibold text-slate-100">
              Lịch sử & Chi tiết Tác vụ Vận hành (Persistent Jobs)
            </h3>
          </div>
          <button
            onClick={onClose}
            className="p-1 rounded-lg text-slate-400 hover:text-white hover:bg-slate-800 transition"
          >
            <X className="w-5 h-5" />
          </button>
        </div>

        {/* Modal Body */}
        <div className="flex-1 flex overflow-hidden">
          {/* Jobs List (Left Sidebar) */}
          <div className="w-72 border-r border-slate-800 bg-slate-950/30 p-3 overflow-y-auto space-y-1.5 shrink-0">
            <div className="text-xs font-semibold uppercase text-slate-400 px-2 py-1">
              Các tác vụ gần nhất
            </div>
            {jobsList.length === 0 ? (
              <p className="text-xs text-slate-500 px-2 py-4">Chưa có tác vụ nào.</p>
            ) : (
              jobsList.map((j) => (
                <button
                  key={j.id}
                  onClick={() => setSelectedJobId(j.id)}
                  className={`w-full text-left p-2.5 rounded-lg text-xs transition flex flex-col space-y-1 ${
                    selectedJobId === j.id
                      ? 'bg-sky-500/10 border border-sky-500/30 text-white'
                      : 'hover:bg-slate-800/50 text-slate-400 hover:text-slate-200 border border-transparent'
                  }`}
                >
                  <div className="flex items-center justify-between font-medium">
                    <span className="truncate text-slate-200">{j.operation_name}</span>
                    <span
                      className={`w-2 h-2 rounded-full ${
                        j.status === 'succeeded'
                          ? 'bg-emerald-400'
                          : j.status === 'failed'
                          ? 'bg-rose-400'
                          : j.status === 'running'
                          ? 'bg-sky-400 animate-ping'
                          : 'bg-amber-400'
                      }`}
                    />
                  </div>
                  <div className="flex items-center justify-between text-[11px] text-slate-400">
                    <span className="uppercase font-mono font-bold text-sky-400">
                      {j.profile_id}
                    </span>
                    <span>{formatClock(j.started_at, timezone)}</span>
                  </div>
                </button>
              ))
            )}
          </div>

          {/* Job Details & Terminal Output (Right) */}
          <div className="flex-1 flex flex-col p-5 overflow-y-auto bg-slate-900/60">
            {job ? (
              <div className="space-y-4 flex-1 flex flex-col">
                <div className="flex flex-wrap items-center justify-between gap-4 pb-4 border-b border-slate-800">
                  <div>
                    <div className="flex items-center space-x-3">
                      <h4 className="text-lg font-bold text-white">{job.operation_name}</h4>
                      {getStatusBadge(job.status)}
                    </div>
                    <p className="text-xs text-slate-400 font-mono mt-1">
                      Job ID: {job.id} • Kênh: <span className="uppercase font-bold text-sky-400">{job.profile_id}</span> • Nguồn: {getJobTriggerLabel(job)}
                    </p>
                  </div>
                  <div className="text-right text-xs text-slate-400 space-y-1">
                    <div>Bắt đầu: {formatTimestamp(job.started_at, timezone)}</div>
                    {job.completed_at && (
                      <div>Kết thúc: {formatTimestamp(job.completed_at, timezone)}</div>
                    )}
                  </div>
                </div>

                {job.error_message && (
                  <div className="p-3 bg-rose-500/10 border border-rose-500/30 rounded-lg text-rose-300 text-xs">
                    <strong>Lỗi:</strong> {job.error_message}
                  </div>
                )}

                {Array.isArray(job.metadata?.argv) && (
                  <div className="rounded-lg border border-slate-800 bg-slate-950/50 p-3 text-xs text-slate-300 font-mono break-all">
                    {job.metadata.argv.join(' ')}
                  </div>
                )}

                {/* Console Log Area */}
                <div className="flex-1 flex flex-col min-h-[250px] bg-black/70 border border-slate-800 rounded-lg overflow-hidden">
                  <div className="px-3 py-2 bg-slate-950 border-b border-slate-800 flex items-center justify-between text-xs text-slate-400">
                    <div className="flex items-center space-x-2 font-mono">
                      <span>Console Logs / Stdout & Stderr</span>
                    </div>
                    <button
                      onClick={copyLogs}
                      className="flex items-center space-x-1 hover:text-white transition"
                      title="Sao chép toàn bộ logs"
                    >
                      {copied ? (
                        <>
                          <Check className="w-3.5 h-3.5 text-emerald-400" />
                          <span className="text-emerald-400">Đã chép</span>
                        </>
                      ) : (
                        <>
                          <Copy className="w-3.5 h-3.5" />
                          <span>Sao chép</span>
                        </>
                      )}
                    </button>
                  </div>
                  <div className="flex-1 p-4 overflow-y-auto font-mono text-xs text-slate-300 whitespace-pre-wrap select-text leading-relaxed">
                    {job.log_output || (
                      <span className="text-slate-600 italic">Đang chờ nhận luồng dữ liệu log...</span>
                    )}
                  </div>
                </div>
              </div>
            ) : (
              <div className="flex items-center justify-center flex-1 text-slate-500 text-sm">
                Chọn một tác vụ bên trái để xem nhật ký vận hành chi tiết.
              </div>
            )}
          </div>
        </div>
      </div>
    </div>
  );
};
