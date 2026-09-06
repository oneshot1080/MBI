import React, { useEffect, useState } from 'react';
import {
  Settings,
  FileCode,
  Save,
  CheckCircle2,
  AlertCircle,
  Code2,
  SlidersHorizontal,
} from 'lucide-react';
import { ConfigFileInfo } from '../types';
import { api } from '../api';

export const ConfigPage: React.FC = () => {
  const [files, setFiles] = useState<ConfigFileInfo[]>([]);
  const [selectedFile, setSelectedFile] = useState<string>('');
  const [fileData, setFileData] = useState<{
    name: string;
    path: string;
    content: string;
    parsed_doc?: any;
  } | null>(null);
  const [rawContent, setRawContent] = useState('');
  const [viewMode, setViewMode] = useState<'form' | 'raw'>('form');
  const [isSaving, setIsSaving] = useState(false);
  const [message, setMessage] = useState<{ text: string; isError: boolean } | null>(null);

  useEffect(() => {
    loadFiles();
  }, []);

  const loadFiles = async () => {
    try {
      const list = await api.getConfigFiles();
      setFiles(list);
      if (list.length > 0 && !selectedFile) {
        setSelectedFile(list[0].name);
        loadFileContent(list[0].name);
      }
    } catch (err: any) {
      console.error(err);
    }
  };

  const loadFileContent = async (name: string) => {
    try {
      setSelectedFile(name);
      setMessage(null);
      const data = await api.getConfigFile(name);
      setFileData(data);
      setRawContent(data.content);
    } catch (err: any) {
      setMessage({ text: `Không thể đọc file: ${err.message}`, isError: true });
    }
  };

  const handleSaveRaw = async () => {
    try {
      setIsSaving(true);
      setMessage(null);
      await api.updateConfigFile(selectedFile, rawContent);
      setMessage({ text: `Đã lưu cấu hình '${selectedFile}' thành công!`, isError: false });
      loadFileContent(selectedFile);
    } catch (err: any) {
      setMessage({ text: `Lưu thất bại: ${err.message}`, isError: true });
    } finally {
      setIsSaving(false);
    }
  };

  return (
    <div className="space-y-6">
      {/* Header */}
      <div>
        <h2 className="text-xl font-bold text-white tracking-wide">
          Quản Lý Cấu Hình Hệ Thống (Config Bundle)
        </h2>
        <p className="text-xs text-slate-400 mt-1">
          Xem và chỉnh sửa các file cấu hình sản xuất được bảo vệ an toàn với kiểm tra xác thực cú pháp.
        </p>
      </div>

      {message && (
        <div
          className={`p-3.5 rounded-xl text-xs flex items-center space-x-2 ${
            message.isError
              ? 'bg-rose-500/10 border border-rose-500/30 text-rose-300'
              : 'bg-emerald-500/10 border border-emerald-500/30 text-emerald-300'
          }`}
        >
          {message.isError ? (
            <AlertCircle className="w-4 h-4 shrink-0" />
          ) : (
            <CheckCircle2 className="w-4 h-4 shrink-0" />
          )}
          <span>{message.text}</span>
        </div>
      )}

      {/* Main Layout */}
      <div className="grid grid-cols-1 lg:grid-cols-4 gap-6">
        {/* Left Files List */}
        <div className="lg:col-span-1 bg-slate-900/70 border border-slate-800 rounded-xl p-3 space-y-1.5 self-start">
          <div className="px-3 py-2 text-xs font-semibold uppercase tracking-wider text-slate-400">
            Files Cấu Hình ({files.length})
          </div>
          {files.map((f) => (
            <button
              key={f.name}
              onClick={() => loadFileContent(f.name)}
              className={`w-full text-left p-2.5 rounded-lg text-xs transition flex flex-col space-y-1 ${
                selectedFile === f.name
                  ? 'bg-sky-600 text-white font-semibold shadow-sm'
                  : 'text-slate-300 hover:bg-slate-800/60 hover:text-white'
              }`}
            >
              <div className="flex items-center space-x-2">
                <FileCode className="w-4 h-4 shrink-0" />
                <span className="truncate">{f.title || f.name}</span>
              </div>
              <span className="text-[11px] opacity-75 font-mono truncate pl-6">
                {f.path}
              </span>
            </button>
          ))}
        </div>

        {/* Right Editor / Form Area */}
        <div className="lg:col-span-3 bg-slate-900/70 border border-slate-800 rounded-xl overflow-hidden flex flex-col shadow-sm">
          {fileData ? (
            <div className="flex-1 flex flex-col">
              {/* Header Bar */}
              <div className="p-4 bg-slate-950 border-b border-slate-800 flex flex-wrap items-center justify-between gap-4">
                <div>
                  <h3 className="text-sm font-bold text-white font-mono">
                    {fileData.path}
                  </h3>
                  {fileData.parsed_doc?.summary && (
                    <p className="text-xs text-slate-400 mt-0.5">
                      {fileData.parsed_doc.summary}
                    </p>
                  )}
                </div>

                <div className="flex items-center space-x-3">
                  {fileData.parsed_doc && (
                    <div className="flex items-center bg-slate-900 border border-slate-800 rounded-lg p-1">
                      <button
                        onClick={() => setViewMode('form')}
                        className={`px-3 py-1 rounded text-xs font-medium transition ${
                          viewMode === 'form'
                            ? 'bg-sky-600 text-white shadow-sm'
                            : 'text-slate-400 hover:text-slate-200'
                        }`}
                      >
                        Thông số
                      </button>
                      <button
                        onClick={() => setViewMode('raw')}
                        className={`px-3 py-1 rounded text-xs font-medium transition ${
                          viewMode === 'raw'
                            ? 'bg-sky-600 text-white shadow-sm'
                            : 'text-slate-400 hover:text-slate-200'
                        }`}
                      >
                        Mã nguồn
                      </button>
                    </div>
                  )}

                  <button
                    onClick={handleSaveRaw}
                    disabled={isSaving}
                    className="px-4 py-1.5 rounded-lg text-xs font-semibold bg-emerald-600 hover:bg-emerald-500 text-white transition flex items-center space-x-1.5 shadow-sm"
                  >
                    <Save className="w-3.5 h-3.5" />
                    <span>{isSaving ? 'Đang lưu...' : 'Lưu File'}</span>
                  </button>
                </div>
              </div>

              {/* Form Mode */}
              {viewMode === 'form' && fileData.parsed_doc ? (
                <div className="p-5 space-y-4 overflow-y-auto max-h-[600px]">
                  <div className="space-y-4">
                    {fileData.parsed_doc.parameters.map((param: any) => (
                      <div
                        key={param.key}
                        className="p-4 bg-slate-950/60 rounded-xl border border-slate-800/80 space-y-2"
                      >
                        <div className="flex items-start justify-between gap-4">
                          <div>
                            <div className="font-mono text-xs font-bold text-sky-400">
                              {param.key}
                            </div>
                            {param.doc && (
                              <p className="text-xs text-slate-400 mt-1 leading-relaxed">
                                {param.doc}
                              </p>
                            )}
                          </div>
                          <span className="px-2 py-0.5 rounded text-[10px] font-mono uppercase bg-slate-800 text-slate-400">
                            {param.value_type}
                          </span>
                        </div>
                        <div className="font-mono text-xs text-slate-200 bg-slate-900 p-2.5 rounded-lg border border-slate-800">
                          {typeof param.value === 'object'
                            ? JSON.stringify(param.value)
                            : String(param.value)}
                        </div>
                      </div>
                    ))}
                  </div>
                </div>
              ) : (
                /* Raw Editor Mode */
                <div className="flex-1 flex flex-col">
                  <textarea
                    rows={24}
                    value={rawContent}
                    onChange={(e) => setRawContent(e.target.value)}
                    className="w-full h-full bg-slate-950 p-5 font-mono text-xs text-slate-200 focus:outline-none resize-none leading-relaxed"
                    spellCheck={false}
                  />
                </div>
              )}
            </div>
          ) : (
            <div className="p-12 text-center text-slate-500 text-sm">
              Chọn một file cấu hình bên trái để xem nội dung.
            </div>
          )}
        </div>
      </div>
    </div>
  );
};
