const ILLEGAL_FILENAME_CHARACTERS = /[\\\\/*?:"<>|]/g;

export function reportFilename(reportId: string, title: string): string {
  const safeId = (reportId.trim() || "Báo cáo").replace(ILLEGAL_FILENAME_CHARACTERS, "_");
  const safeTitle = (title.trim() || "Báo cáo").replace(ILLEGAL_FILENAME_CHARACTERS, "_");
  return `[${safeId}] ${safeTitle}.docx`;
}
