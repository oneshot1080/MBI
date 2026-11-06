import React from 'react';
import { Shield, Activity, RefreshCw, Cpu, Layers, User as UserIcon, LogOut } from 'lucide-react';
import { Profile } from '../types';
import { useAuth } from '../lib/AuthContext';

interface HeaderProps {
  profiles: Profile[];
  activeProfile: string;
  onSelectProfile: (id: string) => void;
  runningJobsCount: number;
  onOpenJobs: () => void;
  onRefresh: () => void;
  isRefreshing?: boolean;
}

export const Header: React.FC<HeaderProps> = ({
  profiles,
  activeProfile,
  onSelectProfile,
  runningJobsCount,
  onOpenJobs,
  onRefresh,
  isRefreshing = false,
}) => {
  const { user, logout } = useAuth();

  const getRoleBadge = (role: string) => {
    switch (role) {
      case 'admin':
        return 'bg-purple-500/10 text-purple-400 border-purple-500/30';
      case 'operator':
        return 'bg-sky-500/10 text-sky-400 border-sky-500/30';
      default:
        return 'bg-slate-500/10 text-slate-400 border-slate-500/30';
    }
  };

  return (
    <header className="h-16 border-b border-slate-800 bg-slate-900/80 backdrop-blur px-6 flex items-center justify-between sticky top-0 z-30">
      <div className="flex items-center space-x-4">
        <div className="flex items-center space-x-3">
          <div className="p-2 bg-gradient-to-tr from-sky-600 to-indigo-600 rounded-lg shadow-lg shadow-sky-500/20 text-white">
            <Shield className="w-5 h-5" />
          </div>
          <div>
            <div className="flex items-center space-x-2">
              <span className="font-bold text-lg tracking-wide text-white">MBI</span>
              <span className="text-xs px-2 py-0.5 rounded-full font-semibold uppercase tracking-wider bg-sky-500/10 text-sky-400 border border-sky-500/20">
                v1.0.0
              </span>
            </div>
            <p className="text-xs text-slate-400 hidden sm:block">Multi-Channel Intelligence Platform</p>
          </div>
        </div>
      </div>

      <div className="flex items-center space-x-3">
        {/* Profile Switcher */}
        <div className="flex items-center space-x-2 bg-slate-800/80 border border-slate-700/80 rounded-lg px-3 py-1.5 shadow-sm">
          <Layers className="w-4 h-4 text-sky-400" />
          <span className="text-xs text-slate-400 font-medium hidden md:inline">Kênh giám sát:</span>
          <select
            value={activeProfile}
            onChange={(e) => onSelectProfile(e.target.value)}
            className="bg-transparent text-sm font-semibold text-slate-200 focus:outline-none cursor-pointer pr-2"
          >
            {profiles.map((p) => (
              <option key={p.id} value={p.id} className="bg-slate-900 text-slate-200">
                {p.name} ({p.id.toUpperCase()})
              </option>
            ))}
          </select>
        </div>

        {/* Running Jobs Pill */}
        {runningJobsCount > 0 ? (
          <button
            onClick={onOpenJobs}
            className="flex items-center space-x-2 px-3 py-1.5 rounded-lg bg-emerald-500/10 border border-emerald-500/30 text-emerald-400 hover:bg-emerald-500/20 transition animate-pulse"
          >
            <Activity className="w-4 h-4 animate-spin" />
            <span className="text-xs font-semibold">{runningJobsCount} tác vụ đang chạy</span>
          </button>
        ) : (
          <button
            onClick={onOpenJobs}
            className="flex items-center space-x-1.5 px-3 py-1.5 rounded-lg bg-slate-800/60 border border-slate-700/60 text-slate-400 hover:text-slate-200 hover:bg-slate-800 transition"
          >
            <Cpu className="w-4 h-4" />
            <span className="text-xs font-medium">Lịch sử tác vụ</span>
          </button>
        )}

        {/* Global Refresh Button */}
        <button
          onClick={onRefresh}
          disabled={isRefreshing}
          className="p-2 rounded-lg bg-slate-800/60 border border-slate-700/60 text-slate-400 hover:text-slate-200 hover:bg-slate-800 transition"
          title="Làm mới dữ liệu"
        >
          <RefreshCw className={`w-4 h-4 ${isRefreshing ? 'animate-spin text-sky-400' : ''}`} />
        </button>

        {/* User Pill & Logout */}
        {user && (
          <div className="flex items-center space-x-2 pl-2 border-l border-slate-800">
            <div className="flex items-center space-x-2 bg-slate-800/60 border border-slate-700/60 rounded-lg px-2.5 py-1.5">
              <div className="w-6 h-6 rounded-full bg-slate-700 flex items-center justify-center text-slate-300">
                <UserIcon className="w-3.5 h-3.5" />
              </div>
              <span className="text-xs font-medium text-slate-200">{user.username}</span>
              <span className={`text-[10px] font-bold uppercase px-1.5 py-0.5 rounded border ${getRoleBadge(user.role)}`}>
                {user.role}
              </span>
            </div>
            <button
              onClick={() => logout()}
              className="p-2 rounded-lg bg-slate-800/60 border border-slate-700/60 text-slate-400 hover:text-rose-400 hover:bg-rose-500/10 hover:border-rose-500/30 transition"
              title="Đăng xuất"
            >
              <LogOut className="w-4 h-4" />
            </button>
          </div>
        )}
      </div>
    </header>
  );
};
