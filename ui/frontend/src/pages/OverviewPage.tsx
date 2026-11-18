import React, { useEffect, useState } from 'react';
import { api } from '../api';
import {
  Activity,
  CheckCircle,
  AlertTriangle,
  Database,
  Radio,
  Sliders,
  Send,
  ArrowRight,
  ShieldCheck,
  ExternalLink,
  RefreshCw,
} from 'lucide-react';
import { Profile, RealtimeStatus, TelemetryData } from '../types';
import { ActiveTab } from '../components/Sidebar';

interface OverviewPageProps {
  telemetry: TelemetryData | null;
  profile: Profile | null;
  profiles: Profile[];
  onSelectProfile: (id: string) => void;
  onNavigate: (tab: ActiveTab) => void;
  onTriggerQuickOp: (key: string) => void;
}

const REASON_LABELS: Record<string, string> = {
  listening: 'Đang lắng nghe',
  connecting: 'Đang kết nối',
  analysis_failed: 'Phân tích lỗi — đang thử lại có giới hạn',
  catch_up_throttled: 'Đang xử lý tồn đọng theo đợt (throttled)',
  retrying: 'Lỗi nguồn — đang kết nối lại',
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
  onSelectProfile,
  onNavigate,
  onTriggerQuickOp,
}) => {
  const metrics = telemetry?.profile_metrics || {};
  const [realtime, setRealtime] = useState<RealtimeStatus | null>(null);
  const [connectionError, setConnectionError] = useState(false);
  const [promotingId, setPromotingId] = useState<number | null>(null);
  const [promoteMessage, setPromoteMessage] = useState<string | null>(null);
  const [scanningRadar, setScanningRadar] = useState(false);

  const handleManualRadarScan = async () => {
    if (!profile || scanningRadar) return;
    setScanningRadar(true);
    setPromoteMessage(null);
    try {
      const res = await api.triggerUncertainRadarScan(profile.id);
      if (res.radar) {
        setRealtime(prev => prev ? {
          ...prev,
          uncertain_radar: {
            ...prev.uncertain_radar,
            ...res.radar,
          }
        } : prev);
      }
    } catch (err: any) {
      alert(`Lỗi khi quét radar: ${err?.message || err}`);
    } finally {
      setScanningRadar(false);
    }
  };

  const handlePromoteCandidate = async (messageId: number) => {
    if (!profile) return;
    const confirmPromote = window.confirm(`Xác nhận chuyển Observation #${messageId} thành Sự cố (Incident) chính thức?`);
    if (!confirmPromote) return;
    setPromotingId(messageId);
    setPromoteMessage(null);
    try {
      const res = await api.promoteObservation(profile.id, messageId);
      setPromoteMessage(`Đã chuyển #${messageId} thành sự cố ${res.incident_id} thành công!`);
      // Optimistically remove from radar state immediately
      setRealtime(prev => {
        if (!prev || !prev.uncertain_radar || !profile) return prev;
        const profileRadar = prev.uncertain_radar[profile.id];
        if (!profileRadar) return prev;
        const remaining = profileRadar.candidates.filter(c => c.message_id !== messageId);
        const highCount = remaining.filter(c => c.tier === 'HIGH').length;
        return {
          ...prev,
          uncertain_radar: {
            ...prev.uncertain_radar,
            [profile.id]: {
              ...profileRadar,
              candidates_count: remaining.length,
              high_tier_count: highCount,
              candidates: remaining,
            }
          }
        };
      });
      const status = await api.getRealtimeStatus();
      setRealtime(status);
    } catch (err: any) {
      alert(`Lỗi chuyển sự cố: ${err?.message || err}`);
    } finally {
      setPromotingId(null);
    }
  };
  useEffect(() => {
    let alive = true;
    let timer: ReturnType<typeof setTimeout>;
    const poll = async () => {
      try {
        const status = await api.getRealtimeStatus();
        if (alive) { setRealtime(status); setConnectionError(false); }
      } catch { if (alive) setConnectionError(true); }
      if (alive) timer = setTimeout(poll, 5000);
    };
    void poll();
    return () => { alive = false; clearTimeout(timer); };
  }, []);

  return (
    <div className="space-y-6">
      {/* Realtime Listener & Uncertain Radar Row */}
      <div className="grid grid-cols-1 lg:grid-cols-2 gap-4">
        <section aria-label="Trạng thái realtime" aria-live="polite" className="rounded-xl border border-slate-700 bg-slate-900/60 p-4 text-sm text-slate-200 space-y-2">
          <div className="flex items-center justify-between">
            <h2 className="font-semibold flex items-center gap-2">
              <Radio className="w-4 h-4 text-sky-400 animate-pulse" />
              Realtime theo phiên
            </h2>
            <span className="text-xs font-mono text-slate-400">Daemon Active</span>
          </div>
          {connectionError ? <p role="alert" className="text-amber-400">Mất kết nối API; trạng thái worker chưa xác định.</p> :
            !realtime ? <p className="text-slate-400">Đang kiểm tra…</p> : !realtime.active ? <p className="text-slate-400">API đang hoạt động · Realtime tắt</p> :
            Object.entries(realtime.workers).map(([id, worker]) => (
              <div key={id} className="bg-slate-800/60 rounded-lg p-2.5 space-y-1">
                <div className="flex items-center justify-between">
                  <span className="font-mono font-medium text-sky-300">{id}</span>
                  <span className={`text-xs px-2 py-0.5 rounded-full ${worker.status === 'running' ? 'bg-emerald-950 text-emerald-400 border border-emerald-800' : 'bg-amber-950 text-amber-400 border border-amber-800'}`}>
                    {worker.status} · {REASON_LABELS[worker.reason] ?? worker.reason}
                  </span>
                </div>
                {worker.retry_at && <span className="text-xs text-slate-400">Thử lại: {new Date(worker.retry_at).toLocaleString()}</span>}
                {worker.error && <p className="text-amber-300 text-xs break-words">{worker.error}</p>}
              </div>
            ))}
        </section>

        {/* Uncertain Radar Card */}
        {(() => {
          const activeRadar = profile && realtime?.uncertain_radar ? realtime.uncertain_radar[profile.id] : null;
          const isPeriodic = Boolean(activeRadar?.next_run_at);
          return (
            <section aria-label="Radar rà soát tin nghi ngờ" className="rounded-xl border border-slate-700 bg-slate-900/60 p-4 text-sm text-slate-200 space-y-2">
              <div className="flex items-center justify-between">
                <h2 className="font-semibold flex items-center gap-2">
                  <Activity className="w-4 h-4 text-amber-400" />
                  Uncertain Radar {isPeriodic ? '(Tự động định kỳ)' : '— Thủ công (On-Demand)'}
                </h2>
                <div className="flex items-center gap-2">
                  <button
                    onClick={handleManualRadarScan}
                    disabled={scanningRadar}
                    title="Quét ngay các tin nghi ngờ (Uncertain) từ CSDL local (0% tốn mạng)"
                    className="flex items-center gap-1.5 px-2.5 py-1 bg-slate-800 hover:bg-slate-700 disabled:opacity-50 text-slate-200 border border-slate-600 rounded text-xs font-medium transition-colors cursor-pointer"
                  >
                    <RefreshCw className={`w-3.5 h-3.5 text-sky-400 ${scanningRadar ? 'animate-spin' : ''}`} />
                    {scanningRadar ? 'Đang quét…' : 'Quét thủ công'}
                  </button>
                  {activeRadar && (
                    <span className={`text-xs px-2 py-0.5 rounded-full font-mono ${
                      activeRadar.high_tier_count > 0
                        ? 'bg-red-950 text-red-300 border border-red-700 animate-pulse'
                        : 'bg-emerald-950 text-emerald-400 border border-emerald-800'
                    }`}>
                      {activeRadar.high_tier_count > 0 ? `${activeRadar.high_tier_count} tin HIGH cần duyệt` : 'Không có tin sót'}
                    </span>
                  )}
                </div>
              </div>
              {!activeRadar ? (
                <div className="py-2 text-xs text-slate-400">
                  Chế độ thủ công đang bật (0% dung lượng mạng). Bấm &quot;Quét thủ công&quot; ở trên để rà soát tin nghi ngờ từ CSDL local.
                </div>
              ) : (
                <div className="space-y-2">
                  <div className="flex items-center justify-between text-xs text-slate-400">
                    <span>Quét gần nhất: {activeRadar.last_run_at ? new Date(activeRadar.last_run_at).toLocaleTimeString() : 'N/A'}</span>
                    <span>
                      {isPeriodic
                        ? `Lần tới: ${new Date(activeRadar.next_run_at!).toLocaleTimeString()}`
                        : 'Chế độ: Thủ công (0% mạng)'}
                    </span>
                  </div>
                  {promoteMessage && (
                    <div className="p-2 bg-emerald-950/80 border border-emerald-700 rounded text-xs text-emerald-300">
                      {promoteMessage}
                    </div>
                  )}
                  {activeRadar.candidates.length === 0 ? (
                    <p className="text-xs text-slate-400 italic">Không phát hiện tin nghi ngờ chứa định danh an ninh nào trong 72 giờ qua.</p>
                  ) : (
                    <div className="space-y-2 max-h-48 overflow-y-auto pr-1">
                      {activeRadar.candidates.slice(0, 3).map((c) => (
                        <div key={c.message_id} className="p-2 bg-slate-800/80 border border-slate-700 rounded text-xs space-y-1">
                          <div className="flex items-center justify-between gap-2">
                            <div className="flex items-center gap-1.5 font-mono">
                              <span className="text-sky-300 font-semibold">#{c.message_id}</span>
                              <span className={`px-1.5 py-0.2 rounded text-[10px] font-bold ${
                                c.tier === 'HIGH' ? 'bg-red-900/80 text-red-200 border border-red-600' : 'bg-sky-900/80 text-sky-200'
                              }`}>
                                {c.tier}
                              </span>
                            </div>
                            <button
                              disabled={promotingId === c.message_id}
                              onClick={() => handlePromoteCandidate(c.message_id)}
                              className="px-2 py-0.5 bg-emerald-700 hover:bg-emerald-600 disabled:opacity-50 text-white rounded text-[11px] font-medium transition-colors cursor-pointer"
                            >
                              {promotingId === c.message_id ? 'Đang duyệt…' : 'Duyệt thành Incident'}
                            </button>
                          </div>
                          <p className="text-slate-300 line-clamp-2">{c.summary}</p>
                          <div className="flex items-center justify-between text-[11px] text-slate-400">
                            <span>{c.identifiers.length > 0 ? c.identifiers.join(', ') : c.products.join(', ')}</span>
                            {c.canonical_url && (
                              <a href={c.canonical_url} target="_blank" rel="noopener noreferrer" className="text-sky-400 hover:underline flex items-center gap-1">
                                Xem nguồn <ExternalLink className="w-3 h-3" />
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
      {telemetry?.last_run && (
        <section aria-label="Telemetry lần chạy gần nhất" className="rounded-xl border border-slate-700 p-4 text-sm text-slate-200 space-y-2">
          <h2 className="font-semibold">Lần chạy gần nhất</h2>
          <p className="font-mono text-xs text-slate-400">
            {telemetry.last_run.run_id} · {telemetry.last_run.status} · {telemetry.last_run.started_at}
          </p>
          <div className="flex flex-wrap items-center gap-x-6 gap-y-1.5 text-xs font-mono text-slate-300">
            <div className="whitespace-nowrap">
              Lượt gọi AI: {telemetry.last_run.telemetry?.codex_invocations ?? 0} lần
              {' / '}{telemetry.last_run.telemetry?.analysis_attempts ?? 0} attempt
            </div>
            <div className="whitespace-nowrap">Prompt: {formatBytes(telemetry.last_run.telemetry?.prompt_bytes)}</div>
            <div className="whitespace-nowrap">
              Input: {formatBytes(telemetry.last_run.telemetry?.input_bytes)}{' · '}
              Rules: {formatBytes(telemetry.last_run.telemetry?.rules_bytes)}{' · '}
              Schema: {formatBytes(telemetry.last_run.telemetry?.schema_bytes)}
            </div>
            <div className="whitespace-nowrap">
              Output: {formatBytes(telemetry.last_run.telemetry?.bytes_out)}{' · '}
              {((telemetry.last_run.telemetry?.duration_ms ?? 0) / 1000).toFixed(1)}s
            </div>
          </div>
        </section>
      )}
      {/* Top Banner */}
      <div className="bg-gradient-to-r from-slate-900 via-slate-900 to-sky-950/40 border border-slate-800 rounded-xl p-6 shadow-xl relative overflow-hidden">
        <div className="relative z-10 flex flex-col md:flex-row md:items-center justify-between gap-4">
          <div>
            <div className="flex items-center space-x-2">
              <h2 className="text-xl font-bold text-white tracking-wide">
                Bảng Giám Sát Đa Kênh MBI
              </h2>
              <span className="px-2 py-0.5 rounded text-xs font-semibold uppercase bg-sky-500/20 text-sky-400 border border-sky-500/30">
                {profile?.id.toUpperCase() || 'MTI'} Profile
              </span>
            </div>
            <p className="text-sm text-slate-400 mt-1 max-w-2xl">
              Hệ thống thu thập, trích xuất và cảnh báo tình báo an ninh đa kênh. Đang giám sát kênh{' '}
              <strong className="text-slate-200">{metrics.effective_source_channel || profile?.source_channel || 'N/A'}</strong>, chuyển tiếp tới{' '}
              <strong className="text-slate-200">{metrics.effective_destination_chat || profile?.destination_chat || 'N/A'}</strong>.
            </p>
          </div>

          <div className="flex flex-wrap items-center gap-2">
            <button
              onClick={() => onTriggerQuickOp('status')}
              className="px-3.5 py-2 rounded-lg text-xs font-semibold bg-slate-800 hover:bg-slate-700 text-slate-200 border border-slate-700 transition shadow-sm flex items-center space-x-1.5"
            >
              <Activity className="w-3.5 h-3.5 text-sky-400" />
              <span>Kiểm tra Status</span>
            </button>
            <button
              onClick={() => onTriggerQuickOp('validate')}
              className="px-3.5 py-2 rounded-lg text-xs font-semibold bg-slate-800 hover:bg-slate-700 text-slate-200 border border-slate-700 transition shadow-sm flex items-center space-x-1.5"
            >
              <ShieldCheck className="w-3.5 h-3.5 text-emerald-400" />
              <span>Validate Config</span>
            </button>
            <button
              onClick={() => onNavigate('reports')}
              className="px-3.5 py-2 rounded-lg text-xs font-semibold bg-sky-600 hover:bg-sky-500 text-white transition shadow-md shadow-sky-600/20 flex items-center space-x-1.5"
            >
              <span>Soạn Báo Cáo AI</span>
              <ArrowRight className="w-3.5 h-3.5" />
            </button>
          </div>
        </div>
      </div>

      {/* Metric Cards Grid */}
      <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-4">
        {/* Checkpoint */}
        <div className="bg-slate-900/70 border border-slate-800 rounded-xl p-5 shadow-sm hover:border-slate-700 transition">
          <div className="flex items-center justify-between text-slate-400 mb-2">
            <span className="text-xs font-medium uppercase tracking-wider">Checkpoint Hiện Tại</span>
            <Activity className="w-4 h-4 text-sky-400" />
          </div>
          <div className="text-2xl font-bold font-mono text-white tracking-tight">
            {metrics.checkpoint || 'Chưa có'}
          </div>
          <div className="text-xs text-slate-400 mt-2 truncate">
            Cập nhật: {metrics.checkpoint_time || 'Chưa ghi nhận'}
          </div>
        </div>

        {/* Security Rules */}
        <div className="bg-slate-900/70 border border-slate-800 rounded-xl p-5 shadow-sm hover:border-slate-700 transition">
          <div className="flex items-center justify-between text-slate-400 mb-2">
            <span className="text-xs font-medium uppercase tracking-wider">Luật Cảnh Báo</span>
            <Sliders className="w-4 h-4 text-indigo-400" />
          </div>
          <div className="text-2xl font-bold text-white tracking-tight flex items-baseline space-x-2">
            <span>{metrics.enabled_rules ?? 0}</span>
            <span className="text-xs text-slate-400 font-normal">/ {metrics.rules_count ?? 0} active</span>
          </div>
          <div className="flex items-center space-x-3 text-xs text-slate-400 mt-2">
            <span className="text-rose-400 font-medium">{metrics.critical_rules ?? 0} Critical</span>
            <span>•</span>
            <span className="text-amber-400 font-medium">{metrics.high_rules ?? 0} High</span>
          </div>
        </div>

        {/* Incidents Stored */}
        <div className="bg-slate-900/70 border border-slate-800 rounded-xl p-5 shadow-sm hover:border-slate-700 transition">
          <div className="flex items-center justify-between text-slate-400 mb-2">
            <span className="text-xs font-medium uppercase tracking-wider">Sự Kiện Lưu Trữ</span>
            <Database className="w-4 h-4 text-emerald-400" />
          </div>
          <div className="text-2xl font-bold text-white tracking-tight">
            {telemetry?.total_incidents ?? 0}
          </div>
          <div className="text-xs text-slate-400 mt-2 flex items-center space-x-1.5">
            <span className="w-2 h-2 rounded-full bg-emerald-400" />
            <span className="capitalize">{telemetry?.database_status || 'Sẵn sàng'}</span>
          </div>
        </div>

        {/* Channel & Vendor Status */}
        <div className="bg-slate-900/70 border border-slate-800 rounded-xl p-5 shadow-sm hover:border-slate-700 transition">
          <div className="flex items-center justify-between text-slate-400 mb-2">
            <span className="text-xs font-medium uppercase tracking-wider">Hạ Tầng Kết Nối</span>
            <Radio className="w-4 h-4 text-amber-400" />
          </div>
          <div className="space-y-1.5 mt-1">
            <div className="flex items-center justify-between text-xs">
              <span className="text-slate-400">Telegram:</span>
              <span className="text-emerald-400 font-semibold">{telemetry?.source_status || 'OK'}</span>
            </div>
            <div className="flex items-center justify-between text-xs">
              <span className="text-slate-400">LLM Provider:</span>
              <span className="text-sky-400 font-semibold">{telemetry?.vendor_status || 'Ready'}</span>
            </div>
          </div>
        </div>
      </div>

      {/* Per-Profile Cards Grid */}
      <div className="space-y-3">
        <div className="flex items-center justify-between">
          <h3 className="text-sm font-bold text-slate-100 uppercase tracking-wider">
            Các Kênh Giám Sát (Profiles)
          </h3>
          <span className="text-xs text-slate-400">
            {profiles.length} profile được nạp
          </span>
        </div>

        <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-4">
          {profiles.map((p) => {
            const isSelected = p.id === profile?.id;
            const summary = telemetry?.profiles_summary.find((s) => s.id === p.id);
            return (
              <div
                key={p.id}
                className={`bg-slate-900/70 border rounded-xl p-5 flex flex-col justify-between transition shadow-sm ${
                  isSelected
                    ? 'border-sky-500/60 bg-sky-950/20 shadow-sky-500/5'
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
                          ? 'bg-sky-500/20 text-sky-400 border border-sky-500/30'
                          : 'bg-slate-800 text-slate-400'
                      }`}
                    >
                      {isSelected ? 'Đang chọn' : p.status}
                    </span>
                  </div>

                  <p className="text-xs text-slate-400 line-clamp-2">
                    {p.domain} — {p.description || 'Kênh giám sát độc lập'}
                  </p>

                  <div className="bg-slate-950/60 rounded-lg p-3 text-xs space-y-1.5 font-mono">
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

                <div className="mt-4 pt-3 border-t border-slate-800/80 flex items-center justify-between">
                  <span className="text-[11px] text-slate-400 font-mono">
                    {p.source_channel ? `@${p.source_channel}` : 'No source'}
                  </span>
                  <button
                    onClick={() => onSelectProfile(p.id)}
                    className={`px-3 py-1.5 rounded-lg text-xs font-semibold transition flex items-center space-x-1.5 ${
                      isSelected
                        ? 'bg-sky-500 text-white shadow-sm'
                        : 'bg-slate-800 hover:bg-slate-700 text-slate-300 hover:text-white'
                    }`}
                  >
                    <span>{isSelected ? 'Đang kích hoạt' : 'Chọn quản lý'}</span>
                    <ArrowRight className="w-3.5 h-3.5" />
                  </button>
                </div>
              </div>
            );
          })}
        </div>
      </div>

      {/* Profiles Directory Table */}
      <div className="bg-slate-900/70 border border-slate-800 rounded-xl overflow-hidden shadow-sm">
        <div className="p-4 border-b border-slate-800 flex items-center justify-between">
          <div>
            <h3 className="text-sm font-bold text-slate-100 uppercase tracking-wider">
              Bảng Tổng Hợp Kênh Giám Sát (Directory)
            </h3>
            <p className="text-xs text-slate-400 mt-0.5">
              Các kênh được phân tách dữ liệu độc lập với ruleset và cấu hình riêng biệt.
            </p>
          </div>
        </div>

        <div className="overflow-x-auto">
          <table className="w-full text-left text-sm">
            <thead className="bg-slate-950/60 text-xs uppercase text-slate-400 border-b border-slate-800 font-semibold">
              <tr>
                <th className="px-6 py-3">Profile ID</th>
                <th className="px-6 py-3">Tên Kênh</th>
                <th className="px-6 py-3">Lĩnh Vực Giám Sát</th>
                <th className="px-6 py-3">Checkpoint</th>
                <th className="px-6 py-3">Số Luật</th>
                <th className="px-6 py-3">Thao tác</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-800/60 font-mono text-xs">
              {telemetry?.profiles_summary.map((p) => (
                <tr
                  key={p.id}
                  onClick={() => onSelectProfile(p.id)}
                  className={`hover:bg-slate-800/40 cursor-pointer transition ${
                    p.id === profile?.id ? 'bg-sky-500/10' : ''
                  }`}
                >
                  <td className="px-6 py-4 font-bold text-sky-400 uppercase tracking-wider">
                    {p.id}
                  </td>
                  <td className="px-6 py-4 font-sans font-medium text-slate-200">
                    {p.name}
                  </td>
                  <td className="px-6 py-4 font-sans text-slate-400">
                    {p.domain}
                  </td>
                  <td className="px-6 py-4 text-slate-300">
                    {p.checkpoint || 'Chưa có'}
                  </td>
                  <td className="px-6 py-4 text-slate-300">
                    {p.rules_count ?? 0} quy tắc ({p.enabled_rules ?? 0} bật)
                  </td>
                  <td className="px-6 py-4 font-sans">
                    <button
                      onClick={(e) => {
                        e.stopPropagation();
                        onSelectProfile(p.id);
                      }}
                      className="px-2.5 py-1 rounded text-xs font-semibold bg-slate-800 hover:bg-sky-600 text-slate-300 hover:text-white transition"
                    >
                      {p.id === profile?.id ? 'Đang chọn' : 'Chọn'}
                    </button>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </div>
    </div>
  );
};
