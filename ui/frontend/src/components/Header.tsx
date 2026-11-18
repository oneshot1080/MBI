import React from 'react';
import { Shield, Activity, RefreshCw, Cpu, Layers, User as UserIcon, LogOut, Menu } from 'lucide-react';
import { Profile } from '../types';
import { useAuth } from '../lib/AuthContext';

interface HeaderProps {
  profiles: Profile[];
  activeProfile: string;
  onSelectProfile: (id: string) => void;
  runningJobsCount: number;
  onOpenJobs: () => void;
  onRefresh: () => void;
  onOpenMobileMenu?: () => void;
  isRefreshing?: boolean;
}

export const Header: React.FC<HeaderProps> = ({
  profiles,
  activeProfile,
  onSelectProfile,
  runningJobsCount,
  onOpenJobs,
  onRefresh,
  onOpenMobileMenu,
  isRefreshing = false,
}) => {
  const { user, logout } = useAuth();

  const getRoleBadge = (role: string) => {
    switch (role) {
      case 'admin':
        return 'bg-sky-500/15 text-sky-300 border-sky-500/30';
      case 'operator':
        return 'bg-emerald-500/10 text-emerald-300 border-emerald-500/30';
      default:
        return 'bg-slate-700/40 text-slate-300 border-slate-600/40';
    }
  };

  return (
    <header className="h-16 border-b border-slate-800 bg-slate-900/90 backdrop-blur px-4 md:px-6 flex items-center justify-between sticky top-0 z-30">
      <div className="flex items-center gap-3">
        {onOpenMobileMenu && (
          <button
            type="button"
            onClick={onOpenMobileMenu}
            aria-label="Mở menu điều hướng"
            className="lg:hidden p-2 rounded-lg bg-slate-800/70 border border-slate-700/70 text-slate-300 hover:text-white hover:bg-slate-800 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-sky-500 transition"
          >
            <Menu className="w-5 h-5" />
          </button>
        )}

        <div className="flex items-center space-x-3">
          <div className="p-2 bg-sky-600 rounded-lg text-white">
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

      <div className="flex items-center space-x-2.5 md:space-x-3">
        {/* Profile Switcher */}
        <div className="flex items-center space-x-2 bg-slate-800/80 border border-slate-700 rounded-lg px-2.5 md:px-3 py-1.5">
          <Layers className="w-4 h-4 text-sky-400 shrink-0" />
          <label htmlFor="mbi-profile-select" className="text-xs text-slate-300 font-medium hidden md:inline">
            Profile:
          </label>
          <select
            id="mbi-profile-select"
            value={activeProfile}
            onChange={(e) => onSelectProfile(e.target.value)}
            className="bg-transparent text-xs md:text-sm font-semibold text-slate-100 focus:outline-none focus-visible:ring-2 focus-visible:ring-sky-500 rounded cursor-pointer pr-1 max-w-[140px] md:max-w-none"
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
            type="button"
            onClick={onOpenJobs}
            className="flex items-center space-x-2 px-3 py-1.5 rounded-lg bg-emerald-500/10 border border-emerald-500/30 text-emerald-300 hover:bg-emerald-500/20 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-emerald-400 transition"
          >
            <Activity className="w-4 h-4 animate-spin" />
            <span className="text-xs font-semibold tabular-nums hidden sm:inline">{runningJobsCount} tác vụ đang chạy</span>
          </button>
        ) : (
          <button
            type="button"
            onClick={onOpenJobs}
            aria-label="Mở lịch sử tác vụ"
            className="flex items-center space-x-1.5 px-2.5 md:px-3 py-1.5 rounded-lg bg-slate-800/70 border border-slate-700 text-slate-300 hover:text-white hover:bg-slate-800 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-sky-500 transition"
          >
            <Cpu className="w-4 h-4" />
            <span className="text-xs font-medium hidden sm:inline">Lịch sử tác vụ</span>
          </button>
        )}

        {/* Global Refresh Button */}
        <button
          type="button"
          onClick={onRefresh}
          disabled={isRefreshing}
          aria-label="Làm mới dữ liệu"
          className="p-2 rounded-lg bg-slate-800/70 border border-slate-700 text-slate-300 hover:text-white hover:bg-slate-800 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-sky-500 transition"
          title="Làm mới dữ liệu"
        >
          <RefreshCw className={`w-4 h-4 ${isRefreshing ? 'animate-spin text-sky-400' : ''}`} />
        </button>

        {/* User Pill & Logout */}
        {user && (
          <div className="flex items-center space-x-2 pl-2 border-l border-slate-800">
            <div className="hidden sm:flex items-center space-x-2 bg-slate-800/60 border border-slate-700/70 rounded-lg px-2.5 py-1.5">
              <div className="w-5 h-5 rounded-full bg-slate-700 flex items-center justify-center text-slate-200">
                <UserIcon className="w-3 h-3" />
              </div>
              <span className="text-xs font-medium text-slate-200">{user.username}</span>
              <span className={`text-[10px] font-bold uppercase px-1.5 py-0.5 rounded border ${getRoleBadge(user.role)}`}>
                {user.role}
              </span>
            </div>
            <button
              type="button"
              onClick={() => logout()}
              aria-label="Đăng xuất"
              className="p-2 rounded-lg bg-slate-800/70 border border-slate-700 text-slate-300 hover:text-rose-300 hover:bg-rose-500/10 hover:border-rose-500/30 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-rose-500 transition"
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
