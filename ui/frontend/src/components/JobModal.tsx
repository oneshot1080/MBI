import React, { useEffect, useState } from 'react';
import { CheckCircle2, AlertCircle, Clock, Copy, Check, Terminal } from 'lucide-react';
import { JobRecord } from '../types';
import { api } from '../api';
import { formatClock, formatTimestamp } from '../time';
import { Modal } from './Modal';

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
  if (trigger === 'systemd' || trigger === 'scheduler') return 'Lịch tự động';
  if (trigger === 'cli') return 'Dòng lệnh';
  return 'Thủ công';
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

  useEffect(() => {
    if (!isOpen || !selectedJobId) return;

    let timer: number | null = null;
    const loadSelectedJob = async () => {
      try {
        const data = await api.getJob(selectedJobId);
        setJob(data);
        if (data.status === 'pending' || data.status === 'running') {
          timer = window.setTimeout(loadSelectedJob, 1500);
        }
      } catch (err) {
        console.error('Failed to poll job', err);
      }
    };

    loadSelectedJob();

    return () => {
      if (timer) window.clearTimeout(timer);
    };
  }, [isOpen, selectedJobId]);

  const copyLogs = () => {
    if (job?.log_output) {
      navigator.clipboard.writeText(job.log_output);
      setCopied(true);
      window.setTimeout(() => setCopied(false), 2000);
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
          <span className="flex items-center space-x-1.5 px-2.5 py-1 rounded-full text-xs font-semibold bg-sky-500/10 text-sky-400 border border-sky-500/30">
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

  const statusTextLabel = (status: string) => {
    if (status === 'succeeded') return 'Xong';
    if (status === 'failed') return 'Lỗi';
    if (status === 'running') return 'Chạy';
    return 'Chờ';
  };

  return (
    <Modal
      isOpen={isOpen}
      onClose={onClose}
      title="Lịch sử & Nhật ký Tác vụ Vận hành"
      icon={<Terminal className="w-5 h-5 text-sky-400" />}
      maxWidthClass="max-w-5xl"
      bodyClassName="flex-1 flex flex-col md:flex-row overflow-hidden h-[72vh]"
    >
      <div className="w-full md:w-72 border-b md:border-b-0 md:border-r border-slate-800 bg-slate-950/30 p-3 overflow-y-auto space-y-1.5 shrink-0 max-h-48 md:max-h-none">
        <div className="text-xs font-semibold uppercase text-slate-400 px-2 py-1">
          Các tác vụ gần nhất
        </div>
        {jobsList.length === 0 ? (
          <p className="text-xs text-slate-400 px-2 py-4">Chưa có tác vụ nào.</p>
        ) : (
          jobsList.map((j) => (
            <button
              type="button"
              key={j.id}
              onClick={() => setSelectedJobId(j.id)}
              className={`w-full text-left p-2.5 rounded-lg text-xs transition flex flex-col space-y-1 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-sky-500 ${
                selectedJobId === j.id
                  ? 'bg-sky-500/10 border border-sky-500/30 text-white'
                  : 'hover:bg-slate-800/50 text-slate-300 hover:text-white border border-transparent'
              }`}
            >
              <div className="flex items-center justify-between gap-2 font-medium">
                <span className="truncate text-slate-200">{j.operation_name}</span>
                <span
                  className={`inline-flex items-center gap-1 text-[10px] font-semibold px-1.5 py-0.5 rounded ${
                    j.status === 'succeeded'
                      ? 'bg-emerald-500/10 text-emerald-400'
                      : j.status === 'failed'
                      ? 'bg-rose-500/10 text-rose-400'
                      : j.status === 'running'
                      ? 'bg-sky-500/10 text-sky-400'
                      : 'bg-amber-500/10 text-amber-400'
                  }`}
                >
                  {statusTextLabel(j.status)}
                </span>
              </div>
              <div className="flex items-center justify-between text-[11px] text-slate-400 tabular-nums">
                <span className="uppercase font-mono font-bold text-sky-400">
                  {j.profile_id}
                </span>
                <span>{formatClock(j.started_at, timezone)}</span>
              </div>
            </button>
          ))
        )}
      </div>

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
                  Mã tác vụ: {job.id} • Kênh: <span className="uppercase font-bold text-sky-400">{job.profile_id}</span> • Nguồn: {getJobTriggerLabel(job)}
                </p>
              </div>
              <div className="text-right text-xs text-slate-400 space-y-1 tabular-nums">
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

            <div className="flex-1 flex flex-col min-h-[240px] bg-black/70 border border-slate-800 rounded-lg overflow-hidden">
              <div className="px-3 py-2 bg-slate-950 border-b border-slate-800 flex items-center justify-between text-xs text-slate-400">
                <span className="font-mono">Nhật ký thực thi</span>
                <button
                  type="button"
                  onClick={copyLogs}
                  className="flex items-center space-x-1 hover:text-white focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-sky-500 rounded px-1.5 py-0.5 transition"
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
                  <span className="text-slate-400 italic">Đang chờ nhận luồng dữ liệu log...</span>
                )}
              </div>
            </div>
          </div>
        ) : (
          <div className="flex items-center justify-center flex-1 text-slate-400 text-sm">
            Chọn một tác vụ bên trái để xem nhật ký vận hành chi tiết.
          </div>
        )}
      </div>
    </Modal>
  );
};
