import React, { useEffect, useState } from 'react';
import {
  Search,
  AlertOctagon,
  ExternalLink,
  ShieldAlert,
  Tag,
  Calendar,
  Layers,
  Info,
  ChevronLeft,
  ChevronRight,
} from 'lucide-react';
import { IncidentPage, IncidentQuery } from '../types';
import { formatTimestamp, profileDayStart } from '../time';

interface IncidentsPageProps {
  page: IncidentPage;
  activeProfile: string;
  timezone?: string;
  onLoad: (query: IncidentQuery) => void;
  isLoading?: boolean;
}

export const IncidentsPage: React.FC<IncidentsPageProps> = ({
  page,
  activeProfile,
  timezone,
  onLoad,
  isLoading = false,
}) => {
  const [searchTerm, setSearchTerm] = useState('');
  const [severityFilter, setSeverityFilter] = useState('all');
  const [from, setFrom] = useState('');
  const [to, setTo] = useState('');
  const [sort, setSort] = useState<'severity' | 'latest'>('severity');
  const [cursorHistory, setCursorHistory] = useState<string[]>([]);

  useEffect(() => {
    setCursorHistory([]);
  }, [activeProfile]);

  const query = (cursor?: string): IncidentQuery => ({
    search: searchTerm || undefined,
    severity: severityFilter === 'all' ? undefined : severityFilter,
    from: from ? new Date(from).toISOString() : undefined,
    to: to ? new Date(to).toISOString() : undefined,
    sort,
    cursor,
  });

  const applyFilters = () => {
    setCursorHistory([]);
    onLoad(query());
  };

  const showToday = () => {
    const now = new Date();
    const start = profileDayStart(now, timezone);
    const formatLocal = (value: Date) => {
      const pad = (part: number) => String(part).padStart(2, '0');
      return `${value.getFullYear()}-${pad(value.getMonth() + 1)}-${pad(value.getDate())}T${pad(value.getHours())}:${pad(value.getMinutes())}`;
    };
    setFrom(formatLocal(start));
    setTo(formatLocal(now));
    setCursorHistory([]);
    onLoad({ ...query(), from: start.toISOString(), to: now.toISOString() });
  };

  const showLatest = () => {
    setSort('latest');
    setCursorHistory([]);
    onLoad({ ...query(), sort: 'latest' });
  };

  const previousPage = () => {
    const history = cursorHistory.slice(0, -1);
    setCursorHistory(history);
    onLoad(query(history[history.length - 1]));
  };

  const getSeverityBadge = (sev: string) => {
    const s = sev.toLowerCase();
    if (s.includes('critical') || s.includes('nghiêm trọng')) {
      return (
        <span className="px-2.5 py-0.5 rounded-full text-xs font-bold uppercase tracking-wider bg-rose-500/10 text-rose-400 border border-rose-500/30">
          Critical
        </span>
      );
    }
    if (s.includes('high') || s.includes('cao')) {
      return (
        <span className="px-2.5 py-0.5 rounded-full text-xs font-bold uppercase tracking-wider bg-amber-500/10 text-amber-400 border border-amber-500/30">
          High
        </span>
      );
    }
    if (s.includes('medium') || s.includes('trung bình')) {
      return (
        <span className="px-2.5 py-0.5 rounded-full text-xs font-bold uppercase tracking-wider bg-sky-500/10 text-sky-400 border border-sky-500/30">
          Medium
        </span>
      );
    }
    if (s === 'unknown') {
      return (
        <span className="px-2.5 py-0.5 rounded-full text-xs font-bold uppercase tracking-wider bg-slate-700/50 text-slate-300 border border-slate-600/30">
          Chưa xác định
        </span>
      );
    }
    return (
      <span className="px-2.5 py-0.5 rounded-full text-xs font-bold uppercase tracking-wider bg-slate-700/50 text-slate-300 border border-slate-600/30">
        {sev}
      </span>
    );
  };

  return (
    <div className="space-y-6">
      {/* Header and Controls */}
      <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-4">
        <div>
          <div className="flex items-center space-x-2">
            <h2 className="text-xl font-bold text-white tracking-wide">
              Dòng Sự Kiện & Tình Báo (Incidents Feed)
            </h2>
            <span className="px-2 py-0.5 rounded text-xs font-semibold uppercase bg-sky-500/20 text-sky-400 border border-sky-500/30">
              {activeProfile.toUpperCase()}
            </span>
          </div>
          <p className="text-xs text-slate-400 mt-1">
            Tổng hợp các sự cố an ninh trích xuất tự động từ tin nhắn nguồn Telegram.
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-3">
          {/* Search Bar */}
          <div className="relative">
            <Search className="w-4 h-4 absolute left-3 top-1/2 -translate-y-1/2 text-slate-400" />
            <input
              type="text"
              placeholder="Tìm CVE, mục tiêu, mã độc..."
              value={searchTerm}
              onChange={(e) => setSearchTerm(e.target.value)}
              className="bg-slate-900 border border-slate-800 rounded-lg pl-9 pr-3 py-1.5 text-xs text-slate-200 placeholder:text-slate-500 focus:outline-none focus:border-sky-500 w-64"
            />
          </div>

          {/* Severity Filter */}
          <div className="flex items-center bg-slate-900 border border-slate-800 rounded-lg p-1">
            {['all', 'critical', 'high', 'medium', 'low'].map((s) => (
              <button
                key={s}
                onClick={() => setSeverityFilter(s)}
                className={`px-2.5 py-1 rounded text-xs font-medium capitalize transition ${
                  severityFilter === s
                    ? 'bg-sky-600 text-white shadow-sm'
                    : 'text-slate-400 hover:text-slate-200'
                }`}
              >
                {s}
              </button>
            ))}
          </div>
          <input type="datetime-local" value={from} onChange={(e) => setFrom(e.target.value)} className="bg-slate-900 border border-slate-800 rounded-lg px-2.5 py-1.5 text-xs text-slate-200" aria-label="Từ thời điểm" />
          <input type="datetime-local" value={to} onChange={(e) => setTo(e.target.value)} className="bg-slate-900 border border-slate-800 rounded-lg px-2.5 py-1.5 text-xs text-slate-200" aria-label="Đến thời điểm" />
          <button onClick={showToday} className="rounded-lg border border-slate-700 px-3 py-1.5 text-xs font-semibold text-slate-200 hover:border-sky-500 hover:text-sky-300">Hôm nay</button>
          <button onClick={showLatest} className={`rounded-lg border px-3 py-1.5 text-xs font-semibold ${sort === 'latest' ? 'border-sky-500 bg-sky-500/10 text-sky-300' : 'border-slate-700 text-slate-200 hover:border-sky-500 hover:text-sky-300'}`}>Mới nhất</button>
          <button onClick={applyFilters} className="rounded-lg bg-sky-600 px-3 py-1.5 text-xs font-semibold text-white hover:bg-sky-500">Áp dụng</button>
        </div>
      </div>

      {/* Incidents List */}
      {page.incidents.length === 0 ? (
        <div className="bg-slate-900/40 border border-slate-800/80 rounded-xl p-12 text-center text-slate-500 space-y-2">
          <Info className="w-8 h-8 mx-auto text-slate-600" />
          <p className="text-sm">Không tìm thấy sự kiện nào phù hợp với bộ lọc.</p>
        </div>
      ) : (
        <div className="space-y-4">
          {page.incidents.map((card) => (
            <div
              key={card.incident_id}
              className="bg-slate-900/70 border border-slate-800 rounded-xl p-5 hover:border-slate-700 transition space-y-3.5 shadow-sm"
            >
              {/* Card Top Row */}
              <div className="flex flex-wrap items-center justify-between gap-2">
                <div className="flex items-center space-x-3">
                  {getSeverityBadge(card.severity)}
                  <span className="text-sm font-bold text-white tracking-wide">
                    {card.legacy_rule_trace_missing ? (
                      <span className="text-xs text-amber-400 font-normal">
                        Dữ liệu lịch sử chưa có rule trace
                      </span>
                    ) : (
                      <span>Rules matched: {card.matched_rules.map((rule) => rule.id).join(', ') || 'Chưa có dữ liệu rule'}</span>
                    )}
                  </span>
                  <span className="text-xs font-mono text-slate-400">
                    ID: {card.incident_id}
                  </span>
                  <span className="inline-flex items-center gap-1 text-xs text-slate-400">
                    <Layers className="h-3.5 w-3.5" /> {card.observation_count} tin nguồn
                  </span>
                </div>

                <div className="flex items-center space-x-3 text-xs text-slate-400">
                  <div className="flex items-center space-x-1 font-mono">
                    <Calendar className="w-3.5 h-3.5" />
                    <span>{formatTimestamp(card.last_seen_at, timezone)}</span>
                  </div>
                  {card.source_url && (
                    <a
                      href={card.source_url}
                      target="_blank"
                      rel="noopener noreferrer"
                      className="px-2 py-1 rounded bg-sky-500/10 hover:bg-sky-500/20 text-sky-400 border border-sky-500/20 transition flex items-center space-x-1"
                    >
                      <span>Tin gốc #{card.source_message_id}</span>
                      <ExternalLink className="w-3 h-3" />
                    </a>
                  )}
                </div>
              </div>

              {/* Summary */}
              {card.summary && (
                <p className="text-xs text-slate-300 leading-relaxed bg-slate-950/40 p-3 rounded-lg border border-slate-800/60">
                  {card.summary}
                </p>
              )}

              {/* Tags Row */}
              <div className="flex flex-wrap items-center gap-2 pt-1">
                {activeProfile === 'sni' && card.profile_data ? (
                  <>
                    {card.profile_data.service && (
                      <span className="px-2 py-0.5 rounded text-xs bg-indigo-500/10 text-indigo-300 border border-indigo-500/20 font-sans">
                        Dịch vụ: {card.profile_data.service}
                      </span>
                    )}
                    {card.profile_data.symptom && (
                      <span className="px-2 py-0.5 rounded text-xs bg-sky-500/10 text-sky-300 border border-sky-500/20 font-sans">
                        Triệu chứng: {card.profile_data.symptom}
                      </span>
                    )}
                    {card.profile_data.scope && (
                      <span className="px-2 py-0.5 rounded text-xs bg-purple-500/10 text-purple-300 border border-purple-500/20 font-sans">
                        Phạm vi: {card.profile_data.scope}
                      </span>
                    )}
                    {card.profile_data.reporter && (
                      <span className="px-2 py-0.5 rounded text-xs bg-slate-500/10 text-slate-300 border border-slate-500/20 font-sans">
                        Nguồn phản ánh: {card.profile_data.reporter}
                      </span>
                    )}
                  </>
                ) : (
                  <>
                    {card.threat_actor && (
                      <span className="px-2 py-0.5 rounded text-xs bg-rose-500/10 text-rose-300 border border-rose-500/20 font-medium flex items-center space-x-1">
                        <ShieldAlert className="w-3 h-3" />
                        <span>Actor: {card.threat_actor}</span>
                      </span>
                    )}

                    {card.cves?.map((cve) => (
                      <span
                        key={cve}
                        className="px-2 py-0.5 rounded text-xs bg-amber-500/10 text-amber-300 border border-amber-500/20 font-mono font-semibold"
                      >
                        {cve}
                      </span>
                    ))}

                    {card.targets?.map((target) => (
                      <span
                        key={target}
                        className="px-2 py-0.5 rounded text-xs bg-sky-500/10 text-sky-300 border border-sky-500/20 font-sans"
                      >
                        Target: {target}
                      </span>
                    ))}

                    {card.affected_products?.map((prod) => (
                      <span
                        key={prod}
                        className="px-2 py-0.5 rounded text-xs bg-indigo-500/10 text-indigo-300 border border-indigo-500/20 font-sans"
                      >
                        Product: {prod}
                      </span>
                    ))}
                  </>
                )}
              </div>

              {/* Evidence / Facts List */}
              {card.evidence_summary && card.evidence_summary.length > 0 && (
                <div className="text-[11px] text-slate-400 pt-1 space-y-1">
                  <div className="font-semibold text-slate-400 uppercase tracking-wider text-[10px]">
                    Bằng chứng & Dữ kiện trích xuất:
                  </div>
                  <ul className="list-disc list-inside space-y-0.5 pl-1 text-slate-400">
                    {card.evidence_summary.map((fact, idx) => (
                      <li key={idx} className="truncate">
                        {fact}
                      </li>
                    ))}
                  </ul>
                </div>
              )}
            </div>
          ))}
          {page.total > 0 && (
            <div className="flex items-center justify-between pt-2 text-xs text-slate-400">
              <span>Hiển thị {page.incidents.length} / {page.total} incidents</span>
              <div className="flex gap-2">
                <button
                  onClick={previousPage}
                  disabled={cursorHistory.length === 0}
                  className="inline-flex items-center gap-1 rounded-md border border-slate-700 px-2 py-1.5 disabled:cursor-not-allowed disabled:opacity-40 hover:border-slate-500"
                >
                  <ChevronLeft className="h-3.5 w-3.5" /> Trước
                </button>
                <button
                  onClick={() => {
                    if (!page.next_cursor) return;
                    setCursorHistory((history) => [...history, page.next_cursor!]);
                    onLoad(query(page.next_cursor));
                  }}
                  disabled={!page.next_cursor}
                  className="inline-flex items-center gap-1 rounded-md border border-slate-700 px-2 py-1.5 disabled:cursor-not-allowed disabled:opacity-40 hover:border-slate-500"
                >
                  Sau <ChevronRight className="h-3.5 w-3.5" />
                </button>
              </div>
            </div>
          )}
        </div>
      )}
    </div>
  );
};
