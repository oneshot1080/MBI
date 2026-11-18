import React, { useEffect, useState } from 'react';
import { api } from '../api';
import {
  Activity,
  Database,
  Radio,
  Sliders,
  ArrowRight,
  ShieldCheck,
  ExternalLink,
  RefreshCw,
} from 'lucide-react';
import { Profile, RealtimeStatus, TelemetryData } from '../types';
import { ActiveTab } from '../components/Sidebar';
import { useToast } from '../lib/ToastContext';
import { ConfirmModal } from '../components/ConfirmModal';

interface OverviewPageProps {
  telemetry: TelemetryData | null;
  profile: Profile | null;
  profiles: Profile[];
  isLoading?: boolean;
  onSelectProfile: (id: string) => void;
  onNavigate: (tab: ActiveTab, view?: 'feed' | 'review') => void;
  onTriggerQuickOp: (key: string) => void;
}

const REASON_LABELS: Record<string, string> = {
  listening: 'Đang lắng nghe',
  connecting: 'Đang kết nối',
  analysis_failed: 'Phân tích lỗi — đang thử lại có giới hạn',
  catch_up_throttled: 'Đang xử lý tồn đọng theo đợt',
  retrying: 'Lỗi kết nối nguồn — đang thử lại',
  profile_disabled: 'Profile đang tắt',
  invalid_config: 'Cấu hình không hợp lệ',
  session_stopped: 'Phiên đã dừng',
  not_started: 'Chưa khởi động',
};

const formatBytes = (value?: number): string => {
  if (!value || value <= 0) return '0 B';
  if (value < 1024) return `${value} B`;
  if (value < 1024 * 1024) return `${(value / 1024).toFixed(1)} KB`;
  return `${(value / (1024 * 1024)).toFixed(2)} MB`;
};

export const OverviewPage: React.FC<OverviewPageProps> = ({
  telemetry,
  profile,
  profiles,
  isLoading = false,
  onSelectProfile,
  onNavigate,
  onTriggerQuickOp,
}) => {
  const toast = useToast();
  const metrics = telemetry?.profile_metrics || {};
  const [realtime, setRealtime] = useState<RealtimeStatus | null>(null);
  const [connectionError, setConnectionError] = useState(false);
  const [promotingId, setPromotingId] = useState<number | null>(null);
  const [confirmPromoteId, setConfirmPromoteId] = useState<number | null>(null);
  const [scanningRadar, setScanningRadar] = useState(false);

  const handleManualRadarScan = async () => {
    if (!profile || scanningRadar) return;
    setScanningRadar(true);
    try {
      const res = await api.triggerUncertainRadarScan(profile.id);
      if (res.radar) {
        setRealtime((prev) =>
          prev
            ? {
                ...prev,
                uncertain_radar: {
                  ...prev.uncertain_radar,
                  ...res.radar,
                },
              }
            : prev
        );
      }
      toast.success('Đã quét lại danh sách tin cần rà soát từ CSDL cục bộ.');
    } catch (err: any) {
      toast.error(`Lỗi khi quét radar: ${err?.message || err}`);
    } finally {
      setScanningRadar(false);
    }
  };

  const executePromoteCandidate = async (messageId: number) => {
    if (!profile) return;
    setPromotingId(messageId);
    try {
      const res = await api.promoteObservation(profile.id, messageId);
      toast.success(`Đã chuyển bản tin #${messageId} thành sự cố ${res.incident_id}.`);
      setRealtime((prev) => {
        if (!prev || !prev.uncertain_radar || !profile) return prev;
        const profileRadar = prev.uncertain_radar[profile.id];
        if (!profileRadar) return prev;
        const remaining = profileRadar.candidates.filter((c) => c.message_id !== messageId);
        const highCount = remaining.filter((c) => c.tier === 'HIGH').length;
        return {
          ...prev,
          uncertain_radar: {
            ...prev.uncertain_radar,
            [profile.id]: {
              ...profileRadar,
              candidates_count: remaining.length,
              high_tier_count: highCount,
              candidates: remaining,
            },
          },
        };
      });
      const status = await api.getRealtimeStatus();
      setRealtime(status);
    } catch (err: any) {
      toast.error(`Lỗi chuyển sự cố: ${err?.message || err}`);
    } finally {
      setPromotingId(null);
      setConfirmPromoteId(null);
    }
  };

  useEffect(() => {
    let alive = true;
    let timer: ReturnType<typeof setTimeout>;
    const poll = async () => {
      try {
        const status = await api.getRealtimeStatus();
        if (alive) {
          setRealtime(status);
          setConnectionError(false);
        }
      } catch {
        if (alive) setConnectionError(true);
      }
      if (alive) timer = setTimeout(poll, 5000);
    };
    void poll();
    return () => {
      alive = false;
      clearTimeout(timer);
    };
  }, []);

  if (isLoading) {
    return (
      <div className="space-y-6" aria-busy="true" aria-label="Đang tải tổng quan">
        <div className="h-32 rounded-xl bg-slate-900 border border-slate-800 animate-pulse" />
        <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-4">
          {[1, 2, 3, 4].map((idx) => (
            <div key={idx} className="h-28 rounded-xl bg-slate-900 border border-slate-800 animate-pulse" />
          ))}
        </div>
        <div className="grid grid-cols-1 lg:grid-cols-2 gap-4">
          <div className="h-44 rounded-xl bg-slate-900 border border-slate-800 animate-pulse" />
          <div className="h-44 rounded-xl bg-slate-900 border border-slate-800 animate-pulse" />
        </div>
      </div>
    );
  }

  return (
    <div className="space-y-6">
      {/* Primary Profile Overview Header */}
      <div className="bg-slate-900 border border-slate-800 rounded-xl p-6">
        <div className="flex flex-col lg:flex-row lg:items-center justify-between gap-4">
          <div>
            <div className="flex flex-wrap items-center gap-2.5">
              <h2 className="text-xl font-bold text-white tracking-tight">
                Tổng Quan Kênh Giám Sát
              </h2>
              <span className="px-2.5 py-0.5 rounded-md text-xs font-semibold uppercase bg-sky-500/15 text-sky-300 border border-sky-500/30">
                Profile: {profile?.id.toUpperCase() || 'DEFAULT'}
              </span>
            </div>
            <p className="text-sm text-slate-300 mt-1.5 max-w-2xl leading-relaxed">
              Kênh nguồn:{' '}
              <strong className="text-slate-100">{metrics.effective_source_channel || profile?.source_channel || 'Chưa cấu hình'}</strong>
              {' • '}
              Kênh cảnh báo:{' '}
              <strong className="text-slate-100">{metrics.effective_destination_chat || profile?.destination_chat || 'Chưa cấu hình'}</strong>
            </p>
          </div>

          <div className="flex flex-wrap items-center gap-2">
            <button
              type="button"
              onClick={() => onTriggerQuickOp('status')}
              className="px-3.5 py-2 rounded-lg text-xs font-semibold bg-slate-800 hover:bg-slate-700 text-slate-200 border border-slate-700 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-sky-500 transition flex items-center space-x-1.5"
            >
              <Activity className="w-3.5 h-3.5 text-sky-400" />
              <span>Kiểm tra trạng thái</span>
            </button>
            <button
              type="button"
              onClick={() => onTriggerQuickOp('validate')}
              className="px-3.5 py-2 rounded-lg text-xs font-semibold bg-slate-800 hover:bg-slate-700 text-slate-200 border border-slate-700 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-sky-500 transition flex items-center space-x-1.5"
            >
              <ShieldCheck className="w-3.5 h-3.5 text-emerald-400" />
              <span>Kiểm tra cấu hình</span>
            </button>
            <button
              type="button"
              onClick={() => onNavigate('reports')}
              className="px-3.5 py-2 rounded-lg text-xs font-semibold bg-sky-600 hover:bg-sky-500 text-white focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-sky-400 transition flex items-center space-x-1.5"
            >
              <span>Soạn Báo cáo AI</span>
              <ArrowRight className="w-3.5 h-3.5" />
            </button>
          </div>
        </div>
      </div>

      {/* Primary KPI Grid */}
      <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-4">
        <div className="bg-slate-900 border border-slate-800 rounded-xl p-5">
          <div className="flex items-center justify-between text-slate-400 mb-2">
            <span className="text-xs font-medium uppercase tracking-wider">Checkpoint hiện tại</span>
            <Activity className="w-4 h-4 text-sky-400" />
          </div>
          <div className="text-2xl font-bold font-mono text-white tracking-tight tabular-nums">
            {metrics.checkpoint || 'Chưa có'}
          </div>
          <div className="text-xs text-slate-400 mt-2 truncate tabular-nums">
            Cập nhật: {metrics.checkpoint_time || 'Chưa ghi nhận'}
          </div>
        </div>

        <div className="bg-slate-900 border border-slate-800 rounded-xl p-5">
          <div className="flex items-center justify-between text-slate-400 mb-2">
            <span className="text-xs font-medium uppercase tracking-wider">Luật cảnh báo</span>
            <Sliders className="w-4 h-4 text-sky-400" />
          </div>
          <div className="text-2xl font-bold text-white tracking-tight flex items-baseline space-x-2 tabular-nums">
            <span>{metrics.enabled_rules ?? 0}</span>
            <span className="text-xs text-slate-400 font-normal">/ {metrics.rules_count ?? 0} đang bật</span>
          </div>
          <div className="flex items-center space-x-3 text-xs text-slate-400 mt-2 tabular-nums">
            <span className="text-rose-400 font-medium">{metrics.critical_rules ?? 0} Nghiêm trọng</span>
            <span>•</span>
            <span className="text-amber-400 font-medium">{metrics.high_rules ?? 0} Cao</span>
          </div>
        </div>

        <div className="bg-slate-900 border border-slate-800 rounded-xl p-5">
          <div className="flex items-center justify-between text-slate-400 mb-2">
            <span className="text-xs font-medium uppercase tracking-wider">Sự cố lưu trữ</span>
            <Database className="w-4 h-4 text-emerald-400" />
          </div>
          <div className="text-2xl font-bold text-white tracking-tight tabular-nums">
            {telemetry?.total_incidents ?? 0}
          </div>
          <div className="text-xs text-slate-400 mt-2 flex items-center space-x-1.5">
            <span className="w-2 h-2 rounded-full bg-emerald-400" />
            <span>{telemetry?.database_status || 'Sẵn sàng'}</span>
          </div>
        </div>

        <div className="bg-slate-900 border border-slate-800 rounded-xl p-5">
          <div className="flex items-center justify-between text-slate-400 mb-2">
            <span className="text-xs font-medium uppercase tracking-wider">Hạ tầng kết nối</span>
            <Radio className="w-4 h-4 text-amber-400" />
          </div>
          <div className="space-y-1.5 mt-1">
            <div className="flex items-center justify-between text-xs">
              <span className="text-slate-400">Nguồn tin:</span>
              <span className="text-emerald-400 font-semibold">{telemetry?.source_status || 'OK'}</span>
            </div>
            <div className="flex items-center justify-between text-xs">
              <span className="text-slate-400">Mô hình AI:</span>
              <span className="text-sky-400 font-semibold">{telemetry?.vendor_status || 'Sẵn sàng'}</span>
            </div>
          </div>
        </div>
      </div>

      {/* Realtime Listener & Quick Triage Radar */}
      <div className="grid grid-cols-1 lg:grid-cols-2 gap-4">
        <section
          aria-label="Trạng thái realtime"
          aria-live="polite"
          className="rounded-xl border border-slate-800 bg-slate-900 p-4 text-sm text-slate-200 space-y-3"
        >
          <div className="flex items-center justify-between">
            <h3 className="font-semibold flex items-center gap-2 text-slate-100">
              <Radio className="w-4 h-4 text-sky-400" />
              Thu thập Realtime theo phiên
            </h3>
            <span className="text-xs font-medium text-slate-400">
              {realtime?.active ? 'Đang chạy' : 'Ngoại tuyến'}
            </span>
          </div>
          {connectionError ? (
            <p role="alert" className="text-amber-400 text-xs">
              Mất kết nối API; trạng thái tiến trình thu thập chưa xác định.
            </p>
          ) : !realtime ? (
            <p className="text-slate-400 text-xs">Đang kiểm tra trạng thái...</p>
          ) : !realtime.active ? (
            <p className="text-slate-400 text-xs">API đang hoạt động • Thu thập realtime theo phiên đang tắt</p>
          ) : (
            <div className="space-y-2">
              {Object.entries(realtime.workers).map(([id, worker]) => (
                <div key={id} className="bg-slate-950/60 border border-slate-800 rounded-lg p-2.5 space-y-1">
                  <div className="flex items-center justify-between gap-2">
                    <span className="font-mono font-semibold text-sky-300 uppercase">{id}</span>
                    <span
                      className={`text-xs px-2 py-0.5 rounded-full border ${
                        worker.status === 'running'
                          ? 'bg-emerald-500/10 text-emerald-300 border-emerald-500/30'
                          : 'bg-amber-500/10 text-amber-300 border-amber-500/30'
                      }`}
                    >
                      {REASON_LABELS[worker.reason] ?? worker.reason}
                    </span>
                  </div>
                  {worker.retry_at && (
                    <span className="text-xs text-slate-400 block tabular-nums">
                      Thử lại lúc: {new Date(worker.retry_at).toLocaleString()}
                    </span>
                  )}
                  {worker.error && <p className="text-amber-300 text-xs break-words">{worker.error}</p>}
                </div>
              ))}
            </div>
          )}
        </section>

        {(() => {
          const activeRadar = profile && realtime?.uncertain_radar ? realtime.uncertain_radar[profile.id] : null;
          const isPeriodic = Boolean(activeRadar?.next_run_at);
          return (
            <section
              aria-label="Tin nghi ngờ cần rà soát"
              className="rounded-xl border border-slate-800 bg-slate-900 p-4 text-sm text-slate-200 space-y-3"
            >
              <div className="flex flex-wrap items-center justify-between gap-2">
                <h3 className="font-semibold flex items-center gap-2 text-slate-100">
                  <Activity className="w-4 h-4 text-amber-400" />
                  Bản tin nghi ngờ cần rà soát
                </h3>
                <div className="flex items-center gap-2">
                  <button
                    type="button"
                    onClick={handleManualRadarScan}
                    disabled={scanningRadar}
                    className="flex items-center gap-1.5 px-2.5 py-1 bg-slate-800 hover:bg-slate-700 disabled:opacity-50 text-slate-200 border border-slate-700 rounded-lg text-xs font-medium focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-sky-500 transition"
                  >
                    <RefreshCw className={`w-3.5 h-3.5 text-sky-400 ${scanningRadar ? 'animate-spin' : ''}`} />
                    {scanningRadar ? 'Đang quét…' : 'Quét lại'}
                  </button>
                  <button
                    type="button"
                    onClick={() => onNavigate('incidents', 'review')}
                    className="flex items-center gap-1 px-2.5 py-1 bg-sky-600 hover:bg-sky-500 text-white rounded-lg text-xs font-semibold focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-sky-400 transition"
                  >
                    <span>Mở hàng đợi</span>
                    <ArrowRight className="w-3.5 h-3.5" />
                  </button>
                </div>
              </div>

              {!activeRadar ? (
                <div className="py-2 text-xs text-slate-400">
                  Bấm &quot;Quét lại&quot; để rà nhanh tin nghi ngờ từ CSDL cục bộ hoặc mở trực tiếp Hàng đợi rà soát.
                </div>
              ) : (
                <div className="space-y-2">
                  <div className="flex items-center justify-between text-xs text-slate-400 tabular-nums">
                    <span>Quét lúc: {activeRadar.last_run_at ? new Date(activeRadar.last_run_at).toLocaleTimeString() : 'N/A'}</span>
                    <span
                      className={`px-2 py-0.5 rounded-full font-semibold ${
                        activeRadar.high_tier_count > 0
                          ? 'bg-rose-500/15 text-rose-300 border border-rose-500/30'
                          : 'bg-emerald-500/10 text-emerald-300 border border-emerald-500/30'
                      }`}
                    >
                      {activeRadar.high_tier_count > 0
                        ? `${activeRadar.high_tier_count} tin mức cao`
                        : isPeriodic
                        ? 'Đã rà xong'
                        : 'Không có tin mức cao'}
                    </span>
                  </div>

                  {activeRadar.candidates.length === 0 ? (
                    <p className="text-xs text-slate-400">Không phát hiện tin nghi ngờ mới trong 72 giờ qua.</p>
                  ) : (
                    <div className="space-y-2 max-h-48 overflow-y-auto pr-1">
                      {activeRadar.candidates.slice(0, 3).map((c) => (
                        <div key={c.message_id} className="p-2.5 bg-slate-950/60 border border-slate-800 rounded-lg text-xs space-y-1.5">
                          <div className="flex items-center justify-between gap-2">
                            <div className="flex items-center gap-1.5 font-mono">
                              <span className="text-sky-300 font-semibold">#{c.message_id}</span>
                              <span
                                className={`px-1.5 py-0.5 rounded text-[10px] font-bold ${
                                  c.tier === 'HIGH'
                                    ? 'bg-rose-500/20 text-rose-300 border border-rose-500/30'
                                    : 'bg-sky-500/20 text-sky-300 border border-sky-500/30'
                                }`}
                              >
                                {c.tier}
                              </span>
                            </div>
                            <button
                              type="button"
                              disabled={promotingId === c.message_id}
                              onClick={() => setConfirmPromoteId(c.message_id)}
                              className="px-2.5 py-1 bg-emerald-600 hover:bg-emerald-500 disabled:opacity-50 text-white rounded text-[11px] font-medium focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-emerald-400 transition"
                            >
                              {promotingId === c.message_id ? 'Đang duyệt…' : 'Duyệt nhanh'}
                            </button>
                          </div>
                          <p className="text-slate-200 line-clamp-2">{c.summary}</p>
                          <div className="flex items-center justify-between text-[11px] text-slate-400">
                            <span className="truncate max-w-[260px]">
                              {c.identifiers.length > 0 ? c.identifiers.join(', ') : c.products.join(', ')}
                            </span>
                            {c.canonical_url && (
                              <a
                                href={c.canonical_url}
                                target="_blank"
                                rel="noopener noreferrer"
                                className="text-sky-400 hover:underline flex items-center gap-1 shrink-0"
                              >
                                Nguồn <ExternalLink className="w-3 h-3" />
                              </a>
                            )}
                          </div>
                        </div>
                      ))}
                    </div>
                  )}
                </div>
              )}
            </section>
          );
        })()}
      </div>

      {/* Last Run Telemetry */}
      {telemetry?.last_run && (
        <section
          aria-label="Lần chạy gần nhất"
          className="rounded-xl border border-slate-800 bg-slate-900 p-4 text-sm text-slate-200 space-y-2"
        >
          <div className="flex flex-wrap items-center justify-between gap-2">
            <h3 className="font-semibold text-slate-100">Phiên phân tích gần nhất</h3>
            <span className="font-mono text-xs text-slate-400 tabular-nums">
              {telemetry.last_run.run_id} • {telemetry.last_run.status} • {telemetry.last_run.started_at}
            </span>
          </div>
          <div className="flex flex-wrap items-center gap-x-6 gap-y-1.5 text-xs font-mono text-slate-300 tabular-nums">
            <div className="whitespace-nowrap">
              Lượt gọi AI: {telemetry.last_run.telemetry?.codex_invocations ?? 0} lần /{' '}
              {telemetry.last_run.telemetry?.analysis_attempts ?? 0} lượt thử
            </div>
            <div className="whitespace-nowrap">Prompt: {formatBytes(telemetry.last_run.telemetry?.prompt_bytes)}</div>
            <div className="whitespace-nowrap">
              Input: {formatBytes(telemetry.last_run.telemetry?.input_bytes)} • Rules:{' '}
              {formatBytes(telemetry.last_run.telemetry?.rules_bytes)} • Schema:{' '}
              {formatBytes(telemetry.last_run.telemetry?.schema_bytes)}
            </div>
            <div className="whitespace-nowrap">
              Output: {formatBytes(telemetry.last_run.telemetry?.bytes_out)} •{' '}
              {((telemetry.last_run.telemetry?.duration_ms ?? 0) / 1000).toFixed(1)}s
            </div>
          </div>
        </section>
      )}

      {/* Per-Profile Cards Grid (single canonical profile directory on Overview) */}
      <div className="space-y-3">
        <div className="flex items-center justify-between">
          <h3 className="text-sm font-bold text-slate-100 uppercase tracking-wider">
            Danh Sách Kênh Giám Sát (Profiles)
          </h3>
          <span className="text-xs text-slate-400 tabular-nums">
            {profiles.length} profile đang hoạt động
          </span>
        </div>

        <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-4">
          {profiles.map((p) => {
            const isSelected = p.id === profile?.id;
            const summary = telemetry?.profiles_summary.find((s) => s.id === p.id);
            return (
              <div
                key={p.id}
                className={`bg-slate-900 border rounded-xl p-5 flex flex-col justify-between transition ${
                  isSelected
                    ? 'border-sky-500/60 bg-sky-950/15'
                    : 'border-slate-800 hover:border-slate-700'
                }`}
              >
                <div className="space-y-3">
                  <div className="flex items-start justify-between gap-2">
                    <div>
                      <span className="font-mono text-xs font-bold uppercase tracking-wider text-sky-400">
                        {p.id}
                      </span>
                      <h4 className="font-bold text-slate-100 text-sm mt-0.5">
                        {p.name}
                      </h4>
                    </div>
                    <span
                      className={`px-2 py-0.5 rounded-full text-[10px] font-semibold uppercase ${
                        isSelected
                          ? 'bg-sky-500/20 text-sky-300 border border-sky-500/30'
                          : 'bg-slate-800 text-slate-300'
                      }`}
                    >
                      {isSelected ? 'Đang chọn' : p.status}
                    </span>
                  </div>

                  <p className="text-xs text-slate-400 line-clamp-2">
                    {p.domain} — {p.description || 'Kênh giám sát độc lập'}
                  </p>

                  <div className="bg-slate-950/70 rounded-lg p-3 text-xs space-y-1.5 font-mono tabular-nums">
                    <div className="flex justify-between text-slate-400">
                      <span>Checkpoint:</span>
                      <span className="text-slate-200 truncate max-w-[140px]">
                        {summary?.checkpoint || p.metrics?.checkpoint || 'Chưa có'}
                      </span>
                    </div>
                    <div className="flex justify-between text-slate-400">
                      <span>Luật an toàn:</span>
                      <span className="text-slate-200">
                        {summary?.enabled_rules ?? p.metrics?.enabled_rules ?? 0} / {summary?.rules_count ?? p.metrics?.rules_count ?? 0}
                      </span>
                    </div>
                  </div>
                </div>

                <div className="mt-4 pt-3 border-t border-slate-800 flex items-center justify-between">
                  <span className="text-xs text-slate-400 font-mono truncate max-w-[150px]">
                    {p.source_channel ? `@${p.source_channel}` : 'Chưa gán nguồn'}
                  </span>
                  <button
                    type="button"
                    onClick={() => onSelectProfile(p.id)}
                    className={`px-3 py-1.5 rounded-lg text-xs font-semibold focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-sky-500 transition flex items-center space-x-1.5 ${
                      isSelected
                        ? 'bg-sky-600 text-white'
                        : 'bg-slate-800 hover:bg-slate-700 text-slate-200 hover:text-white'
                    }`}
                  >
                    <span>{isSelected ? 'Đang kích hoạt' : 'Chọn profile'}</span>
                    <ArrowRight className="w-3.5 h-3.5" />
                  </button>
                </div>
              </div>
            );
          })}
        </div>
      </div>

      <ConfirmModal
        isOpen={confirmPromoteId !== null}
        onClose={() => setConfirmPromoteId(null)}
        onConfirm={() => {
          if (confirmPromoteId !== null) executePromoteCandidate(confirmPromoteId);
        }}
        title="Duyệt bản tin thành sự cố chính thức"
        message={`Xác nhận chuyển bản tin #${confirmPromoteId ?? ''} thành Sự cố (Incident) chính thức?`}
        profileId={profile?.id}
        targetUnit="observations -> incidents"
        confirmText="Duyệt thành sự cố"
        confirmVariant="primary"
        isLoading={promotingId !== null}
      />
    </div>
  );
};
