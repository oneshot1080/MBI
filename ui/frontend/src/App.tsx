import { AuthProvider, useAuth } from './lib/AuthContext';
import { LoginPage } from './pages/LoginPage';
import { Loader2 } from 'lucide-react';
import React, { useEffect, useState, useCallback } from 'react';
import { Header } from './components/Header';
import { Sidebar, ActiveTab } from './components/Sidebar';
import { JobModal } from './components/JobModal';
import { OverviewPage } from './pages/OverviewPage';
import { OperationsPage } from './pages/OperationsPage';
import { IncidentsPage } from './pages/IncidentsPage';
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

const DashboardApp: React.FC = () => {
  const { user } = useAuth();
  const [activeTab, setActiveTab] = useState<ActiveTab>('overview');
  const [profiles, setProfiles] = useState<Profile[]>([]);
  const [activeProfile, setActiveProfile] = useState<string>('mti');
  const [telemetry, setTelemetry] = useState<TelemetryData | null>(null);
  const [specs, setSpecs] = useState<OperationSpec[]>([]);
  const [jobs, setJobs] = useState<JobRecord[]>([]);
  const [scheduledOperations, setScheduledOperations] = useState<ScheduledOperation[]>([]);
  const [incidentPage, setIncidentPage] = useState<IncidentPage>({ incidents: [], total: 0, next_cursor: null });
  const [rulesData, setRulesData] = useState<RulesData | null>(null);

  const [isRefreshing, setIsRefreshing] = useState(false);
  const [activeJobIdModal, setActiveJobIdModal] = useState<string | null>(null);
  const [isJobModalOpen, setIsJobModalOpen] = useState(false);

  // Load basic system data
  const loadInitialData = useCallback(async () => {
    try {
      setIsRefreshing(true);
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
    } catch (err) {
      console.error('Failed to load initial data:', err);
    } finally {
      setIsRefreshing(false);
    }
  }, [activeProfile]);

  // Load profile specific data (incidents, rules)
  const loadProfileSpecificData = useCallback(async () => {
    try {
      const [incCards, rData, telData, profJobs, scheduled] = await Promise.all([
        api.getIncidents(activeProfile),
        api.getRules(activeProfile).catch(() => null),
        api.getTelemetry(activeProfile),
        api.getJobs(activeProfile, 100),
        api.getScheduledOperations(activeProfile),
      ]);
      setIncidentPage(incCards);
      setRulesData(rData);
      setTelemetry(telData);
      setJobs(profJobs);
      setScheduledOperations(scheduled);
    } catch (err) {
      console.error('Failed to load profile specific data:', err);
    }
  }, [activeProfile]);

  useEffect(() => {
    loadInitialData();
  }, [loadInitialData]);

  useEffect(() => {
    loadProfileSpecificData();
  }, [loadProfileSpecificData]);

  // Periodic polling for running jobs
  useEffect(() => {
    const hasRunning = jobs.some((j) => j.status === 'running' || j.status === 'pending');
    if (!hasRunning) return;

    const interval = setInterval(async () => {
      try {
        const updatedJobs = await api.getJobs(activeProfile, 100);
        setJobs(updatedJobs);
      } catch {
        // ignore background poll errors
      }
    }, 2500);

    return () => clearInterval(interval);
  }, [jobs]);

  const handleRunOperation = async (key: string, confirmed: boolean) => {
    const job = await api.runOperation(key, activeProfile, confirmed);
    setActiveJobIdModal(job.id);
    setIsJobModalOpen(true);
    // Refresh jobs list
    const updated = await api.getJobs(activeProfile, 100);
    setJobs(updated);
  };

  const [isIncidentsLoading, setIsIncidentsLoading] = useState(false);

  const handleLoadIncidents = async (query: IncidentQuery) => {
    setIsIncidentsLoading(true);
    try {
      setIncidentPage(await api.getIncidents(activeProfile, query));
    } catch (err) {
      console.error('Failed to search incidents:', err);
    } finally {
      setIsIncidentsLoading(false);
    }
  };

  const currentProfileObj = profiles.find((p) => p.id === activeProfile) || null;
  const runningJobsCount = jobs.filter(
    (j) => j.status === 'running' || j.status === 'pending'
  ).length;

  return (
    <div className="min-h-screen bg-slate-950 text-slate-100 flex flex-col font-sans selection:bg-sky-500 selection:text-white">
      {/* Top Header */}
      <Header
        profiles={profiles}
        activeProfile={activeProfile}
        onSelectProfile={(id) => setActiveProfile(id)}
        runningJobsCount={runningJobsCount}
        onOpenJobs={() => setIsJobModalOpen(true)}
        onRefresh={() => {
          loadInitialData();
          loadProfileSpecificData();
        }}
        isRefreshing={isRefreshing}
      />

      {/* Main Container */}
      <div className="flex-1 flex overflow-hidden">
        {/* Navigation Sidebar */}
        <Sidebar
          activeTab={activeTab}
          onSelectTab={setActiveTab}
          unreadIncidentsCount={incidentPage.total}
        />

        {/* Page Content Canvas */}
        <main className="flex-1 p-6 md:p-8 overflow-y-auto max-h-[calc(100vh-4rem)]">
          {activeTab === 'overview' && (
            <OverviewPage
              telemetry={telemetry}
              profile={currentProfileObj}
              profiles={profiles}
              onSelectProfile={(id) => setActiveProfile(id)}
              onNavigate={setActiveTab}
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
              isRunningAny={runningJobsCount > 0}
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

          {activeTab === 'rules' && (
            <RulesPage
              rulesData={rulesData}
              activeProfile={activeProfile}
              onRefresh={loadProfileSpecificData}
            />
          )}

          {activeTab === 'reports' && (
            <ReportGeneratorPage activeProfile={activeProfile} />
          )}

          {activeTab === 'config' && <ConfigPage activeProfile={activeProfile} />}

          {activeTab === 'profiles' && (
            <ProfilesPage
              profiles={profiles}
              activeProfile={activeProfile}
              onSelectProfile={setActiveProfile}
              onProfilesChanged={loadInitialData}
              onNavigate={(tab) => setActiveTab(tab)}
            />
          )}

          {activeTab === 'docs' && <DocsPage />}

          {activeTab === 'users' && user?.role === 'admin' && <UsersAdminPage />}
        </main>
      </div>

      {/* Persistent Jobs Modal / Log Viewer */}
          <JobModal
        isOpen={isJobModalOpen}
        onClose={() => setIsJobModalOpen(false)}
            jobId={activeJobIdModal}
            profileId={activeProfile}
            timezone={currentProfileObj?.timezone}
      />
    </div>
  );
};


const AppContent: React.FC = () => {
  const { user, loading } = useAuth();

  if (loading) {
    return (
      <div className="min-h-screen bg-slate-950 flex flex-col items-center justify-center text-slate-400">
        <Loader2 className="w-8 h-8 animate-spin text-sky-500 mb-3" />
        <span className="text-sm font-medium tracking-wide">Đang khởi tạo phiên làm việc MTI...</span>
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
      <AppContent />
    </AuthProvider>
  );
};
