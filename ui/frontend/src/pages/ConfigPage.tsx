import React, { useEffect, useState, useCallback } from 'react';
import {
  FileCode,
  Save,
  CheckCircle2,
  AlertCircle,
  KeyRound,
  FileText,
  AlertTriangle,
  Lock,
  SlidersHorizontal,
} from 'lucide-react';
import { ProfileConfigFile } from '../types';
import { api } from '../api';

interface ConfigPageProps {
  activeProfile: string;
}

const componentLabels: Record<string, string> = {
  source: 'Nguồn dữ liệu',
  analyzer: 'Động cơ phân tích AI',
  renderer: 'Bộ kết xuất báo cáo',
  publisher: 'Kênh xuất bản',
  state_store: 'Kho checkpoint/trạng thái',
  report_store: 'Kho lưu báo cáo',
};

export const ConfigPage: React.FC<ConfigPageProps> = ({ activeProfile }) => {
  const [subTab, setSubTab] = useState<'config' | 'prompts' | 'secrets'>('config');

  // Config files state
  const [configFiles, setConfigFiles] = useState<ProfileConfigFile[]>([]);
  const [selectedConfigFile, setSelectedConfigFile] = useState<string>('');
  const [configContent, setConfigContent] = useState<string>('');
  const [componentValues, setComponentValues] = useState<Record<string, string>>({});

  // Prompts state
  const [prompts, setPrompts] = useState<Record<string, string>>({});
  const [selectedPrompt, setSelectedPrompt] = useState<string>('');
  const [promptContent, setPromptContent] = useState<string>('');

  // Secrets state
  const [secrets, setSecrets] = useState<Record<string, string>>({});

  const [isSaving, setIsSaving] = useState(false);
  const [message, setMessage] = useState<{ text: string; isError: boolean } | null>(null);

  const loadData = useCallback(async () => {
    if (!activeProfile) return;
    try {
      setMessage(null);
      const [cfgData, promptData] = await Promise.all([
        api.getProfileConfig(activeProfile),
        api.getProfilePrompts(activeProfile).catch(() => ({ profile_id: activeProfile, prompts: {} })),
      ]);

      setConfigFiles(cfgData.files);
      setSecrets(cfgData.secrets || {});
      if (cfgData.files.length > 0) {
        const initialFile = cfgData.files.find((f) => f.name === selectedConfigFile) || cfgData.files[0];
        setSelectedConfigFile(initialFile.name);
        setConfigContent(initialFile.content);
        setComponentValues(initialFile.component_values || {});
      }

      const promptMap: Record<string, string> = promptData.prompts || {};
      setPrompts(promptMap);
      const promptKeys = Object.keys(promptMap);
      if (promptKeys.length > 0) {
        const initialPrompt = promptKeys.includes(selectedPrompt) ? selectedPrompt : promptKeys[0];
        setSelectedPrompt(initialPrompt);
        setPromptContent(promptMap[initialPrompt] || '');
      }
    } catch (err: any) {
      setMessage({ text: `Không thể tải cấu hình: ${err.message}`, isError: true });
    }
  }, [activeProfile]);

  useEffect(() => {
    loadData();
  }, [loadData]);

  const handleSelectConfigFile = (name: string) => {
    setSelectedConfigFile(name);
    const f = configFiles.find((file) => file.name === name);
    if (f) {
      setConfigContent(f.content);
      setComponentValues(f.component_values || {});
    }
  };

  const handleSelectPrompt = (name: string) => {
    setSelectedPrompt(name);
    setPromptContent(prompts[name] || '');
  };

  const handleSaveConfig = async () => {
    if (!activeProfile) {
      alert('Hãy chọn profile trước khi thao tác');
      return;
    }
    try {
      setIsSaving(true);
      setMessage(null);
      await api.updateProfileConfig(activeProfile, selectedConfigFile === 'components.toml'
        ? { filename: selectedConfigFile, content: configContent, component_values: componentValues }
        : { filename: selectedConfigFile, content: configContent });
      setMessage({
        text: `Đã cập nhật cấu hình '${selectedConfigFile}' thành công! (Git commit tự động)`,
        isError: false,
      });
      loadData();
    } catch (err: any) {
      setMessage({ text: `Lưu cấu hình thất bại: ${err.message}`, isError: true });
    } finally {
      setIsSaving(false);
    }
  };

  const handleSavePrompt = async () => {
    if (!activeProfile) {
      alert('Hãy chọn profile trước khi thao tác');
      return;
    }
    try {
      setIsSaving(true);
      setMessage(null);
      await api.updateProfilePrompts(activeProfile, {
        name: selectedPrompt,
        content: promptContent,
      });
      setMessage({
        text: `Đã cập nhật prompt '${selectedPrompt}' thành công!`,
        isError: false,
      });
      loadData();
    } catch (err: any) {
      setMessage({ text: `Lưu prompt thất bại: ${err.message}`, isError: true });
    } finally {
      setIsSaving(false);
    }
  };

  return (
    <div className="space-y-6">
      {/* Header */}
      <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-4">
        <div>
          <div className="flex items-center space-x-2">
            <h2 className="text-xl font-bold text-white tracking-wide">
              Quản Lý Cấu Hình & Prompts
            </h2>
            {activeProfile && (
              <span className="px-2 py-0.5 rounded text-xs font-semibold uppercase bg-sky-500/10 text-sky-400 border border-sky-500/20">
                {activeProfile.toUpperCase()}
              </span>
            )}
          </div>
          <p className="text-xs text-slate-400 mt-1">
            Chỉnh sửa file cấu hình TOML, Markdown prompts và kiểm tra tình trạng biến môi trường bảo mật của profile.
          </p>
        </div>

        {/* SubTab Switcher */}
        <div className="flex items-center bg-slate-900 border border-slate-800 rounded-lg p-1 self-start">
          <button
            onClick={() => setSubTab('config')}
            className={`px-3 py-1.5 rounded-md text-xs font-medium transition flex items-center space-x-1.5 ${
              subTab === 'config'
                ? 'bg-sky-600 text-white shadow-sm'
                : 'text-slate-400 hover:text-slate-200'
            }`}
          >
            <FileCode className="w-3.5 h-3.5" />
            <span>Cấu hình TOML</span>
          </button>
          <button
            onClick={() => setSubTab('prompts')}
            className={`px-3 py-1.5 rounded-md text-xs font-medium transition flex items-center space-x-1.5 ${
              subTab === 'prompts'
                ? 'bg-sky-600 text-white shadow-sm'
                : 'text-slate-400 hover:text-slate-200'
            }`}
          >
            <FileText className="w-3.5 h-3.5" />
            <span>System Prompts</span>
          </button>
          <button
            onClick={() => setSubTab('secrets')}
            className={`px-3 py-1.5 rounded-md text-xs font-medium transition flex items-center space-x-1.5 ${
              subTab === 'secrets'
                ? 'bg-sky-600 text-white shadow-sm'
                : 'text-slate-400 hover:text-slate-200'
            }`}
          >
            <KeyRound className="w-3.5 h-3.5" />
            <span>Biến Bảo Mật (Secrets)</span>
          </button>
        </div>
      </div>

      {!activeProfile && (
        <div className="p-4 rounded-xl bg-amber-500/10 border border-amber-500/30 text-amber-300 text-xs flex items-center space-x-2">
          <AlertTriangle className="w-4 h-4 shrink-0" />
          <span>Hãy chọn profile trước khi thao tác cấu hình hoặc chỉnh sửa prompts.</span>
        </div>
      )}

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

      {/* Content based on subTab */}
      {subTab === 'config' && (
        <div className="grid grid-cols-1 lg:grid-cols-4 gap-6">
          {/* Left Files List */}
          <div className="lg:col-span-1 bg-slate-900/70 border border-slate-800 rounded-xl p-3 space-y-1.5 self-start">
            <div className="px-3 py-2 text-xs font-semibold uppercase tracking-wider text-slate-400">
              Files Cấu Hình ({configFiles.length})
            </div>
            {configFiles.map((f) => (
              <button
                key={f.name}
                onClick={() => handleSelectConfigFile(f.name)}
                className={`w-full text-left p-2.5 rounded-lg text-xs transition flex flex-col space-y-1 ${
                  selectedConfigFile === f.name
                    ? 'bg-sky-600 text-white font-semibold shadow-sm'
                    : 'text-slate-300 hover:bg-slate-800/60 hover:text-white'
                }`}
              >
                <div className="flex items-center space-x-2">
                  <FileCode className="w-4 h-4 shrink-0" />
                  <span className="truncate">{f.name}</span>
                </div>
                <span className="text-[11px] opacity-75 font-mono truncate pl-6">
                  {f.size} bytes
                </span>
              </button>
            ))}
          </div>

          {/* Right Editor */}
          <div className="lg:col-span-3 bg-slate-900/70 border border-slate-800 rounded-xl overflow-hidden flex flex-col shadow-sm">
            {selectedConfigFile ? (
              <div className="flex-1 flex flex-col">
                <div className="p-4 bg-slate-950 border-b border-slate-800 flex items-center justify-between gap-4">
                  <div>
                    <div className="flex items-center gap-2 text-sm font-bold text-white">
                      <FileCode className="h-4 w-4 text-sky-400" />
                      {configFiles.find((file) => file.name === selectedConfigFile)?.metadata?.title || selectedConfigFile}
                    </div>
                    <div className="mt-1 font-mono text-[11px] text-slate-500">
                      config/profiles/{activeProfile}/{selectedConfigFile}
                    </div>
                  </div>
                  <button
                    onClick={handleSaveConfig}
                    disabled={!activeProfile || isSaving}
                    className="px-4 py-1.5 rounded-lg text-xs font-semibold bg-emerald-600 hover:bg-emerald-500 disabled:opacity-50 disabled:cursor-not-allowed text-white transition flex items-center space-x-1.5 shadow-sm"
                  >
                    <Save className="w-3.5 h-3.5" />
                    <span>{isSaving ? 'Đang xác thực & lưu...' : 'Lưu File Cấu Hình'}</span>
                  </button>
                </div>
                {configFiles.find((file) => file.name === selectedConfigFile)?.metadata?.description && (
                  <div className="border-b border-slate-800 bg-slate-900/80 px-5 py-3 text-xs leading-relaxed text-slate-400">
                    {configFiles.find((file) => file.name === selectedConfigFile)?.metadata?.description}
                  </div>
                )}
                {selectedConfigFile === 'components.toml' && configFiles.find((file) => file.name === selectedConfigFile)?.component_options ? (
                  <ComponentSelector
                    values={componentValues}
                    options={configFiles.find((file) => file.name === selectedConfigFile)?.component_options || {}}
                    docs={configFiles.find((file) => file.name === selectedConfigFile)?.metadata?.docs || {}}
                    disabled={!activeProfile || isSaving}
                    onChange={(key, value) => setComponentValues({ ...componentValues, [key]: value })}
                  />
                ) : (
                  <textarea
                    rows={24}
                    value={configContent}
                    onChange={(e) => setConfigContent(e.target.value)}
                    disabled={!activeProfile}
                    className="w-full h-full bg-slate-950 p-5 font-mono text-xs text-slate-200 focus:outline-none resize-none leading-relaxed"
                    spellCheck={false}
                  />
                )}
              </div>
            ) : (
              <div className="p-12 text-center text-slate-500 text-sm">
                Chọn một file cấu hình bên trái để xem nội dung.
              </div>
            )}
          </div>
        </div>
      )}

      {subTab === 'prompts' && (
        <div className="grid grid-cols-1 lg:grid-cols-4 gap-6">
          {/* Left Prompts List */}
          <div className="lg:col-span-1 bg-slate-900/70 border border-slate-800 rounded-xl p-3 space-y-1.5 self-start">
            <div className="px-3 py-2 text-xs font-semibold uppercase tracking-wider text-slate-400">
              System Prompts ({Object.keys(prompts).length})
            </div>
            {Object.keys(prompts).map((name) => (
              <button
                key={name}
                onClick={() => handleSelectPrompt(name)}
                className={`w-full text-left p-2.5 rounded-lg text-xs transition flex flex-col space-y-1 ${
                  selectedPrompt === name
                    ? 'bg-sky-600 text-white font-semibold shadow-sm'
                    : 'text-slate-300 hover:bg-slate-800/60 hover:text-white'
                }`}
              >
                <div className="flex items-center space-x-2">
                  <FileText className="w-4 h-4 shrink-0" />
                  <span className="truncate">{name}</span>
                </div>
              </button>
            ))}
          </div>

          {/* Right Prompt Editor */}
          <div className="lg:col-span-3 bg-slate-900/70 border border-slate-800 rounded-xl overflow-hidden flex flex-col shadow-sm">
            {selectedPrompt ? (
              <div className="flex-1 flex flex-col">
                <div className="p-4 bg-slate-950 border-b border-slate-800 flex items-center justify-between gap-4">
                  <span className="text-sm font-bold text-white font-mono">
                    config/profiles/{activeProfile}/prompts/{selectedPrompt}
                  </span>
                  <button
                    onClick={handleSavePrompt}
                    disabled={!activeProfile || isSaving}
                    className="px-4 py-1.5 rounded-lg text-xs font-semibold bg-emerald-600 hover:bg-emerald-500 disabled:opacity-50 disabled:cursor-not-allowed text-white transition flex items-center space-x-1.5 shadow-sm"
                  >
                    <Save className="w-3.5 h-3.5" />
                    <span>{isSaving ? 'Đang lưu...' : 'Lưu Prompt'}</span>
                  </button>
                </div>
                <textarea
                  rows={24}
                  value={promptContent}
                  onChange={(e) => setPromptContent(e.target.value)}
                  disabled={!activeProfile}
                  className="w-full h-full bg-slate-950 p-5 font-mono text-xs text-slate-200 focus:outline-none resize-none leading-relaxed"
                  spellCheck={false}
                />
              </div>
            ) : (
              <div className="p-12 text-center text-slate-500 text-sm">
                Chọn một prompt bên trái để xem và chỉnh sửa.
              </div>
            )}
          </div>
        </div>
      )}

      {subTab === 'secrets' && (
        <div className="bg-slate-900/70 border border-slate-800 rounded-xl overflow-hidden shadow-sm p-6 space-y-4">
          <div className="flex items-center space-x-2">
            <Lock className="w-5 h-5 text-sky-400" />
            <h3 className="text-sm font-bold text-white tracking-wide">
              Trạng Thái Biến Môi Trường Bí Mật (Secrets Status)
            </h3>
          </div>
          <p className="text-xs text-slate-400">
            Theo nguyên tắc an toàn MBI, API chỉ hiển thị trạng thái cấu hình (configured/missing) và không bao giờ tiết lộ hoặc cho phép sửa trực tiếp giá trị bí mật qua web console.
          </p>

          <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 gap-4 pt-2">
            {Object.entries(secrets).map(([key, state]) => (
              <div
                key={key}
                className="p-4 bg-slate-950 rounded-lg border border-slate-800 flex items-center justify-between"
              >
                <div className="font-mono text-xs text-slate-200 truncate pr-2">
                  {key}
                </div>
                <span
                  className={`px-2.5 py-0.5 rounded-full text-[11px] font-semibold uppercase tracking-wider ${
                    state === 'configured'
                      ? 'bg-emerald-500/10 text-emerald-400 border border-emerald-500/20'
                      : 'bg-rose-500/10 text-rose-400 border border-rose-500/20'
                  }`}
                >
                  {state}
                </span>
              </div>
            ))}
            {Object.keys(secrets).length === 0 && (
              <div className="text-xs text-slate-500 py-4 col-span-full">
                Không tìm thấy biến bí mật nào được định nghĩa cho profile này.
              </div>
            )}
          </div>
        </div>
      )}
    </div>
  );
};

const ComponentSelector: React.FC<{
  values: Record<string, string>;
  options: Record<string, string[]>;
  docs: Record<string, string>;
  disabled: boolean;
  onChange: (key: string, value: string) => void;
}> = ({ values, options, docs, disabled, onChange }) => (
  <div className="grid flex-1 grid-cols-1 content-start gap-4 bg-slate-950/40 p-5 md:grid-cols-2">
    {Object.entries(options).map(([key, choices]) => (
      <label key={key} className="rounded-xl border border-slate-800 bg-slate-900/70 p-4">
        <span className="flex items-center gap-2 text-sm font-semibold text-slate-100">
          <SlidersHorizontal className="h-4 w-4 text-sky-400" />
          {componentLabels[key] || key}
        </span>
        <span className="mt-2 block text-xs leading-relaxed text-slate-400">{docs[key] || 'Chọn implementation đã đăng ký trong ComponentRegistry.'}</span>
        <select
          value={values[key] || ''}
          disabled={disabled}
          onChange={(event) => onChange(key, event.target.value)}
          className="mt-3 w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-sm text-white outline-none focus:border-sky-500 disabled:opacity-50"
        >
          {choices.map((choice) => <option key={choice} value={choice}>{choice}</option>)}
        </select>
      </label>
    ))}
  </div>
);
