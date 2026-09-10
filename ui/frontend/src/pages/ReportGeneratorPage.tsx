import React, { useState } from 'react';
import {
  FileText,
  Globe,
  Sparkles,
  Download,
  CheckCircle2,
  AlertCircle,
  Plus,
  Trash2,
  Image as ImageIcon,
  Layers,
} from 'lucide-react';
import { ScrapedArticle } from '../types';
import { api } from '../api';
import { reportFilename } from '../lib/report_filename';

const QUALIFIER_OPTIONS = [
  { value: '', label: 'None' },
  { value: 'Lỗ hổng đang được khai thác ngoài thực tế bởi tin tặc.', label: 'Đang được khai thác thực tế' },
  { value: 'Lỗ hổng hiện chưa có bản vá từ nhà phát hành.', label: 'Chưa có bản vá từ nhà phát hành' },
  { value: 'Lỗ hổng đã có mã khai thác được công bố trên không gian mạng.', label: 'Đã công bố mã khai thác' },
  { value: 'Lỗ hổng đã có phân tích chi tiết được công bố trên không gian mạng.', label: 'Đã công bố phân tích chi tiết' },
];

interface ReportGeneratorPageProps {
  activeProfile: string;
}

export const ReportGeneratorPage: React.FC<ReportGeneratorPageProps> = ({
  activeProfile,
}) => {
  const [reportType, setReportType] = useState<'vulnerability' | 'malware'>('vulnerability');
  const [sourceUrl, setSourceUrl] = useState('');
  const [rawSourceText, setRawSourceText] = useState('');
  const [scrapedData, setScrapedData] = useState<ScrapedArticle | null>(null);

  const [isScraping, setIsScraping] = useState(false);
  const [isDrafting, setIsDrafting] = useState(false);
  const [isRendering, setIsRendering] = useState(false);
  const [statusMessage, setStatusMessage] = useState<{ text: string; isError: boolean } | null>(null);

  // Structured Draft Data
  const [draftData, setDraftData] = useState<any>(null);

  const handleScrape = async () => {
    const url = sourceUrl.trim();
    const text = rawSourceText.trim();
    if (!url && !text) {
      alert('Vui lòng nhập URL bài viết hoặc dán văn bản phân tích kỹ thuật.');
      return;
    }
    try {
      setIsScraping(true);
      setStatusMessage(null);
      setScrapedData(null);
      if (url) setRawSourceText('');
      const article = await api.scrapeContent(url || undefined, url ? undefined : text);
      if (!article.raw_text?.trim()) {
        throw new Error('Không trích xuất được nội dung bài viết.');
      }
      setScrapedData(article);
      if (url) {
        setRawSourceText(article.raw_text);
      }
      setStatusMessage({
        text: `Đã trích xuất ${article.raw_text.length.toLocaleString()} ký tự Markdown từ "${article.title}"`,
        isError: false,
      });
    } catch (err: any) {
      setStatusMessage({ text: `Lỗi cào dữ liệu: ${err.message}`, isError: true });
    } finally {
      setIsScraping(false);
    }
  };

  const handleDraft = async () => {
    const textToUse = rawSourceText.trim() || scrapedData?.raw_text?.trim();
    if (!textToUse) {
      alert('Chưa có nội dung văn bản để AI phân tích và soạn thảo.');
      return;
    }
    try {
      setIsDrafting(true);
      setStatusMessage(null);
      const res = await api.draftReport(
        reportType,
        textToUse,
        scrapedData?.title,
        sourceUrl,
        activeProfile
      );
      setDraftData(res.report);
      setStatusMessage({ text: 'Bản thảo báo cáo đã được AI tạo thành công!', isError: false });
    } catch (err: any) {
      setStatusMessage({ text: `Lỗi soạn thảo AI: ${err.message}`, isError: true });
    } finally {
      setIsDrafting(false);
    }
  };

  const handleRenderDocx = async () => {
    if (!draftData) {
      alert('Vui lòng soạn thảo báo cáo trước khi xuất file Word.');
      return;
    }
    try {
      setIsRendering(true);
      const blob = await api.renderReport(reportType, draftData);
      const filename = reportFilename(draftData.report_id || '', draftData.title || draftData.name || '');
      const url = window.URL.createObjectURL(blob);
      const a = document.createElement('a');
      a.href = url;
      a.download = filename;
      document.body.appendChild(a);
      a.click();
      document.body.removeChild(a);
      window.URL.revokeObjectURL(url);
      setStatusMessage({ text: `Đã tải về file: ${filename}`, isError: false });
    } catch (err: any) {
      setStatusMessage({ text: `Lỗi xuất file Word: ${err.message}`, isError: true });
    } finally {
      setIsRendering(false);
    }
  };

  return (
    <div className="space-y-8 max-w-6xl mx-auto">
      {/* Page Title */}
      <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-4">
        <div>
          <div className="flex items-center space-x-2">
            <h2 className="text-xl font-bold text-white tracking-wide">
              Khởi Tạo & Biên Tập Báo Cáo Kỹ Thuật (AI Report Studio)
            </h2>
            <span className="px-2 py-0.5 rounded text-xs font-semibold uppercase bg-sky-500/20 text-sky-400 border border-sky-500/30">
              {activeProfile.toUpperCase()}
            </span>
          </div>
          <p className="text-xs text-slate-400 mt-1">
            Trích xuất bài viết từ web, tự động tạo cấu trúc báo cáo bằng AI và xuất văn bản Word (.docx) chuẩn hóa.
          </p>
        </div>

        {/* Report Type Switcher */}
        <div className="flex items-center bg-slate-900 border border-slate-800 rounded-lg p-1">
          <button
            onClick={() => {
              setReportType('vulnerability');
              setDraftData(null);
            }}
            className={`px-3 py-1.5 rounded-md text-xs font-medium transition ${
              reportType === 'vulnerability'
                ? 'bg-sky-600 text-white shadow-sm'
                : 'text-slate-400 hover:text-slate-200'
            }`}
          >
            Lỗ hổng bảo mật (Vulnerability)
          </button>
          <button
            onClick={() => {
              setReportType('malware');
              setDraftData(null);
            }}
            className={`px-3 py-1.5 rounded-md text-xs font-medium transition ${
              reportType === 'malware'
                ? 'bg-sky-600 text-white shadow-sm'
                : 'text-slate-400 hover:text-slate-200'
            }`}
          >
            Mã độc tấn công (Malware)
          </button>
        </div>
      </div>

      {statusMessage && (
        <div
          className={`p-3.5 rounded-xl text-xs flex items-center space-x-2 ${
            statusMessage.isError
              ? 'bg-rose-500/10 border border-rose-500/30 text-rose-300'
              : 'bg-emerald-500/10 border border-emerald-500/30 text-emerald-300'
          }`}
        >
          {statusMessage.isError ? (
            <AlertCircle className="w-4 h-4 shrink-0" />
          ) : (
            <CheckCircle2 className="w-4 h-4 shrink-0" />
          )}
          <span>{statusMessage.text}</span>
        </div>
      )}

      {/* Step 1: Article Source Extraction */}
      <div className="bg-slate-900/70 border border-slate-800 rounded-xl p-5 space-y-4 shadow-sm">
        <h3 className="text-sm font-bold text-slate-200 uppercase tracking-wider flex items-center space-x-2">
          <Globe className="w-4 h-4 text-sky-400" />
          <span>Bước 1: Nguồn Bài Viết Kỹ Thuật</span>
        </h3>

        <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
          <div>
            <label className="block text-xs font-medium text-slate-300 mb-1">
              Đường dẫn bài viết (URL)
            </label>
            <div className="flex space-x-2">
              <input
                type="url"
                placeholder="https://thehackernews.com/..."
                value={sourceUrl}
                onChange={(e) => setSourceUrl(e.target.value)}
                className="flex-1 bg-slate-950 border border-slate-800 rounded-lg px-3 py-2 text-xs text-slate-200 focus:outline-none focus:border-sky-500"
              />
              <button
                onClick={handleScrape}
                disabled={isScraping || (!sourceUrl.trim() && !rawSourceText.trim())}
                className="px-4 py-2 rounded-lg text-xs font-semibold bg-slate-800 hover:bg-slate-700 text-slate-200 border border-slate-700 transition flex items-center space-x-1.5"
              >
                {isScraping && <span className="w-3.5 h-3.5 border-2 border-slate-400 border-t-white rounded-full animate-spin" />}
                <span>{sourceUrl.trim() ? 'Tải & trích xuất' : 'Chuẩn hoá nội dung'}</span>
              </button>
            </div>
          </div>

          <div>
            <label className="block text-xs font-medium text-slate-300 mb-1">
              Nội dung Markdown phân tích
            </label>
            <textarea
              rows={4}
              placeholder="Dán nội dung chi tiết bài viết kỹ thuật..."
              value={rawSourceText}
              onChange={(e) => setRawSourceText(e.target.value)}
              className="w-full bg-slate-950 border border-slate-800 rounded-lg p-3 text-xs text-slate-200 focus:outline-none focus:border-sky-500"
            />
          </div>
        </div>

        {scrapedData && (
          <div className="pt-2 flex items-center justify-between text-xs text-slate-400 border-t border-slate-800/80">
            <div>
              Tiêu đề: <strong className="text-slate-200">{scrapedData.title}</strong> ({scrapedData.paragraphs.length} đoạn văn)
            </div>
            {scrapedData.images.length > 0 && (
              <div className="flex items-center space-x-1 text-sky-400">
                <ImageIcon className="w-3.5 h-3.5" />
                <span>Tìm thấy {scrapedData.images.length} hình ảnh</span>
              </div>
            )}
          </div>
        )}

        <div className="pt-2 flex justify-end">
          <button
            onClick={handleDraft}
            disabled={isDrafting || (!rawSourceText && !scrapedData)}
            className="px-5 py-2.5 rounded-lg text-xs font-semibold bg-gradient-to-r from-sky-600 to-indigo-600 hover:from-sky-500 hover:to-indigo-500 text-white transition shadow-lg shadow-sky-600/20 flex items-center space-x-2"
          >
            {isDrafting ? (
              <span className="w-4 h-4 border-2 border-white/30 border-t-white rounded-full animate-spin" />
            ) : (
              <Sparkles className="w-4 h-4" />
            )}
            <span>Tạo Bản Thảo Báo Cáo AI (Bước 2)</span>
          </button>
        </div>
      </div>

      {/* Step 2: Structured Review & Export */}
      {draftData && (
        <div className="bg-slate-900/70 border border-slate-800 rounded-xl p-6 space-y-6 shadow-sm">
          <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-4 pb-4 border-b border-slate-800">
            <h3 className="text-sm font-bold text-slate-200 uppercase tracking-wider flex items-center space-x-2">
              <FileText className="w-4 h-4 text-emerald-400" />
              <span>Bước 3: Biên Tập Chi Tiết & Xuất Bản</span>
            </h3>

            <button
              onClick={handleRenderDocx}
              disabled={isRendering}
              className="px-5 py-2.5 rounded-lg text-xs font-semibold bg-emerald-600 hover:bg-emerald-500 text-white transition shadow-lg shadow-emerald-600/20 flex items-center space-x-2"
            >
              {isRendering ? (
                <span className="w-4 h-4 border-2 border-white/30 border-t-white rounded-full animate-spin" />
              ) : (
                <Download className="w-4 h-4" />
              )}
              <span>Tải Xuống Báo Cáo Word (.docx)</span>
            </button>
          </div>

          {/* Form Fields for Vulnerability */}
          {reportType === 'vulnerability' ? (
            <div className="space-y-4">
              <div className="grid grid-cols-1 md:grid-cols-3 gap-4">
                <div>
                  <label className="block text-xs font-medium text-slate-400 mb-1">Mã Báo Cáo</label>
                  <input
                    type="text"
                    value={draftData.report_id || ''}
                    onChange={(e) => setDraftData({ ...draftData, report_id: e.target.value })}
                    className="w-full bg-slate-950 border border-slate-800 rounded-lg p-2 text-xs text-slate-200 focus:outline-none focus:border-sky-500 font-mono"
                  />
                </div>
                <div>
                  <label className="block text-xs font-medium text-slate-400 mb-1">Ngày Báo Cáo</label>
                  <input
                    type="text"
                    value={draftData.date_str || ''}
                    onChange={(e) => setDraftData({ ...draftData, date_str: e.target.value })}
                    className="w-full bg-slate-950 border border-slate-800 rounded-lg p-2 text-xs text-slate-200 focus:outline-none focus:border-sky-500"
                  />
                </div>
                <div>
                  <label className="block text-xs font-medium text-slate-400 mb-1">Mức Độ Cảnh Báo</label>
                  <select
                    value={draftData.severity || 'Nghiêm trọng'}
                    onChange={(e) => setDraftData({ ...draftData, severity: e.target.value })}
                    className="w-full bg-slate-950 border border-slate-800 rounded-lg p-2 text-xs text-slate-200 focus:outline-none focus:border-sky-500"
                  >
                    <option value="Nghiêm trọng">Nghiêm trọng</option>
                    <option value="Cao">Cao</option>
                    <option value="Trung bình">Trung bình</option>
                    <option value="Thấp">Thấp</option>
                  </select>
                </div>
              </div>

              <div>
                <label className="block text-xs font-medium text-slate-400 mb-1">Tiêu Đề Báo Cáo</label>
                <input
                  type="text"
                  value={draftData.title || ''}
                  onChange={(e) => setDraftData({ ...draftData, title: e.target.value })}
                  className="w-full bg-slate-950 border border-slate-800 rounded-lg p-2 text-xs text-slate-200 focus:outline-none focus:border-sky-500"
                />
              </div>

              <div>
                <label className="block text-xs font-medium text-slate-400 mb-1">Sản Phẩm Bị Ảnh Hưởng</label>
                <input
                  type="text"
                  value={draftData.products || ''}
                  onChange={(e) => setDraftData({ ...draftData, products: e.target.value })}
                  className="w-full bg-slate-950 border border-slate-800 rounded-lg p-2 text-xs text-slate-200 focus:outline-none focus:border-sky-500"
                />
              </div>

              <div>
                <label className="block text-xs font-medium text-slate-400 mb-1">Tóm Tắt Tổng Quan</label>
                <textarea
                  rows={3}
                  value={draftData.summary || ''}
                  onChange={(e) => setDraftData({ ...draftData, summary: e.target.value })}
                  className="w-full bg-slate-950 border border-slate-800 rounded-lg p-2 text-xs text-slate-200 focus:outline-none focus:border-sky-500"
                />
              </div>

              <div>
                <label className="block text-xs font-medium text-slate-400 mb-1">Câu Định Tính Hậu Quả</label>
                <select
                  value={draftData.qualifier_sentence || ''}
                  onChange={(e) => setDraftData({ ...draftData, qualifier_sentence: e.target.value })}
                  className="w-full bg-slate-950 border border-slate-800 rounded-lg p-2 text-xs text-slate-200 focus:outline-none focus:border-sky-500"
                >
                  {QUALIFIER_OPTIONS.map((option) => (
                    <option key={option.value || 'none'} value={option.value}>{option.label}</option>
                  ))}
                </select>
              </div>

              {/* CVEs List */}
              <div className="space-y-3 pt-2">
                <div className="flex items-center justify-between">
                  <h4 className="text-xs font-bold text-slate-300 uppercase tracking-wider">
                    Danh Sách Lỗ Hổng Chi Tiết ({draftData.cve_list?.length || 0})
                  </h4>
                </div>
                {draftData.cve_list?.map((cve: any, idx: number) => (
                  <div key={idx} className="p-3 bg-slate-950 rounded-lg border border-slate-800 space-y-2">
                    <div className="flex items-center space-x-3">
                      <span className="font-mono text-xs font-bold text-sky-400">{cve.cve_id}</span>
                      <span className="text-xs text-amber-400 font-mono">CVSS: {cve.cvss}</span>
                      <span className="text-xs text-slate-300 font-semibold">{cve.name}</span>
                    </div>
                    <p className="text-xs text-slate-400">
                      {cve.detail_paragraphs?.join(' ')}
                    </p>
                  </div>
                ))}
              </div>
            </div>
          ) : (
            /* Form Fields for Malware */
            <div className="space-y-4">
              <div className="grid grid-cols-1 md:grid-cols-3 gap-4">
                <div>
                  <label className="block text-xs font-medium text-slate-400 mb-1">Mã Báo Cáo</label>
                  <input
                    type="text"
                    value={draftData.report_id || ''}
                    onChange={(e) => setDraftData({ ...draftData, report_id: e.target.value })}
                    className="w-full bg-slate-950 border border-slate-800 rounded-lg p-2 text-xs text-slate-200 font-mono"
                  />
                </div>
                <div>
                  <label className="block text-xs font-medium text-slate-400 mb-1">Tiêu Đề Báo Cáo</label>
                  <input
                    type="text"
                    value={draftData.name || ''}
                    onChange={(e) => setDraftData({ ...draftData, name: e.target.value })}
                    className="w-full bg-slate-950 border border-slate-800 rounded-lg p-2 text-xs text-slate-200"
                  />
                </div>
                <div>
                  <label className="block text-xs font-medium text-slate-400 mb-1">Khu Vực Ảnh Hưởng</label>
                  <input
                    type="text"
                    value={draftData.region || 'Toàn cầu'}
                    onChange={(e) => setDraftData({ ...draftData, region: e.target.value })}
                    className="w-full bg-slate-950 border border-slate-800 rounded-lg p-2 text-xs text-slate-200"
                  />
                </div>
              </div>

              <div>
                <label className="block text-xs font-medium text-slate-400 mb-1">Tóm Tắt Hoạt Động Mã Độc</label>
                <textarea
                  rows={3}
                  value={draftData.summary || ''}
                  onChange={(e) => setDraftData({ ...draftData, summary: e.target.value })}
                  className="w-full bg-slate-950 border border-slate-800 rounded-lg p-2 text-xs text-slate-200"
                />
              </div>

              <div>
                <label className="block text-xs font-medium text-slate-400 mb-1">Nội Dung Phân Tích Chi Tiết</label>
                <textarea
                  rows={12}
                  value={(draftData.analysis_paragraphs || []).join('\n\n')}
                  onChange={(e) => setDraftData({
                    ...draftData,
                    analysis_paragraphs: e.target.value.split(/\n\s*\n/).map((item: string) => item.trim()).filter(Boolean),
                  })}
                  className="w-full bg-slate-950 border border-slate-800 rounded-lg p-2 text-xs leading-6 text-slate-200"
                />
              </div>

              <div>
                <label className="block text-xs font-medium text-slate-400 mb-1">Khuyến Nghị</label>
                <textarea
                  rows={4}
                  value={draftData.recommendations || ''}
                  onChange={(e) => setDraftData({ ...draftData, recommendations: e.target.value })}
                  className="w-full bg-slate-950 border border-slate-800 rounded-lg p-2 text-xs text-slate-200"
                />
              </div>

              {/* IOCs Summary */}
              <div className="grid grid-cols-1 sm:grid-cols-3 gap-3 pt-2">
                <div className="p-3 bg-slate-950 rounded-lg border border-slate-800 text-xs">
                  <div className="text-slate-400 font-medium mb-1">Hashes (SHA256):</div>
                  <div className="font-mono text-sky-400 truncate">
                    {draftData.sha256_list?.length || 0} hashes
                  </div>
                </div>
                <div className="p-3 bg-slate-950 rounded-lg border border-slate-800 text-xs">
                  <div className="text-slate-400 font-medium mb-1">Domains C2:</div>
                  <div className="font-mono text-sky-400 truncate">
                    {draftData.domains_list?.length || 0} domains
                  </div>
                </div>
                <div className="p-3 bg-slate-950 rounded-lg border border-slate-800 text-xs">
                  <div className="text-slate-400 font-medium mb-1">IPs Độc Hại:</div>
                  <div className="font-mono text-sky-400 truncate">
                    {draftData.ips_list?.length || 0} IPs
                  </div>
                </div>
              </div>

              <details className="rounded-lg border border-slate-800 bg-slate-950 p-3 text-xs text-slate-300">
                <summary className="cursor-pointer font-medium">IOC trích xuất ({(draftData.md5_list?.length || 0) + (draftData.sha1_list?.length || 0) + (draftData.sha256_list?.length || 0) + (draftData.domains_list?.length || 0) + (draftData.ips_list?.length || 0)})</summary>
                <pre className="mt-3 max-h-48 overflow-auto whitespace-pre-wrap font-mono text-[11px] text-sky-300">{[
                  ...draftData.md5_list || [], ...draftData.sha1_list || [], ...draftData.sha256_list || [],
                  ...draftData.domains_list || [], ...draftData.ips_list || [],
                ].join('\n') || 'Không có IOC được trích xuất.'}</pre>
              </details>
            </div>
          )}
        </div>
      )}
    </div>
  );
};
