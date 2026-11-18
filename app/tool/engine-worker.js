// 브라우저 안의 Python(Pyodide)으로 실제 엔진을 돌리는 작업자 (DECISIONS D-035).
// 화면이 멈추지 않도록 별도 스레드에서 실행한다. 엔진 코드는 engine/engine.zip의 원본 그대로이며,
// 서버(app/engine_api/server.py)와 같은 진입점 service.handle()·catalog()를 부른다.
const PYODIDE = 'https://cdn.jsdelivr.net/pyodide/v0.26.4/full/';
importScripts(PYODIDE + 'pyodide.js');

let ready = null;
async function boot() {
  const started = performance.now();
  const pyodide = await loadPyodide({ indexURL: PYODIDE });
  await pyodide.loadPackage('pyyaml');
  const zip = await fetch('./engine/engine.zip?v=20261112k').then(r => {
    if (!r.ok) throw new Error(`engine.zip을 읽지 못했습니다 (${r.status})`);
    return r.arrayBuffer();
  });
  pyodide.unpackArchive(zip, 'zip', { extractDir: '/afpk' });
  pyodide.runPython(`
import sys, json
sys.path.insert(0, '/afpk')
from app.engine_api import service
def _calc(text):
    status, body = service.handle(json.loads(text))
    return json.dumps({"http_status": status, "body": body}, ensure_ascii=False)
def _catalog():
    return json.dumps(service.catalog(), ensure_ascii=False)
def _verdicts(text):
    return json.dumps(service.verdicts(json.loads(text)), ensure_ascii=False)
`);
  return { pyodide, calc: pyodide.globals.get('_calc'), catalog: pyodide.globals.get('_catalog'),
           verdicts: pyodide.globals.get('_verdicts'), bootMs: performance.now() - started };
}

self.onmessage = async ({ data }) => {
  const { id, type, request } = data;
  try {
    ready ??= boot();
    const engine = await ready;
    const started = performance.now();
    let result;
    if (type === 'boot') result = { bootMs: engine.bootMs };
    else if (type === 'catalog') result = JSON.parse(engine.catalog());
    else if (type === 'calculate') result = JSON.parse(engine.calc(JSON.stringify(request)));
    // 지도 다시 그리기용: 요청 여러 개를 한 번에 받아 판정·잔고만 돌려준다 (D-061)
    else if (type === 'verdicts') result = JSON.parse(engine.verdicts(JSON.stringify(request)));
    else throw new Error(`알 수 없는 요청: ${type}`);
    self.postMessage({ id, ok: true, result, ms: performance.now() - started });
  } catch (error) {
    self.postMessage({ id, ok: false, error: String(error && error.message || error) });
  }
};
