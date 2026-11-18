import React, { useEffect, useState } from 'react';
import { BookOpen, FileText, Search, Copy, Check } from 'lucide-react';
import { DocItem } from '../types';
import { api } from '../api';
import { MarkdownContent } from '../components/MarkdownContent';

export const DocsPage: React.FC = () => {
  const [docs, setDocs] = useState<DocItem[]>([]);
  const [selectedPath, setSelectedPath] = useState<string>('architecture.md');
  const [docContent, setDocContent] = useState<string>('');
  const [docTitle, setDocTitle] = useState<string>('');
  const [searchTerm, setSearchTerm] = useState<string>('');
  const [copied, setCopied] = useState(false);
  const [isLoadingList, setIsLoadingList] = useState(true);
  const [isLoadingDoc, setIsLoadingDoc] = useState(false);

  useEffect(() => {
    loadDocs();
  }, []);

  const loadDocs = async () => {
    setIsLoadingList(true);
    try {
      const list = await api.getDocsList();
      setDocs(list);
      if (list.length > 0) {
        const defaultDoc = list.find((d) => d.path.includes('architecture.md')) || list[0];
        setSelectedPath(defaultDoc.path);
        await loadDocContent(defaultDoc.path);
      }
    } catch (err) {
      console.error(err);
    } finally {
      setIsLoadingList(false);
    }
  };

  const loadDocContent = async (path: string) => {
    setIsLoadingDoc(true);
    try {
      setSelectedPath(path);
      const data = await api.getDocFile(path);
      setDocContent(data.content);
      setDocTitle(data.title);
    } catch (err: any) {
      setDocContent(`Lỗi đọc tài liệu: ${err.message}`);
    } finally {
      setIsLoadingDoc(false);
    }
  };

  const copyDoc = () => {
    navigator.clipboard.writeText(docContent);
    setCopied(true);
    setTimeout(() => setCopied(false), 2000);
  };

  const filteredDocs = docs.filter(
    (d) =>
      d.title.toLowerCase().includes(searchTerm.toLowerCase()) ||
      d.path.toLowerCase().includes(searchTerm.toLowerCase())
  );

  return (
    <div className="space-y-6">
      {/* Header */}
      <div>
        <h2 className="text-xl font-bold text-white tracking-wide">
          Tài Liệu & Hướng Dẫn Kỹ Thuật (System Documentation)
        </h2>
        <p className="text-xs text-slate-400 mt-1">
          Toàn bộ tài liệu kiến trúc, cẩm nang lập trình mẫu và sổ tay quy trình vận hành nền tảng MBI.
        </p>
      </div>

      <div className="grid grid-cols-1 gap-6 lg:grid-cols-[minmax(220px,260px)_minmax(0,1fr)]">
        {/* Left Sidebar */}
        <div className="bg-slate-900/70 border border-slate-800 rounded-xl p-3 space-y-3 self-start">
          <div className="relative">
            <Search className="w-3.5 h-3.5 absolute left-3 top-1/2 -translate-y-1/2 text-slate-400" />
            <input
              type="text"
              placeholder="Lọc tài liệu..."
              value={searchTerm}
              onChange={(e) => setSearchTerm(e.target.value)}
              className="w-full bg-slate-950 border border-slate-800 rounded-lg pl-8 pr-3 py-1.5 text-xs text-slate-200 placeholder:text-slate-500 focus:outline-none focus:border-sky-500"
            />
          </div>

          <div className="space-y-1">
            {isLoadingList ? (
              <div className="space-y-2 py-2" aria-busy="true">
                {[1, 2, 3, 4].map((i) => (
                  <div key={i} className="h-11 rounded-lg bg-slate-800/70 animate-pulse" />
                ))}
              </div>
            ) : filteredDocs.length === 0 ? (
              <p className="text-xs text-slate-400 px-2 py-4 text-center">
                Không tìm thấy tài liệu phù hợp.
              </p>
            ) : (
              filteredDocs.map((doc) => (
                <button
                  type="button"
                  key={doc.id}
                  onClick={() => loadDocContent(doc.path)}
                  className={`w-full text-left p-2.5 rounded-lg text-xs transition flex flex-col space-y-0.5 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-sky-500 ${
                    selectedPath === doc.path
                      ? 'bg-sky-500/15 text-sky-300 border border-sky-500/30 font-semibold'
                      : 'text-slate-300 hover:bg-slate-800/60 hover:text-white border border-transparent'
                  }`}
                >
                  <div className="flex items-center space-x-2">
                    <FileText className="w-3.5 h-3.5 shrink-0" />
                    <span className="truncate">{doc.title}</span>
                  </div>
                  <span className="text-[11px] opacity-80 font-mono truncate pl-5">
                    {doc.path}
                  </span>
                </button>
              ))
            )}
          </div>
        </div>

        {/* Right Reader Area */}
        <div className="min-w-0 bg-slate-900 border border-slate-800 rounded-xl overflow-hidden flex flex-col">
          <div className="p-4 bg-slate-950 border-b border-slate-800 flex items-center justify-between">
            <div className="flex items-center space-x-2">
              <BookOpen className="w-4 h-4 text-sky-400" />
              <h3 className="text-sm font-bold text-white">{docTitle || 'Tài liệu'}</h3>
            </div>
            <button
              type="button"
              onClick={copyDoc}
              disabled={!docContent}
              className="px-3 py-1.5 rounded-lg text-xs text-slate-300 hover:text-white bg-slate-800 hover:bg-slate-700 disabled:opacity-40 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-sky-500 transition flex items-center space-x-1.5"
            >
              {copied ? (
                <>
                  <Check className="w-3.5 h-3.5 text-emerald-400" />
                  <span className="text-emerald-400">Đã chép</span>
                </>
              ) : (
                <>
                  <Copy className="w-3.5 h-3.5" />
                  <span>Sao chép Markdown</span>
                </>
              )}
            </button>
          </div>

          <div className="min-h-[calc(100vh-14rem)] p-6 overflow-y-auto select-text bg-slate-950/40">
            {isLoadingDoc ? (
              <div className="space-y-3 max-w-[72ch]" aria-busy="true">
                <div className="h-7 w-2/3 rounded bg-slate-800 animate-pulse" />
                <div className="h-4 w-full rounded bg-slate-800/70 animate-pulse" />
                <div className="h-4 w-5/6 rounded bg-slate-800/70 animate-pulse" />
                <div className="h-4 w-4/6 rounded bg-slate-800/70 animate-pulse" />
              </div>
            ) : docContent ? (
              <MarkdownContent content={docContent} />
            ) : (
              <p className="text-sm text-slate-400">Chọn một tài liệu bên trái để bắt đầu đọc.</p>
            )}
          </div>
        </div>
      </div>
    </div>
  );
};
