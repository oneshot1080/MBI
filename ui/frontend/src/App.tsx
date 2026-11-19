import { AuthProvider, useAuth } from './lib/AuthContext';
import { ToastProvider, useToast } from './lib/ToastContext';
import { LoginPage } from './pages/LoginPage';
import { AlertCircle, Loader2, RefreshCw } from 'lucide-react';
import React, { useEffect, useState, useCallback, useRef } from 'react';
import { Header } from './components/Header';
import { Sidebar, ActiveTab } from './components/Sidebar';
import { JobModal } from './components/JobModal';
import { ConfirmModal } from './components/ConfirmModal';
import { OverviewPage } from './pages/OverviewPage';
import { OperationsPage } from './pages/OperationsPage';
import { SentMessagesPage } from './pages/SentMessagesPage';
import { IncidentsPage } from './pages/IncidentsPage';
import { ReviewPage } from './pages/ReviewPage';
import { RulesPage } from './pages/RulesPage';
import { ReportGeneratorPage } from './pages/ReportGeneratorPage';
import { ConfigPage } from './pages/ConfigPage';
import { DocsPage } from './pages/DocsPage';
import { UsersAdminPage } from './pages/UsersAdminPage';
import { ProfilesPage } from './pages/ProfilesPage';
import {
  IncidentPage,
  IncidentQuery,
  JobRecord,
  OperationSpec,
  Profile,
  RulesData,
  ScheduledOperation,
  TelemetryData,
} from './types';
import { api } from './api';

const VALID_TABS: readonly ActiveTab[] = [
  'overview',
  'operations',
  'sent-messages',
  'incidents',
  'review',
  'rules',
  'reports',
  'config',
  'profiles',
  'docs',
  'users',
];

function readUrlNavigation(): { tab: ActiveTab; profile: string } {
  const params = new URLSearchParams(window.location.search);
  const rawTab = params.get('tab') as ActiveTab | null;
  let tab: ActiveTab = rawTab && VALID_TABS.includes(rawTab) ? rawTab : 'overview';
  // Backwards compatibility for legacy ?tab=incidents&view=review bookmarks
  if (tab === 'incidents' && params.get('view') === 'review') {
    tab = 'review';
  }
  const profile = params.get('profile')?.trim() || 'mti';
  return { tab, profile };
}

const DashboardApp: React.FC = () => {
  const { user } = useAuth();
  const toast = useToast();
  const initialNav = useRef(readUrlNavigation()).current;

  const [activeTab, setActiveTab] = useState<ActiveTab>(initialNav.tab);
  const [profiles, setProfiles] = useState<Profile[]>([]);
  const [activeProfile, setActiveProfile] = useState<string>(initialNav.profile);
  const [telemetry, setTelemetry] = useState<TelemetryData | null>(null);
  const [specs, setSpecs] = useState<OperationSpec[]>([]);
  const [jobs, setJobs] = useState<JobRecord[]>([]);
  const [scheduledOperations, setScheduledOperations] = useState<ScheduledOperation[]>([]);
  const [incidentPage, setIncidentPage] = useState<IncidentPage>({ incidents: [], total: 0, next_cursor: null });
  const [rulesData, setRulesData] = useState<RulesData | null>(null);
  const [reviewQueueCount, setReviewQueueCount] = useState<number>(0);

  const [isRefreshing, setIsRefreshing] = useState(false);
  const [isInitialLoading, setIsInitialLoading] = useState(true);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [isMobileSidebarOpen, setIsMobileSidebarOpen] = useState(false);
  const [activeJobIdModal, setActiveJobIdModal] = useState<string | null>(null);
  const [isJobModalOpen, setIsJobModalOpen] = useState(false);

  // Unsaved-changes guard shared across editors
  const [dirtyReason, setDirtyReason] = useState<string | null>(null);
  const [pendingNavAction, setPendingNavAction] = useState<{
    label: string;
    apply: () => void;
  } | null>(null);

  const handleDirtyChange = useCallback((isDirty: boolean, label?: string) => {
    setDirtyReason(isDirty ? label || 'nội dung đang chỉnh sửa' : null);
  }, []);

  useEffect(() => {
    if (!dirtyReason) return;
    const onBeforeUnload = (e: BeforeUnloadEvent) => {
      e.preventDefault();
      e.returnValue = '';
    };
    window.addEventListener('beforeunload', onBeforeUnload);
    return () => window.removeEventListener('beforeunload', onBeforeUnload);
  }, [dirtyReason]);

  // Keep URL synchronized with current tab/profile
  useEffect(() => {
    const params = new URLSearchParams(window.location.search);
    params.set('tab', activeTab);
    params.set('profile', activeProfile);
    params.delete('view');
    const nextUrl = `${window.location.pathname}?${params.toString()}`;
    window.history.replaceState(null, '', nextUrl);
  }, [activeTab, activeProfile]);

  const guardedNavigate = useCallback(
    (label: string, action: () => void) => {
      if (dirtyReason) {
        setPendingNavAction({ label, apply: action });
      } else {
        action();
      }
    },
    [dirtyReason]
  );

  const handleSelectTab = useCallback(
    (tab: ActiveTab) => {
      if (tab === activeTab) return;
      guardedNavigate(`chuyển sang mục "${tab}"`, () => {
        setDirtyReason(null);
        setActiveTab(tab);
      });
    },
    [activeTab, guardedNavigate]
  );

  const handleSelectProfile = useCallback(
    (profileId: string) => {
      if (profileId === activeProfile) return;
      guardedNavigate(`chuyển sang profile "${profileId.toUpperCase()}"`, () => {
        setDirtyReason(null);
        setActiveProfile(profileId);
      });
    },
    [activeProfile, guardedNavigate]
  );

  // Load basic system data
  const loadInitialData = useCallback(async () => {
    try {
      setIsRefreshing(true);
      setLoadError(null);
      const [profilesList, opSpecs, telemetryData, recentJobs, scheduled] = await Promise.all([
        api.getProfiles(),
        api.getOperationSpecs(),
        api.getTelemetry(activeProfile),
        api.getJobs(activeProfile, 100),
        api.getScheduledOperations(activeProfile),
      ]);
      setProfiles(profilesList);
      setSpecs(opSpecs);
      setTelemetry(telemetryData);
      setJobs(recentJobs);
      setScheduledOperations(scheduled);
    } catch (err: any) {
      const msg = err?.message || 'Không thể tải dữ liệu hệ thống MBI.';
      setLoadError(msg);
      toast.error(msg, 'Lỗi kết nối dữ liệu');
    } finally {
      setIsRefreshing(false);
      setIsInitialLoading(false);
    }
  }, [activeProfile, toast]);

  // Load profile specific data (incidents, rules, review queue count)
  const loadProfileSpecificData = useCallback(async () => {
    try {
      const [incCards, rData, telData, profJobs, scheduled, rq] = await Promise.all([
        api.getIncidents(activeProfile),
        api.getRules(activeProfile).catch(() => null),
        api.getTelemetry(activeProfile),
        api.getJobs(activeProfile, 100),
        api.getScheduledOperations(activeProfile),
        api.incidentWorkflow<{ total: number }>(activeProfile, 'review?limit=1').catch(() => ({ total: 0 })),
      ]);
      setIncidentPage(incCards);
      setRulesData(rData);
      setTelemetry(telData);
      setJobs(profJobs);
      setScheduledOperations(scheduled);
      setReviewQueueCount(Number((rq as any)?.total || 0));
    } catch (err: any) {
      const msg = err?.message || 'Không thể tải dữ liệu cho profile hiện tại.';
      setLoadError(msg);
    }
  }, [activeProfile]);

  useEffect(() => {
    loadInitialData();
  }, [loadInitialData]);

  useEffect(() => {
    loadProfileSpecificData();
  }, [loadProfileSpecificData]);

  // Periodic polling for running jobs without resetting timer on every tick
  const hasRunningJobs = jobs.some((j) => j.status === 'running' || j.status === 'pending');
  useEffect(() => {
    if (!hasRunningJobs) return;
    const interval = window.setInterval(async () => {
      try {
        const updatedJobs = await api.getJobs(activeProfile, 100);
        setJobs(updatedJobs);
      } catch {
        // ignore transient poll errors
      }
    }, 2500);

    return () => window.clearInterval(interval);
  }, [hasRunningJobs, activeProfile]);

  const handleRunOperation = async (key: string, confirmed: boolean) => {
    const job = await api.runOperation(key, activeProfile, confirmed);
    setActiveJobIdModal(job.id);
    setIsJobModalOpen(true);
    const updated = await api.getJobs(activeProfile, 100);
    setJobs(updated);
  };

  const [isIncidentsLoading, setIsIncidentsLoading] = useState(false);

  const handleLoadIncidents = async (query: IncidentQuery) => {
    setIsIncidentsLoading(true);
    try {
      setIncidentPage(await api.getIncidents(activeProfile, query));
    } catch (err: any) {
      toast.error(err?.message || 'Không thể tải danh sách sự cố.');
    } finally {
      setIsIncidentsLoading(false);
    }
  };

  const currentProfileObj = profiles.find((p) => p.id === activeProfile) || null;
  const runningJobsCount = jobs.filter(
    (j) => j.status === 'running' || j.status === 'pending'
  ).length;

  return (
    <div className="min-h-screen bg-slate-950 text-slate-100 flex flex-col font-sans selection:bg-sky-600/30 selection:text-sky-100">
      <Header
        profiles={profiles}
        activeProfile={activeProfile}
        onSelectProfile={handleSelectProfile}
        runningJobsCount={runningJobsCount}
        onOpenJobs={() => setIsJobModalOpen(true)}
        onRefresh={() => {
          loadInitialData();
          loadProfileSpecificData();
        }}
        onOpenMobileMenu={() => setIsMobileSidebarOpen(true)}
        isRefreshing={isRefreshing}
      />

      <div className="flex-1 flex overflow-hidden">
        <Sidebar
          activeTab={activeTab}
          onSelectTab={(tab) => handleSelectTab(tab)}
          unreadIncidentsCount={incidentPage.total}
          reviewQueueCount={reviewQueueCount}
          isMobileOpen={isMobileSidebarOpen}
          onCloseMobile={() => setIsMobileSidebarOpen(false)}
        />

        <main className="flex-1 p-4 sm:p-6 md:p-8 overflow-y-auto max-h-[calc(100vh-4rem)]">
          {loadError && (
            <div
              role="alert"
              className="mb-6 p-4 bg-rose-500/10 border border-rose-500/30 rounded-xl flex flex-wrap items-center justify-between gap-3 text-rose-200 text-sm"
            >
              <div className="flex items-center gap-2.5">
                <AlertCircle className="w-5 h-5 text-rose-400 shrink-0" />
                <span>{loadError}</span>
              </div>
              <button
                type="button"
                onClick={() => {
                  loadInitialData();
                  loadProfileSpecificData();
                }}
                className="px-3 py-1.5 rounded-lg bg-rose-600 hover:bg-rose-500 text-white text-xs font-semibold flex items-center gap-1.5 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-rose-400 transition"
              >
                <RefreshCw className="w-3.5 h-3.5" />
                <span>Thử lại</span>
              </button>
            </div>
          )}

          {activeTab === 'overview' && (
            <OverviewPage
              telemetry={telemetry}
              profile={currentProfileObj}
              profiles={profiles}
              isLoading={isInitialLoading && !telemetry}
              onSelectProfile={handleSelectProfile}
              onNavigate={(tab) => handleSelectTab(tab)}
              onTriggerQuickOp={(key) => handleRunOperation(key, false)}
            />
          )}

          {activeTab === 'operations' && (
            <OperationsPage
              specs={specs}
              jobs={jobs}
              scheduled={scheduledOperations}
              activeProfile={activeProfile}
              timezone={currentProfileObj?.timezone}
              onRunOperation={handleRunOperation}
              onViewJobLogs={(id) => {
                setActiveJobIdModal(id);
                setIsJobModalOpen(true);
              }}
              onNavigateReview={() => handleSelectTab('review')}
              isRunningAny={runningJobsCount > 0}
            />
          )}

          {activeTab === 'sent-messages' && (
            <SentMessagesPage
              activeProfile={activeProfile}
              timezone={currentProfileObj?.timezone}
            />
          )}

          {activeTab === 'incidents' && (
            <IncidentsPage
              page={incidentPage}
              activeProfile={activeProfile}
              timezone={currentProfileObj?.timezone}
              onLoad={handleLoadIncidents}
              isLoading={isIncidentsLoading}
            />
          )}

          {activeTab === 'review' && (
            <ReviewPage
              activeProfile={activeProfile}
              onQueueCountChange={setReviewQueueCount}
              onChanged={loadProfileSpecificData}
              onNavigateIncidents={() => handleSelectTab('incidents')}
            />
          )}

          {activeTab === 'rules' && (
            <RulesPage
              rulesData={rulesData}
              activeProfile={activeProfile}
              onRefresh={loadProfileSpecificData}
              onDirtyChange={handleDirtyChange}
            />
          )}

          {activeTab === 'reports' && (
            <ReportGeneratorPage
              activeProfile={activeProfile}
              onDirtyChange={handleDirtyChange}
            />
          )}

          {activeTab === 'config' && (
            <ConfigPage
              activeProfile={activeProfile}
              onDirtyChange={handleDirtyChange}
            />
          )}

          {activeTab === 'profiles' && (
            <ProfilesPage
              profiles={profiles}
              activeProfile={activeProfile}
              onSelectProfile={handleSelectProfile}
              onProfilesChanged={loadInitialData}
              onNavigate={(tab) => handleSelectTab(tab)}
            />
          )}

          {activeTab === 'docs' && <DocsPage />}

          {activeTab === 'users' && user?.role === 'admin' && <UsersAdminPage />}
        </main>
      </div>

      <JobModal
        isOpen={isJobModalOpen}
        onClose={() => setIsJobModalOpen(false)}
        jobId={activeJobIdModal}
        profileId={activeProfile}
        timezone={currentProfileObj?.timezone}
      />

      <ConfirmModal
        isOpen={pendingNavAction !== null}
        onClose={() => setPendingNavAction(null)}
        onConfirm={() => {
          const action = pendingNavAction;
          setPendingNavAction(null);
          action?.apply();
        }}
        title="Thay đổi chưa được lưu"
        message={`Bạn đang có ${dirtyReason || 'dữ liệu chưa lưu'}. Nếu tiếp tục ${pendingNavAction?.label || 'chuyển màn hình'}, các thay đổi chưa lưu sẽ bị hủy bỏ.`}
        confirmText="Bỏ thay đổi và tiếp tục"
        confirmVariant="warning"
      />
    </div>
  );
};

const AppContent: React.FC = () => {
  const { user, loading } = useAuth();

  if (loading) {
    return (
      <div className="min-h-screen bg-slate-950 flex flex-col items-center justify-center text-slate-300">
        <Loader2 className="w-8 h-8 animate-spin text-sky-500 mb-3" />
        <span className="text-sm font-medium tracking-wide">Đang khởi tạo phiên làm việc MBI...</span>
      </div>
    );
  }

  if (!user) {
    return <LoginPage />;
  }

  return <DashboardApp />;
};

export const App: React.FC = () => {
  return (
    <AuthProvider>
      <ToastProvider>
        <AppContent />
      </ToastProvider>
    </AuthProvider>
  );
};
