// 계획 붕괴 지도 — 서버 없이 열리는 통합 도구 (DECISIONS D-035).
// 숫자는 두 곳에서만 온다: 이 브라우저의 엔진 계산(engine-worker.js)과 미리 계산한 실험 결과(data/results.json).
import { bootEngine, getCatalog, calculate, calculateVerdicts } from './engine.mjs?v=20261112k'; // 판이 바뀌면 v도 바꾼다: 예전 파일이 캐시에 남으면 새 함수를 못 찾음 (D-061)
import { number, won, manWon, dateLabel, displayValue, inputDisplay, readInputs, sameInputs } from '../lib/domain.mjs';
import { createCashChart } from '../lib/chart.mjs';
import { drawMap, axisPosition, axisValue, marginAt, bandColors, BAND_LABELS } from './maps.mjs?v=20261112b';

const $ = id => document.getElementById(id);
const BASE_PLAN = '02_base_proposal';
const LIVE_STEPS = 12; // 지도 다시 그리기: 축마다 12칸 (12×12 = 계산 144회, 쉬는 기간 지도는 12×13). 미리 계산한 지도(30칸)보다 성김
const GAP_CODES = ['gap_months', 'gap_start', 'reemployment_ratio', 'gap_extra_spending'];
const GAP_LOCKED = new Set(['gap_start', 'reemployment_ratio', 'gap_extra_spending']);
const REDUCED = matchMedia('(prefers-reduced-motion: reduce)');
const controls = new Map();
const dials = new Map();
let catalog, results;
let plan = BASE_PLAN;
let mapIndex = 0;
const liveGrids = new Map(); // `${안}|${지도}` → 이 브라우저에서 지금 조건으로 다시 계산한 격자 (D-059)
let lastResult = null;
let requestSeq = 0;
let timer;
let aiMetric = 'accuracy';
const chart = createCashChart($('cash-chart'), $('inspect-month'), $('inspected-month'), $('inspected-value'), $('chart-events'), $('chart-scope'));

function text(tag, content, className) {
  const e = document.createElement(tag);
  if (content !== undefined) e.textContent = content;
  if (className) e.className = className;
  return e;
}
const percent = v => `${number(v * 100, 1)}%`;
const defaultsOf = code => catalog.scenarios.find(s => s.code === code).defaults;
const shortLabel = label => label.replace(/\(.*\)/, '').trim();
// 화면에 보이는 조건·설계안 이름 (AI·계산 용어를 모르는 사람 기준, 쉬운 말 1단계).
// 계산기·데이터 안의 이름은 그대로 두고 화면에서만 바꿔 부른다.
const NAMES = {
  gap_start: '쉬기 시작하는 달',
  gap_months: '일을 쉬는 기간',
  reemployment_ratio: '복귀 후 월급 (쉬기 전 = 100%)',
  gap_extra_spending: '쉬는 동안 추가 지출',
  inflation: '물가 상승률 (해마다)',
  housing_growth: '집값 상승률 (해마다)',
  real_income_gap: '월급이 물가보다 더 오르는 정도',
  home_price: '실제 집값 (계획한 예산 = 100%)',
};
const SHORT_NAMES = { ...NAMES, gap_months: '쉬는 기간', reemployment_ratio: '복귀 후 월급', inflation: '물가 상승률', housing_growth: '집값 상승률', home_price: '살 집 가격' };
const nameOf = (code, fallback) => SHORT_NAMES[code] ?? shortLabel(fallback ?? code);
// 세 안은 본문 4단계 4-3절 「자가 마련과 대안 비교」의 비교안이다. 칸에는 짧은 줄, 칸 아래에는 고른 안의 설명.
const PLAN_INFO = {
  '02a_home_2034': {
    short: '2034년 · 4억 원',
    detail: '고객이 원래 원한 대로 2034년 1월에 4억 원 집을 삽니다. 둘째 육아휴직 직후라, 본문 계산에서는 집을 산 직후 남은 돈이 6개월치 비상금 목표보다 적습니다(잔고가 0원 밑으로 가지는 않음).',
  },
  '02_base_proposal': {
    short: '2035년 · 4억 원',
    detail: '집 예산 4억 원은 그대로 두고 사는 시기만 2035년 1월로 1년 늦춥니다. 그동안 돈을 더 모아 집을 산 직후에도 비상금을 지킵니다. 본문이 추천하는 안입니다.',
  },
  '02c_home_2034_360m': {
    short: '2034년 · 3.6억 원',
    detail: '2034년 1월에 사되 집 예산을 3.6억 원으로 낮춥니다. 비상금은 지키지만 원하던 집 수준을 낮추는 안입니다.',
  },
};
const PLAN_NAME = { '02a_home_2034': '대안 A', '02_base_proposal': '권고안 B', '02c_home_2034_360m': '대안 C' };
const METHOD_NAMES = { active: 'AI 탐색', random: '무작위로 고르기', lhs: '고르게 나눠 고르기' };
const METRIC_NAMES = { accuracy: '맞힌 비율', near_accuracy: '아슬아슬한 조합에서 맞힌 비율', missed_fail_rate: '위험을 놓친 비율', false_alarm_rate: '괜히 위험하다고 한 비율' };
const fmt = (code, v) => {
  const variable = catalog?.variables.find(x => x.code === code);
  return variable ? displayValue(v, variable.unit, catalog.display_units) : '';
};

// 큰 숫자는 이전 값에서 새 값으로 짧게 넘어간다 (움직임 줄이기 설정이면 바로 바꾼다).
function tween(node, to, format) {
  const from = Number(node.dataset.value);
  node.dataset.value = String(to);
  cancelAnimationFrame(node.__raf);
  if (REDUCED.matches || !Number.isFinite(from) || from === to) { node.textContent = format(to); return; }
  const start = performance.now(), span = 420;
  const step = now => {
    const t = Math.min(1, (now - start) / span), e = 1 - (1 - t) ** 3;
    node.textContent = format(t < 1 ? from + (to - from) * e : to);
    if (t < 1) node.__raf = requestAnimationFrame(step);
  };
  node.__raf = requestAnimationFrame(step);
}

// ---------- 안 고르기 (미리 계산한 결과) ----------
function renderPlans() {
  const target = $('plan-cards'); target.replaceChildren();
  const comparison = $('plan-comparison');
  for (const p of results.plans) {
    const name = PLAN_NAME[p.code] ?? p.name;
    const tab = text('button', '', 'plan-tab');
    tab.append(text('span', name, 'plan-tab-name'));
    if (PLAN_INFO[p.code]) tab.append(text('span', PLAN_INFO[p.code].short, 'plan-tab-sub'));
    tab.type = 'button'; tab.dataset.plan = p.code;
    tab.setAttribute('role', 'radio');
    tab.setAttribute('aria-checked', String(p.code === plan));
    tab.addEventListener('click', () => selectPlan(p.code));
    target.append(tab);
    const stress = results.stress_map.plans.find(row => row.code === p.code);
    if (stress) comparison.append(text('li', `${name} · ${number(stress.n, 0)}가지 중 ${number(stress.fail, 0)}가지에서 잔고 부족 (${percent(stress.fail_share)})`));
  }
  renderPlanDetail();
}
function renderPlanDetail() {
  const p = results.plans.find(row => row.code === plan);
  const detail = $('plan-detail');
  if (!p || !detail) return;
  detail.replaceChildren(text('strong', PLAN_NAME[p.code] ?? p.name), ` ${PLAN_INFO[p.code]?.detail ?? p.description}`);
}
function selectPlan(code) {
  plan = code;
  for (const tab of document.querySelectorAll('.plan-tab')) tab.setAttribute('aria-checked', String(tab.dataset.plan === code));
  renderPlanDetail();
  updateTicks();
  renderAtlas();
  schedule(0);
}

// ---------- 입력 ----------
function thresholdTicks(code, values) {
  // 02에서 한 가지씩 바꿨을 때 처음 깨지는 값. 공백 기간은 지금 시작월의 최소 공백 기간을 쓴다.
  if (code === 'gap_months') {
    const start = values.gap_start;
    const row = start && results.thresholds.gap_profile.find(g => g.gap_start === start);
    return row && row.min_fail_months !== null ? [{ value: row.min_fail_months, note: `${dateLabel(start)}에 쉬기 시작하면 ${row.min_fail_months}개월부터 바닥남` }] : [];
  }
  return results.thresholds.one_at_a_time.filter(t => t.code === code && t.fails_within_range)
    .map(t => ({ value: t.threshold, note: `${t.direction === 'low' ? '이 값보다 낮으면' : '이 값보다 높으면'} 바닥남 (${t.cause_label} 때)` }));
}
function updateTicks() {
  const values = currentValues();
  for (const [code, dial] of dials) {
    const wrap = dial.parentElement;
    wrap.querySelectorAll('.tick').forEach(t => t.remove());
    if (plan !== BASE_PLAN) continue;
    const variable = catalog.variables.find(v => v.code === code);
    const scale = catalog.display_units[variable.unit].scale;
    for (const tick of thresholdTicks(code, values)) {
      const display = tick.value * scale;
      const pct = (display - Number(dial.min)) / (Number(dial.max) - Number(dial.min)) * 100;
      if (!(pct >= 0 && pct <= 100)) continue;
      const mark = text('span', undefined, 'tick');
      mark.style.left = `${pct}%`;
      mark.title = `${displayValue(tick.value, variable.unit, catalog.display_units)}: ${tick.note}`;
      mark.setAttribute('aria-hidden', 'true');
      wrap.append(mark);
    }
  }
}
function createField(variable) {
  const unit = catalog.display_units[variable.unit];
  const field = text('div', undefined, 'field'); field.id = `${variable.code}-field`;
  const heading = text('div', undefined, 'field-heading');
  const label = text('label', NAMES[variable.code] ?? variable.short_label);
  label.htmlFor = variable.code;
  const shell = text('div', undefined, 'input-shell');
  const input = document.createElement('input');
  input.id = variable.code; input.name = variable.code; input.autocomplete = 'off';
  input.type = variable.kind === 'month' ? 'month' : 'number';
  input.setAttribute('aria-describedby', `${variable.code}-range ${variable.code}-error`);
  if (variable.kind === 'month') { input.min = variable.low; input.max = variable.high; }
  else {
    input.min = inputDisplay(variable.low, variable, catalog.display_units);
    input.max = inputDisplay(variable.high, variable, catalog.display_units);
    input.step = variable.step === null ? 'any' : String(Number((variable.step * unit.scale).toFixed(10)));
    input.inputMode = variable.kind === 'int' || variable.kind === 'won' ? 'numeric' : 'decimal';
  }
  shell.append(input);
  if (unit.suffix) shell.append(text('span', variable.code === 'gap_extra_spending' ? `${unit.suffix}/월` : unit.suffix, 'input-unit'));
  heading.append(label, shell);
  field.append(heading);
  if (variable.kind !== 'month') {
    // 숫자 칸이 원본, 슬라이더는 보조 (보조기기에는 숨김)
    const wrap = text('div', undefined, 'dial-wrap');
    const dial = document.createElement('input');
    dial.type = 'range'; dial.className = 'dial'; dial.tabIndex = -1; dial.setAttribute('aria-hidden', 'true');
    dial.min = input.min; dial.max = input.max; dial.step = input.step;
    dial.addEventListener('input', () => { input.value = dial.value; input.dispatchEvent(new Event('input', { bubbles: true })); });
    input.addEventListener('input', () => { dial.value = input.value; });
    wrap.append(dial); field.append(wrap); dials.set(variable.code, dial);
  }
  const range = text('p', undefined, 'field-range'); range.id = `${variable.code}-range`;
  range.append(text('span', displayValue(variable.low, variable.unit, catalog.display_units)), text('span', displayValue(variable.high, variable.unit, catalog.display_units)));
  field.append(range);
  if (GAP_LOCKED.has(variable.code)) {
    const locked = text('p', '「일을 쉬는 기간」을 1개월 이상으로 하면 열립니다.', 'locked-message'); locked.id = `${variable.code}-locked-message`;
    field.append(locked);
  }
  const source = document.createElement('details'); source.className = 'source-details';
  source.append(text('summary', '이 조건 설명'), text('p', variable.note, 'field-help'), text('p', variable.source_text, 'source-text'));
  const error = text('p', '', 'field-error'); error.id = `${variable.code}-error`; error.hidden = true;
  field.append(source, error);
  controls.set(variable.code, input);
  return field;
}
function buildInputs() {
  const target = $('inputs'); target.replaceChildren();
  const byCode = new Map(catalog.variables.map(v => [v.code, v]));
  const groups = [
    ['경제 상황', catalog.variables.map(v => v.code).filter(c => !GAP_CODES.includes(c))],
    ['일을 쉬는 경우 (선택)', GAP_CODES],
  ];
  for (const [title, codes] of groups) {
    const group = text('section', undefined, 'input-group');
    const header = text('div', undefined, 'input-group-header');
    header.append(text('h3', title));
    group.append(header);
    for (const code of codes) group.append(createField(byCode.get(code)));
    target.append(group);
  }
  setValues(defaultsOf(BASE_PLAN));
}
function setValue(code, value) {
  const variable = catalog.variables.find(v => v.code === code);
  const input = controls.get(code);
  input.value = value === null ? '' : inputDisplay(value, variable, catalog.display_units);
  if (dials.has(code)) dials.get(code).value = input.value;
}
function setValues(values) {
  for (const variable of catalog.variables) setValue(variable.code, values[variable.code]);
  syncGap();
}
function syncGap() {
  const hasGap = Number(controls.get('gap_months').value) > 0;
  for (const code of GAP_LOCKED) {
    controls.get(code).disabled = !hasGap;
    if (dials.has(code)) dials.get(code).disabled = !hasGap;
    $(`${code}-locked-message`).hidden = hasGap;
    $(`${code}-field`).dataset.locked = String(!hasGap);
  }
  // 공백을 처음 켜면 시작월을 범위 첫 달로 채워 바로 계산되게 한다.
  const start = controls.get('gap_start');
  if (hasGap && !start.value) start.value = catalog.variables.find(v => v.code === 'gap_start').low;
}
function currentValues() {
  const { values } = readInputs(catalog.variables, controls, catalog.display_units);
  return values;
}
function clearFieldErrors() {
  for (const [code, input] of controls) { input.removeAttribute('aria-invalid'); $(`${code}-error`).hidden = true; }
}
function markField(code, message) {
  const input = controls.get(code);
  if (!input) return;
  input.setAttribute('aria-invalid', 'true');
  $(`${code}-error`).textContent = message; $(`${code}-error`).hidden = false;
}

// ---------- 계산 ----------
function schedule(delay = 220) {
  clearTimeout(timer);
  timer = setTimeout(run, delay);
}
async function run() {
  if (!catalog) return;
  clearFieldErrors();
  const { values, errors } = readInputs(catalog.variables, controls, catalog.display_units);
  if (errors.length) {
    errors.forEach(e => markField(e.field, e.message));
    $('form-status').textContent = '입력한 숫자가 형식이나 시험 범위를 벗어났습니다. 바로 전 계산 결과를 그대로 보여 줍니다.';
    $('result-state').textContent = '입력 확인 필요'; $('result-state').dataset.state = 'stale';
    return;
  }
  const seq = ++requestSeq;
  $('result-panel').setAttribute('aria-busy', 'true');
  $('result-state').textContent = '계산 중'; $('result-state').dataset.state = 'busy';
  try {
    const { http_status: status, body, ms } = await calculate({ contract_version: catalog.contract_version, scenario: plan, inputs: values });
    if (seq !== requestSeq) return; // 그사이 입력이 또 바뀌었으면 버린다
    if (body.status !== 'ok') {
      markField(body.error.field, body.error.message);
      $('form-status').textContent = `${body.error.message} (${status})`;
      $('result-state').textContent = '입력 확인 필요'; $('result-state').dataset.state = 'stale';
      return;
    }
    if (!sameInputs(values, body.inputs)) throw new Error('계산 응답의 입력이 요청과 다릅니다.');
    lastResult = body;
    renderResult(body);
    renderAtlas();
    $('form-status').textContent = '';
    $('engine-timing').textContent = `마지막 계산: 이 브라우저 안의 계산 엔진으로 ${number(ms, 0)}ms`;
  } catch (error) {
    if (seq !== requestSeq) return;
    $('global-error').textContent = `계산하지 못했습니다: ${error.message}`; $('global-error').hidden = false;
    $('result-state').textContent = '계산 오류'; $('result-state').dataset.state = 'stale';
  } finally {
    if (seq === requestSeq) $('result-panel').setAttribute('aria-busy', 'false');
  }
}
function renderResult(result) {
  const { verdict, first_shortfall: first } = result;
  $('results').hidden = false; $('global-error').hidden = true;
  const code = result.scenario.code;
  const defaults = defaultsOf(code);
  const isDefault = sameInputs(result.inputs, defaults);
  const changes = catalog.variables
    .filter(v => (result.inputs.gap_months > 0 || !GAP_LOCKED.has(v.code)) && result.inputs[v.code] !== defaults[v.code])
    .map(v => `${NAMES[v.code] ?? v.short_label} ${displayValue(result.inputs[v.code], v.unit, catalog.display_units)}`);
  $('condition-summary').textContent = changes.length ? `바꾼 조건 · ${changes.join(' · ')}` : '기본 조건으로 계산';
  $('result-state').textContent = PLAN_NAME[code] ?? result.scenario.name; $('result-state').dataset.state = 'ok';
  $('verdict').dataset.failed = String(verdict.failed);
  $('verdict-label').textContent = verdict.failed ? '바닥남' : '버팀';
  $('criterion').textContent = `판정 기준: 은퇴 전 어느 달이든 월말 잔고가 ${won(verdict.cash_floor)} 아래로 내려가면 ‘바닥남’으로 봅니다.`;
  const where = isDefault ? '기본 가정에서는' : '지금 조건에서는';
  $('result-heading').textContent = first ? `${where} ${dateLabel(first.month)}에 통장 잔고가 처음 0원 아래로 내려갑니다.` : `${where} 은퇴 전 잔고가 0원 이상 유지됩니다.`;
  // 현재 입력의 판정과 여러 조건을 시험한 비교 비율을 함께 설명한다.
  const s = results.stress_map.plans.find(p => p.code === code);
  const spread = $('spread-note'); spread.hidden = !s;
  if (s) spread.textContent = `${isDefault ? '조건을 하나도 바꾸지 않았을 때' : '지금 입력한 조건 한 가지'}의 결과입니다. 이 안은 조건을 ${number(s.n, 0)}가지로 바꿔 계산하면 그중 ${number(s.fail, 0)}가지(${percent(s.fail_share)})에서 통장이 바닥납니다. 어떤 조건에서 바닥나는지는 색 지도에서 볼 수 있습니다.`;
  $('result-heading').dataset.failed = String(verdict.failed);
  tween($('min-cash'), verdict.min_cash, manWon);
  $('min-cash').classList.toggle('negative', verdict.min_cash < verdict.cash_floor);
  $('min-month').textContent = `${dateLabel(verdict.min_cash_month)} (${won(verdict.min_cash)})`;
  // 좁은 화면에서 지도를 보는 동안 위쪽에 붙어 있는 결과 요약 줄 (D-057). 넓은 화면에서는 CSS로 숨긴다.
  const mini = $('mini-result');
  if (mini) {
    const low = text('strong', manWon(verdict.min_cash));
    low.classList.toggle('negative', verdict.min_cash < verdict.cash_floor);
    mini.replaceChildren(`${PLAN_NAME[code] ?? result.scenario.name} · 은퇴 전 최저 `, low, first ? ` · ${dateLabel(first.month)} 바닥남` : ' · 은퇴 전까지 버팀');
    mini.hidden = false;
  }
  $('first-month').textContent = first ? dateLabel(first.month) : '없음';
  $('first-month').classList.toggle('negative', !!first);
  $('first-cause').textContent = first ? `그때 있었던 일: ${first.cause_label}` : `${dateLabel(result.retirement.retire_month)} 은퇴 전까지 없음`;
  tween($('margin-value'), verdict.margin, manWon);
  $('margin-value').classList.toggle('negative', verdict.margin < 0);
  $('margin-label').textContent = `${dateLabel(verdict.margin_from)}부터 은퇴 전까지, 잔고가 가장 적을 때`;
  $('margin-note').textContent = `색 지도의 색이 이 값입니다. 상담 직후 몇 달은 빼고 봅니다. ${dateLabel(verdict.margin_month)} (${won(verdict.margin)})`;
  const cause = $('cause-note'); cause.hidden = !first;
  if (first) {
    const details = [];
    if (first.trigger_won !== null) details.push(`그달 가장 크게 나빠진 항목이 한 달 전보다 ${won(first.trigger_won)} 바뀜`);
    if (first.recent_event_label) details.push(`바로 앞의 큰 일: ${first.recent_event_label}(${dateLabel(first.recent_event_month)})`);
    cause.textContent = details.join('. ') + (details.length ? '.' : '');
    cause.hidden = !details.length;
  }
  const checks = $('engine-warning'); checks.hidden = result.engine_checks.length === 0;
  checks.textContent = `계산 검산에서 경고가 나왔습니다.\n${result.engine_checks.join('\n')}`;
  const applied = $('applied-values'); applied.replaceChildren();
  for (const item of result.applied) {
    if (result.inputs.gap_months === 0 && ['gap_start', 'reemployment_income_ratio', 'gap_extra_spending'].includes(item.key)) continue;
    const row = text('div'); row.append(text('dt', item.label), text('dd', displayValue(item.value, item.unit, catalog.display_units))); applied.append(row);
  }
  chart.update(result);
}

// ---------- 붕괴 지도 (첫 화면) ----------
// 고른 안의 지도. 세 안 모두 같은 축·칸으로 미리 계산해 두었다(나머지 조건은 그 안의 기본값, D-059).
const maps = () => results.maps.by_plan?.[plan] ?? results.maps.maps;
const liveOf = grid => liveGrids.get(`${plan}|${grid.pair}`);
// 지도가 어떤 조건으로 그려졌나: 미리 계산한 지도 = 고른 안의 기본값, 다시 그린 지도 = 그때의 입력
const basisOf = live => live?.inputs ?? (catalog ? defaultsOf(plan) : {});
// 지도 두 축 말고 지도와 지금 조건이 다른 조건들 (쉬는 기간이 둘 다 0이면 쉬는 조건 세부값은 보지 않는다)
function changedOffMap(grid, live) {
  if (!lastResult || !catalog) return [];
  const basis = basisOf(live), values = lastResult.inputs;
  return catalog.variables.filter(v => ![grid.x.code, grid.y.code].includes(v.code))
    .filter(v => !(GAP_LOCKED.has(v.code) && values.gap_months === 0 && basis.gap_months === 0))
    .filter(v => values[v.code] !== basis[v.code]);
}
function mapIsExact(grid, live) {
  return !!lastResult && lastResult.scenario.code === plan && changedOffMap(grid, live).length === 0;
}
const currentPoint = () => lastResult?.inputs ?? (catalog ? defaultsOf(plan) : null);
function buildAtlas() {
  // 색 막대: 7단계 색을 왼쪽(가장 모자람)부터 이어 붙이고, 단계 사이에 금액을 적는다 (D-060).
  const legend = $('atlas-legend');
  const colors = bandColors();
  colors.forEach((c, k) => {
    const li = text('li', undefined, 'scale-step');
    li.style.setProperty('--swatch', c);
    li.title = BAND_LABELS[k];
    li.append(text('span', BAND_LABELS[k], 'sr-only'));
    legend.append(li);
  });
  const ticks = $('scale-ticks');
  ['−1억', '−3천만', '−1천만', '0원', '500만', '1천만'].forEach((label, k) => {
    const tick = text('span', label, k === 3 ? 'scale-tick zero' : 'scale-tick');
    tick.style.left = `${(k + 1) / colors.length * 100}%`;
    ticks.append(tick);
  });
  const tabs = $('map-tabs');
  maps().forEach((grid, i) => {
    const tab = text('button', undefined, 'map-tab');
    tab.type = 'button'; tab.setAttribute('role', 'tab'); tab.dataset.index = String(i);
    tab.setAttribute('aria-controls', 'atlas-svg');
    const svg = document.createElementNS('http://www.w3.org/2000/svg', 'svg');
    svg.setAttribute('aria-hidden', 'true');
    tab.append(svg, text('span', `${nameOf(grid.x.code, grid.x.label)} × ${nameOf(grid.y.code, grid.y.label)}`));
    tab.addEventListener('click', () => { mapIndex = i; renderAtlas(); });
    tabs.append(tab);
  });
  tabs.addEventListener('keydown', event => {
    const d = { ArrowRight: 1, ArrowLeft: -1 }[event.key];
    if (!d) return;
    mapIndex = (mapIndex + d + maps().length) % maps().length;
    renderAtlas();
    tabs.children[mapIndex].focus();
  });
  const svg = $('atlas-svg');
  svg.addEventListener('click', event => {
    const box = svg.getBoundingClientRect();
    pickOnMap((event.clientX - box.left) / box.width, 1 - (event.clientY - box.top) / box.height);
  });
  $('live-redraw').addEventListener('click', () => redrawLive(maps()[mapIndex]));
  $('live-back').addEventListener('click', () => { liveGrids.delete(`${plan}|${maps()[mapIndex].pair}`); renderAtlas(); });
  svg.addEventListener('keydown', event => {
    const grid = shownGrid();
    const move = { ArrowRight: [1, 0], ArrowLeft: [-1, 0], ArrowUp: [0, 1], ArrowDown: [0, -1] }[event.key];
    if (!move || !catalog) return;
    event.preventDefault();
    const values = currentPoint();
    const nx = grid.x.values.length, ny = grid.y.values.length;
    const px = axisPosition(grid.x.values, values[grid.x.code]) ?? .5 / nx;
    const py = axisPosition(grid.y.values, values[grid.y.code]) ?? .5 / ny;
    pickOnMap(px + move[0] / nx, py + move[1] / ny);
  });
}
const shownGrid = () => { const grid = maps()[mapIndex]; return liveOf(grid) ?? grid; };
// 입력 간격(step)에 맞춰 반올림하고 시험 범위 안으로 자른다. 월 값은 그대로.
function snap(code, value) {
  const variable = catalog.variables.find(x => x.code === code);
  if (variable.kind === 'month') return value;
  const step = variable.step ?? 1e-9;
  return Number(Math.min(variable.high, Math.max(variable.low, Math.round(value / step) * step)).toFixed(10));
}
// 지도에서 누른 위치의 두 조건을 입력에 넣고 다시 계산한다. 값은 입력 간격에 맞춰 반올림한다.
function pickOnMap(u, v) {
  if (!catalog) return;
  const grid = shownGrid();
  u = Math.min(1, Math.max(0, u)); v = Math.min(1, Math.max(0, v));
  for (const [axis, pos] of [[grid.x, u], [grid.y, v]]) {
    setValue(axis.code, snap(axis.code, axisValue(axis.values, pos)));
  }
  syncGap(); updateTicks(); schedule(0);
}
function renderAtlas() {
  if (!results) return;
  const base = maps()[mapIndex], live = liveOf(base), grid = live ?? base;
  const values = currentPoint() ?? {};
  const exact = mapIsExact(base, live);
  const planName = PLAN_NAME[plan] ?? plan;
  $('atlas-title').textContent = `${nameOf(base.x.code, base.x.label)} × ${nameOf(base.y.code, base.y.label)}`;
  $('atlas-source').textContent = live
    ? `${planName}, 지금 조건으로 다시 그린 지도`
    : `${planName}, 나머지 조건은 기본값. ${number(grid.x.values.length * grid.y.values.length, 0)}가지 조합을 계산기로 모두 계산한 그림`;
  // 지도 두 축 말고 다른 조건을 바꾸면 지도 색은 그대로라, 무엇이 달라졌는지와 다시 그리는 방법을 알린다.
  const changed = changedOffMap(base, live);
  const warning = $('atlas-plan-warning');
  warning.hidden = !changed.length;
  if (changed.length) {
    const names = changed.map(v => SHORT_NAMES[v.code] ?? v.short_label).join(', ');
    warning.textContent = `바꾼 조건(${names})은 이 지도의 두 축에 없어서, 지도 색은 ${live ? '다시 그렸을 때' : '기본값'} 그대로입니다. 「지금 조건으로 다시 그리기」를 누르면 지금 조건으로 지도를 새로 계산합니다(144번 계산, 컴퓨터에 따라 10~40초).`;
  }
  const busy = $('live-redraw').dataset.busy === 'true';
  $('live-redraw').disabled = busy || !lastResult || !changed.length;
  $('live-redraw').dataset.attention = String(!busy && changed.length > 0);
  $('live-back').hidden = !live || busy;
  $('x-low').textContent = fmt(base.x.code, grid.x.values[0]);
  $('x-high').textContent = fmt(base.x.code, grid.x.values.at(-1));
  $('x-label').textContent = nameOf(base.x.code, base.x.label);
  $('y-high').textContent = fmt(base.y.code, grid.y.values.at(-1));
  $('y-low').textContent = fmt(base.y.code, grid.y.values[0]);
  $('y-label').textContent = nameOf(base.y.code, base.y.label);
  const svg = $('atlas-svg');
  svg.setAttribute('tabindex', catalog ? '0' : '-1');
  svg.setAttribute('aria-label', `${planName}의 ${nameOf(base.x.code, base.x.label)}, ${nameOf(base.y.code, base.y.label)}에 따른 잔고 색 지도. 화살표 키로 조건을 한 칸씩 옮깁니다.`);
  const drawn = drawMap(svg, grid, { x: values[base.x.code], y: values[base.y.code], exact });
  $('atlas-reading').textContent = readMap(base, grid, values, drawn, exact);
  [...$('map-tabs').children].forEach((tab, i) => {
    tab.setAttribute('aria-selected', String(i === mapIndex));
    tab.tabIndex = i === mapIndex ? 0 : -1;
    const g = maps()[i];
    drawMap(tab.querySelector('svg'), liveOf(g) ?? g, null, { width: 120, height: 80, resolution: 2, thin: true });
  });
}
function readMap(base, grid, values, drawn, exact) {
  if (!drawn.onMap) {
    const noGap = values.gap_months === 0 && [base.x.code, base.y.code].includes('gap_start');
    return noGap ? '지금 조건은 일을 쉬는 기간이 없어 이 지도 위에 점이 없습니다. 지도를 누르면 그 위치의 쉬는 조건이 들어갑니다.' : '지금 조건은 이 지도의 범위 밖에 있습니다.';
  }
  // 점이 빨간 선의 어느 쪽인지는 지도 색으로 판단한다. 지도와 지금 조건이 정확히 같을 때만 계산 결과를 쓴다.
  const mapValue = drawn.pos ? marginAt(grid, ...drawn.pos) : null;
  const mapFailed = exact ? !!lastResult?.verdict.failed : mapValue !== null && mapValue < 0;
  const side = mapFailed ? '바닥나는 쪽(빨강)' : '버티는 쪽(파랑)';
  const state = exact ? `검은 점이 지금 조건이고, 빨간 선의 ${side}에 있습니다.`
    : `빈 점은 지금 두 조건 값을 이 지도에 찍은 참고 위치로, 지도에서는 ${side}에 있습니다. 지도 밖 조건이 달라 왼쪽 결과와 다를 수 있습니다.`;
  if (!drawn.near) return state;
  const [u, v] = drawn.near.q;
  const move = [[base.x, u], [base.y, v]].map(([axis, pos]) => {
    const to = snap(axis.code, axisValue(grid[axis === base.x ? 'x' : 'y'].values, pos));
    return `${nameOf(axis.code, axis.label)} ${fmt(axis.code, values[axis.code])}에서 ${fmt(axis.code, to)}로`;
  });
  const after = mapFailed ? '빨간 선에 닿고, 그보다 더 가면 버티는 쪽으로 넘어갑니다' : '바닥나기 직전까지 갑니다';
  return `${state} 점선 끝은 ${exact ? '' : '이 지도에서 '}빨간 선까지 가장 가까운 곳입니다: ${move.join(', ')} 바뀌면 ${after}.`;
}
function pick(values, n) {
  if (values.length <= n) return values;
  return Array.from({ length: n }, (_, i) => values[Math.round(i * (values.length - 1) / (n - 1))]);
}
// 지금 고른 안과 지금 조건으로 지도 한 장을 이 브라우저에서 다시 계산한다 (D-059, D-056에서 뺀 기능을 되살림).
// 한 줄(가로 칸 전체)을 한 번에 보내 판정·잔고만 받고(D-061), 한 줄 끝날 때마다 그린다.
// 그사이 바꾼 조건은 줄과 줄 사이에 함께 처리된다.
async function redrawLive(grid) {
  if (!lastResult || !catalog) return;
  const button = $('live-redraw');
  const planCode = plan, inputs0 = { ...lastResult.inputs };
  const xs = pick(grid.x.values, LIVE_STEPS), ys = pick(grid.y.values, grid.y.code === 'gap_months' ? 13 : LIVE_STEPS);
  const margin = ys.map(() => xs.map(() => null)), fail = ys.map(() => xs.map(() => false));
  const total = xs.length * ys.length;
  const gapLow = catalog.variables.find(v => v.code === 'gap_start').low;
  let done = 0;
  button.disabled = true; button.dataset.busy = 'true'; button.dataset.attention = 'false';
  $('live-back').hidden = true;
  // version: 같은 격자 객체를 줄마다 채우므로, 줄이 늘 때마다 올려야 drawMap이 그림을 새로 만든다(캐시 무효화).
  const live = { pair: grid.pair, x: { ...grid.x, values: xs }, y: { ...grid.y, values: ys }, margin, fail, calls: total, inputs: inputs0, version: 0 };
  try {
    for (let j = 0; j < ys.length; j++) {
      const row = xs.map(x => {
        const inputs = { ...inputs0, [grid.x.code]: x, [grid.y.code]: ys[j] };
        if (grid.y.code === 'gap_months' && ys[j] === 0) inputs.gap_start = null;
        if (inputs.gap_months > 0 && !inputs.gap_start) inputs.gap_start = gapLow;
        return { contract_version: catalog.contract_version, scenario: planCode, inputs };
      });
      const { results: bodies } = await calculateVerdicts(row);
      bodies.forEach((body, i) => {
        if (body.status === 'ok') { margin[j][i] = body.verdict.margin; fail[j][i] = body.verdict.failed; }
      });
      done += xs.length;
      button.textContent = `계산 중 ${done}/${total}`;
      live.version = j + 1;
      liveGrids.set(`${planCode}|${grid.pair}`, live);
      renderAtlas();
    }
  } finally {
    button.dataset.busy = 'false'; button.textContent = '지금 조건으로 다시 그리기';
    renderAtlas();
  }
}

// ---------- 가장 가까운 붕괴 조건 (미리 계산한 결과) ----------
// 카드 하나 = 조합 하나. 결과를 맨 위에, 일을 쉬는 조건은 한 줄로 묶고, 나머지는 모든 카드에서 같은 순서로 (D-062).
// 데이터의 changes 글("재취업 소득 비율 100.0%→90.0%, …")을 조건별 {전, 후}로 나눠 표기만 다듬는다. 값은 그대로.
const NEAR_ORDER = ['real_income_gap', 'inflation', 'housing_growth', 'home_price'];
function parseChanges(changes) {
  const byLabel = new Map((results.variables ?? []).map(v => [v.short_label, v.code]));
  const out = {};
  for (const part of changes.split(', ')) {
    const label = [...byLabel.keys()].find(l => part.startsWith(`${l} `));
    if (!label) continue;
    const [before, after] = part.slice(label.length + 1).split('→');
    out[byLabel.get(label)] = { before: before?.trim(), after: (after ?? before).trim() };
  }
  return out;
}
// "100.0%"→"100%", "+0.0%p"→"0%p", "-0.5%p"→"−0.5%p", "2027-01"→"2027년 1월"
function tidyValue(s) {
  if (/^\d{4}-\d{2}$/.test(s)) return dateLabel(s);
  const m = /^([+-]?\d+(?:\.\d+)?)(.*)$/.exec(s);
  if (!m) return s;
  const n = Number(m[1]);
  const body = number(Math.abs(n), Number.isInteger(n) ? 0 : (m[1].split('.')[1]?.length ?? 0)).replace(/\.0+$/, '');
  return `${n < 0 ? '−' : ''}${body}${m[2]}`;
}
const numOf = s => Number(/^([+-]?\d+(?:\.\d+)?)/.exec(s)?.[1]);
function gapPhrase(c) {
  if (!c.gap_months) return null;
  const details = [];
  if (c.gap_start) details.push(`${tidyValue(c.gap_start.after)}부터`);
  if (c.reemployment_ratio) details.push(`복귀 후 월급 ${tidyValue(c.reemployment_ratio.after)}`);
  if (c.gap_extra_spending) details.push(`쉬는 동안 추가 지출 ${tidyValue(c.gap_extra_spending.after)}`);
  return `일을 ${tidyValue(c.gap_months.after)} 쉼${details.length ? ` (${details.join(', ')})` : ''}`;
}
// 모든 조합에 들어 있는 조건을 범위로 요약한다 (데이터에서 계산, 해석 문장 아님).
function commonSummary(all) {
  const range = code => {
    const vals = all.map(c => c[code].after);
    const nums = vals.map(numOf);
    const lo = vals[nums.indexOf(Math.min(...nums))], hi = vals[nums.indexOf(Math.max(...nums))];
    return lo === hi ? tidyValue(lo) : `${tidyValue(lo).replace(/[^\d.−-]+$/, '')}~${tidyValue(hi)}`;
  };
  const inAll = code => all.every(c => c[code]);
  const parts = [];
  if (inAll('gap_months')) parts.push(`일을 ${range('gap_months')} 쉬고${inAll('reemployment_ratio') ? ` 복귀 후 월급이 ${range('reemployment_ratio')}로 줄어듦` : ''}`);
  for (const code of NEAR_ORDER) if (inAll(code)) parts.push(`${SHORT_NAMES[code]} ${range(code)}`);
  return parts.length ? `${all.length}개 조합 모두에 들어 있는 조건: ${parts.join(' · ')}` : '';
}
function renderNearest() {
  const near = $('nearest'); near.replaceChildren();
  const list = results.thresholds.nearest.map(n => ({ n, c: parseChanges(n.changes) }));
  for (const { n, c } of list) {
    const li = text('li', undefined, 'near-card');
    const head = text('p', undefined, 'near-result');
    head.append(text('strong', `${dateLabel(n.first_fail_month)} 바닥남`), ` · 가장 적을 때 ${manWon(n.margin)}`);
    const cause = text('p', `원인: ${n.cause_label}`, 'near-cause');
    const changes = text('ul', undefined, 'changes');
    const gap = gapPhrase(c);
    if (gap) changes.append(text('li', gap, 'near-gap'));
    for (const code of NEAR_ORDER) {
      if (!c[code]) continue;
      const row = text('li');
      row.append(`${SHORT_NAMES[code]} ${tidyValue(c[code].before)} → `, text('strong', tidyValue(c[code].after)));
      changes.append(row);
    }
    li.append(head, cause, changes);
    near.append(li);
  }
  const common = $('near-common');
  if (common) { common.textContent = commonSummary(list.map(x => x.c)); common.hidden = !common.textContent; }
}

// ---------- AI 비교 차트 (미리 계산한 결과) ----------
const AI_METRICS = ['accuracy', 'near_accuracy', 'missed_fail_rate', 'false_alarm_rate'];
function buildAiMetrics() {
  const c = results.compare, target = $('ai-metrics');
  for (const code of AI_METRICS) {
    const m = c.metrics.find(x => x.code === code);
    if (!m) continue;
    const b = text('button', METRIC_NAMES[code] ?? m.label); b.type = 'button'; b.dataset.metric = code;
    b.setAttribute('aria-pressed', String(code === aiMetric));
    b.addEventListener('click', () => {
      aiMetric = code;
      for (const other of target.children) other.setAttribute('aria-pressed', String(other === b));
      drawAiChart();
    });
    target.append(b);
  }
  new ResizeObserver(() => drawAiChart()).observe($('ai-chart'));
}
function drawAiChart() {
  const c = results.compare, box = $('ai-chart');
  const metric = c.metrics.find(m => m.code === aiMetric);
  const W = Math.max(280, Math.round(box.clientWidth || 520)), H = 260;
  const pad = { l: 44, r: W < 420 ? 78 : 104, t: 16, b: 34 };
  const series = c.methods.map(m => ({ ...m, label: METHOD_NAMES[m.code] ?? m.label, pts: c.budgets.map(b => ({ b, ...c.values[m.code][String(b)][aiMetric] })) }));
  const all = series.flatMap(s => s.pts.flatMap(p => [p.min, p.max]));
  const lo = Math.floor(Math.min(...all) * 20) / 20, hi = Math.ceil(Math.max(...all) * 20) / 20;
  const x = i => pad.l + i / (c.budgets.length - 1) * (W - pad.l - pad.r);
  const y = v => pad.t + (hi - v) / (hi - lo || 1) * (H - pad.t - pad.b);
  const NS = 'http://www.w3.org/2000/svg';
  const el = (tag, attrs, content) => { const e = document.createElementNS(NS, tag); for (const [k, v] of Object.entries(attrs)) e.setAttribute(k, String(v)); if (content !== undefined) e.textContent = content; return e; };
  const svg = el('svg', { viewBox: `0 0 ${W} ${H}`, width: W, height: H });
  for (let v = lo; v <= hi + 1e-9; v += .05) {
    svg.append(el('line', { x1: pad.l, x2: W - pad.r, y1: y(v), y2: y(v), class: 'ai-grid' }), el('text', { x: pad.l - 8, y: y(v) + 4, 'text-anchor': 'end' }, `${number(v * 100, 0)}%`));
  }
  c.budgets.forEach((b, i) => svg.append(el('text', { x: x(i), y: H - 12, 'text-anchor': 'middle' }, `계산 ${number(b, 0)}번`)));
  const worse = c.ai_worse.filter(w => w.metric === aiMetric);
  // 범위 띠(3회 반복의 최소~최대)는 AI만 그린다 — 선이 겹치는 곳에서 흔들림 폭을 보이려고.
  const ai = series.find(s => s.code === 'active');
  const band = ai.pts.map((p, i) => `${i ? 'L' : 'M'}${x(i)} ${y(p.max)}`).join('') + ai.pts.slice().reverse().map((p, k) => `L${x(ai.pts.length - 1 - k)} ${y(p.min)}`).join('') + 'Z';
  svg.append(el('path', { d: band, class: 'ai-band' }));
  const ends = [];
  for (const s of series) {
    const d = s.pts.map((p, i) => `${i ? 'L' : 'M'}${x(i).toFixed(1)} ${y(p.mean).toFixed(1)}`).join('');
    svg.append(el('path', { d, class: `ai-line ai-${s.code}` }));
    s.pts.forEach((p, i) => svg.append(el('circle', { cx: x(i), cy: y(p.mean), r: s.code === 'active' ? 3.5 : 2.5, class: `ai-pt ai-${s.code}` })));
    ends.push({ s, y: y(s.pts.at(-1).mean) });
  }
  // 끝 이름표가 겹치지 않게 줄 수만큼(한 줄 14px) 민다. 좁은 화면에서 긴 이름표는 마지막 띄어쓰기에서 두 줄로 나눈다
  for (const e of ends) {
    const name = e.s.label.replace(/\(.*\)/, '').trim(), cut = name.lastIndexOf(' ');
    e.lines = W < 420 && name.length > 5 && cut > 0 ? [name.slice(0, cut), name.slice(cut + 1)] : [name];
  }
  ends.sort((a, b) => a.y - b.y);
  const step = e => 14 * e.lines.length + (e.lines.length > 1 ? 4 : 0);
  for (let k = 1; k < ends.length; k++) ends[k].y = Math.max(ends[k].y, ends[k - 1].y + step(ends[k - 1]));
  // 아래로 밀린 이름표가 가로축 글자(계산 n번)와 겹치지 않게, 넘치면 위로 되민다
  const last = ends.at(-1), floor = H - pad.b - 14 * (last.lines.length - 1) - 4;
  if (last.y > floor) {
    last.y = floor;
    for (let k = ends.length - 2; k >= 0; k--) ends[k].y = Math.min(ends[k].y, ends[k + 1].y - step(ends[k]));
  }
  for (const e of ends) {
    const t = el('text', { x: W - pad.r + 8, y: e.y + 4, class: `ai-label ai-${e.s.code}` });
    e.lines.forEach((line, i) => t.append(el('tspan', { x: W - pad.r + 8, dy: i ? 14 : 0 }, line)));
    svg.append(t);
  }
  // AI가 다른 방법보다 못한 예산은 주홍 고리로 표시한다
  for (const b of new Set(worse.map(w => w.budget))) {
    const i = c.budgets.indexOf(b), p = ai.pts[i];
    svg.append(el('circle', { cx: x(i), cy: y(p.mean), r: 8, class: 'ai-worse-ring' }));
  }
  box.replaceChildren(svg);
  box.setAttribute('aria-label', `${METRIC_NAMES[aiMetric] ?? metric.label}: ${series.map(s => `${s.label} ${s.pts.map(p => `${p.b}회 ${percent(p.mean)}`).join(', ')}`).join('; ')}`);
  $('ai-caption').textContent = `계산기를 정해진 횟수만 돌릴 수 있을 때, 위험한 조합을 얼마나 잘 가려내는지 세 방법을 비교했습니다. 처음 보는 조합 ${number(c.test_n, 0)}가지로 채점, ${c.repeats}번 반복한 평균. ${metric.better === 'high' ? '높을수록' : '낮을수록'} 좋음`;
  const versus = w => METHOD_NAMES[c.methods.find(m => m.label === w.versus_label)?.code] ?? w.versus_label.replace(/\(.*\)/, '').trim();
  $('ai-worse').textContent = worse.length
    ? `빨간 고리: AI가 다른 방법보다 못한 곳. ${worse.map(w => `${number(w.budget, 0)}번 계산에서 ${versus(w)}보다 ${percent(Math.abs(w.active_mean - w.other_mean))}p 나쁨${w.ranges_overlap ? '(반복마다 차이가 있어 우연일 수 있음)' : ''}`).join(', ')}.`
    : '이 기준에서는 계산 횟수가 같을 때 AI가 다른 두 방법보다 못한 경우가 없었습니다.';
}

// ---------- 읽는 법 ----------
function renderReading() {
  const items = [
    ['바닥남', '은퇴 전 어느 달이든 월말 통장 잔고가 0원 아래로 내려가면 ‘바닥남’, 한 번도 내려가지 않으면 ‘버팀’입니다. 은퇴 이후 생활비가 충분한지, 비상자금 목표를 채웠는지는 이 판정에 들어 있지 않습니다. 일을 쉬는 경우 복귀 후 월급이 은퇴까지 그대로 이어진다는 것은 아직 확정하지 않은 계산 가정입니다.'],
    ['바닥난 비율', `조건 여덟 가지를 팀이 정한 범위 안에서 바꿔 ${number(results.stress_map.plans[0]?.n ?? 0, 0)}가지 경우를 만들고, 그중 통장이 바닥난 경우의 비율입니다. 범위는 아직 공식 출처로 확인하지 않은 팀 가정(AI 제안)이라 실제로 일어날 확률이 아니며, 세 안을 같은 경우들로 계산해 안끼리 비교하는 데 씁니다.`],
    ['색 지도', '고른 설계안에서 가로·세로 두 조건만 바꾸고 나머지는 그 안의 기본값에 둔 결과입니다(세 안 모두 미리 계산). 지도에 없는 조건을 바꾸면 「지금 조건으로 다시 그리기」로 지금 조건 기준의 지도를 새로 그릴 수 있습니다. 색은 2027년 1월부터 은퇴 전까지 잔고가 가장 적을 때 금액이고, 빨간 선(잔고 0원)의 빨간 쪽이 바닥나는 조합입니다. 검은 점은 지금 조건(빈 점은 지도와 조건이 달라 참고 위치), 점선 끝은 빨간 선까지 가장 가까운 곳입니다.'],
    ['AI가 한 일', 'AI는 지금까지 계산한 결과를 보고 ‘바닥날지 말지 가장 헷갈리는 조합’을 골라 다음 계산을 요청해, 적은 계산으로 위험한 경계를 찾습니다. 화면의 지도와 숫자는 모두 계산기로 다시 계산한 값이며 AI 추정을 그대로 쓰지 않았습니다.'],
  ];
  const dl = $('reading');
  for (const [k, v] of items) { const d = text('div'); d.append(text('dt', k), text('dd', v)); dl.append(d); }
  $('notice').textContent = '화면의 결과는 정해 둔 시험 가정을 현금흐름 계산기로 계산한 모의 결과입니다. 미래 예측이나 특정 금융상품 권유, 실행 권고가 아닙니다. 바꿔 보는 조건의 범위는 모두 아직 확인하지 않은 팀 가정(AI 제안)입니다.';
}

// ---------- 시작 ----------
function showLoadError(message, detail) {
  $('engine-status').lastChild.textContent = message;
  $('global-error').textContent = detail;
  $('global-error').hidden = false;
  $('result-heading').textContent = `${message}.`;
}

async function init() {
  document.body.dataset.started = 'true'; // index.html의 멈춤 감지가 이 표시를 본다
  // 계산기(Python) 준비가 가장 오래 걸리므로, 미리 계산해 둔 결과를 그리는 동안 함께 시작한다.
  const booting = bootEngine();
  booting.catch(() => {}); // 실패는 아래 try에서 처리한다
  const slowNotice = setTimeout(() => {
    if (!catalog) $('form-status').textContent = '계산기를 아직 준비하고 있습니다. 인터넷이 느리면 처음 한 번은 30초 넘게 걸릴 수 있습니다. 아래 위험 지도는 지금 볼 수 있습니다.';
  }, 12000);
  let res, info;
  try {
    [res, info] = await Promise.all([
      fetch('./data/results.json?v=20261112i').then(r => { // ?v= : 결과 파일이 바뀌면 옛 캐시를 쓰지 않게
        if (!r.ok) throw new Error(`결과 파일(results.json)을 읽지 못했습니다 (${r.status})`);
        return r.json();
      }),
      fetch('./engine/build_info.json').then(r => r.json()).catch(() => null),
    ]);
  } catch (error) {
    clearTimeout(slowNotice);
    showLoadError('결과를 불러오지 못했습니다', `미리 계산해 둔 결과를 불러오지 못했습니다: ${error.message}. 새로고침해 보세요.`);
    return;
  }
  results = res;
  renderPlans();
  buildAtlas();
  renderAtlas();
  renderNearest();
  const closest = results.thresholds.nearest[0];
  if (closest) $('ai-overview').textContent = `AI가 찾고 계산기로 확인한 가장 가까운 위험 조합에서 권고안 B는 ${dateLabel(closest.first_fail_month)}에 잔고가 부족해집니다.`;
  buildAiMetrics();
  drawAiChart();
  renderReading();
  if (info) $('build-info').textContent = `계산 엔진 묶음: 커밋 ${info.git_commit ?? '미확인'}${info.git_dirty ? ' (커밋 외 변경 포함)' : ''}, ${info.built_at}. 실험 결과 ${results.meta?.generated_at ?? ''}`;
  try {
    const boot = await booting;
    catalog = await getCatalog();
    $('engine-status').lastChild.textContent = '계산 준비 완료';
    $('engine-timing').textContent = `계산 엔진 준비 ${number(boot.result.bootMs / 1000, 1)}초 (이 브라우저 안의 Python)`;
  } catch (error) {
    showLoadError('계산기를 불러오지 못했습니다', `계산기를 불러오지 못했습니다(처음 열 때 인터넷 연결이 필요합니다): ${error.message}. 미리 계산해 둔 지도와 비율은 그대로 볼 수 있습니다.`);
    return;
  } finally {
    clearTimeout(slowNotice);
  }
  buildInputs();
  $('inputs-fieldset').disabled = false; $('reset').disabled = false;
  document.body.dataset.ready = 'true';
  updateTicks();
  renderAtlas();
  await run();
}
$('condition-form').addEventListener('input', event => {
  if (!catalog) return;
  if (event.target.name === 'gap_months') syncGap();
  if (['gap_start', 'gap_months'].includes(event.target.name)) updateTicks();
  schedule();
});
$('condition-form').addEventListener('submit', event => { event.preventDefault(); schedule(0); });
$('reset').addEventListener('click', () => { setValues(defaultsOf(plan)); updateTicks(); schedule(0); });
for (const button of document.querySelectorAll('[data-period]')) {
  button.addEventListener('click', () => {
    for (const other of document.querySelectorAll('[data-period]')) other.setAttribute('aria-pressed', String(other === button));
    chart.period(button.dataset.period);
  });
}
init();
