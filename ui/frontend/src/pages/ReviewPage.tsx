import React, { useState } from 'react';
import { ClipboardList, Layers } from 'lucide-react';
import { IncidentWorkflowPanel } from '../components/IncidentWorkflowPanel';

interface ReviewPageProps {
  activeProfile: string;
  onQueueCountChange?: (total: number) => void;
  onChanged: () => void;
  onNavigateIncidents?: () => void;
}

export const ReviewPage: React.FC<ReviewPageProps> = ({
  activeProfile,
  onQueueCountChange,
  onChanged,
  onNavigateIncidents,
}) => {
  const [queueCount, setQueueCount] = useState<number | null>(null);

  const handleCountChange = (total: number) => {
    setQueueCount(total);
    onQueueCountChange?.(total);
  };

  return (
    <div className="space-y-6">
      <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-4">
        <div>
          <div className="flex items-center space-x-2">
            <h2 className="text-xl font-bold text-white tracking-tight flex items-center gap-2">
              <ClipboardList className="w-5 h-5 text-amber-400" />
              <span>Hàng Đợi Rà Soát</span>
            </h2>
            <span className="px-2 py-0.5 rounded text-xs font-semibold uppercase bg-sky-500/15 text-sky-300 border border-sky-500/30">
              {activeProfile.toUpperCase()}
            </span>
            {queueCount !== null && (
              <span className="px-2 py-0.5 rounded text-xs font-semibold tabular-nums bg-amber-500/15 text-amber-300 border border-amber-500/30">
                {queueCount} chờ rà soát
              </span>
            )}
          </div>
          <p className="text-xs text-slate-400 mt-1">
            Kiểm tra các bản tin nghi ngờ cần quyết định duyệt thành sự cố chính thức hoặc bỏ qua.
          </p>
        </div>

        {onNavigateIncidents && (
          <button
            type="button"
            onClick={onNavigateIncidents}
            className="self-start sm:self-auto inline-flex items-center gap-1.5 px-3 py-2 rounded-lg text-xs font-semibold border border-slate-700 bg-slate-900 hover:bg-slate-800 text-slate-200 transition focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-sky-500"
          >
            <Layers className="w-3.5 h-3.5 text-sky-400" />
            <span>Xem Sự cố chính thức</span>
          </button>
        )}
      </div>

      <IncidentWorkflowPanel
        key={activeProfile}
        profile={activeProfile}
        embeddedAsTab
        onQueueCountChange={handleCountChange}
        onChanged={onChanged}
      />
    </div>
  );
};
