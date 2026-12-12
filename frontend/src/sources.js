// 계약 10.1: TXT/MD/PDF, 파일당 10 MiB, 목표당 20개. 최종 판단은 서버가 한다.
export const ACCEPTED_EXTENSIONS = ['.txt', '.md', '.pdf'];
export const MAX_FILE_BYTES = 10 * 1024 * 1024;
export const MAX_FILES_PER_GOAL = 20;

// 업로드 전에 걸러낼 문제를 사용자 문장으로 돌려준다. 문제가 없으면 null.
export function uploadProblem(file, fileCount) {
  if (!file) return '올릴 파일을 선택해 주세요.';
  const name = file.name.toLowerCase();
  if (!ACCEPTED_EXTENSIONS.some((ext) => name.endsWith(ext))) return 'TXT, MD, PDF 파일만 올릴 수 있습니다.';
  if (file.size > MAX_FILE_BYTES) return '파일은 10 MiB 이하만 올릴 수 있습니다.';
  if (fileCount >= MAX_FILES_PER_GOAL) return `목표 하나에 파일은 최대 ${MAX_FILES_PER_GOAL}개까지 올릴 수 있습니다.`;
  return null;
}

// 상세 화면에 아직 처리 중인 자료가 있으면 폴링한다(계약 5.1).
export function hasProcessing(goal) {
  if (!goal) return false;
  return [...(goal.sources ?? []), ...(goal.files ?? [])].some((item) => item.status === 'processing');
}

export function formatBytes(bytes) {
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
  return `${(bytes / 1024 / 1024).toFixed(1)} MB`;
}
