import test from 'node:test';
import assert from 'node:assert/strict';
import { formatBytes, hasProcessing, MAX_FILE_BYTES, uploadProblem } from './sources.js';

test('업로드 전 검사: 확장자(대소문자 무시), 10 MiB, 20개', () => {
  assert.equal(uploadProblem({ name: '안내.PDF', size: 100 }, 0), null);
  assert.equal(uploadProblem({ name: 'a.md', size: MAX_FILE_BYTES }, 19), null);
  assert.match(uploadProblem({ name: 'a.docx', size: 1 }, 0), /TXT, MD, PDF/);
  assert.match(uploadProblem({ name: 'a.txt', size: MAX_FILE_BYTES + 1 }, 0), /10 MiB/);
  assert.match(uploadProblem({ name: 'a.txt', size: 1 }, 20), /20개/);
  assert.match(uploadProblem(null, 0), /선택/);
});

test('처리 중 자료가 있을 때만 폴링 대상', () => {
  assert.equal(hasProcessing(null), false);
  assert.equal(hasProcessing({ sources: [{ status: 'ready' }, { status: 'failed' }], files: [] }), false);
  assert.equal(hasProcessing({ sources: [{ status: 'processing' }] }), true);
  assert.equal(hasProcessing({ files: [{ status: 'processing' }] }), true);
});

test('파일 크기 표시', () => {
  assert.equal(formatBytes(500), '500 B');
  assert.equal(formatBytes(125000), '122.1 KB');
  assert.equal(formatBytes(MAX_FILE_BYTES), '10.0 MB');
});
