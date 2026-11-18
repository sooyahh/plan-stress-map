// 화면 쪽에서 엔진 작업자를 부르는 얇은 층. 요청마다 번호를 붙여 응답을 짝짓는다.
let worker;
let next = 0;
const waiting = new Map();

function call(type, request) {
  if (!worker) {
    worker = new Worker(new URL('../engine-worker.js?v=20261112k', import.meta.url));
    worker.onmessage = ({ data }) => {
      const entry = waiting.get(data.id);
      if (!entry) return;
      waiting.delete(data.id);
      data.ok ? entry.resolve({ result: data.result, ms: data.ms }) : entry.reject(new Error(data.error));
    };
    worker.onerror = event => {
      for (const entry of waiting.values()) entry.reject(new Error(event.message || '엔진 작업자 오류'));
      waiting.clear();
    };
  }
  const id = ++next;
  return new Promise((resolve, reject) => {
    waiting.set(id, { resolve, reject });
    worker.postMessage({ id, type, request });
  });
}

export const bootEngine = () => call('boot');
export const getCatalog = async () => (await call('catalog')).result;
// 서버와 같은 형태: { http_status, body }. body.status가 'error'면 입력 오류다.
export async function calculate(request) {
  const { result, ms } = await call('calculate', request);
  return { ...result, ms };
}
// 지도 다시 그리기용 가벼운 계산: 요청 목록 → [{ status, verdict: { failed, margin, min_cash } } | 오류 본문] (D-061)
export async function calculateVerdicts(requests) {
  const { result, ms } = await call('verdicts', requests);
  return { results: result, ms };
}
