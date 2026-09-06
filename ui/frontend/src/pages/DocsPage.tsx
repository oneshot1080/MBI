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

  useEffect(() => {
    loadDocs();
  }, []);

  const loadDocs = async () => {
    try {
      const list = await api.getDocsList();
      setDocs(list);
      if (list.length > 0) {
        const defaultDoc = list.find((d) => d.path.includes('architecture.md')) || list[0];
        setSelectedPath(defaultDoc.path);
        loadDocContent(defaultDoc.path);
      }
    } catch (err) {
      console.error(err);
    }
  };

  const loadDocContent = async (path: string) => {
    try {
      setSelectedPath(path);
      const data = await api.getDocFile(path);
      setDocContent(data.content);
      setDocTitle(data.title);
    } catch (err: any) {
      setDocContent(`Lỗi đọc tài liệu: ${err.message}`);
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
            {filteredDocs.map((doc) => (
              <button
                key={doc.id}
                onClick={() => loadDocContent(doc.path)}
                className={`w-full text-left p-2 rounded-lg text-xs transition flex flex-col space-y-0.5 ${
                  selectedPath === doc.path
                    ? 'bg-sky-600 text-white font-semibold shadow-sm'
                    : 'text-slate-300 hover:bg-slate-800/60 hover:text-white'
                }`}
              >
                <div className="flex items-center space-x-2">
                  <FileText className="w-3.5 h-3.5 shrink-0" />
                  <span className="truncate">{doc.title}</span>
                </div>
                <span className="text-[10px] opacity-75 font-mono truncate pl-5">
                  {doc.path}
                </span>
              </button>
            ))}
          </div>
        </div>

        {/* Right Reader Area */}
        <div className="min-w-0 bg-slate-900/70 border border-slate-800 rounded-xl overflow-hidden shadow-sm flex flex-col">
          <div className="p-4 bg-slate-950 border-b border-slate-800 flex items-center justify-between">
            <div className="flex items-center space-x-2">
              <BookOpen className="w-4 h-4 text-sky-400" />
              <h3 className="text-sm font-bold text-white">{docTitle}</h3>
            </div>
            <button
              onClick={copyDoc}
              className="px-3 py-1 rounded-lg text-xs text-slate-300 hover:text-white bg-slate-800 hover:bg-slate-700 transition flex items-center space-x-1.5"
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
            <MarkdownContent content={docContent} />
          </div>
        </div>
      </div>
    </div>
  );
};
