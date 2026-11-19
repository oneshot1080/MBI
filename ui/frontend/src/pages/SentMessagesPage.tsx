import React, { useCallback, useEffect, useMemo, useState } from 'react';
import {
  Send,
  Search,
  RefreshCw,
  Eye,
  Copy,
  Check,
  Download,
  FileText,
  CornerDownRight,
  ChevronLeft,
  ChevronRight,
  AlertCircle,
  Loader2,
  Code2,
  MessageSquare,
  Paperclip,
  Clock,
  Inbox,
} from 'lucide-react';
import { api } from '../api';
import {
  SentTelegramMessage,
  SentTelegramMessageDetail,
  SentTelegramMessagesResponse,
} from '../types';
import { Modal } from '../components/Modal';
import { useToast } from '../lib/ToastContext';

interface SentMessagesPageProps {
  activeProfile: string;
  timezone?: string;
}

const PAGE_SIZE = 50;

const KIND_META: Record<string, { label: string; badgeClass: string }> = {
  realtime_new: {
    label: 'Cảnh báo mới',
    badgeClass: 'bg-rose-500/15 text-rose-300 border-rose-500/30',
  },
  realtime_update: {
    label: 'Cập nhật sự cố',
    badgeClass: 'bg-amber-500/15 text-amber-300 border-amber-500/30',
  },
  morning_digest: {
    label: 'Bản tin sáng',
    badgeClass: 'bg-emerald-500/15 text-emerald-300 border-emerald-500/30',
  },
  morning_digest_doc: {
    label: 'File bản tin sáng',
    badgeClass: 'bg-teal-500/15 text-teal-300 border-teal-500/30',
  },
  evening_digest: {
    label: 'Bản tin tối',
    badgeClass: 'bg-indigo-500/15 text-indigo-300 border-indigo-500/30',
  },
  evening_digest_doc: {
    label: 'File bản tin tối',
    badgeClass: 'bg-violet-500/15 text-violet-300 border-violet-500/30',
  },
  test_alert: {
    label: 'Thử nghiệm',
    badgeClass: 'bg-sky-500/15 text-sky-300 border-sky-500/30',
  },
};

const KIND_FILTERS: { id: string; label: string }[] = [
  { id: 'all', label: 'Tất cả' },
  { id: 'realtime_new', label: 'Cảnh báo mới' },
  { id: 'realtime_update', label: 'Cập nhật sự cố' },
  { id: 'morning_digest', label: 'Bản tin sáng' },
  { id: 'evening_digest', label: 'Bản tin tối' },
  { id: 'attachment', label: 'Có tệp .md' },
];

function formatSentTime(iso: string | null | undefined, tz?: string): string {
  if (!iso) return '—';
  try {
    const date = new Date(iso);
    if (Number.isNaN(date.getTime())) return iso;
    return new Intl.DateTimeFormat('vi-VN', {
      timeZone: tz || 'Asia/Ho_Chi_Minh',
      day: '2-digit',
      month: '2-digit',
      year: 'numeric',
      hour: '2-digit',
      minute: '2-digit',
      second: '2-digit',
      hour12: false,
    }).format(date);
  } catch {
    return iso;
  }
}

/**
 * Render Telegram HTML subset safely into React nodes without raw dangerouslySetInnerHTML.
 * Supports <b>, <strong>, <i>, <em>, <code>, <pre>, <u>, <s>, <a href="https?://..."> and line breaks.
 */
function renderSafeTelegramHtml(rawHtml: string): React.ReactNode {
  if (!rawHtml.trim()) return null;
  if (typeof DOMParser === 'undefined') {
    return <pre className="whitespace-pre-wrap text-sm text-slate-200">{rawHtml}</pre>;
  }
  const doc = new DOMParser().parseFromString(`<div>${rawHtml}</div>`, 'text/html');
  const root = doc.body.firstElementChild;
  if (!root) {
    return <pre className="whitespace-pre-wrap text-sm text-slate-200">{rawHtml}</pre>;
  }

  let keySeq = 0;
  const walk = (node: ChildNode): React.ReactNode => {
    const key = `tg-${keySeq++}`;
    if (node.nodeType === Node.TEXT_NODE) {
      return node.textContent;
    }
    if (node.nodeType !== Node.ELEMENT_NODE) {
      return null;
    }
    const el = node as HTMLElement;
    const tag = el.tagName.toLowerCase();
    const children = Array.from(el.childNodes).map(walk);

    switch (tag) {
      case 'b':
      case 'strong':
        return (
          <strong key={key} className="font-semibold text-white">
            {children}
          </strong>
        );
      case 'i':
      case 'em':
        return (
          <em key={key} className="italic text-slate-200">
            {children}
          </em>
        );
      case 'u':
        return (
          <span key={key} className="underline">
            {children}
          </span>
        );
      case 's':
      case 'strike':
      case 'del':
        return (
          <span key={key} className="line-through text-slate-400">
            {children}
          </span>
        );
      case 'code':
        return (
          <code
            key={key}
            className="px-1.5 py-0.5 rounded bg-slate-800 border border-slate-700 text-sky-300 font-mono text-xs"
          >
            {children}
          </code>
        );
      case 'pre':
        return (
          <pre
            key={key}
            className="my-2 p-3 rounded-lg bg-slate-950 border border-slate-800 text-xs font-mono text-slate-200 overflow-x-auto"
          >
            {children}
          </pre>
        );
      case 'br':
        return <br key={key} />;
      case 'a': {
        const href = (el.getAttribute('href') || '').trim();
        const isSafe = /^https?:\/\//i.test(href);
        if (!isSafe) {
          return <span key={key}>{children}</span>;
        }
        return (
          <a
            key={key}
            href={href}
            target="_blank"
            rel="noopener noreferrer"
            className="text-sky-400 hover:text-sky-300 underline underline-offset-2 break-all"
          >
            {children}
          </a>
        );
      }
      default:
        return <React.Fragment key={key}>{children}</React.Fragment>;
    }
  };

  return (
    <div className="whitespace-pre-wrap break-words text-sm leading-relaxed text-slate-200">
      {Array.from(root.childNodes).map(walk)}
    </div>
  );
}

export const SentMessagesPage: React.FC<SentMessagesPageProps> = ({ activeProfile, timezone }) => {
  const toast = useToast();
  const [data, setData] = useState<SentTelegramMessagesResponse | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const [searchInput, setSearchInput] = useState('');
  const [appliedQuery, setAppliedQuery] = useState('');
  const [kindFilter, setKindFilter] = useState('all');
  const [contentFilter, setContentFilter] = useState<'all' | 'with_content' | 'metadata_only'>('all');
  const [offset, setOffset] = useState(0);

  const [selectedDetail, setSelectedDetail] = useState<SentTelegramMessageDetail | null>(null);
  const [detailLoading, setDetailLoading] = useState(false);
  const [detailOpen, setDetailOpen] = useState(false);
  const [detailViewMode, setDetailViewMode] = useState<'rendered' | 'raw'>('rendered');
  const [copiedId, setCopiedId] = useState<string | null>(null);

  const loadMessages = useCallback(async () => {
    try {
      setLoading(true);
      setError(null);
      const res = await api.getSentMessages(activeProfile, {
        q: appliedQuery || undefined,
        kind: kindFilter,
        content_filter: contentFilter,
        limit: PAGE_SIZE,
        offset,
      });
      setData(res);
    } catch (err: any) {
      const msg = err?.message || 'Không thể tải danh sách tin đã gửi Telegram.';
      setError(msg);
    } finally {
      setLoading(false);
    }
  }, [activeProfile, appliedQuery, kindFilter, contentFilter, offset]);

  useEffect(() => {
    setOffset(0);
  }, [activeProfile, appliedQuery, kindFilter, contentFilter]);

  useEffect(() => {
    loadMessages();
  }, [loadMessages]);

  const handleSearchSubmit = (e: React.FormEvent) => {
    e.preventDefault();
    setOffset(0);
    setAppliedQuery(searchInput.trim());
  };

  const handleOpenDetail = async (row: SentTelegramMessage) => {
    setDetailOpen(true);
    setDetailLoading(true);
    setDetailViewMode('rendered');
    setSelectedDetail(null);
    try {
      const detail = await api.getSentMessageDetail(activeProfile, row.id);
      setSelectedDetail(detail);
    } catch (err: any) {
      toast.error(err?.message || 'Không thể tải chi tiết tin đã gửi.');
      setDetailOpen(false);
    } finally {
      setDetailLoading(false);
    }
  };

  const handleCopy = async (text: string, label: string, key: string) => {
    try {
      await navigator.clipboard.writeText(text);
      setCopiedId(key);
      toast.success(`Đã sao chép ${label}`);
      window.setTimeout(() => setCopiedId((prev) => (prev === key ? null : prev)), 1800);
    } catch {
      toast.error('Không thể sao chép vào bộ nhớ tạm.');
    }
  };

  const handleDownloadAttachment = (detail: SentTelegramMessageDetail) => {
    if (!detail.attachment_content) return;
    const blob = new Blob([detail.attachment_content], { type: 'text/markdown;charset=utf-8' });
    const url = URL.createObjectURL(blob);
    const link = document.createElement('a');
    link.href = url;
    link.download = detail.attachment_filename || `telegram-msg-${detail.telegram_message_id}.md`;
    document.body.appendChild(link);
    link.click();
    link.remove();
    URL.revokeObjectURL(url);
  };

  const stats = data?.stats;
  const realtimeCount = useMemo(() => {
    if (!stats?.by_kind) return 0;
    return (stats.by_kind.realtime_new || 0) + (stats.by_kind.realtime_update || 0);
  }, [stats]);

  const digestCount = useMemo(() => {
    if (!stats?.by_kind) return 0;
    return (
      (stats.by_kind.morning_digest || 0) +
      (stats.by_kind.morning_digest_doc || 0) +
      (stats.by_kind.evening_digest || 0) +
      (stats.by_kind.evening_digest_doc || 0)
    );
  }, [stats]);

  const messages = data?.messages || [];
  const total = data?.total || 0;
  const rangeStart = total === 0 ? 0 : offset + 1;
  const rangeEnd = Math.min(offset + messages.length, total);

  return (
    <div className="space-y-6">
      {/* Header */}
      <div className="flex flex-wrap items-start justify-between gap-4">
        <div>
          <div className="flex items-center gap-2.5">
            <div className="p-2 rounded-lg bg-sky-500/15 border border-sky-500/30 text-sky-400">
              <Send className="w-5 h-5" />
            </div>
            <div>
              <h1 className="text-xl sm:text-2xl font-bold text-white tracking-tight">
                Quản trị Tin đã gửi Telegram
              </h1>
              <p className="text-sm text-slate-400 mt-0.5">
                Lưu trữ tập trung cảnh báo realtime và bản tin sáng/tối đã phát đi cho profile{' '}
                <span className="font-semibold text-slate-200">{activeProfile.toUpperCase()}</span>
                {data?.destination_chat ? (
                  <>
                    {' '}
                    · Kênh đích:{' '}
                    <code className="px-1.5 py-0.5 rounded bg-slate-800 text-sky-300 text-xs font-mono">
                      {data.destination_chat}
                    </code>
                  </>
                ) : null}
              </p>
            </div>
          </div>
        </div>

        <button
          type="button"
          onClick={loadMessages}
          disabled={loading}
          className="px-3.5 py-2 rounded-lg bg-slate-800 hover:bg-slate-700 border border-slate-700 text-slate-200 text-sm font-medium inline-flex items-center gap-2 transition focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-sky-500 disabled:opacity-50"
        >
          <RefreshCw className={`w-4 h-4 ${loading ? 'animate-spin' : ''}`} />
          <span>Làm mới</span>
        </button>
      </div>

      {/* KPI Strip */}
      <div className="grid grid-cols-2 lg:grid-cols-4 gap-3 sm:gap-4">
        <div className="bg-slate-900 border border-slate-800 rounded-xl p-4">
          <div className="text-xs font-medium text-slate-400">Tổng tin đã phát</div>
          <div className="mt-1.5 text-2xl font-bold text-white tabular-nums">
            {stats ? stats.total_all.toLocaleString('vi-VN') : '—'}
          </div>
          <div className="mt-1 text-xs text-slate-400 flex items-center gap-1.5">
            <Clock className="w-3.5 h-3.5 text-slate-500 shrink-0" />
            <span className="truncate">
              Gần nhất: {formatSentTime(stats?.latest_sent_at, timezone)}
            </span>
          </div>
        </div>

        <div className="bg-slate-900 border border-slate-800 rounded-xl p-4">
          <div className="text-xs font-medium text-slate-400">Có nội dung đầy đủ</div>
          <div className="mt-1.5 text-2xl font-bold text-emerald-300 tabular-nums">
            {stats ? stats.with_content.toLocaleString('vi-VN') : '—'}
          </div>
          <div className="mt-1 text-xs text-slate-400">
            Metadata lịch sử cũ: {stats ? stats.metadata_only.toLocaleString('vi-VN') : '—'}
          </div>
        </div>

        <div className="bg-slate-900 border border-slate-800 rounded-xl p-4">
          <div className="text-xs font-medium text-slate-400">Cảnh báo Realtime</div>
          <div className="mt-1.5 text-2xl font-bold text-rose-300 tabular-nums">
            {stats ? realtimeCount.toLocaleString('vi-VN') : '—'}
          </div>
          <div className="mt-1 text-xs text-slate-400">
            Mới: {stats?.by_kind?.realtime_new || 0} · Cập nhật: {stats?.by_kind?.realtime_update || 0}
          </div>
        </div>

        <div className="bg-slate-900 border border-slate-800 rounded-xl p-4">
          <div className="text-xs font-medium text-slate-400">Bản tin Sáng / Tối</div>
          <div className="mt-1.5 text-2xl font-bold text-sky-300 tabular-nums">
            {stats ? digestCount.toLocaleString('vi-VN') : '—'}
          </div>
          <div className="mt-1 text-xs text-slate-400">
            Bao gồm tin HTML và tệp Markdown đính kèm
          </div>
        </div>
      </div>

      {/* Filters */}
      <div className="bg-slate-900 border border-slate-800 rounded-xl p-4 space-y-3">
        <div className="flex flex-col md:flex-row gap-3">
          <form onSubmit={handleSearchSubmit} className="flex-1 flex gap-2">
            <div className="relative flex-1">
              <Search className="w-4 h-4 text-slate-400 absolute left-3 top-1/2 -translate-y-1/2 pointer-events-none" />
              <input
                type="text"
                value={searchInput}
                onChange={(e) => setSearchInput(e.target.value)}
                placeholder="Tìm theo nội dung, tiêu đề, mã sự cố (inc-...), hoặc Telegram message ID..."
                aria-label="Tìm kiếm tin đã gửi Telegram"
                className="w-full pl-9 pr-3 py-2 bg-slate-950 border border-slate-800 rounded-lg text-sm text-slate-100 placeholder:text-slate-500 focus:outline-none focus:border-sky-500 focus:ring-1 focus:ring-sky-500"
              />
            </div>
            <button
              type="submit"
              className="px-4 py-2 rounded-lg bg-sky-600 hover:bg-sky-500 text-white text-sm font-medium transition focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-sky-400"
            >
              Tìm kiếm
            </button>
            {appliedQuery && (
              <button
                type="button"
                onClick={() => {
                  setSearchInput('');
                  setAppliedQuery('');
                }}
                className="px-3 py-2 rounded-lg bg-slate-800 hover:bg-slate-700 text-slate-300 text-sm transition"
              >
                Xóa lọc
              </button>
            )}
          </form>

          <select
            value={contentFilter}
            onChange={(e) =>
              setContentFilter(e.target.value as 'all' | 'with_content' | 'metadata_only')
            }
            aria-label="Lọc theo trạng thái nội dung"
            className="px-3 py-2 bg-slate-950 border border-slate-800 rounded-lg text-sm text-slate-200 focus:outline-none focus:border-sky-500"
          >
            <option value="all">Mọi bản ghi</option>
            <option value="with_content">Chỉ tin có nội dung đầy đủ</option>
            <option value="metadata_only">Chỉ lịch sử metadata cũ</option>
          </select>
        </div>

        <div className="flex flex-wrap items-center gap-1.5">
          {KIND_FILTERS.map((f) => {
            const active = kindFilter === f.id;
            return (
              <button
                key={f.id}
                type="button"
                onClick={() => setKindFilter(f.id)}
                className={`px-3 py-1.5 rounded-lg text-xs font-medium border transition focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-sky-500 ${
                  active
                    ? 'bg-sky-500/20 text-sky-200 border-sky-500/40'
                    : 'bg-slate-950 text-slate-300 border-slate-800 hover:border-slate-700 hover:text-white'
                }`}
              >
                {f.label}
              </button>
            );
          })}
        </div>
      </div>

      {/* Error */}
      {error && (
        <div
          role="alert"
          className="p-4 rounded-xl bg-rose-500/10 border border-rose-500/30 text-rose-200 text-sm flex flex-wrap items-center justify-between gap-3"
        >
          <div className="flex items-center gap-2.5">
            <AlertCircle className="w-5 h-5 text-rose-400 shrink-0" />
            <span>{error}</span>
          </div>
          <button
            type="button"
            onClick={loadMessages}
            className="px-3 py-1.5 rounded-lg bg-rose-600 hover:bg-rose-500 text-white text-xs font-semibold"
          >
            Thử lại
          </button>
        </div>
      )}

      {/* Table */}
      <div className="bg-slate-900 border border-slate-800 rounded-xl overflow-hidden">
        {loading && !data ? (
          <div className="py-16 flex flex-col items-center justify-center text-slate-400 gap-3">
            <Loader2 className="w-7 h-7 animate-spin text-sky-400" />
            <span className="text-sm">Đang tải lịch sử tin đã gửi Telegram...</span>
          </div>
        ) : messages.length === 0 ? (
          <div className="py-16 px-4 flex flex-col items-center justify-center text-center">
            <div className="p-3 rounded-full bg-slate-800/80 text-slate-400 mb-3">
              <Inbox className="w-6 h-6" />
            </div>
            <h3 className="text-sm font-semibold text-slate-200">
              Chưa có tin nhắn nào khớp bộ lọc
            </h3>
            <p className="text-xs text-slate-400 mt-1 max-w-md">
              Mọi cảnh báo realtime, bản tin sáng và bản tin tối gửi tới channel Telegram từ thời
              điểm này sẽ tự động được lưu đầy đủ tại đây.
            </p>
          </div>
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full text-left border-collapse">
              <thead>
                <tr className="border-b border-slate-800 bg-slate-950/60 text-xs uppercase tracking-wider text-slate-400">
                  <th className="py-3 px-4 font-semibold whitespace-nowrap">Thời gian gửi</th>
                  <th className="py-3 px-4 font-semibold whitespace-nowrap">Loại tin</th>
                  <th className="py-3 px-4 font-semibold">Tiêu đề / Nội dung</th>
                  <th className="py-3 px-4 font-semibold whitespace-nowrap">Telegram ID</th>
                  <th className="py-3 px-4 font-semibold text-right whitespace-nowrap">Thao tác</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-800/80 text-sm">
                {messages.map((row) => {
                  const meta = KIND_META[row.message_kind] || {
                    label: row.message_kind,
                    badgeClass: 'bg-slate-800 text-slate-300 border-slate-700',
                  };
                  return (
                    <tr
                      key={row.id}
                      onClick={() => handleOpenDetail(row)}
                      className="hover:bg-slate-800/40 cursor-pointer transition"
                    >
                      <td className="py-3 px-4 text-xs text-slate-300 whitespace-nowrap tabular-nums align-top">
                        {formatSentTime(row.sent_at, timezone)}
                      </td>
                      <td className="py-3 px-4 whitespace-nowrap align-top">
                        <span
                          className={`inline-flex items-center px-2 py-0.5 rounded-md text-xs font-medium border ${meta.badgeClass}`}
                        >
                          {meta.label}
                        </span>
                      </td>
                      <td className="py-3 px-4 align-top max-w-xl">
                        <div className="flex flex-wrap items-center gap-1.5 mb-1">
                          {row.incident_id && (
                            <span className="px-1.5 py-0.5 rounded bg-slate-800 border border-slate-700 text-[11px] font-mono text-sky-300">
                              {row.incident_id}
                            </span>
                          )}
                          {row.has_attachment && (
                            <span className="inline-flex items-center gap-1 px-1.5 py-0.5 rounded bg-violet-500/15 border border-violet-500/30 text-[11px] text-violet-300">
                              <Paperclip className="w-3 h-3" />
                              {row.attachment_filename || 'Tệp đính kèm'}
                            </span>
                          )}
                          {!row.has_content && (
                            <span className="px-1.5 py-0.5 rounded bg-slate-800/90 border border-slate-700 text-[11px] text-slate-400">
                              Lịch sử cũ (chỉ metadata)
                            </span>
                          )}
                        </div>
                        <div className="font-medium text-slate-100 line-clamp-1">
                          {row.title || '(Không tiêu đề)'}
                        </div>
                        {row.content_preview && (
                          <div className="text-xs text-slate-400 line-clamp-2 mt-0.5">
                            {row.content_preview}
                          </div>
                        )}
                      </td>
                      <td className="py-3 px-4 whitespace-nowrap align-top">
                        <div className="font-mono text-xs text-slate-200 tabular-nums">
                          #{row.telegram_message_id}
                        </div>
                        {row.reply_to_message_id && (
                          <div className="inline-flex items-center gap-1 text-[11px] text-amber-300/90 font-mono mt-0.5">
                            <CornerDownRight className="w-3 h-3" />
                            <span>#{row.reply_to_message_id}</span>
                          </div>
                        )}
                      </td>
                      <td className="py-3 px-4 text-right whitespace-nowrap align-top">
                        <button
                          type="button"
                          onClick={(e) => {
                            e.stopPropagation();
                            handleOpenDetail(row);
                          }}
                          className="px-2.5 py-1.5 rounded-lg bg-slate-800 hover:bg-slate-700 border border-slate-700 text-xs font-medium text-slate-200 inline-flex items-center gap-1.5 transition"
                        >
                          <Eye className="w-3.5 h-3.5" />
                          <span>Chi tiết</span>
                        </button>
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        )}

        {/* Pagination */}
        {total > 0 && (
          <div className="px-4 py-3 border-t border-slate-800 bg-slate-950/50 flex flex-wrap items-center justify-between gap-3 text-xs text-slate-400">
            <div className="tabular-nums">
              Hiển thị <span className="text-slate-200 font-semibold">{rangeStart}</span>–
              <span className="text-slate-200 font-semibold">{rangeEnd}</span> trên tổng{' '}
              <span className="text-slate-200 font-semibold">{total.toLocaleString('vi-VN')}</span>{' '}
              tin nhắn
            </div>
            <div className="flex items-center gap-2">
              <button
                type="button"
                disabled={offset === 0 || loading}
                onClick={() => setOffset(Math.max(0, offset - PAGE_SIZE))}
                className="px-2.5 py-1.5 rounded-lg bg-slate-800 hover:bg-slate-700 text-slate-200 disabled:opacity-40 inline-flex items-center gap-1 transition"
              >
                <ChevronLeft className="w-3.5 h-3.5" />
                <span>Trước</span>
              </button>
              <button
                type="button"
                disabled={offset + PAGE_SIZE >= total || loading}
                onClick={() => setOffset(offset + PAGE_SIZE)}
                className="px-2.5 py-1.5 rounded-lg bg-slate-800 hover:bg-slate-700 text-slate-200 disabled:opacity-40 inline-flex items-center gap-1 transition"
              >
                <span>Sau</span>
                <ChevronRight className="w-3.5 h-3.5" />
              </button>
            </div>
          </div>
        )}
      </div>

      {/* Detail Modal */}
      <Modal
        isOpen={detailOpen}
        onClose={() => setDetailOpen(false)}
        maxWidthClass="max-w-3xl"
        icon={
          <div className="p-2 rounded-lg bg-sky-500/15 border border-sky-500/30 text-sky-400">
            <Send className="w-4 h-4" />
          </div>
        }
        title={
          selectedDetail
            ? `Tin Telegram #${selectedDetail.telegram_message_id}`
            : 'Chi tiết tin đã gửi Telegram'
        }
        subtitle={
          selectedDetail
            ? `${KIND_META[selectedDetail.message_kind]?.label || selectedDetail.message_kind} · ${formatSentTime(selectedDetail.sent_at, timezone)}`
            : undefined
        }
        footer={
          selectedDetail ? (
            <>
              {selectedDetail.content_html && (
                <button
                  type="button"
                  onClick={() =>
                    handleCopy(
                      detailViewMode === 'raw'
                        ? selectedDetail.content_html
                        : selectedDetail.content_plain || selectedDetail.content_html,
                      detailViewMode === 'raw' ? 'mã HTML' : 'nội dung tin nhắn',
                      `msg-${selectedDetail.id}`
                    )
                  }
                  className="px-3 py-1.5 rounded-lg bg-slate-800 hover:bg-slate-700 border border-slate-700 text-xs font-medium text-slate-200 inline-flex items-center gap-1.5"
                >
                  {copiedId === `msg-${selectedDetail.id}` ? (
                    <Check className="w-3.5 h-3.5 text-emerald-400" />
                  ) : (
                    <Copy className="w-3.5 h-3.5" />
                  )}
                  <span>Sao chép nội dung</span>
                </button>
              )}
              {selectedDetail.attachment_content && (
                <button
                  type="button"
                  onClick={() => handleDownloadAttachment(selectedDetail)}
                  className="px-3 py-1.5 rounded-lg bg-violet-600 hover:bg-violet-500 text-xs font-medium text-white inline-flex items-center gap-1.5"
                >
                  <Download className="w-3.5 h-3.5" />
                  <span>Tải {selectedDetail.attachment_filename || 'tệp .md'}</span>
                </button>
              )}
              <button
                type="button"
                onClick={() => setDetailOpen(false)}
                className="px-3.5 py-1.5 rounded-lg bg-sky-600 hover:bg-sky-500 text-xs font-semibold text-white"
              >
                Đóng
              </button>
            </>
          ) : null
        }
      >
        {detailLoading || !selectedDetail ? (
          <div className="py-12 flex items-center justify-center gap-2.5 text-slate-400 text-sm">
            <Loader2 className="w-5 h-5 animate-spin text-sky-400" />
            <span>Đang tải nội dung tin nhắn...</span>
          </div>
        ) : (
          <div className="space-y-4">
            {/* Metadata Grid */}
            <div className="grid grid-cols-2 sm:grid-cols-4 gap-2.5 text-xs">
              <div className="p-2.5 rounded-lg bg-slate-950 border border-slate-800">
                <div className="text-slate-500">Telegram Msg ID</div>
                <div className="font-mono text-slate-200 mt-0.5">
                  #{selectedDetail.telegram_message_id}
                </div>
              </div>
              <div className="p-2.5 rounded-lg bg-slate-950 border border-slate-800">
                <div className="text-slate-500">Trả lời tin</div>
                <div className="font-mono text-slate-200 mt-0.5">
                  {selectedDetail.reply_to_message_id
                    ? `#${selectedDetail.reply_to_message_id}`
                    : 'Tin gốc'}
                </div>
              </div>
              <div className="p-2.5 rounded-lg bg-slate-950 border border-slate-800">
                <div className="text-slate-500">Sự cố liên kết</div>
                <div className="font-mono text-sky-300 mt-0.5">
                  {selectedDetail.incident_id || '—'}
                </div>
              </div>
              <div className="p-2.5 rounded-lg bg-slate-950 border border-slate-800">
                <div className="text-slate-500">Kênh đích</div>
                <div className="font-mono text-slate-200 mt-0.5 truncate">
                  {selectedDetail.destination_chat || '—'}
                </div>
              </div>
            </div>

            {/* HTML Message Body */}
            {selectedDetail.content_html ? (
              <div className="space-y-2">
                <div className="flex items-center justify-between gap-2">
                  <span className="text-xs font-semibold uppercase tracking-wider text-slate-400">
                    Nội dung gửi tới Telegram
                  </span>
                  <div className="inline-flex rounded-lg border border-slate-800 bg-slate-950 p-0.5 text-xs">
                    <button
                      type="button"
                      onClick={() => setDetailViewMode('rendered')}
                      className={`px-2.5 py-1 rounded-md inline-flex items-center gap-1 transition ${
                        detailViewMode === 'rendered'
                          ? 'bg-sky-500/20 text-sky-300'
                          : 'text-slate-400 hover:text-slate-200'
                      }`}
                    >
                      <MessageSquare className="w-3.5 h-3.5" />
                      <span>Hiển thị</span>
                    </button>
                    <button
                      type="button"
                      onClick={() => setDetailViewMode('raw')}
                      className={`px-2.5 py-1 rounded-md inline-flex items-center gap-1 transition ${
                        detailViewMode === 'raw'
                          ? 'bg-sky-500/20 text-sky-300'
                          : 'text-slate-400 hover:text-slate-200'
                      }`}
                    >
                      <Code2 className="w-3.5 h-3.5" />
                      <span>HTML gốc</span>
                    </button>
                  </div>
                </div>

                <div className="p-4 rounded-xl bg-slate-950 border border-slate-800">
                  {detailViewMode === 'rendered' ? (
                    renderSafeTelegramHtml(selectedDetail.content_html)
                  ) : (
                    <pre className="whitespace-pre-wrap break-words font-mono text-xs text-slate-300 leading-relaxed">
                      {selectedDetail.content_html}
                    </pre>
                  )}
                </div>
              </div>
            ) : !selectedDetail.attachment_content ? (
              <div className="p-4 rounded-xl bg-slate-950/70 border border-slate-800 text-sm text-slate-400">
                <p className="font-medium text-slate-300 mb-1">
                  Bản ghi lịch sử trước thời điểm bật lưu nội dung
                </p>
                <p className="text-xs leading-relaxed">
                  Tin nhắn này được gửi trước khi bật kho lưu trữ đầy đủ nên chỉ có metadata
                  (Telegram Message ID, loại cảnh báo, sự cố liên kết và thời điểm phát). Các tin
                  phát đi từ nay về sau sẽ được lưu toàn văn HTML và tệp đính kèm.
                </p>
              </div>
            ) : null}

            {/* Markdown Attachment */}
            {selectedDetail.attachment_content && (
              <div className="space-y-2">
                <div className="flex items-center justify-between gap-2">
                  <span className="text-xs font-semibold uppercase tracking-wider text-slate-400 inline-flex items-center gap-1.5">
                    <FileText className="w-3.5 h-3.5 text-violet-400" />
                    <span>Tệp đính kèm: {selectedDetail.attachment_filename}</span>
                  </span>
                </div>
                <pre className="p-4 rounded-xl bg-slate-950 border border-slate-800 text-xs font-mono text-slate-300 whitespace-pre-wrap break-words max-h-80 overflow-y-auto">
                  {selectedDetail.attachment_content}
                </pre>
              </div>
            )}
          </div>
        )}
      </Modal>
    </div>
  );
};
