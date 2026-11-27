import React, { useEffect, useState, useCallback, useRef } from 'react';
import {
  FileCode,
  Save,
  CheckCircle2,
  AlertCircle,
  KeyRound,
  FileText,
  AlertTriangle,
  Lock,
} from 'lucide-react';
import { ProfileConfigFile } from '../types';
import { api } from '../api';
import { ConfigFieldEditor } from '../components/ConfigFieldEditor';
import { chooseProfileConfigFile } from '../configProfileState';
import { ConfirmModal } from '../components/ConfirmModal';
import { useToast } from '../lib/ToastContext';

interface ConfigPageProps {
  activeProfile: string;
  onDirtyChange?: (isDirty: boolean, label?: string) => void;
}

const valuesFromFile = (file: ProfileConfigFile) =>
  Object.fromEntries(
    (file.form_schema?.parameters || []).map((parameter) => [parameter.key, parameter.value])
  );

export const ConfigPage: React.FC<ConfigPageProps> = ({ activeProfile, onDirtyChange }) => {
  const toast = useToast();
  const [subTab, setSubTab] = useState<'config' | 'prompts' | 'secrets'>('config');

  const [configFiles, setConfigFiles] = useState<ProfileConfigFile[]>([]);
  const [selectedConfigFile, setSelectedConfigFile] = useState<string>('');
  const [configContent, setConfigContent] = useState<string>('');
  const [initialConfigContent, setInitialConfigContent] = useState<string>('');
  const [parameterValues, setParameterValues] = useState<Record<string, unknown>>({});
  const [initialParameterValues, setInitialParameterValues] = useState<Record<string, unknown>>({});

  const [prompts, setPrompts] = useState<Record<string, string>>({});
  const [selectedPrompt, setSelectedPrompt] = useState<string>('');
  const [promptContent, setPromptContent] = useState<string>('');
  const [initialPromptContent, setInitialPromptContent] = useState<string>('');

  const [secrets, setSecrets] = useState<Record<string, string>>({});

  const [isLoading, setIsLoading] = useState(true);
  const [isSaving, setIsSaving] = useState(false);
  const [message, setMessage] = useState<{ text: string; isError: boolean } | null>(null);
  const [pendingSwitch, setPendingSwitch] = useState<{ label: string; apply: () => void } | null>(null);

  const activeProfileRef = useRef(activeProfile);
  const loadGeneration = useRef(0);

  const currentFileObj = configFiles.find((file) => file.name === selectedConfigFile);
  const isConfigDirty = Boolean(
    selectedConfigFile &&
      (currentFileObj?.form_schema
        ? JSON.stringify(parameterValues) !== JSON.stringify(initialParameterValues)
        : configContent !== initialConfigContent)
  );
  const isPromptDirty = Boolean(selectedPrompt && promptContent !== initialPromptContent);
  const isDirty = isConfigDirty || isPromptDirty;

  useEffect(() => {
    onDirtyChange?.(
      isDirty,
      isConfigDirty
        ? `file cấu hình '${selectedConfigFile}'`
        : isPromptDirty
        ? `prompt '${selectedPrompt}'`
        : undefined
    );
  }, [isDirty, isConfigDirty, isPromptDirty, selectedConfigFile, selectedPrompt, onDirtyChange]);

  useEffect(() => {
    return () => {
      onDirtyChange?.(false);
    };
  }, [onDirtyChange]);

  const loadData = useCallback(async (profileId: string, previousFileName = '', previousPromptName = '') => {
    if (!profileId) return;
    const generation = ++loadGeneration.current;
    setIsLoading(true);
    try {
      setMessage(null);
      const [cfgData, promptData] = await Promise.all([
        api.getProfileConfig(profileId),
        api.getProfilePrompts(profileId).catch(() => ({ profile_id: profileId, prompts: {} })),
      ]);
      if (generation !== loadGeneration.current || activeProfileRef.current !== profileId) return;

      setConfigFiles(cfgData.files);
      setSecrets(cfgData.secrets || {});
      if (cfgData.files.length > 0) {
        const initialFile = chooseProfileConfigFile(
          profileId,
          activeProfileRef.current,
          cfgData.files,
          previousFileName
        );
        if (!initialFile) return;
        const vals = valuesFromFile(initialFile);
        setSelectedConfigFile(initialFile.name);
        setConfigContent(initialFile.content);
        setInitialConfigContent(initialFile.content);
        setParameterValues(vals);
        setInitialParameterValues(vals);
      }

      const promptMap: Record<string, string> = promptData.prompts || {};
      setPrompts(promptMap);
      const promptKeys = Object.keys(promptMap);
      if (promptKeys.length > 0) {
        const initialPrompt = promptKeys.includes(previousPromptName) ? previousPromptName : promptKeys[0];
        const pBody = promptMap[initialPrompt] || '';
        setSelectedPrompt(initialPrompt);
        setPromptContent(pBody);
        setInitialPromptContent(pBody);
      }
    } catch (err: any) {
      setMessage({ text: `Không thể tải cấu hình: ${err.message}`, isError: true });
    } finally {
      if (generation === loadGeneration.current) {
        setIsLoading(false);
      }
    }
  }, []);

  useEffect(() => {
    activeProfileRef.current = activeProfile;
    setConfigFiles([]);
    setSelectedConfigFile('');
    setConfigContent('');
    setInitialConfigContent('');
    setParameterValues({});
    setInitialParameterValues({});
    setPrompts({});
    setSelectedPrompt('');
    setPromptContent('');
    setInitialPromptContent('');
    setSecrets({});
    void loadData(activeProfile);
  }, [activeProfile, loadData]);

  const guardInternalSwitch = (label: string, action: () => void) => {
    if (isDirty) {
      setPendingSwitch({ label, apply: action });
    } else {
      action();
    }
  };

  const handleSelectConfigFile = (name: string) => {
    if (name === selectedConfigFile) return;
    guardInternalSwitch(`chuyển sang file '${name}'`, () => {
      setSelectedConfigFile(name);
      const f = configFiles.find((file) => file.name === name);
      if (f) {
        const vals = valuesFromFile(f);
        setConfigContent(f.content);
        setInitialConfigContent(f.content);
        setParameterValues(vals);
        setInitialParameterValues(vals);
      }
    });
  };

  const handleSelectPrompt = (name: string) => {
    if (name === selectedPrompt) return;
    guardInternalSwitch(`chuyển sang prompt '${name}'`, () => {
      const pBody = prompts[name] || '';
      setSelectedPrompt(name);
      setPromptContent(pBody);
      setInitialPromptContent(pBody);
    });
  };

  const handleSelectSubTab = (tab: 'config' | 'prompts' | 'secrets') => {
    if (tab === subTab) return;
    guardInternalSwitch(`chuyển sang tab khác`, () => setSubTab(tab));
  };

  const handleSaveConfig = useCallback(async () => {
    if (!activeProfile) {
      toast.warning('Hãy chọn profile trước khi lưu cấu hình.');
      return;
    }
    try {
      setIsSaving(true);
      setMessage(null);
      const selectedFile = configFiles.find((file) => file.name === selectedConfigFile);
      await api.updateProfileConfig(
        activeProfile,
        selectedFile?.form_schema
          ? { filename: selectedConfigFile, parameters: parameterValues }
          : { filename: selectedConfigFile, content: configContent }
      );
      const msg = `Đã lưu cấu hình '${selectedConfigFile}' thành công.`;
      setMessage({ text: msg, isError: false });
      toast.success(msg);
      await loadData(activeProfile, selectedConfigFile, selectedPrompt);
    } catch (err: any) {
      const msg = `Lưu cấu hình thất bại: ${err.message}`;
      setMessage({ text: msg, isError: true });
      toast.error(msg);
    } finally {
      setIsSaving(false);
    }
  }, [activeProfile, configFiles, selectedConfigFile, parameterValues, configContent, loadData, selectedPrompt, toast]);

  const handleSavePrompt = useCallback(async () => {
    if (!activeProfile) {
      toast.warning('Hãy chọn profile trước khi lưu prompt.');
      return;
    }
    try {
      setIsSaving(true);
      setMessage(null);
      await api.updateProfilePrompts(activeProfile, {
        name: selectedPrompt,
        content: promptContent,
      });
      const msg = `Đã lưu prompt '${selectedPrompt}' thành công.`;
      setMessage({ text: msg, isError: false });
      toast.success(msg);
      await loadData(activeProfile, selectedConfigFile, selectedPrompt);
    } catch (err: any) {
      const msg = `Lưu prompt thất bại: ${err.message}`;
      setMessage({ text: msg, isError: true });
      toast.error(msg);
    } finally {
      setIsSaving(false);
    }
  }, [activeProfile, selectedPrompt, promptContent, loadData, selectedConfigFile, toast]);

  // Ctrl/Cmd + S shortcut
  useEffect(() => {
    const onKeyDown = (e: KeyboardEvent) => {
      if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === 's') {
        if (subTab === 'config' && selectedConfigFile && !isSaving) {
          e.preventDefault();
          void handleSaveConfig();
        } else if (subTab === 'prompts' && selectedPrompt && !isSaving) {
          e.preventDefault();
          void handleSavePrompt();
        }
      }
    };
    window.addEventListener('keydown', onKeyDown);
    return () => window.removeEventListener('keydown', onKeyDown);
  }, [subTab, selectedConfigFile, selectedPrompt, isSaving, handleSaveConfig, handleSavePrompt]);

  return (
    <div className="space-y-6">
      <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-4">
        <div>
          <div className="flex flex-wrap items-center gap-2">
            <h2 className="text-xl font-bold text-white tracking-tight">
              Cấu Hình Bundle & System Prompts
            </h2>
            {activeProfile && (
              <span className="px-2 py-0.5 rounded text-xs font-semibold uppercase bg-sky-500/15 text-sky-300 border border-sky-500/30">
                {activeProfile.toUpperCase()}
              </span>
            )}
            {isDirty && (
              <span className="px-2 py-0.5 rounded text-xs font-semibold bg-amber-500/15 text-amber-300 border border-amber-500/30">
                Chưa lưu
              </span>
            )}
          </div>
          <p className="text-xs text-slate-400 mt-1">
            Chỉnh sửa nhanh cấu hình vận hành (settings.toml, models.toml, profile.toml), System Prompts và trạng thái biến bảo mật. Quy tắc phát hiện được quản lý ở tab Quy tắc cảnh báo.
          </p>
        </div>

        <div role="tablist" className="flex items-center bg-slate-900 border border-slate-800 rounded-xl p-1 self-start">
          <button
            type="button"
            role="tab"
            aria-selected={subTab === 'config'}
            onClick={() => handleSelectSubTab('config')}
            className={`px-3 py-1.5 rounded-lg text-xs font-medium transition flex items-center space-x-1.5 ${
              subTab === 'config'
                ? 'bg-sky-600 text-white'
                : 'text-slate-300 hover:text-white'
            }`}
          >
            <FileCode className="w-3.5 h-3.5" />
            <span>Cấu hình TOML</span>
          </button>
          <button
            type="button"
            role="tab"
            aria-selected={subTab === 'prompts'}
            onClick={() => handleSelectSubTab('prompts')}
            className={`px-3 py-1.5 rounded-lg text-xs font-medium transition flex items-center space-x-1.5 ${
              subTab === 'prompts'
                ? 'bg-sky-600 text-white'
                : 'text-slate-300 hover:text-white'
            }`}
          >
            <FileText className="w-3.5 h-3.5" />
            <span>System Prompts</span>
          </button>
          <button
            type="button"
            role="tab"
            aria-selected={subTab === 'secrets'}
            onClick={() => handleSelectSubTab('secrets')}
            className={`px-3 py-1.5 rounded-lg text-xs font-medium transition flex items-center space-x-1.5 ${
              subTab === 'secrets'
                ? 'bg-sky-600 text-white'
                : 'text-slate-300 hover:text-white'
            }`}
          >
            <KeyRound className="w-3.5 h-3.5" />
            <span>Biến bảo mật</span>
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
          role={message.isError ? 'alert' : 'status'}
          className={`p-3.5 rounded-xl text-xs flex items-center space-x-2 ${
            message.isError
              ? 'bg-rose-500/10 border border-rose-500/30 text-rose-200'
              : 'bg-emerald-500/10 border border-emerald-500/30 text-emerald-200'
          }`}
        >
          {message.isError ? (
            <AlertCircle className="w-4 h-4 shrink-0 text-rose-400" />
          ) : (
            <CheckCircle2 className="w-4 h-4 shrink-0 text-emerald-400" />
          )}
          <span>{message.text}</span>
        </div>
      )}

      {isLoading ? (
        <div className="grid grid-cols-1 lg:grid-cols-4 gap-6" aria-busy="true">
          <div className="h-56 rounded-xl bg-slate-900 border border-slate-800 animate-pulse" />
          <div className="lg:col-span-3 h-96 rounded-xl bg-slate-900 border border-slate-800 animate-pulse" />
        </div>
      ) : (
        <>
          {subTab === 'config' && (
            <div className="grid grid-cols-1 lg:grid-cols-4 gap-6">
              <div className="lg:col-span-1 bg-slate-900 border border-slate-800 rounded-xl p-3 space-y-1.5 self-start">
                <div className="px-3 py-2 text-xs font-semibold uppercase tracking-wider text-slate-400">
                  File Cấu Hình ({configFiles.length})
                </div>
                {configFiles.map((f) => (
                  <button
                    type="button"
                    key={f.name}
                    onClick={() => handleSelectConfigFile(f.name)}
                    className={`w-full text-left p-2.5 rounded-lg text-xs transition flex flex-col space-y-1 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-sky-500 ${
                      selectedConfigFile === f.name
                        ? 'bg-sky-500/15 text-sky-300 border border-sky-500/30 font-semibold'
                        : 'text-slate-300 hover:bg-slate-800/60 hover:text-white border border-transparent'
                    }`}
                  >
                    <div className="flex items-center space-x-2">
                      <FileCode className="w-4 h-4 shrink-0" />
                      <span className="truncate">{f.name}</span>
                    </div>
                    <span className="text-[11px] opacity-80 font-mono truncate pl-6 tabular-nums">
                      {f.size} bytes
                    </span>
                  </button>
                ))}
              </div>

              <div className="lg:col-span-3 bg-slate-900 border border-slate-800 rounded-xl overflow-hidden flex flex-col">
                {selectedConfigFile ? (
                  <div className="flex-1 flex flex-col">
                    <div className="p-4 bg-slate-950 border-b border-slate-800 flex items-center justify-between gap-4">
                      <div>
                        <div className="flex items-center gap-2 text-sm font-bold text-white">
                          <FileCode className="h-4 w-4 text-sky-400" />
                          {currentFileObj?.metadata?.title || selectedConfigFile}
                        </div>
                        <div className="mt-1 font-mono text-[11px] text-slate-400">
                          config/profiles/{activeProfile}/{selectedConfigFile}
                        </div>
                      </div>
                      <button
                        type="button"
                        onClick={handleSaveConfig}
                        disabled={!activeProfile || isSaving}
                        className="px-4 py-2 rounded-lg text-xs font-semibold bg-emerald-600 hover:bg-emerald-500 disabled:opacity-50 text-white focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-emerald-400 transition flex items-center space-x-1.5"
                      >
                        <Save className="w-3.5 h-3.5" />
                        <span>{isSaving ? 'Đang lưu...' : 'Lưu cấu hình'}</span>
                      </button>
                    </div>
                    {currentFileObj?.metadata?.description && (
                      <div className="border-b border-slate-800 bg-slate-900/80 px-5 py-3 text-xs leading-relaxed text-slate-300">
                        {currentFileObj.metadata.description}
                      </div>
                    )}
                    {currentFileObj?.form_schema ? (
                      <ConfigFieldEditor
                        schema={currentFileObj.form_schema}
                        values={parameterValues}
                        disabled={!activeProfile || isSaving}
                        onChange={(key, value) => setParameterValues({ ...parameterValues, [key]: value })}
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
                  <div className="p-12 text-center text-slate-400 text-sm">
                    Chọn một file cấu hình bên trái để xem nội dung.
                  </div>
                )}
              </div>
            </div>
          )}

          {subTab === 'prompts' && (
            <div className="grid grid-cols-1 lg:grid-cols-4 gap-6">
              <div className="lg:col-span-1 bg-slate-900 border border-slate-800 rounded-xl p-3 space-y-1.5 self-start">
                <div className="px-3 py-2 text-xs font-semibold uppercase tracking-wider text-slate-400">
                  System Prompts ({Object.keys(prompts).length})
                </div>
                {Object.keys(prompts).map((name) => (
                  <button
                    type="button"
                    key={name}
                    onClick={() => handleSelectPrompt(name)}
                    className={`w-full text-left p-2.5 rounded-lg text-xs transition flex flex-col space-y-1 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-sky-500 ${
                      selectedPrompt === name
                        ? 'bg-sky-500/15 text-sky-300 border border-sky-500/30 font-semibold'
                        : 'text-slate-300 hover:bg-slate-800/60 hover:text-white border border-transparent'
                    }`}
                  >
                    <div className="flex items-center space-x-2">
                      <FileText className="w-4 h-4 shrink-0" />
                      <span className="truncate">{name}</span>
                    </div>
                  </button>
                ))}
              </div>

              <div className="lg:col-span-3 bg-slate-900 border border-slate-800 rounded-xl overflow-hidden flex flex-col">
                {selectedPrompt ? (
                  <div className="flex-1 flex flex-col">
                    <div className="p-4 bg-slate-950 border-b border-slate-800 flex items-center justify-between gap-4">
                      <span className="text-sm font-bold text-white font-mono">
                        config/profiles/{activeProfile}/prompts/{selectedPrompt}
                      </span>
                      <button
                        type="button"
                        onClick={handleSavePrompt}
                        disabled={!activeProfile || isSaving}
                        className="px-4 py-2 rounded-lg text-xs font-semibold bg-emerald-600 hover:bg-emerald-500 disabled:opacity-50 text-white focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-emerald-400 transition flex items-center space-x-1.5"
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
                  <div className="p-12 text-center text-slate-400 text-sm">
                    Chọn một prompt bên trái để xem và chỉnh sửa.
                  </div>
                )}
              </div>
            </div>
          )}

          {subTab === 'secrets' && (
            <div className="bg-slate-900 border border-slate-800 rounded-xl p-6 space-y-4">
              <div className="flex items-center space-x-2">
                <Lock className="w-5 h-5 text-sky-400" />
                <h3 className="text-sm font-bold text-white">
                  Trạng thái biến môi trường bảo mật
                </h3>
              </div>
              <p className="text-xs text-slate-300 leading-relaxed max-w-[72ch]">
                Theo nguyên tắc an toàn của MBI, hệ thống chỉ hiển thị trạng thái đã cấu hình hay chưa (configured/missing) và không hiển thị hoặc cho phép sửa giá trị bí mật trực tiếp qua giao diện web.
              </p>

              <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 gap-4 pt-2">
                {Object.entries(secrets).map(([key, state]) => (
                  <div
                    key={key}
                    className="p-4 bg-slate-950 rounded-xl border border-slate-800 flex items-center justify-between"
                  >
                    <div className="font-mono text-xs text-slate-200 truncate pr-2">{key}</div>
                    <span
                      className={`px-2.5 py-0.5 rounded-full text-[11px] font-semibold uppercase tracking-wider ${
                        state === 'configured'
                          ? 'bg-emerald-500/10 text-emerald-300 border border-emerald-500/20'
                          : 'bg-rose-500/10 text-rose-300 border border-rose-500/20'
                      }`}
                    >
                      {state}
                    </span>
                  </div>
                ))}
                {Object.keys(secrets).length === 0 && (
                  <div className="text-xs text-slate-400 py-4 col-span-full">
                    Không tìm thấy biến bảo mật nào được định nghĩa cho profile này.
                  </div>
                )}
              </div>
            </div>
          )}
        </>
      )}

      <ConfirmModal
        isOpen={pendingSwitch !== null}
        onClose={() => setPendingSwitch(null)}
        onConfirm={() => {
          const next = pendingSwitch;
          setPendingSwitch(null);
          next?.apply();
        }}
        title="Hủy thay đổi chưa lưu?"
        message={`Bạn đang có chỉnh sửa chưa lưu. Nếu ${pendingSwitch?.label || 'chuyển sang mục khác'}, các thay đổi này sẽ bị mất.`}
        confirmText="Bỏ thay đổi"
        confirmVariant="warning"
      />
    </div>
  );
};
