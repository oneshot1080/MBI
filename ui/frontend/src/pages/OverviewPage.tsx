import React from 'react';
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
} from 'lucide-react';
import { Profile, TelemetryData } from '../types';
import { ActiveTab } from '../components/Sidebar';

interface OverviewPageProps {
  telemetry: TelemetryData | null;
  profile: Profile | null;
  onNavigate: (tab: ActiveTab) => void;
  onTriggerQuickOp: (key: string) => void;
}

export const OverviewPage: React.FC<OverviewPageProps> = ({
  telemetry,
  profile,
  onNavigate,
  onTriggerQuickOp,
}) => {
  const metrics = telemetry?.profile_metrics || {};

  return (
    <div className="space-y-6">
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

      {/* Profiles Directory Table */}
      <div className="bg-slate-900/70 border border-slate-800 rounded-xl overflow-hidden shadow-sm">
        <div className="p-4 border-b border-slate-800 flex items-center justify-between">
          <div>
            <h3 className="text-sm font-bold text-slate-100 uppercase tracking-wider">
              Danh Sách Kênh Giám Sát (Channel Profiles)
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
                <th className="px-6 py-3">Trạng Thái</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-800/60 font-mono text-xs">
              {telemetry?.profiles_summary.map((p) => (
                <tr
                  key={p.id}
                  className={`hover:bg-slate-800/30 transition ${
                    p.id === profile?.id ? 'bg-sky-500/5' : ''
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
                    <span
                      className={`inline-flex items-center px-2 py-0.5 rounded-full text-[11px] font-semibold ${
                        p.status === 'active'
                          ? 'bg-emerald-500/10 text-emerald-400 border border-emerald-500/20'
                          : 'bg-slate-700/30 text-slate-400'
                      }`}
                    >
                      {p.status}
                    </span>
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
