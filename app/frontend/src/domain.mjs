export const number = (value, digits = 2) => new Intl.NumberFormat('ko-KR', { maximumFractionDigits: digits }).format(value);
export const won = value => `${number(value, 0)}원`;
// 큰 숫자 표시용: 만 원 단위 반올림, 1억 이상은 "5억 4,492만". 정확한 값은 won()으로 함께 보인다.
export function manWon(value) {
  const sign = value < 0 ? '−' : '';
  const abs = Math.abs(value);
  const rounded = Math.round(abs / 1e4);
  const eok = Math.floor(rounded / 1e4);
  const man = rounded % 1e4;
  if (eok && man) return `${sign}${eok}억 ${number(man, 0)}만 원`;
  if (eok) return `${sign}${eok}억 원`;
  return `${sign}${number(man, 0)}만 원`;
}
export function dateLabel(value) {
  if (value === null || value === undefined) return '없음';
  return `${String(value).slice(0, 4)}년 ${Number(String(value).slice(5, 7))}월`;
}
export function displayValue(value, unit, units) {
  if (value === null || value === undefined) return '없음';
  if (unit === 'month') return dateLabel(value);
  if (unit === 'bool') return value ? '예' : '아니오 (휴직)';
  const conversion = units[unit];
  if (!conversion) throw new Error(`정의되지 않은 표시 단위: ${unit}`);
  return `${number(value * conversion.scale, unit === 'won' || unit === 'int' ? 0 : 3)}${conversion.suffix}`;
}
export function inputDisplay(value, variable, units) {
  if (value === null) return '';
  if (variable.kind === 'month') return value;
  return String(Number((value * units[variable.unit].scale).toFixed(10)));
}
export function readInputs(variables, controls, units) {
  const values = {};
  const errors = [];
  for (const variable of variables) {
    const raw = controls.get(variable.code).value.trim();
    if (variable.kind === 'month') { values[variable.code] = raw || null; continue; }
    const displayed = Number(raw);
    if (raw === '' || !Number.isFinite(displayed)) { errors.push({field: variable.code, message: '숫자를 입력해 주세요.'}); continue; }
    const value = Number((displayed / units[variable.unit].scale).toFixed(12));
    if ((variable.kind === 'int' || variable.kind === 'won') && !Number.isInteger(value)) {
      errors.push({field: variable.code, message: variable.kind === 'won' ? '금액은 원 단위 정수로 입력해 주세요.' : '개월 수는 정수로 입력해 주세요.'});
    } else if (value < variable.low || value > variable.high) {
      errors.push({field: variable.code, message: `시험 범위: ${displayValue(variable.low, variable.unit, units)} ~ ${displayValue(variable.high, variable.unit, units)}`});
    } else { values[variable.code] = value; }
  }
  const start = variables.find(v => v.code === 'gap_start');
  if (values.gap_months === 0) { values.gap_start = null; }
  else if (!/^\d{4}-(0[1-9]|1[0-2])$/.test(values.gap_start || '')) {
    errors.push({field: 'gap_start', message: '공백이 있으면 시작월을 선택해 주세요.'});
  } else if (values.gap_start < start.low || values.gap_start > start.high) {
    errors.push({field: 'gap_start', message: `시작월은 ${dateLabel(start.low)} ~ ${dateLabel(start.high)}입니다.`});
  }
  return { values, errors };
}
export function sameInputs(a, b) {
  return !!a && !!b && Object.keys(a).length === Object.keys(b).length && Object.keys(a).every(key => a[key] === b[key]);
}
