import React from 'react';
import { AlertTriangle, X } from 'lucide-react';

interface ConfirmModalProps {
  isOpen: boolean;
  onClose: () => void;
  onConfirm: () => void;
  title: string;
  message: string;
  profileId?: string;
  systemdUnit?: string;
  sideEffects?: string[];
  confirmText?: string;
  confirmVariant?: 'danger' | 'warning' | 'primary';
  isLoading?: boolean;
}

export const ConfirmModal: React.FC<ConfirmModalProps> = ({
  isOpen,
  onClose,
  onConfirm,
  title,
  message,
  profileId,
  systemdUnit,
  sideEffects,
  confirmText = 'Xác nhận thực hiện',
  confirmVariant = 'warning',
  isLoading = false,
}) => {
  if (!isOpen) return null;

  const getButtonClass = () => {
    switch (confirmVariant) {
      case 'danger':
        return 'bg-rose-600 hover:bg-rose-500 text-white';
      case 'warning':
        return 'bg-amber-600 hover:bg-amber-500 text-white';
      default:
        return 'bg-sky-600 hover:bg-sky-500 text-white';
    }
  };

  return (
    <div className="fixed inset-0 z-50 bg-black/70 backdrop-blur-sm flex items-center justify-center p-4">
      <div className="bg-slate-900 border border-slate-800 rounded-xl shadow-2xl max-w-md w-full p-6 space-y-4 animate-in fade-in zoom-in-95">
        <div className="flex items-start justify-between">
          <div className="flex items-center space-x-3">
            <div className="p-2.5 rounded-lg bg-amber-500/10 text-amber-400 border border-amber-500/20">
              <AlertTriangle className="w-5 h-5" />
            </div>
            <h3 className="text-base font-bold text-slate-100">{title}</h3>
          </div>
          <button
            onClick={onClose}
            disabled={isLoading}
            className="text-slate-400 hover:text-white p-1"
          >
            <X className="w-5 h-5" />
          </button>
        </div>

        <p className="text-sm text-slate-300 leading-relaxed">{message}</p>

        {(profileId || systemdUnit || (sideEffects && sideEffects.length > 0)) && (
          <div className="p-3 bg-slate-950/80 rounded-lg border border-slate-800 text-xs space-y-1.5 font-mono">
            {profileId && (
              <div className="flex justify-between">
                <span className="text-slate-400">Profile / Kênh:</span>
                <span className="font-bold text-sky-400 uppercase">{profileId}</span>
              </div>
            )}
            {systemdUnit && (
              <div className="flex justify-between">
                <span className="text-slate-400">Tiến trình / Dịch vụ:</span>
                <span className="text-amber-400">{systemdUnit}</span>
              </div>
            )}
            {sideEffects && sideEffects.length > 0 && (
              <div className="pt-1">
                <span className="text-slate-400 block mb-1">Tác động hệ thống:</span>
                <ul className="list-disc list-inside text-slate-300 space-y-0.5">
                  {sideEffects.map((eff, i) => (
                    <li key={i}>{eff}</li>
                  ))}
                </ul>
              </div>
            )}
          </div>
        )}

        <div className="pt-3 flex items-center justify-end space-x-3">
          <button
            onClick={onClose}
            disabled={isLoading}
            className="px-4 py-2 text-sm font-medium rounded-lg text-slate-300 hover:bg-slate-800 transition"
          >
            Hủy bỏ
          </button>
          <button
            onClick={onConfirm}
            disabled={isLoading}
            className={`px-4 py-2 text-sm font-semibold rounded-lg shadow-md transition flex items-center space-x-2 ${getButtonClass()}`}
          >
            {isLoading && (
              <span className="w-3.5 h-3.5 border-2 border-white/30 border-t-white rounded-full animate-spin" />
            )}
            <span>{confirmText}</span>
          </button>
        </div>
      </div>
    </div>
  );
};
