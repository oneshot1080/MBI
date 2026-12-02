import React, { useState, useEffect } from 'react';
import {
  FileText,
  Globe,
  Sparkles,
  Download,
  CheckCircle2,
  AlertCircle,
  Image as ImageIcon,
  Loader2,
} from 'lucide-react';
import { ScrapedArticle } from '../types';
import { api } from '../api';
import { reportFilename } from '../lib/report_filename';
import { ConfirmModal } from '../components/ConfirmModal';
import { useToast } from '../lib/ToastContext';

const QUALIFIER_OPTIONS = [
  { value: '', label: 'None' },
  { value: 'Lỗ hổng đang được khai thác ngoài thực tế bởi tin tặc.', label: 'Đang được khai thác thực tế' },
  { value: 'Lỗ hổng hiện chưa có bản vá từ nhà phát hành.', label: 'Chưa có bản vá từ nhà phát hành' },
  { value: 'Lỗ hổng đã có mã khai thác được công bố trên không gian mạng.', label: 'Đã công bố mã khai thác' },
  { value: 'Lỗ hổng đã có phân tích chi tiết được công bố trên không gian mạng.', label: 'Đã công bố phân tích chi tiết' },
];

interface ReportGeneratorPageProps {
  activeProfile: string;
  onDirtyChange?: (isDirty: boolean, label?: string) => void;
}

type ReportType = 'vulnerability' | 'malware' | 'patch_tuesday' | 'fortinet_patch' | 'mongodb_patch' | 'vendor_patch';

const ReportPreview: React.FC<{ type: ReportType; data: any }> = ({ type, data }) => {
  if (type === 'patch_tuesday' || type === 'fortinet_patch') {
    return <CycleReportPreview type={type} data={data} />;
  }
  if (type === 'mongodb_patch') {
    return <MongoDBPatchPreview data={data} />;
  }
  if (type === 'vendor_patch') {
    return <VendorPatchPreview data={data} />;
  }
  const versionGroups = data.affected_versions?.length
    ? data.affected_versions
    : data.versions_list?.length
      ? [{ product: data.products, versions: data.versions_list }]
      : [];

  return (
    <section className="space-y-3">
      <h3 className="text-sm font-semibold text-slate-200">Bản xem trước trong trình duyệt</h3>
      <div className="max-h-[80vh] overflow-auto rounded-xl border border-slate-700 bg-slate-950 p-4 sm:p-8">
        <article className="mx-auto min-h-[297mm] w-full max-w-[210mm] bg-white px-[18mm] py-[20mm] font-serif text-[13pt] leading-7 text-black shadow-2xl">
          <h1 className="mb-2 text-[17pt] font-bold leading-6 text-[#c69300]">
            [{data.report_id}] Cảnh báo về {type === 'vulnerability' ? data.title : data.name}
          </h1>
          <h2 className="mb-1 text-[14pt] font-bold">Tóm tắt cảnh báo</h2>
          <p className="mb-2 text-justify">{type === 'vulnerability'
            ? <>TT.ATTT cảnh báo lỗ hổng mức <strong className="text-red-700">{data.severity}</strong> trên {data.products}. {data.summary}</>
            : <>TT.ATTT cảnh báo về {data.name}. {data.summary}</>}</p>
          {type === 'malware' && (
            <p className="mb-2 text-justify">
              TT.ATTT đánh giá đây là nguy cơ mức <strong className="text-red-700">{data.severity}</strong>.
            </p>
          )}
          {data.qualifier_sentence && <p className="mb-3 text-red-600">{data.qualifier_sentence}</p>}

          {type === 'vulnerability' ? <>
            <h2 className="mb-1 text-[14pt] font-bold">Mô tả về lỗ hổng</h2>
            {(data.cve_list || []).map((cve: any) => <section key={cve.cve_id} className="mb-3">
              <h3 className="font-bold">{cve.cve_id}: Lỗ hổng {cve.name} trên {cve.product || data.products}</h3>
              <p className="font-bold text-red-600">Điểm CVSS: {cve.cvss}</p>
              <p className="font-bold">Chi tiết lỗ hổng:</p>
              {(cve.detail_paragraphs || []).map((paragraph: string, index: number) => <p key={index} className="mb-2 text-justify">{paragraph}</p>)}
              {!!cve.attack_scenarios?.length && <><p className="font-bold">Kịch bản tấn công:</p><ul className="mb-2 list-disc pl-6">{cve.attack_scenarios.map((step: string, index: number) => <li key={index}>{step}</li>)}</ul></>}
            </section>)}
            {!!data.conditions_list?.length && <><h2 className="mb-1 text-[14pt] font-bold">Điều kiện khai thác</h2><ul className="mb-3 list-disc pl-6">{data.conditions_list.map((item: string, index: number) => <li key={index}>{item}</li>)}</ul></>}
            {!!versionGroups.length && <VersionGroups title="Phiên bản bị ảnh hưởng" groups={versionGroups} />}
            {!!(data.fixed_versions?.length || data.recommendations_list?.length) && <>
              <h2 className="mb-1 text-[14pt] font-bold">Khuyến cáo thực hiện</h2>
              {!!data.fixed_versions?.length && data.fixed_versions.map((group: any, gIdx: number) => (
                <div key={`${group.product}-${gIdx}`} className="mb-1">
                  <ul className="list-disc pl-6">
                    <li>
                      Quản trị viên hệ thống thực hiện cập nhật {group.product} lên phiên bản vá lỗi:
                      <ul className="list-[circle] pl-6">
                        {(group.versions || []).map((ver: string, vIdx: number) => <li key={vIdx}>{ver}</li>)}
                      </ul>
                    </li>
                  </ul>
                </div>
              ))}
              {!!data.recommendations_list?.length && <ul className="mb-3 list-disc pl-6">{data.recommendations_list.map((item: string, index: number) => <li key={index}>{item}</li>)}</ul>}
            </>}
          </> : <>
            <h2 className="mb-1 text-[14pt] font-bold">Thông tin về mã độc / chiến dịch tấn công:</h2>
            <p className="mb-2"><strong>Khu vực mục tiêu:</strong> {data.region || 'Toàn cầu'}</p>
            <h2 className="mb-1 text-[14pt] font-bold">Phân tích chi tiết</h2>
            <ul className="list-disc pl-6 space-y-2 mb-3">
              {(data.analysis_paragraphs || []).map((paragraph: string, index: number) => {
                const assignedImg = data.image_assignments?.[index] ?? data.image_assignments?.[String(index)];
                return (
                  <li key={index} className="text-justify">
                    <span>{paragraph}</span>
                    {assignedImg && (
                      <div className="my-2 rounded border border-sky-300 bg-sky-50 px-3 py-1.5 font-sans text-xs text-sky-900">
                        [Ảnh minh họa tự động chèn sau đoạn #{index + 1}: <code>{assignedImg.split('/').pop()}</code>]
                      </div>
                    )}
                  </li>
                );
              })}
            </ul>
            {((data.package_names_list?.length || 0) > 0 || Boolean(data.is_android_malware)) && (
              <section className="mb-3">
                <h2 className="mb-1 text-[14pt] font-bold">Dấu hiệu nhận biết - Android Package name</h2>
                {data.package_names_list?.length ? (
                  <ul className="list-disc pl-6 font-mono text-[11pt]">
                    {data.package_names_list.map((pkg: string) => (
                      <li key={pkg}>{pkg}</li>
                    ))}
                  </ul>
                ) : (
                  <p className="text-xs text-red-700">
                    Chưa ghi nhận (mã độc Android bắt buộc phải có trường Package name).
                  </p>
                )}
              </section>
            )}
            {((data.sha256_list?.length || 0) + (data.md5_list?.length || 0) + (data.sha1_list?.length || 0) > 0) && (
              <section className="mb-3">
                <h2 className="mb-1 text-[14pt] font-bold">Dấu hiệu nhận biết - Mã băm tệp tin</h2>
                <div className="overflow-x-auto">
                  <table className="w-full border-collapse border border-slate-400 text-xs text-left mb-2">
                    <thead>
                      <tr className="bg-slate-100 font-bold">
                        <th className="border border-slate-400 p-1 w-12 text-center">STT</th>
                        <th className="border border-slate-400 p-1 w-20">Loại</th>
                        <th className="border border-slate-400 p-1">Giá trị mã băm</th>
                      </tr>
                    </thead>
                    <tbody>
                      {data.sha256_list?.map((h: string, idx: number) => (
                        <tr key={`sha256-${idx}`}>
                          <td className="border border-slate-400 p-1 text-center">{idx + 1}</td>
                          <td className="border border-slate-400 p-1 font-semibold text-slate-700">SHA-256</td>
                          <td className="border border-slate-400 p-1 font-mono break-all">{h}</td>
                        </tr>
                      ))}
                      {data.sha1_list?.map((h: string, idx: number) => (
                        <tr key={`sha1-${idx}`}>
                          <td className="border border-slate-400 p-1 text-center">-</td>
                          <td className="border border-slate-400 p-1 font-semibold text-slate-700">SHA-1</td>
                          <td className="border border-slate-400 p-1 font-mono break-all">{h}</td>
                        </tr>
                      ))}
                      {data.md5_list?.map((h: string, idx: number) => (
                        <tr key={`md5-${idx}`}>
                          <td className="border border-slate-400 p-1 text-center">-</td>
                          <td className="border border-slate-400 p-1 font-semibold text-slate-700">MD5</td>
                          <td className="border border-slate-400 p-1 font-mono break-all">{h}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              </section>
            )}
            {((data.domains_list?.length || 0) > 0 || (data.ips_list?.length || 0) > 0) && (
              <section className="mb-3">
                <h2 className="mb-1 text-[14pt] font-bold">Dấu hiệu nhận biết - Mạng và máy chủ điều khiển</h2>
                {!!data.domains_list?.length && (
                  <p className="mb-1"><strong>Tên miền:</strong> {data.domains_list.join(', ')}</p>
                )}
                {!!data.ips_list?.length && (
                  <p className="mb-1"><strong>Địa chỉ IP:</strong> {data.ips_list.join(', ')}</p>
                )}
              </section>
            )}
            <h2 className="mb-1 text-[14pt] font-bold">Khuyến cáo thực hiện</h2>
            <p className="mb-3 text-justify">{data.recommendations}</p>
          </>}
          {!!data.reference_urls?.length && <><h2 className="mb-1 text-[14pt] font-bold">Tham khảo tại</h2><ul className="list-disc pl-6 text-blue-700">{data.reference_urls.map((url: string) => <li key={url}><a href={url} target="_blank" rel="noreferrer" className="underline">{url}</a></li>)}</ul></>}
        </article>
      </div>
    </section>
  );
};

const CycleReportPreview: React.FC<{ type: 'patch_tuesday' | 'fortinet_patch'; data: any }> = ({ type, data }) => {
  const counts: Array<[string, number]> = (type === 'patch_tuesday' ? data.breakdown : data.severity_counts) || [];
  return (
    <section className="space-y-3">
      <h3 className="text-sm font-semibold text-slate-200">Bản xem trước trong trình duyệt</h3>
      <div className="max-h-[80vh] overflow-auto rounded-xl border border-slate-700 bg-slate-950 p-4 sm:p-8">
        <article className="mx-auto min-h-[297mm] w-full max-w-[210mm] bg-white px-[18mm] py-[20mm] font-serif text-[13pt] leading-7 text-black shadow-2xl">
          <h1 className="mb-2 text-[17pt] font-bold leading-6 text-[#c69300]">{data.title}</h1>
          <h2 className="mb-1 text-[14pt] font-bold">Tóm tắt cảnh báo</h2>
          <p className="mb-2 text-justify">
            TT.ATTT thông tin về {type === 'patch_tuesday' ? 'các bản vá lỗi Patch Tuesday Microsoft' : 'các lỗ hổng bảo mật Fortinet'},{' '}
            <strong className="text-red-600">{data.total_count}</strong>{' '}
            {type === 'patch_tuesday' ? 'lỗ hổng' : 'advisory'} được liệt kê trong danh sách này.
          </p>
          {type === 'patch_tuesday' && <p className="mb-2 font-bold">Số lượng lỗ hổng của các nhóm như sau:</p>}
          {type === 'fortinet_patch' && <p className="mb-2 font-bold">Số lượng advisory theo mức độ nghiêm trọng như sau:</p>}
          <ul className="list-disc pl-6 mb-3">
            {counts.map(([label, count]: [string, number]) => (
              <li key={label}>{count} {type === 'patch_tuesday' ? `lỗ hổng ${label}` : `advisory mức ${label}`}</li>
            ))}
          </ul>
          {!!data.deep_dives?.length && (
            <>
              <h2 className="mb-1 text-[14pt] font-bold">Mô tả về lỗ hổng</h2>
              {data.deep_dives.map((dive: any) => (
                <section key={dive.cve_id} className="mb-3">
                  <p className="font-bold">{dive.cve_id}: {dive.title_vi}</p>
                  <p className="font-bold text-red-600">Điểm CVSSv3: {dive.cvss}</p>
                  <p className="text-justify">{dive.khai_thac_thanh_cong}</p>
                  {!!dive.dieu_kien?.length && (
                    <><span className="font-bold">Điều kiện khai thác:</span><ul className="list-disc pl-6">{dive.dieu_kien.map((item: string, i: number) => <li key={i}>{item}</li>)}</ul></>
                  )}
                  <p className="mt-1 text-justify">{dive.khuyen_cao}</p>
                  <p className="text-blue-700 break-all">{dive.link}</p>
                </section>
              ))}
            </>
          )}
          <p className="font-bold text-red-600">
            Danh sách tổng hợp {data.total_count} {type === 'patch_tuesday' ? 'lỗ hổng' : 'advisory'} (chi tiết đầy đủ trong file Word).
          </p>
        </article>
      </div>
    </section>
  );
};

const MongoDBPatchPreview: React.FC<{ data: any }> = ({ data }) => {
  const severityPhrase = data.has_critical && data.has_high
    ? 'Cao đến Nghiêm trọng'
    : data.has_critical
      ? 'Nghiêm trọng'
      : 'Cao';
  return (
    <section className="space-y-3">
      <h3 className="text-sm font-semibold text-slate-200">Bản xem trước trong trình duyệt (Landscape Quick Alert)</h3>
      <div className="max-h-[80vh] overflow-auto rounded-xl border border-slate-700 bg-slate-950 p-4 sm:p-8">
        <article className="mx-auto min-h-[210mm] w-full max-w-[297mm] bg-white px-[15mm] py-[15mm] font-serif text-[13pt] leading-7 text-black shadow-2xl">
          <h1 className="mb-2 text-[17pt] font-bold leading-6 text-[#c69300]">{data.title}</h1>
          <h2 className="mb-1 text-[14pt] font-bold">Tóm tắt cảnh báo</h2>
          <p className="mb-3 text-justify">
            TT.ATTT cảnh báo về việc phát hiện một số lỗ hổng bảo mật mới có mức độ từ{' '}
            <strong>{severityPhrase}</strong> ảnh hưởng đến <strong>MongoDB Server</strong>. {data.summary_impact}
          </p>
          <h2 className="mb-2 text-[14pt] font-bold">Mô tả lỗ hổng</h2>
          <div className="overflow-x-auto mb-4">
            <table className="w-full border-collapse border border-slate-400 text-[11pt] text-left">
              <thead>
                <tr className="bg-slate-100 font-bold text-center">
                  <th className="border border-slate-400 p-2 w-40">CVE</th>
                  <th className="border border-slate-400 p-2 w-28">Mức độ</th>
                  <th className="border border-slate-400 p-2">Chi tiết lỗ hổng</th>
                  <th className="border border-slate-400 p-2 w-44">Phiên bản ảnh hưởng</th>
                  <th className="border border-slate-400 p-2 w-36">Tham khảo</th>
                </tr>
              </thead>
              <tbody>
                {(data.table_rows || []).map((row: any, idx: number) => (
                  <tr key={row.cve_id || idx} className="align-top">
                    <td className="border border-slate-400 p-2 text-center font-semibold">{row.cve_id}</td>
                    <td className="border border-slate-400 p-2 text-center">{row.severity_vi}</td>
                    <td className="border border-slate-400 p-2">
                      <p className="mb-1"><strong>Tên lỗ hổng:</strong> {row.ten_lo_hong}</p>
                      <p><strong>Mô tả:</strong> {row.mo_ta}</p>
                    </td>
                    <td className="border border-slate-400 p-2">
                      <p className="font-semibold mb-1">{row.affected_product || 'MongoDB Server:'}</p>
                      <ul className="list-disc pl-4 space-y-0.5">
                        {(row.affected_ranges || []).map((rng: string, rIdx: number) => (
                          <li key={rIdx}>{rng}</li>
                        ))}
                      </ul>
                    </td>
                    <td className="border border-slate-400 p-2 break-all text-blue-700 text-xs">
                      {row.reference_url}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          <h2 className="mb-1 text-[14pt] font-bold">Khuyến cáo thực hiện</h2>
          <p className="mb-1">Cập nhật phiên bản vá lỗi:</p>
          <ul className="list-disc pl-6 space-y-1">
            {(data.fixed_version_bullets || []).map((bullet: string, idx: number) => (
              <li key={idx}>{bullet}</li>
            ))}
          </ul>
        </article>
      </div>
    </section>
  );
};

const VersionGroups: React.FC<{ title: string; groups: Array<{ product: string; versions: string[] }> }> = ({ title, groups }) => (
  <section className="mb-3">
    <h2 className="mb-1 text-[14pt] font-bold">{title}</h2>
    {groups.map((group, index) => <div key={`${group.product}-${index}`} className="mb-1"><p className="font-bold">{group.product}:</p><ul className="list-disc pl-10">{group.versions.map((version, versionIndex) => <li key={versionIndex}>{version}</li>)}</ul></div>)}
  </section>
);

const VendorPatchPreview: React.FC<{ data: any }> = ({ data }) => (
  <section className="space-y-3">
    <h3 className="text-sm font-semibold text-slate-200">Bản xem trước trong trình duyệt</h3>
    <div className="max-h-[80vh] overflow-auto rounded-xl border border-slate-700 bg-slate-950 p-4 sm:p-8">
      <article className="mx-auto min-h-[297mm] w-full max-w-[210mm] bg-white px-[18mm] py-[20mm] font-serif text-[13pt] leading-7 text-black shadow-2xl">
        <h1 className="mb-2 text-[17pt] font-bold leading-6 text-[#c69300]">{data.title}</h1>
        <h2 className="mb-1 text-[14pt] font-bold">Tóm tắt cảnh báo</h2>
        <p className="mb-2 text-justify">
          <span className="text-[#00B0F0]">TT.ATTT</span> thông tin về các bản vá lỗi -{' '}
          <strong>{data.advisory_name}</strong> từ hãng {data.vendor} công bố {data.publish_date},{' '}
          <strong className="text-red-600">{data.total_cves}</strong> lỗ hổng của {data.vendor} được liệt kê trong danh sách này.
          Số lượng lỗ hổng của các nhóm như sau:
        </p>
        <ul className="list-disc pl-6 mb-2">
          {(data.categories || []).map((cat: string, idx: number) => (
            <li key={idx}>{cat}</li>
          ))}
        </ul>
        {(data.callouts || []).map((note: string, idx: number) => (
          <p key={idx} className="mb-2 text-justify font-semibold text-red-700">{note}</p>
        ))}

        {!!data.detailed_cves?.length && (
          <>
            <h2 className="mb-1 text-[14pt] font-bold">Mô tả về lỗ hổng</h2>
            {data.detailed_cves.map((cve: any) => (
              <section key={cve.cve_id} className="mb-4">
                <p className="font-bold">- {cve.cve_id}: {cve.title}</p>
                <p className="font-bold">Phân tích lỗ hổng:</p>
                <p className="font-bold text-red-600">Điểm {cve.cvss_version || 'CVSSv3.1'}: {cve.cvss_score}</p>
                <p className="text-justify">Khai thác lỗ hổng thành công: {cve.impact}</p>
                {(cve.description_paragraphs || []).map((p: string, i: number) => (
                  <p key={i} className="text-justify">{p}</p>
                ))}
                {!!cve.conditions?.length && (
                  <>
                    <p className="font-bold">Điều kiện khai thác:</p>
                    <ul className="list-disc pl-6">
                      {cve.conditions.map((cond: string, i: number) => <li key={i}>{cond}</li>)}
                    </ul>
                  </>
                )}
                {!!cve.affected_products?.length && (
                  <>
                    <p className="font-bold">Phiên bản bị ảnh hưởng:</p>
                    <ul className="list-disc pl-6">
                      {cve.affected_products.map((ap: any, i: number) => (
                        <li key={i}>
                          {ap.product} các phiên bản:
                          <ul className="list-[circle] pl-6">
                            {(ap.versions || []).map((v: string, vi: number) => <li key={vi}>{v}</li>)}
                          </ul>
                        </li>
                      ))}
                    </ul>
                  </>
                )}
                {!!cve.recommendations?.fixed_products?.length && (
                  <>
                    <p className="font-bold">Khuyến cáo thực hiện:</p>
                    <ul className="list-disc pl-6">
                      <li>
                        {cve.recommendations.lead_line}
                        <ul className="list-[circle] pl-6">
                          {cve.recommendations.fixed_products.map((fp: any, i: number) => (
                            <li key={i}>
                              {fp.product}: {(fp.versions || []).join(', ')}
                            </li>
                          ))}
                        </ul>
                      </li>
                    </ul>
                  </>
                )}
                {!!cve.references?.length && (
                  <>
                    <p className="font-bold">Thông tin tham khảo:</p>
                    {cve.references.map((u: string, i: number) => (
                      <p key={i} className="text-blue-700 break-all text-xs">{u}</p>
                    ))}
                  </>
                )}
              </section>
            ))}
          </>
        )}

        <p className="font-bold text-red-700 mb-2">{data.table_heading}</p>
        <div className="overflow-x-auto">
          <table className="w-full border-collapse border border-slate-400 text-xs text-left">
            <thead>
              <tr className="bg-slate-100 font-bold">
                {(data.table_headers || ['Sản phẩm', 'CVE ID', 'Lỗ hổng', 'Mức độ']).map((h: string) => (
                  <th key={h} className="border border-slate-400 p-1.5">{h}</th>
                ))}
              </tr>
            </thead>
            <tbody>
              {(data.table_rows || []).map((row: any[], idx: number) => (
                <tr key={idx}>
                  <td className="border border-slate-400 p-1.5">{row[0]}</td>
                  <td className="border border-slate-400 p-1.5 font-mono text-blue-700">
                    {typeof row[1] === 'object' ? row[1]?.text : row[1]}
                  </td>
                  <td className="border border-slate-400 p-1.5">{row[2]}</td>
                  <td className="border border-slate-400 p-1.5 font-bold">{row[3]}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </article>
    </div>
  </section>
);

const REPORT_TYPE_TABS: Array<{ id: ReportType; label: string }> = [
  { id: 'vulnerability', label: 'Lỗ hổng bảo mật (Vulnerability)' },
  { id: 'malware', label: 'Mã độc tấn công (Malware)' },
  { id: 'vendor_patch', label: 'Bản vá lỗ hổng (Patch Style 1-Click)' },
  { id: 'patch_tuesday', label: 'Patch Tuesday (Microsoft)' },
  { id: 'fortinet_patch', label: 'Fortinet PSIRT' },
  { id: 'mongodb_patch', label: 'MongoDB (Quick Alert)' },
];

export const ReportGeneratorPage: React.FC<ReportGeneratorPageProps> = ({
  activeProfile,
  onDirtyChange,
}) => {
  const toast = useToast();
  const [reportType, setReportType] = useState<ReportType>('vulnerability');
  const [pendingReportType, setPendingReportType] = useState<ReportType | null>(null);
  const [sourceUrls, setSourceUrls] = useState('');
  const [scrapedArticles, setScrapedArticles] = useState<ScrapedArticle[]>([]);
  // Tham số flow theo chu kỳ vá (Patch Tuesday / Fortinet PSIRT / MongoDB Quick Alert)
  const [monthId, setMonthId] = useState('');
  const [deepDiveIds, setDeepDiveIds] = useState('');
  const [publishDate, setPublishDate] = useState('');
  const [releaseVersion, setReleaseVersion] = useState('');
  const [reportCode, setReportCode] = useState('');
  const [vendorPatchUrls, setVendorPatchUrls] = useState('');
  const [vendorDeepDiveInput, setVendorDeepDiveInput] = useState('');
  const [vendorMaxDetailed, setVendorMaxDetailed] = useState(5);
  const isCycleType =
    reportType === 'patch_tuesday' ||
    reportType === 'fortinet_patch' ||
    reportType === 'mongodb_patch' ||
    reportType === 'vendor_patch';

  const [isScraping, setIsScraping] = useState(false);
  const [isDrafting, setIsDrafting] = useState(false);
  const [isRendering, setIsRendering] = useState(false);
  const [isVtLookingUp, setIsVtLookingUp] = useState(false);
  const [vtLookupNote, setVtLookupNote] = useState<{ text: string; isError: boolean } | null>(null);
  const [statusMessage, setStatusMessage] = useState<{ text: string; isError: boolean } | null>(null);

  // Structured Draft Data
  const [draftData, setDraftData] = useState<any>(null);
  const [previewData, setPreviewData] = useState<any>(null);

  const hasUnsavedWork = Boolean(draftData || previewData || scrapedArticles.length > 0);

  useEffect(() => {
    onDirtyChange?.(
      hasUnsavedWork,
      hasUnsavedWork ? 'Trình soạn báo cáo đang có dữ liệu trích xuất hoặc bản thảo chưa xuất' : undefined
    );
  }, [hasUnsavedWork, onDirtyChange]);

  useEffect(() => {
    return () => {
      onDirtyChange?.(false);
    };
  }, [onDirtyChange]);

  const applyReportTypeSwitch = (nextType: ReportType) => {
    setReportType(nextType);
    setDraftData(null);
    setPreviewData(null);
    setStatusMessage(null);
  };

  const handleSelectReportType = (nextType: ReportType) => {
    if (nextType === reportType) return;
    if (draftData || previewData) {
      setPendingReportType(nextType);
      return;
    }
    applyReportTypeSwitch(nextType);
  };

  const handleScrape = async () => {
    const urls = [...new Set(sourceUrls.split('\n').map((url) => url.trim()).filter(Boolean))];
    if (!urls.length) {
      toast.warning('Vui lòng nhập ít nhất một URL, mỗi dòng một URL.');
      return;
    }
    try {
      setIsScraping(true);
      setStatusMessage(null);
      setScrapedArticles([]);
      setDraftData(null);
      setPreviewData(null);
      const articles = await Promise.all(urls.map(async (url) => {
        try {
          const article = await api.scrapeContent(url);
          if (!article.raw_text?.trim()) throw new Error('Không trích xuất được nội dung bài viết.');
          return article;
        } catch (err: any) {
          throw new Error(`${url}: ${err.message}`);
        }
      }));
      setScrapedArticles(articles);
      setStatusMessage({
        text: `Đã trích xuất ${articles.length} nguồn với ${articles.reduce((total, article) => total + article.raw_text.length, 0).toLocaleString()} ký tự Markdown.`,
        isError: false,
      });
    } catch (err: any) {
      setStatusMessage({ text: `Lỗi cào dữ liệu: ${err.message}`, isError: true });
    } finally {
      setIsScraping(false);
    }
  };

  const handleDraft = async () => {
    if (
      reportType === 'patch_tuesday' ||
      reportType === 'fortinet_patch' ||
      reportType === 'mongodb_patch' ||
      reportType === 'vendor_patch'
    ) {
      if (reportType === 'patch_tuesday' && !monthId.trim()) {
        toast.warning('Nhập mã tháng MSRC (dạng YYYY-Mon, ví dụ 2026-Nov).');
        return;
      }
      if (reportType === 'fortinet_patch' && !publishDate.trim()) {
        toast.warning('Nhập ngày công bố đợt PSIRT (dạng YYYY-MM-DD, ví dụ 2026-11-10).');
        return;
      }
      if (reportType === 'vendor_patch' && !vendorPatchUrls.trim() && !vendorDeepDiveInput.trim()) {
        toast.warning('Nhập ít nhất một URL bài viết/advisory hoặc mã CVE.');
        return;
      }
      try {
        setIsDrafting(true);
        setStatusMessage(null);
        const rawVendorLines = vendorPatchUrls
          .split('\n')
          .map((line) => line.trim())
          .filter(Boolean);
        const vendorUrlList = rawVendorLines.filter((line) => /^https?:\/\//i.test(line));
        const inlineCveText = rawVendorLines.filter((line) => !/^https?:\/\//i.test(line)).join('\n');
        const vendorDeepDiveList = vendorDeepDiveInput
          .split(/[\n,]+/)
          .map((c) => c.trim())
          .filter(Boolean);

        const res = await api.draftCycleReport({
          type: reportType,
          profile_id: activeProfile,
          ...(reportType === 'patch_tuesday'
            ? {
                month_id: monthId.trim(),
                deep_dive_ids: deepDiveIds.split('\n').map((cve) => cve.trim()).filter(Boolean),
              }
            : reportType === 'fortinet_patch'
              ? { publish_date: publishDate.trim() }
              : reportType === 'vendor_patch'
                ? {
                    urls: vendorUrlList,
                    ...(vendorDeepDiveList.length ? { deep_dive_ids: vendorDeepDiveList } : {}),
                    max_detailed: Math.max(1, Math.min(20, Number(vendorMaxDetailed) || 5)),
                    ...(inlineCveText ? { text: inlineCveText } : {}),
                  }
                : {
                    ...(releaseVersion.trim() ? { release_version: releaseVersion.trim() } : {}),
                    ...(publishDate.trim() ? { publish_date: publishDate.trim() } : {}),
                  }),
          ...(reportCode.trim() ? { report_code: reportCode.trim() } : {}),
        });
        if (reportType === 'mongodb_patch') {
          const { drafted: _unusedDraft, ...cleanMongoReport } = res.report || {};
          setDraftData(cleanMongoReport);
          setPreviewData(null);
          setStatusMessage({
            text: `Đã dựng dữ liệu MongoDB ${res.report.release_version}: lọc ${res.report.filtered_count}/${res.report.total_cve_count} CVE mức Cao & Nghiêm trọng.`,
            isError: false,
          });
        } else if (reportType === 'vendor_patch') {
          setDraftData(res.report);
          setPreviewData(null);
          const warnCount = res.report?._meta?.warnings?.length || 0;
          setStatusMessage({
            text: warnCount > 0
              ? `Đã truy nguồn & soạn thảo ${res.report.total_cves} CVE (${res.report.detailed_cves?.length || 0} CVE chi tiết), kèm ${warnCount} cảnh báo kiểm tra.`
              : `Đã truy nguồn chính thống & soạn thảo thành công ${res.report.total_cves} CVE (${res.report.detailed_cves?.length || 0} CVE chi tiết)!`,
            isError: false,
          });
        } else {
          setDraftData(res.report);
          setPreviewData(null);
          setStatusMessage({
            text: `Đã dựng dữ liệu ${res.report.total_count} mục và biên tập ${res.report.deep_dives?.length || 0} deep-dive.`,
            isError: false,
          });
        }
      } catch (err: any) {
        setStatusMessage({ text: `Lỗi dựng báo cáo: ${err.message}`, isError: true });
      } finally {
        setIsDrafting(false);
      }
      return;
    }
    if (!scrapedArticles.length) {
      toast.warning('Hãy trích xuất toàn bộ URL trước khi tạo báo cáo.');
      return;
    }
    const textToUse = scrapedArticles.map((article, index) => (
      `--- NGUỒN ${index + 1} ---\nTiêu đề: ${article.title}\nURL: ${article.url}\n\n${article.raw_text}`
    )).join('\n\n');
    const allExtractedImages = scrapedArticles.flatMap((article) => article.images || []);
    try {
      setIsDrafting(true);
      setStatusMessage(null);
      const res = await api.draftReport(
        reportType,
        textToUse,
        `Tổng hợp ${scrapedArticles.length} nguồn kỹ thuật`,
        scrapedArticles[0].url,
        activeProfile,
        scrapedArticles.map((article) => article.url),
        allExtractedImages
      );
      setDraftData(res.report);
      setPreviewData(null);
      const assignedCount = Object.keys(res.report?.image_assignments || {}).length;
      setStatusMessage({
        text: assignedCount > 0
          ? `Bản thảo báo cáo đã được AI tạo thành công (tự động chèn ${assignedCount} ảnh minh họa)!`
          : 'Bản thảo báo cáo đã được AI tạo thành công!',
        isError: false,
      });
    } catch (err: any) {
      setStatusMessage({ text: `Lỗi soạn thảo AI: ${err.message}`, isError: true });
    } finally {
      setIsDrafting(false);
    }
  };

  const handleRenderPreview = () => {
    if (!draftData) {
      toast.warning('Vui lòng soạn thảo báo cáo trước khi render bản xem trước.');
      return;
    }
    setPreviewData(JSON.parse(JSON.stringify(draftData)));
    setStatusMessage({ text: 'Đã render bản xem trước từ nội dung hiện tại.', isError: false });
  };

  const handleVtLookup = async () => {
    if (!draftData || reportType !== 'malware') return;
    const hasInput = Boolean(
      (draftData.md5_list?.length || 0) +
      (draftData.sha1_list?.length || 0) +
      (draftData.sha256_list?.length || 0) +
      (draftData.domains_list?.length || 0) +
      (draftData.ips_list?.length || 0)
    );
    if (!hasInput) {
      toast.warning('Nhập ít nhất một Hash, Domain hoặc IP trước khi tra cứu VirusTotal.');
      return;
    }
    try {
      setIsVtLookingUp(true);
      setVtLookupNote(null);
      const res = await api.vtLookupIocs({
        md5_list: draftData.md5_list || [],
        sha1_list: draftData.sha1_list || [],
        sha256_list: draftData.sha256_list || [],
        domains_list: draftData.domains_list || [],
        ips_list: draftData.ips_list || [],
        package_names_list: draftData.package_names_list || [],
        is_android: Boolean(draftData.is_android_malware),
      });
      setDraftData({
        ...draftData,
        md5_list: res.md5_list,
        sha1_list: res.sha1_list,
        sha256_list: res.sha256_list,
        domains_list: res.domains_list,
        ips_list: res.ips_list,
        package_names_list: res.package_names_list,
        is_android_malware: Boolean(draftData.is_android_malware || res.is_android_malware),
      });
      if (!res.vt_meta?.vt_verified) {
        setVtLookupNote({
          text: String(res.vt_meta?.reason || 'Không thể xác thực qua VirusTotal.'),
          isError: true,
        });
      } else {
        const hashTotal = res.md5_list.length + res.sha1_list.length + res.sha256_list.length;
        setVtLookupNote({
          text: `Đã đồng bộ VirusTotal: ${hashTotal} hash và ${res.package_names_list.length} package name.`,
          isError: false,
        });
      }
    } catch (err: any) {
      setVtLookupNote({ text: `Lỗi tra cứu VirusTotal: ${err.message}`, isError: true });
    } finally {
      setIsVtLookingUp(false);
    }
  };

  const handleRenderDocx = async () => {
    if (!draftData) {
      toast.warning('Vui lòng soạn thảo báo cáo trước khi xuất file Word.');
      return;
    }
    if (
      reportType === 'malware' &&
      draftData.is_android_malware &&
      !(draftData.package_names_list?.length)
    ) {
      toast.warning('Mã độc Android bắt buộc phải có Package name. Hãy nhập hoặc bấm "Tra cứu VirusTotal" trước khi xuất.');
      return;
    }
    try {
      setIsRendering(true);
      const blob = await api.renderReport(reportType, draftData);
      const filename = reportType === 'vendor_patch' && draftData.output_filename
        ? draftData.output_filename
        : reportFilename(
            draftData.report_id || draftData.report_code || draftData._meta?.report_code || '',
            draftData.title || draftData.name || '',
          );
      const url = window.URL.createObjectURL(blob);
      const a = document.createElement('a');
      a.href = url;
      a.download = filename;
      document.body.appendChild(a);
      a.click();
      document.body.removeChild(a);
      window.URL.revokeObjectURL(url);
      setStatusMessage({ text: `Đã tải về file: ${filename}`, isError: false });
      toast.success(`Đã xuất báo cáo '${filename}'.`);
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
            Trích xuất nhiều bài viết từ web, tổng hợp bằng AI và xuất văn bản Word (.docx) chuẩn hóa.
          </p>
        </div>

        {/* Report Type Switcher */}
        <div className="flex flex-wrap items-center bg-slate-900 border border-slate-800 rounded-lg p-1 gap-1">
          {REPORT_TYPE_TABS.map((tab) => (
            <button
              key={tab.id}
              type="button"
              onClick={() => handleSelectReportType(tab.id)}
              className={`px-3 py-1.5 rounded-md text-xs font-medium transition focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-sky-500 ${
                reportType === tab.id
                  ? 'bg-sky-600 text-white shadow-sm'
                  : 'text-slate-400 hover:text-slate-200'
              }`}
            >
              {tab.label}
            </button>
          ))}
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

      {/* Step 1: Nguồn dữ liệu */}
      <div className="bg-slate-900/70 border border-slate-800 rounded-xl p-5 space-y-4 shadow-sm">
        <h3 className="text-sm font-bold text-slate-200 uppercase tracking-wider flex items-center space-x-2">
          <Globe className="w-4 h-4 text-sky-400" />
          <span>
            Bước 1: {isCycleType
              ? reportType === 'patch_tuesday'
                ? 'Dữ liệu chu kỳ MSRC (SUG OData)'
                : reportType === 'fortinet_patch'
                  ? 'Dữ liệu FortiGuard PSIRT'
                  : reportType === 'vendor_patch'
                    ? 'Truy nguồn chính thống & Soạn 1-Click (Patch Tuesday Style)'
                    : 'Dữ liệu MongoDB 9.0 Release Notes & MITRE CVE API'
              : 'Nguồn Bài Viết Kỹ Thuật'}
          </span>
        </h3>

        {isCycleType ? (
          <div className="space-y-4">
            {reportType === 'patch_tuesday' && (
              <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
                <div>
                  <label className="block text-xs font-medium text-slate-300 mb-1">
                    Mã tháng MSRC (YYYY-Mon)
                  </label>
                  <input
                    type="text"
                    placeholder="2026-Nov"
                    value={monthId}
                    onChange={(e) => {
                      setMonthId(e.target.value);
                      setDraftData(null);
                    }}
                    className="w-full bg-slate-950 border border-slate-800 rounded-lg p-2 text-xs text-slate-200 font-mono focus:outline-none focus:border-sky-500"
                  />
                </div>
                <div>
                  <label className="block text-xs font-medium text-slate-300 mb-1">
                    Mã báo cáo (để trống tự sinh MTI-ngàyhiện-tại)
                  </label>
                  <input
                    type="text"
                    placeholder="MTI-1011202601"
                    value={reportCode}
                    onChange={(e) => setReportCode(e.target.value)}
                    className="w-full bg-slate-950 border border-slate-800 rounded-lg p-2 text-xs text-slate-200 font-mono focus:outline-none focus:border-sky-500"
                  />
                </div>
              </div>
            )}
            {reportType === 'fortinet_patch' && (
              <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
                <div>
                  <label className="block text-xs font-medium text-slate-300 mb-1">
                    Ngày công bố đợt PSIRT (YYYY-MM-DD)
                  </label>
                  <input
                    type="text"
                    placeholder="2026-11-10"
                    value={publishDate}
                    onChange={(e) => {
                      setPublishDate(e.target.value);
                      setDraftData(null);
                    }}
                    className="w-full bg-slate-950 border border-slate-800 rounded-lg p-2 text-xs text-slate-200 font-mono focus:outline-none focus:border-sky-500"
                  />
                </div>
                <div>
                  <label className="block text-xs font-medium text-slate-300 mb-1">
                    Mã báo cáo (để trống tự sinh MTI-ngàyhiện-tại)
                  </label>
                  <input
                    type="text"
                    placeholder="MTI-1011202601"
                    value={reportCode}
                    onChange={(e) => setReportCode(e.target.value)}
                    className="w-full bg-slate-950 border border-slate-800 rounded-lg p-2 text-xs text-slate-200 font-mono focus:outline-none focus:border-sky-500"
                  />
                </div>
              </div>
            )}
            {reportType === 'mongodb_patch' && (
              <div className="grid grid-cols-1 md:grid-cols-3 gap-4">
                <div>
                  <label className="block text-xs font-medium text-slate-300 mb-1">
                    Phiên bản phát hành (để trống tự lấy bản mới nhất)
                  </label>
                  <input
                    type="text"
                    placeholder="9.0.7"
                    value={releaseVersion}
                    onChange={(e) => {
                      setReleaseVersion(e.target.value);
                      setDraftData(null);
                    }}
                    className="w-full bg-slate-950 border border-slate-800 rounded-lg p-2 text-xs text-slate-200 font-mono focus:outline-none focus:border-sky-500"
                  />
                </div>
                <div>
                  <label className="block text-xs font-medium text-slate-300 mb-1">
                    Ngày công bố (tuỳ chọn, YYYY-MM-DD)
                  </label>
                  <input
                    type="text"
                    placeholder="2026-11-10"
                    value={publishDate}
                    onChange={(e) => {
                      setPublishDate(e.target.value);
                      setDraftData(null);
                    }}
                    className="w-full bg-slate-950 border border-slate-800 rounded-lg p-2 text-xs text-slate-200 font-mono focus:outline-none focus:border-sky-500"
                  />
                </div>
                <div>
                  <label className="block text-xs font-medium text-slate-300 mb-1">
                    Mã báo cáo (để trống tự sinh MTI-ngàyhiện-tại)
                  </label>
                  <input
                    type="text"
                    placeholder="MTI-1111202601"
                    value={reportCode}
                    onChange={(e) => setReportCode(e.target.value)}
                    className="w-full bg-slate-950 border border-slate-800 rounded-lg p-2 text-xs text-slate-200 font-mono focus:outline-none focus:border-sky-500"
                  />
                </div>
              </div>
            )}
            {reportType === 'patch_tuesday' && (
              <div>
                <label className="block text-xs font-medium text-slate-300 mb-1">
                  Danh sách CVE cần phân tích sâu (mỗi dòng một CVE, có thể để trống)
                </label>
                <textarea
                  rows={4}
                  placeholder={'CVE-2026-88234\nCVE-2026-88243'}
                  value={deepDiveIds}
                  onChange={(e) => setDeepDiveIds(e.target.value)}
                  className="w-full bg-slate-950 border border-slate-800 rounded-lg p-2 text-xs text-slate-200 font-mono focus:outline-none focus:border-sky-500"
                />
              </div>
            )}
            {reportType === 'fortinet_patch' && (
              <p className="text-xs text-slate-400">
                Module tự chọn các advisory mức <strong>Critical (CVSS ≥ 9.0)</strong> cho phần phân tích sâu;
                toàn bộ advisory của ngày công bố sẽ vào bảng tổng hợp cuối tài liệu.
              </p>
            )}
            {reportType === 'mongodb_patch' && (
              <p className="text-xs text-slate-400">
                Module tự động trích xuất mục <strong>Fixed Issues</strong> từ{' '}
                <span className="font-mono text-slate-300">mongodb.com/docs/manual/release-notes/9.0/</span>, đối chiếu{' '}
                <strong>MITRE CVE 5.2 API</strong> (CVSS v3.1) và chỉ giữ các lỗ hổng mức{' '}
                <strong>Cao &amp; Nghiêm trọng (CVSS ≥ 7.0)</strong> để kết xuất biểu mẫu{' '}
                <strong>Cảnh báo nhanh (Landscape 5 cột)</strong> kèm đầy đủ nhánh phiên bản bị ảnh hưởng/vá lỗi.
              </p>
            )}
            {reportType === 'vendor_patch' && (
              <div className="space-y-4">
                <div>
                  <label className="block text-xs font-medium text-slate-300 mb-1">
                    Dán URL bài viết / Advisory (SecurityOnline, BleepingComputer, vendor advisory hoặc mã CVE, mỗi dòng một mục)
                  </label>
                  <textarea
                    rows={4}
                    placeholder={'https://securityonline.info/hpe-cop-2-5-8-13-central-on-premises-flaws/\nhttps://support.hpe.com/...'}
                    value={vendorPatchUrls}
                    onChange={(e) => {
                      setVendorPatchUrls(e.target.value);
                      setDraftData(null);
                    }}
                    className="w-full bg-slate-950 border border-slate-800 rounded-lg p-2.5 text-xs text-slate-200 font-mono focus:outline-none focus:border-sky-500"
                  />
                </div>
                <div className="grid grid-cols-1 md:grid-cols-4 gap-4">
                  <div className="md:col-span-2">
                    <label className="block text-xs font-medium text-slate-300 mb-1">
                      CVE cần phân tích chi tiết (tuỳ chọn, để trống = tự chọn)
                    </label>
                    <input
                      type="text"
                      placeholder="CVE-2026-121835, CVE-2026-119106"
                      value={vendorDeepDiveInput}
                      onChange={(e) => {
                        setVendorDeepDiveInput(e.target.value);
                        setDraftData(null);
                      }}
                      className="w-full bg-slate-950 border border-slate-800 rounded-lg p-2 text-xs text-slate-200 font-mono focus:outline-none focus:border-sky-500"
                    />
                  </div>
                  <div>
                    <label className="block text-xs font-medium text-slate-300 mb-1">
                      Số CVE chi tiết (khi để trống)
                    </label>
                    <input
                      type="number"
                      min={1}
                      max={15}
                      value={vendorMaxDetailed}
                      onChange={(e) => {
                        const val = Math.max(1, Math.min(15, Number(e.target.value) || 5));
                        setVendorMaxDetailed(val);
                        setDraftData(null);
                      }}
                      className="w-full bg-slate-950 border border-slate-800 rounded-lg p-2 text-xs text-slate-200 font-mono focus:outline-none focus:border-sky-500"
                    />
                  </div>
                  <div>
                    <label className="block text-xs font-medium text-slate-300 mb-1">
                      Mã báo cáo (để trống tự sinh)
                    </label>
                    <input
                      type="text"
                      placeholder="MTI-0212202601"
                      value={reportCode}
                      onChange={(e) => setReportCode(e.target.value)}
                      className="w-full bg-slate-950 border border-slate-800 rounded-lg p-2 text-xs text-slate-200 font-mono focus:outline-none focus:border-sky-500"
                    />
                  </div>
                </div>
                <p className="text-xs text-slate-400">
                  1-Click tự động đọc bài viết tổng hợp để rút ra mã CVE/link hãng, truy ngược lên{' '}
                  <strong>CVE.org v5.1</strong> + <strong>NVD 2.0</strong> + <strong>Advisory gốc</strong> +{' '}
                  <strong>CISA KEV</strong>, sau đó biên tập chi tiết top CVE &amp; dựng bảng tổng hợp chuẩn Patch Tuesday.
                </p>
              </div>
            )}
          </div>
        ) : (
        <div>
          <label className="block text-xs font-medium text-slate-300 mb-1">
            Danh sách URL nguồn (mỗi dòng một URL)
          </label>
          <textarea
            rows={5}
            placeholder={'https://vendor.example/advisory/CVE-2026-1001\nhttps://vendor.example/advisory/CVE-2026-1002'}
            value={sourceUrls}
            onChange={(e) => {
              setSourceUrls(e.target.value);
              setScrapedArticles([]);
              setDraftData(null);
            }}
            className="w-full bg-slate-950 border border-slate-800 rounded-lg p-3 text-xs text-slate-200 focus:outline-none focus:border-sky-500"
          />
          <button
            onClick={handleScrape}
            disabled={isScraping || !sourceUrls.trim()}
            className="mt-2 px-4 py-2 rounded-lg text-xs font-semibold bg-slate-800 hover:bg-slate-700 text-slate-200 border border-slate-700 transition flex items-center space-x-1.5"
          >
            {isScraping && <Loader2 className="w-3.5 h-3.5 animate-spin text-slate-300" />}
            <span>Tải & trích xuất toàn bộ nguồn</span>
          </button>
        </div>
        )}

        {!isCycleType && scrapedArticles.length > 0 && (
          <div className="pt-2 space-y-2 text-xs text-slate-400 border-t border-slate-800/80">
            {scrapedArticles.map((article, index) => (
              <div key={article.url} className="flex items-center justify-between gap-3">
                <div className="min-w-0 truncate">Nguồn {index + 1}: <strong className="text-slate-200">{article.title}</strong> ({article.paragraphs.length} đoạn)</div>
                {article.images.length > 0 && <div className="shrink-0 flex items-center space-x-1 text-sky-400"><ImageIcon className="w-3.5 h-3.5" /><span>{article.images.length} ảnh</span></div>}
              </div>
            ))}
          </div>
        )}

        <div className="pt-2 flex justify-end">
          <button
            onClick={handleDraft}
            disabled={
              isDrafting ||
              (reportType === 'patch_tuesday' ? !monthId.trim() : false) ||
              (reportType === 'fortinet_patch' ? !publishDate.trim() : false) ||
              (reportType === 'vendor_patch' ? !(vendorPatchUrls.trim() || vendorDeepDiveInput.trim()) : false) ||
              (!isCycleType && !scrapedArticles.length)
            }
            className="px-5 py-2.5 rounded-lg text-xs font-semibold bg-sky-600 hover:bg-sky-500 text-white transition shadow-lg shadow-sky-600/20 flex items-center space-x-2 disabled:opacity-50"
          >
            {isDrafting ? (
              <Loader2 className="w-4 h-4 animate-spin" />
            ) : (
              <Sparkles className="w-4 h-4" />
            )}
            <span>
              {reportType === 'vendor_patch'
                ? 'Truy nguồn chính thống & Soạn báo cáo (1-Click)'
                : 'Tạo Bản Thảo Báo Cáo AI (Bước 2)'}
            </span>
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

            <div className="flex flex-wrap gap-2">
              <button onClick={handleRenderPreview} className="px-5 py-2.5 rounded-lg text-xs font-semibold bg-slate-700 hover:bg-slate-600 text-white transition flex items-center space-x-2"><FileText className="w-4 h-4" /><span>Render bản xem trước</span></button>
              <button
                onClick={handleRenderDocx}
                disabled={isRendering}
                className="px-5 py-2.5 rounded-lg text-xs font-semibold bg-emerald-600 hover:bg-emerald-500 text-white transition shadow-lg shadow-emerald-600/20 flex items-center space-x-2 disabled:opacity-50"
              >
                {isRendering ? <Loader2 className="w-4 h-4 animate-spin" /> : <Download className="w-4 h-4" />}
                <span>Tải Xuống Báo Cáo Word (.docx)</span>
              </button>
            </div>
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
          ) : reportType === 'fortinet_patch' || reportType === 'patch_tuesday' ? (
            /* Form biên tập cho flow theo chu kỳ: mã báo cáo + tiêu đề; dữ liệu deep-dive/bảng tự dựng từ nguồn */
            <div className="space-y-4">
              <div className="grid grid-cols-1 md:grid-cols-3 gap-4">
                <div>
                  <label className="block text-xs font-medium text-slate-400 mb-1">Mã Báo Cáo</label>
                  <input
                    type="text"
                    value={draftData.report_code || ''}
                    onChange={(e) => setDraftData({ ...draftData, report_code: e.target.value })}
                    className="w-full bg-slate-950 border border-slate-800 rounded-lg p-2 text-xs text-slate-200 font-mono focus:outline-none focus:border-sky-500"
                  />
                </div>
                <div>
                  <label className="block text-xs font-medium text-slate-400 mb-1">
                    {reportType === 'patch_tuesday' ? 'Tháng' : 'Ngày công bố'}
                  </label>
                  <input
                    type="text"
                    readOnly
                    value={reportType === 'patch_tuesday' ? (draftData.month_label || '') : (draftData.publish_label || '')}
                    className="w-full bg-slate-950/60 border border-slate-800 rounded-lg p-2 text-xs text-slate-400 font-mono"
                  />
                </div>
                <div>
                  <label className="block text-xs font-medium text-slate-400 mb-1">Tổng số mục</label>
                  <input
                    type="text"
                    readOnly
                    value={String(draftData.total_count ?? 0)}
                    className="w-full bg-slate-950/60 border border-slate-800 rounded-lg p-2 text-xs text-slate-400 font-mono"
                  />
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

              <div className="space-y-3 pt-2">
                <div className="flex items-center justify-between">
                  <h4 className="text-xs font-bold text-slate-300 uppercase tracking-wider">
                    Deep-dive ({draftData.deep_dives?.length || 0} CVE)
                  </h4>
                  <span className="text-xs text-slate-400">
                    Nguồn: {reportType === 'patch_tuesday' ? 'MSRC SUG OData' : 'FortiGuard PSIRT'} — biên tập AI theo giọng văn TT.ATTT
                  </span>
                </div>
                {draftData.deep_dives?.map((dive: any, idx: number) => (
                  <div key={idx} className="p-3 bg-slate-950 rounded-lg border border-slate-800 space-y-1">
                    <div className="flex items-center space-x-3">
                      <span className="font-mono text-xs font-bold text-sky-400">{dive.cve_id}</span>
                      <span className="text-xs text-amber-400 font-mono">CVSS: {dive.cvss}</span>
                      <span className="text-xs text-slate-300 font-semibold">{dive.title_vi}</span>
                    </div>
                    <p className="text-xs text-slate-400">{dive.khai_thac_thanh_cong}</p>
                  </div>
                ))}
              </div>
              <p className="text-xs text-slate-500">
                Bảng tổng hợp {String(draftData.table_rows?.length || 0)} mục được dựng tự động từ nguồn dữ liệu
                và chỉ hiển thị đầy đủ trong file Word.
              </p>
            </div>
          ) : reportType === 'mongodb_patch' ? (
            /* Form biên tập cho MongoDB Quick Alert (Landscape 5 cột) */
            <div className="space-y-4">
              <div className="grid grid-cols-1 md:grid-cols-4 gap-4">
                <div>
                  <label className="block text-xs font-medium text-slate-400 mb-1">Mã Báo Cáo</label>
                  <input
                    type="text"
                    value={draftData.report_code || ''}
                    onChange={(e) => setDraftData({ ...draftData, report_code: e.target.value })}
                    className="w-full bg-slate-950 border border-slate-800 rounded-lg p-2 text-xs text-slate-200 font-mono focus:outline-none focus:border-sky-500"
                  />
                </div>
                <div>
                  <label className="block text-xs font-medium text-slate-400 mb-1">Phiên bản phát hành</label>
                  <input
                    type="text"
                    readOnly
                    value={draftData.release_version || ''}
                    className="w-full bg-slate-950/60 border border-slate-800 rounded-lg p-2 text-xs text-slate-400 font-mono"
                  />
                </div>
                <div>
                  <label className="block text-xs font-medium text-slate-400 mb-1">Ngày công bố</label>
                  <input
                    type="text"
                    readOnly
                    value={draftData.publish_label || ''}
                    className="w-full bg-slate-950/60 border border-slate-800 rounded-lg p-2 text-xs text-slate-400 font-mono"
                  />
                </div>
                <div>
                  <label className="block text-xs font-medium text-slate-400 mb-1">Số CVE (Cao &amp; Nghiêm trọng)</label>
                  <input
                    type="text"
                    readOnly
                    value={`${draftData.filtered_count ?? 0} / ${draftData.total_cve_count ?? 0}`}
                    className="w-full bg-slate-950/60 border border-slate-800 rounded-lg p-2 text-xs text-slate-400 font-mono"
                  />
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
                <label className="block text-xs font-medium text-slate-400 mb-1">
                  Câu Tóm Tắt Tác Động (Summary Impact)
                </label>
                <textarea
                  rows={2}
                  value={draftData.summary_impact || ''}
                  onChange={(e) => setDraftData({ ...draftData, summary_impact: e.target.value })}
                  className="w-full bg-slate-950 border border-slate-800 rounded-lg p-2 text-xs text-slate-200 focus:outline-none focus:border-sky-500"
                />
              </div>

              <div className="space-y-3 pt-2">
                <div className="flex items-center justify-between">
                  <h4 className="text-xs font-bold text-slate-300 uppercase tracking-wider">
                    Bảng Lỗ Hổng Mức Cao &amp; Nghiêm Trọng ({draftData.table_rows?.length || 0} CVE)
                  </h4>
                  <span className="text-xs text-slate-400">
                    Nguồn: MongoDB 9.0 Release Notes + MITRE CVE 5.2 API — biên tập AI theo giọng văn TT.ATTT
                  </span>
                </div>
                {draftData.table_rows?.map((row: any, idx: number) => (
                  <div key={row.cve_id || idx} className="p-3 bg-slate-950 rounded-lg border border-slate-800 space-y-2">
                    <div className="flex flex-wrap items-center justify-between gap-2">
                      <div className="flex items-center space-x-3">
                        <span className="font-mono text-xs font-bold text-sky-400">{row.cve_id}</span>
                        <span className="text-xs text-amber-400 font-mono">{row.severity_vi}</span>
                      </div>
                      <span className="text-[11px] text-slate-500 font-mono truncate max-w-md">{row.reference_url}</span>
                    </div>
                    <div className="grid grid-cols-1 md:grid-cols-3 gap-3">
                      <div className="md:col-span-2 space-y-2">
                        <div>
                          <label className="block text-[11px] font-medium text-slate-400 mb-0.5">Tên lỗ hổng</label>
                          <input
                            type="text"
                            value={row.ten_lo_hong || ''}
                            onChange={(e) => {
                              const nextRows = [...(draftData.table_rows || [])];
                              nextRows[idx] = { ...row, ten_lo_hong: e.target.value };
                              setDraftData({ ...draftData, table_rows: nextRows });
                            }}
                            className="w-full bg-slate-900 border border-slate-800 rounded p-1.5 text-xs text-slate-200 focus:outline-none focus:border-sky-500"
                          />
                        </div>
                        <div>
                          <label className="block text-[11px] font-medium text-slate-400 mb-0.5">Mô tả</label>
                          <textarea
                            rows={2}
                            value={row.mo_ta || ''}
                            onChange={(e) => {
                              const nextRows = [...(draftData.table_rows || [])];
                              nextRows[idx] = { ...row, mo_ta: e.target.value };
                              setDraftData({ ...draftData, table_rows: nextRows });
                            }}
                            className="w-full bg-slate-900 border border-slate-800 rounded p-1.5 text-xs text-slate-200 focus:outline-none focus:border-sky-500"
                          />
                        </div>
                      </div>
                      <div>
                        <label className="block text-[11px] font-medium text-slate-400 mb-0.5">
                          Phiên bản ảnh hưởng (mỗi dòng 1 nhánh)
                        </label>
                        <textarea
                          rows={4}
                          value={(row.affected_ranges || []).join('\n')}
                          onChange={(e) => {
                            const nextRows = [...(draftData.table_rows || [])];
                            nextRows[idx] = {
                              ...row,
                              affected_ranges: e.target.value.split('\n').map((s: string) => s.trim()).filter(Boolean),
                            };
                            setDraftData({ ...draftData, table_rows: nextRows });
                          }}
                          className="w-full bg-slate-900 border border-slate-800 rounded p-1.5 font-mono text-[11px] text-slate-300 focus:outline-none focus:border-sky-500"
                        />
                      </div>
                    </div>
                  </div>
                ))}
              </div>

              <div>
                <label className="block text-xs font-medium text-slate-400 mb-1">
                  Khuyến Cáo Thực Hiện — Cập nhật phiên bản vá lỗi (mỗi dòng 1 mục)
                </label>
                <textarea
                  rows={5}
                  value={(draftData.fixed_version_bullets || []).join('\n')}
                  onChange={(e) =>
                    setDraftData({
                      ...draftData,
                      fixed_version_bullets: e.target.value.split('\n').map((s: string) => s.trim()).filter(Boolean),
                    })
                  }
                  className="w-full bg-slate-950 border border-slate-800 rounded-lg p-2 font-mono text-xs text-slate-200 focus:outline-none focus:border-sky-500"
                />
              </div>
            </div>
          ) : reportType === 'vendor_patch' ? (
            /* Form biên tập cho Vendor Patch 1-Click (Patch Tuesday Style) */
            <div className="space-y-4">
              {!!draftData._meta?.warnings?.length && (
                <div className="p-3.5 rounded-lg bg-amber-500/10 border border-amber-500/40 text-amber-200 text-xs space-y-1">
                  <div className="font-bold flex items-center space-x-1.5 text-amber-300">
                    <AlertCircle className="w-4 h-4 shrink-0" />
                    <span>Cảnh báo đối soát nguồn ({draftData._meta.resolved_cve_count} CVE đã gom)</span>
                  </div>
                  <ul className="list-disc pl-5 space-y-0.5">
                    {draftData._meta.warnings.map((w: string, i: number) => (
                      <li key={i}>{w}</li>
                    ))}
                  </ul>
                </div>
              )}

              {!!(draftData._meta?.advisory_urls?.length || draftData._meta?.resolution_steps?.length) && (
                <div className="p-3 rounded-lg bg-slate-950/80 border border-slate-800 text-xs space-y-1.5">
                  <div className="font-semibold text-sky-400">Nguồn chính thống đã tự động đối soát:</div>
                  {(draftData._meta.resolution_steps || []).map((step: string, i: number) => (
                    <div key={i} className="text-slate-400">• {step}</div>
                  ))}
                  {(draftData._meta.advisory_urls || []).length > 0 && (
                    <div className="pt-1 flex flex-wrap gap-1.5">
                      {draftData._meta.advisory_urls.map((u: string, i: number) => (
                        <span key={i} className="font-mono text-[11px] px-2 py-0.5 rounded bg-slate-900 border border-slate-700 text-sky-300 break-all">
                          {u}
                        </span>
                      ))}
                    </div>
                  )}
                </div>
              )}

              <div className="grid grid-cols-1 md:grid-cols-4 gap-4">
                <div>
                  <label className="block text-xs font-medium text-slate-400 mb-1">Hãng (Vendor)</label>
                  <input
                    type="text"
                    value={draftData.vendor || ''}
                    onChange={(e) => setDraftData({ ...draftData, vendor: e.target.value })}
                    className="w-full bg-slate-950 border border-slate-800 rounded-lg p-2 text-xs text-slate-200"
                  />
                </div>
                <div>
                  <label className="block text-xs font-medium text-slate-400 mb-1">Ngày công bố</label>
                  <input
                    type="text"
                    value={draftData.publish_date || ''}
                    onChange={(e) => setDraftData({ ...draftData, publish_date: e.target.value })}
                    className="w-full bg-slate-950 border border-slate-800 rounded-lg p-2 text-xs text-slate-200"
                  />
                </div>
                <div>
                  <label className="block text-xs font-medium text-slate-400 mb-1">Tổng CVE bảng</label>
                  <input
                    type="text"
                    readOnly
                    value={String(draftData.total_cves ?? 0)}
                    className="w-full bg-slate-950/60 border border-slate-800 rounded-lg p-2 text-xs text-slate-400 font-mono"
                  />
                </div>
                <div>
                  <label className="block text-xs font-medium text-slate-400 mb-1">Tên file DOCX</label>
                  <input
                    type="text"
                    value={draftData.output_filename || ''}
                    onChange={(e) => setDraftData({ ...draftData, output_filename: e.target.value })}
                    className="w-full bg-slate-950 border border-slate-800 rounded-lg p-2 text-xs text-slate-200 font-mono"
                  />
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

              <div className="space-y-3 pt-2">
                <h4 className="text-xs font-bold text-slate-300 uppercase tracking-wider">
                  Các CVE phân tích chi tiết ({draftData.detailed_cves?.length || 0})
                </h4>
                {(draftData.detailed_cves || []).map((cve: any, idx: number) => (
                  <div key={cve.cve_id || idx} className="p-3 bg-slate-950 rounded-lg border border-slate-800 space-y-2">
                    <div className="flex flex-wrap items-center gap-3">
                      <span className="font-mono text-xs font-bold text-sky-400">{cve.cve_id}</span>
                      <span className="text-xs text-amber-400 font-mono">{cve.cvss_version}: {cve.cvss_score}</span>
                      <input
                        type="text"
                        value={cve.title || ''}
                        onChange={(e) => {
                          const next = [...(draftData.detailed_cves || [])];
                          next[idx] = { ...cve, title: e.target.value };
                          setDraftData({ ...draftData, detailed_cves: next });
                        }}
                        className="flex-1 min-w-[220px] bg-slate-900 border border-slate-800 rounded p-1.5 text-xs text-slate-200"
                      />
                    </div>
                    <textarea
                      rows={2}
                      value={(cve.description_paragraphs || []).join('\n\n')}
                      onChange={(e) => {
                        const next = [...(draftData.detailed_cves || [])];
                        next[idx] = {
                          ...cve,
                          description_paragraphs: e.target.value.split(/\n\s*\n/).map((s: string) => s.trim()).filter(Boolean),
                        };
                        setDraftData({ ...draftData, detailed_cves: next });
                      }}
                      className="w-full bg-slate-900 border border-slate-800 rounded p-1.5 text-xs text-slate-300"
                    />
                  </div>
                ))}
              </div>
              <p className="text-xs text-slate-500">
                Bảng tổng hợp {String(draftData.table_rows?.length || 0)} CVE kèm liên kết tới advisory/CVE.org đã được dựng sẵn để xuất ra Word.
              </p>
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

              {(() => {
                const availableImages = scrapedArticles.flatMap((article) => article.images || []);
                if (!availableImages.length && !Object.keys(draftData.image_assignments || {}).length) {
                  return null;
                }
                return (
                  <div className="bg-slate-950/80 border border-slate-800 rounded-lg p-3 space-y-2.5">
                    <div className="flex items-center justify-between">
                      <span className="text-xs font-bold text-slate-300 flex items-center space-x-1.5">
                        <ImageIcon className="w-3.5 h-3.5 text-sky-400" />
                        <span>Ảnh Minh Họa Tự Động Chèn Theo Đoạn Phân Tích</span>
                      </span>
                      <span className="text-[11px] text-sky-400 font-mono">
                        Đã gán {Object.keys(draftData.image_assignments || {}).length} / {availableImages.length} ảnh trích xuất
                      </span>
                    </div>
                    <div className="space-y-2 max-h-60 overflow-y-auto pr-1">
                      {(draftData.analysis_paragraphs || []).map((para: string, pIdx: number) => {
                        const currentAssign = draftData.image_assignments?.[pIdx] ?? draftData.image_assignments?.[String(pIdx)] ?? '';
                        return (
                          <div key={pIdx} className="flex flex-col sm:flex-row sm:items-center gap-2 bg-slate-900/80 border border-slate-800/80 rounded p-2">
                            <div className="flex-1 min-w-0">
                              <span className="text-[11px] font-semibold text-sky-400 mr-1.5">Đoạn #{pIdx + 1}:</span>
                              <span className="text-[11px] text-slate-300 line-clamp-1">{para}</span>
                            </div>
                            <select
                              value={currentAssign}
                              onChange={(e) => {
                                const nextAssigns: Record<string, string> = { ...(draftData.image_assignments || {}) };
                                delete nextAssigns[pIdx as any];
                                delete nextAssigns[String(pIdx)];
                                if (e.target.value) {
                                  nextAssigns[String(pIdx)] = e.target.value;
                                }
                                setDraftData({ ...draftData, image_assignments: nextAssigns });
                              }}
                              className="bg-slate-950 border border-slate-700 rounded px-2 py-1 text-[11px] text-slate-200 sm:w-72 shrink-0"
                            >
                              <option value="">-- Không chèn ảnh sau đoạn này --</option>
                              {availableImages.map((img, iIdx) => (
                                <option key={img.local_path || iIdx} value={img.local_path}>
                                  [Ảnh #{iIdx + 1}] {(img.alt_text || img.url).slice(0, 55)} ({img.width}x{img.height})
                                </option>
                              ))}
                              {currentAssign && !availableImages.some((img) => img.local_path === currentAssign) && (
                                <option value={currentAssign}>{currentAssign.split('/').pop()}</option>
                              )}
                            </select>
                          </div>
                        );
                      })}
                    </div>
                  </div>
                );
              })()}

              <div>
                <label className="block text-xs font-medium text-slate-400 mb-1">Khuyến Nghị</label>
                <textarea
                  rows={4}
                  value={draftData.recommendations || ''}
                  onChange={(e) => setDraftData({ ...draftData, recommendations: e.target.value })}
                  className="w-full bg-slate-950 border border-slate-800 rounded-lg p-2 text-xs text-slate-200"
                />
              </div>

              {/* IOCs Editing */}
              <div className="space-y-3 pt-2">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <h4 className="text-xs font-bold text-slate-300 uppercase tracking-wider">
                    Dấu Hiệu Nhận Biết (IOC) - Chỉnh sửa trước khi xuất báo cáo
                  </h4>
                  <div className="flex items-center gap-3">
                    <button
                      type="button"
                      onClick={handleVtLookup}
                      disabled={isVtLookingUp}
                      className="inline-flex items-center gap-1.5 rounded-lg border border-sky-700 bg-sky-950/60 px-2.5 py-1 text-xs font-medium text-sky-300 hover:bg-sky-900/60 disabled:opacity-50"
                    >
                      {isVtLookingUp ? (
                        <Loader2 className="h-3.5 w-3.5 animate-spin" />
                      ) : (
                        <Sparkles className="h-3.5 w-3.5" />
                      )}
                      Tra cứu VirusTotal (Hash & Package Name)
                    </button>
                    <span className="text-xs text-sky-400 font-mono">
                      Tổng: {(draftData.package_names_list?.length || 0) + (draftData.md5_list?.length || 0) + (draftData.sha1_list?.length || 0) + (draftData.sha256_list?.length || 0) + (draftData.domains_list?.length || 0) + (draftData.ips_list?.length || 0)} mục
                    </span>
                  </div>
                </div>

                {vtLookupNote && (
                  <div
                    className={`rounded-lg border px-3 py-2 text-xs ${
                      vtLookupNote.isError
                        ? 'border-amber-800 bg-amber-950/40 text-amber-300'
                        : 'border-emerald-800 bg-emerald-950/40 text-emerald-300'
                    }`}
                  >
                    {vtLookupNote.text}
                  </div>
                )}

                <div className="rounded-lg border border-slate-800 bg-slate-950/60 p-3 space-y-2">
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <label className="block text-xs font-medium text-slate-300">
                      Android Package Names (Package name) ({draftData.package_names_list?.length || 0})
                      {draftData.is_android_malware && (
                        <span className="ml-2 text-rose-400 font-semibold">* Bắt buộc với mã độc Android</span>
                      )}
                    </label>
                    <label className="inline-flex items-center gap-2 text-xs text-slate-300 cursor-pointer">
                      <input
                        type="checkbox"
                        checked={Boolean(draftData.is_android_malware)}
                        onChange={(e) => setDraftData({
                          ...draftData,
                          is_android_malware: e.target.checked,
                        })}
                        className="rounded border-slate-700 bg-slate-900 text-sky-500"
                      />
                      Mã độc Android
                    </label>
                  </div>
                  <textarea
                    rows={3}
                    value={(draftData.package_names_list || []).join('\n')}
                    onChange={(e) => setDraftData({
                      ...draftData,
                      package_names_list: e.target.value.split('\n').map((s: string) => s.trim()).filter(Boolean),
                    })}
                    placeholder="Mỗi package name một dòng (VD: com.example.malware)..."
                    className="w-full bg-slate-950 border border-slate-800 rounded-lg p-2 font-mono text-[11px] text-rose-300 focus:outline-none focus:border-sky-500"
                  />
                  {draftData.is_android_malware && !(draftData.package_names_list?.length) && (
                    <p className="text-[11px] text-amber-400">
                      Thiếu trường Package name cho mã độc Android. Hãy nhập trực tiếp hoặc bấm &ldquo;Tra cứu VirusTotal&rdquo; để tìm từ Hash / IP / Domain.
                    </p>
                  )}
                </div>

                <div className="grid grid-cols-1 md:grid-cols-3 gap-3">
                  <div>
                    <label className="block text-xs font-medium text-slate-400 mb-1">
                      Mã Băm SHA-256 ({draftData.sha256_list?.length || 0})
                    </label>
                    <textarea
                      rows={4}
                      value={(draftData.sha256_list || []).join('\n')}
                      onChange={(e) => setDraftData({
                        ...draftData,
                        sha256_list: e.target.value.split('\n').map((s: string) => s.trim()).filter(Boolean),
                      })}
                      placeholder="Mỗi mã SHA256 một dòng..."
                      className="w-full bg-slate-950 border border-slate-800 rounded-lg p-2 font-mono text-[11px] text-sky-400 focus:outline-none focus:border-sky-500"
                    />
                  </div>

                  <div>
                    <label className="block text-xs font-medium text-slate-400 mb-1">
                      Mã Băm SHA-1 ({draftData.sha1_list?.length || 0})
                    </label>
                    <textarea
                      rows={4}
                      value={(draftData.sha1_list || []).join('\n')}
                      onChange={(e) => setDraftData({
                        ...draftData,
                        sha1_list: e.target.value.split('\n').map((s: string) => s.trim()).filter(Boolean),
                      })}
                      placeholder="Mỗi mã SHA1 một dòng..."
                      className="w-full bg-slate-950 border border-slate-800 rounded-lg p-2 font-mono text-[11px] text-sky-400 focus:outline-none focus:border-sky-500"
                    />
                  </div>

                  <div>
                    <label className="block text-xs font-medium text-slate-400 mb-1">
                      Mã Băm MD5 ({draftData.md5_list?.length || 0})
                    </label>
                    <textarea
                      rows={4}
                      value={(draftData.md5_list || []).join('\n')}
                      onChange={(e) => setDraftData({
                        ...draftData,
                        md5_list: e.target.value.split('\n').map((s: string) => s.trim()).filter(Boolean),
                      })}
                      placeholder="Mỗi mã MD5 một dòng..."
                      className="w-full bg-slate-950 border border-slate-800 rounded-lg p-2 font-mono text-[11px] text-sky-400 focus:outline-none focus:border-sky-500"
                    />
                  </div>
                </div>

                <div className="grid grid-cols-1 md:grid-cols-2 gap-3">
                  <div>
                    <label className="block text-xs font-medium text-slate-400 mb-1">
                      Tên Miền C2 (Domains) ({draftData.domains_list?.length || 0})
                    </label>
                    <textarea
                      rows={4}
                      value={(draftData.domains_list || []).join('\n')}
                      onChange={(e) => setDraftData({
                        ...draftData,
                        domains_list: e.target.value.split('\n').map((s: string) => s.trim()).filter(Boolean),
                      })}
                      placeholder="Mỗi tên miền một dòng..."
                      className="w-full bg-slate-950 border border-slate-800 rounded-lg p-2 font-mono text-[11px] text-amber-400 focus:outline-none focus:border-sky-500"
                    />
                  </div>

                  <div>
                    <label className="block text-xs font-medium text-slate-400 mb-1">
                      Địa Chỉ IP Máy Chủ Điều Khiển (IPs) ({draftData.ips_list?.length || 0})
                    </label>
                    <textarea
                      rows={4}
                      value={(draftData.ips_list || []).join('\n')}
                      onChange={(e) => setDraftData({
                        ...draftData,
                        ips_list: e.target.value.split('\n').map((s: string) => s.trim()).filter(Boolean),
                      })}
                      placeholder="Mỗi địa chỉ IP một dòng..."
                      className="w-full bg-slate-950 border border-slate-800 rounded-lg p-2 font-mono text-[11px] text-emerald-400 focus:outline-none focus:border-sky-500"
                    />
                  </div>
                </div>
              </div>
            </div>
          )}
          {previewData && <ReportPreview type={reportType} data={previewData} />}
        </div>
      )}

      <ConfirmModal
        isOpen={Boolean(pendingReportType)}
        onClose={() => setPendingReportType(null)}
        onConfirm={() => {
          if (pendingReportType) {
            applyReportTypeSwitch(pendingReportType);
            setPendingReportType(null);
          }
        }}
        title="Đổi loại báo cáo khi chưa xuất bản?"
        message="Bản thảo và bản xem trước hiện tại sẽ bị xóa khi chuyển sang mẫu báo cáo khác."
        profileId={activeProfile}
        confirmText="Chuyển mẫu báo cáo"
        confirmVariant="warning"
      />
    </div>
  );
};
