import React from 'react';
import { AlertTriangle } from 'lucide-react';
import { Modal } from './Modal';

interface ConfirmModalProps {
  isOpen: boolean;
  onClose: () => void;
  onConfirm: () => void;
  title: string;
  message: string;
  profileId?: string;
  targetUnit?: string;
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
  targetUnit,
  sideEffects,
  confirmText = 'Xác nhận thực hiện',
  confirmVariant = 'warning',
  isLoading = false,
}) => {
  const getButtonClass = () => {
    switch (confirmVariant) {
      case 'danger':
        return 'bg-rose-600 hover:bg-rose-500 text-white focus-visible:ring-rose-400';
      case 'warning':
        return 'bg-amber-600 hover:bg-amber-500 text-white focus-visible:ring-amber-400';
      default:
        return 'bg-sky-600 hover:bg-sky-500 text-white focus-visible:ring-sky-400';
    }
  };

  return (
    <Modal
      isOpen={isOpen}
      onClose={onClose}
      title={title}
      disableClose={isLoading}
      maxWidthClass="max-w-md"
      icon={
        <div className="p-2 rounded-lg bg-amber-500/10 text-amber-400 border border-amber-500/20">
          <AlertTriangle className="w-5 h-5" />
        </div>
      }
      footer={
        <>
          <button
            type="button"
            onClick={onClose}
            disabled={isLoading}
            className="px-4 py-2 text-sm font-medium rounded-lg text-slate-300 hover:bg-slate-800 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-sky-500 transition"
          >
            Hủy bỏ
          </button>
          <button
            type="button"
            onClick={onConfirm}
            disabled={isLoading}
            className={`px-4 py-2 text-sm font-semibold rounded-lg shadow-sm focus-visible:outline-none focus-visible:ring-2 transition flex items-center space-x-2 ${getButtonClass()}`}
          >
            {isLoading && (
              <span className="w-3.5 h-3.5 border-2 border-white/30 border-t-white rounded-full animate-spin" />
            )}
            <span>{confirmText}</span>
          </button>
        </>
      }
    >
      <div className="space-y-4">
        <p className="text-sm text-slate-300 leading-relaxed">{message}</p>

        {(profileId || targetUnit || (sideEffects && sideEffects.length > 0)) && (
          <div className="p-3 bg-slate-950/80 rounded-lg border border-slate-800 text-xs space-y-1.5 font-mono">
            {profileId && (
              <div className="flex justify-between gap-2">
                <span className="text-slate-400">Profile / Kênh:</span>
                <span className="font-bold text-sky-400 uppercase">{profileId}</span>
              </div>
            )}
            {targetUnit && (
              <div className="flex justify-between gap-2">
                <span className="text-slate-400">Mục tiêu thực thi:</span>
                <span className="text-amber-300 text-right">{targetUnit}</span>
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
      </div>
    </Modal>
  );
};
