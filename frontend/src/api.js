// 계약 1절: 성공은 객체 그대로, 실패는 {"error":{code,message,details,request_id}}.
export class ApiError extends Error {
  constructor(status, code, message, details = {}) {
    super(message);
    this.status = status;
    this.code = code;
    this.details = details;
  }
}

export async function api(path, { method = 'GET', body } = {}) {
  const options = { method };
  if (body instanceof FormData) {
    options.body = body; // multipart 경계는 브라우저가 Content-Type에 넣는다
  } else if (body !== undefined) {
    options.headers = { 'Content-Type': 'application/json' };
    options.body = JSON.stringify(body);
  }

  let response;
  try {
    response = await fetch(`/api${path}`, options);
  } catch {
    throw new ApiError(0, 'NETWORK_ERROR', '서버에 연결할 수 없습니다. 백엔드가 실행 중인지 확인해 주세요.');
  }

  if (response.status === 204) return null;

  let data = null;
  try {
    data = await response.json();
  } catch {
    // 프록시 오류 페이지처럼 JSON이 아닌 응답
  }

  if (!response.ok) {
    const error = data?.error;
    if (!error) {
      throw new ApiError(response.status, 'UNKNOWN_ERROR', `서버가 응답하지 않거나 형식이 다릅니다. (HTTP ${response.status})`);
    }
    throw new ApiError(response.status, error.code, error.message, error.details ?? {});
  }
  return data;
}

// 목록 API는 limit 최대 100이라, 한 주 일정이 많아도 빠지지 않게 끝까지 읽는다.
export async function fetchAllEvents(fromIso, toIso) {
  const items = [];
  let total = Infinity;
  while (items.length < total) {
    const query = new URLSearchParams({ from: fromIso, to: toIso, limit: '100', offset: String(items.length) });
    const page = await api(`/events?${query}`);
    items.push(...page.items);
    total = page.total;
    if (page.items.length === 0) break;
  }
  return items;
}
