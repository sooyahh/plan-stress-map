/* 서버/브라우저 제공자를 교체할 때 이 계층의 반환 계약을 유지한다. */
export class ServiceError extends Error {
  constructor(message, code = 'network_error', field = null) {
    super(message);
    this.name = 'ServiceError';
    this.code = code;
    this.field = field;
  }
}
export const INPUT_CODES = ['gap_start', 'gap_months', 'reemployment_ratio', 'gap_extra_spending', 'inflation', 'housing_growth', 'real_income_gap', 'home_price'];
const required = (condition, message) => { if (!condition) throw new ServiceError(`계약 응답을 확인해 주세요: ${message}`, 'contract_error'); };
const finite = value => typeof value === 'number' && Number.isFinite(value);
const month = value => typeof value === 'string' && /^\d{4}-(0[1-9]|1[0-2])$/.test(value);

export function validateCatalog(data) {
  required(data?.contract_version === '1.0', '지원하지 않는 계약 버전');
  required(Array.isArray(data.scenarios) && data.scenarios.some(s => s.code === '02_base_proposal'), '02 기본 제안 없음');
  required(Array.isArray(data.variables) && data.variables.length === 8 && new Set(data.variables.map(v => v.code)).size === 8, '여덟 변수 목록');
  for (const variable of data.variables) {
    required(INPUT_CODES.includes(variable.code), '허용 목록 밖 변수');
    required(['month', 'int', 'won', 'float'].includes(variable.kind), '변수 종류');
    const unit = data.display_units?.[variable.unit];
    required(unit && finite(unit.scale) && unit.scale > 0 && typeof unit.suffix === 'string', '표시 단위');
    required(typeof variable.label === 'string' && typeof variable.note === 'string' && typeof variable.source_text === 'string', '입력 설명');
    required(variable.source_status === 'unverified', 'v1.0 범위 출처 상태');
    required(variable.kind === 'month' ? month(variable.low) && month(variable.high) : finite(variable.low) && finite(variable.high), '입력 범위');
  }
  const defaults = data.scenarios.find(s => s.code === '02_base_proposal').defaults;
  required(defaults && INPUT_CODES.every(code => Object.hasOwn(defaults, code)), '02 기본 입력');
  required(typeof data.notice === 'string' && data.failure && typeof data.failure.definition === 'string' && data.gap_type === 'leave', '고정 안내와 판정 기준');
  return data;
}

export function validateResult(data) {
  required(data?.status === 'ok' && data.contract_version === '1.0', '계산 성공 응답 형식');
  required(data.scenario?.code === '02_base_proposal', '최소판 밖 시나리오');
  const v = data.verdict;
  required(v && typeof v.failed === 'boolean' && typeof v.label === 'string' && finite(v.min_cash) && month(v.min_cash_month) && finite(v.margin) && month(v.margin_month) && month(v.margin_from) && finite(v.cash_floor) && typeof v.criterion === 'string', '판정 및 최저 현금');
  required(data.first_shortfall === null || (month(data.first_shortfall?.month) && typeof data.first_shortfall?.cause_label === 'string'), '처음 부족한 월/원인');
  required((v.failed && data.first_shortfall !== null) || (!v.failed && data.first_shortfall === null), '판정과 최초 부족 정보 불일치');
  required(month(data.retirement?.retire_month), '은퇴 기간');
  const m = data.monthly;
  required(m && Array.isArray(m.month) && m.month.length > 0 && m.month.every(month), '월별 날짜 배열');
  for (const key of ['cash', 'net_cashflow', 'client_income', 'spouse_income', 'event_outflow', 'emergency_target']) {
    required(Array.isArray(m[key]) && m[key].length === m.month.length, `월별 ${key} 배열 길이`);
    required(m[key].every(value => finite(value) || (key === 'emergency_target' && value === null)), `월별 ${key} 값`);
  }
  required(m.month.every((value, i) => i === 0 || value > m.month[i - 1]), '월별 날짜 정렬');
  required(Array.isArray(data.events) && data.events.every(e => month(e.month) && typeof e.label === 'string'), '사건 데이터');
  required(Array.isArray(data.applied) && data.applied.every(e => typeof e.label === 'string' && typeof e.key === 'string'), '실제 적용값');
  required(Array.isArray(data.engine_checks) && data.engine_checks.every(e => typeof e === 'string') && data.surrogate === null, '엔진 경고/예약 필드');
  required(data.inputs && INPUT_CODES.every(code => Object.hasOwn(data.inputs, code)), '응답 입력값');
  required(data.meta && typeof data.meta.engine_version === 'string' && typeof data.meta.computed_at === 'string' && typeof data.meta.stress_space_version === 'string' && typeof data.notice === 'string', '재현 메타데이터');
  return data;
}

async function request(url, options = {}) {
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), 20000);
  try {
    const response = await fetch(url, { ...options, cache: 'no-store', signal: controller.signal });
    let body;
    try { body = await response.json(); } catch { throw new ServiceError('서버가 JSON 대신 다른 응답을 보냈습니다. 로컬 Python 서버 주소인지 확인해 주세요.', 'contract_error'); }
    if (body?.status === 'error') {
      throw new ServiceError(body.error?.message || '계산할 수 없습니다.', body.error?.code || 'invalid_request', body.error?.field || null);
    }
    if (!response.ok) throw new ServiceError(`서버 응답 오류(HTTP ${response.status})`, 'server_error');
    return body;
  } catch (error) {
    if (error instanceof ServiceError) throw error;
    if (error.name === 'AbortError') throw new ServiceError('응답 대기 시간이 초과되었습니다. 서버 상태를 확인하고 다시 계산해 주세요.', 'timeout');
    throw new ServiceError('로컬 서버에 연결할 수 없습니다. python -m app.engine_api.server 실행 상태를 확인해 주세요.');
  } finally { clearTimeout(timer); }
}

export async function getCatalog() { return validateCatalog(await request('/api/catalog')); }
export async function calculate(payload) {
  return validateResult(await request('/api/calculate', {
    method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(payload)
  }));
}
