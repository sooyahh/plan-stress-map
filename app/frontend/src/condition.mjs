import { getCatalog, calculate, ServiceError } from './services/engine.mjs';
import { number, won, manWon, dateLabel, displayValue, inputDisplay, readInputs, sameInputs } from './domain.mjs';
import { createCashChart } from './chart.mjs';

const $ = id => document.getElementById(id);
let catalog;
let busy = false;
let lastResult = null;
const controls = new Map();
const dials = new Map();
const form = $('condition-form');
const fieldset = $('inputs-fieldset');
const state = $('result-state');
const GAP_INPUT_CODES = ['gap_months', 'gap_start', 'reemployment_ratio', 'gap_extra_spending'];
const GAP_LOCKED_CODES = new Set(['gap_start', 'reemployment_ratio', 'gap_extra_spending']);
const chart = createCashChart($('cash-chart'), $('inspect-month'), $('inspected-month'), $('inspected-value'), $('chart-events'), $('chart-scope'));
function text(tag, content, className) {
  const element = document.createElement(tag);
  element.textContent = content;
  if (className) element.className = className;
  return element;
}
function showError(error) {
  const target = $('global-error');
  target.textContent = `${error.message}${error.code ? ` (${error.code})` : ''}${error.code === 'contract_error' ? '\n계약이나 엔진을 수정하지 않고 담당자에게 이 응답을 전달해 주세요.' : ''}`;
  target.hidden = false;
  if (error.field && controls.has(error.field)) markField(error.field, error.message);
}
function clearErrors() {
  $('global-error').hidden = true;
  for (const [code, control] of controls) {
    control.removeAttribute('aria-invalid');
    $(`${code}-error`).hidden = true;
    $(`${code}-error`).textContent = '';
  }
}
function markField(code, message) {
  const input = controls.get(code);
  if (!input) return;
  input.setAttribute('aria-invalid', 'true');
  $(`${code}-error`).textContent = message;
  $(`${code}-error`).hidden = false;
}
function syncGap() {
  const hasGap = Number(controls.get('gap_months').value) > 0;
  for (const code of GAP_LOCKED_CODES) {
    controls.get(code).disabled = !hasGap;
    if (dials.has(code)) dials.get(code).disabled = !hasGap;
    $(`${code}-locked-message`).hidden = hasGap;
    $(`${code}-field`).dataset.locked = String(!hasGap);
  }
  controls.get('gap_start').required = hasGap;
  $('gap-setup-guide').hidden = hasGap;
}
function focusGapMonths() {
  const input = controls.get('gap_months');
  input.focus();
  input.scrollIntoView({ block: 'center', behavior: 'smooth' });
}
function createGroupHeader(title, description, className) {
  const header = text('div', '', `input-group-header ${className}`);
  const heading = text('h3', title);
  const descriptionElement = text('p', description);
  header.append(heading, descriptionElement);
  return header;
}
function createField(variable, data) {
  const unit = data.display_units[variable.unit];
  const field = text('div', '', 'field');
  field.id = `${variable.code}-field`;
  const heading = text('div', '', 'field-heading');
  const label = text('label', variable.short_label || variable.label);
  label.htmlFor = variable.code;
  if (variable.code === 'home_price') label.textContent = `${variable.short_label} · 예산 = 100%`;
  const shell = text('div', '', 'input-shell');
  heading.append(label, shell);
  const input = document.createElement('input');
  input.id = variable.code; input.name = variable.code;
  input.type = variable.kind === 'month' ? 'month' : 'number';
  input.required = !variable.nullable;
  const descriptionIds = [`${variable.code}-help`, `${variable.code}-range`, `${variable.code}-error`];
  if (variable.code === 'gap_start') descriptionIds.push(`${variable.code}-entry-help`);
  if (GAP_LOCKED_CODES.has(variable.code)) descriptionIds.push(`${variable.code}-locked-message`);
  input.setAttribute('aria-describedby', descriptionIds.join(' '));
  input.autocomplete = 'off';
  if (variable.kind === 'month') {
    input.min = variable.low; input.max = variable.high;
  } else {
    input.min = inputDisplay(variable.low, variable, data.display_units);
    input.max = inputDisplay(variable.high, variable, data.display_units);
    // step는 조작 간격 제안이다. 범위·형식 검사에서 임의의 학습 입력값을 반올림하지 않는다.
    input.step = variable.step === null ? 'any' : String(Number((variable.step * unit.scale).toFixed(10)));
    input.inputMode = variable.kind === 'int' || variable.kind === 'won' ? 'numeric' : 'decimal';
  }
  input.value = inputDisplay(data.scenarios.find(s => s.code === '02_base_proposal').defaults[variable.code], variable, data.display_units);
  shell.append(input);
  if (unit.suffix) shell.append(text('span', variable.code === 'gap_extra_spending' ? `${unit.suffix}/월` : unit.suffix, 'input-unit'));
  field.append(heading);
  // 숫자 칸이 값의 원본이다. 슬라이더는 같은 값을 끌어서 바꾸는 보조 수단이라 보조기기에는 숨긴다.
  if (variable.kind !== 'month') {
    const dial = document.createElement('input');
    dial.type = 'range'; dial.className = 'dial'; dial.tabIndex = -1;
    dial.setAttribute('aria-hidden', 'true');
    dial.min = input.min; dial.max = input.max; dial.step = input.step; dial.value = input.value;
    dial.addEventListener('input', () => {
      input.value = dial.value;
      input.dispatchEvent(new Event('input', { bubbles: true }));
    });
    input.addEventListener('input', () => { dial.value = input.value; });
    field.append(dial);
    dials.set(variable.code, dial);
  }
  const range = text('p', '', 'field-range');
  range.append(text('span', displayValue(variable.low, variable.unit, data.display_units)), text('span', displayValue(variable.high, variable.unit, data.display_units)));
  range.id = `${variable.code}-range`;
  const note = text('p', variable.note, 'field-help'); note.id = `${variable.code}-help`;
  const source = document.createElement('details'); source.className = 'source-details';
  source.append(text('summary', '설명과 범위 근거'), note, text('p', variable.source_text, 'source-text'));
  const error = text('p', '', 'field-error'); error.id = `${variable.code}-error`; error.hidden = true;
  field.append(range);
  if (variable.code === 'gap_start') {
    const entryHelp = text('p', '입력 방법: 달력 아이콘을 누르거나, 연도와 월 칸을 클릭해 숫자로 입력하세요.', 'entry-help');
    entryHelp.id = `${variable.code}-entry-help`;
    field.append(entryHelp);
  }
  if (GAP_LOCKED_CODES.has(variable.code)) {
    const locked = text('p', '', 'locked-message');
    locked.id = `${variable.code}-locked-message`;
    locked.append(document.createTextNode('공백 기간을 1개월 이상으로 입력하면 열립니다.'));
    field.append(locked);
  }
  field.append(source, error);
  controls.set(variable.code, input);
  return field;
}
function buildInputs(data) {
  const target = $('inputs'); target.replaceChildren();
  const scenario = data.scenarios.find(s => s.code === '02_base_proposal');
  $('scenario-name').textContent = scenario.name;
  $('scenario-description').textContent = scenario.description;
  const variables = new Map(data.variables.map(variable => [variable.code, variable]));
  const gapGroup = text('section', '', 'input-group gap-group');
  gapGroup.append(createGroupHeader('소득 공백 (선택)', '공백은 휴직으로 계산합니다. 퇴사에 따른 스톡옵션 권리 소멸은 시험하지 않으며, 복귀 후 소득 비율이 은퇴까지 이어지는 것은 아직 미결인 엔진 가정입니다.', 'gap-group-header'));
  const guide = text('p', '', 'gap-setup-guide'); guide.id = 'gap-setup-guide';
  guide.append(document.createTextNode('공백 기간이 0개월이면 아래 세 칸은 계산에 쓰이지 않아 잠겨 있습니다. '));
  const focusButton = text('button', '공백 기간 입력하기');
  focusButton.type = 'button'; focusButton.dataset.focusGap = 'true'; guide.append(focusButton);
  gapGroup.append(guide);
  const gapFields = text('div', '', 'fields gap-fields');
  for (const code of GAP_INPUT_CODES) gapFields.append(createField(variables.get(code), data));
  gapGroup.append(gapFields); target.append(gapGroup);
  const otherGroup = text('section', '', 'input-group other-group');
  otherGroup.append(createGroupHeader('경제 가정', '소득 공백과 관계없이 조정할 수 있는 가정입니다.', 'other-group-header'));
  const otherFields = text('div', '', 'fields other-fields');
  for (const variable of data.variables.filter(variable => !GAP_INPUT_CODES.includes(variable.code))) otherFields.append(createField(variable, data));
  otherGroup.append(otherFields); target.append(otherGroup);
  fieldset.disabled = false;
  syncGap();
  $('notice').textContent = data.notice;
  $('form-status').textContent = '기본 제안의 기본값을 불러왔습니다. 원하는 조건을 입력하세요.';
}
function updateStaleness() {
  if (!catalog || busy) return;
  const { values, errors } = readInputs(catalog.variables, controls, catalog.display_units);
  const stale = !!lastResult && (errors.length > 0 || !sameInputs(values, lastResult.inputs));
  $('stale-notice').hidden = !stale;
  if (stale) $('stale-notice').textContent = '입력이 바뀌었습니다. 아래는 마지막 계산 결과입니다. 새 조건은 다시 계산해 주세요.';
  state.textContent = lastResult ? (stale ? '입력 변경 · 재계산 필요' : '계산 완료') : '계산 전';
  state.dataset.state = stale ? 'stale' : lastResult ? 'ok' : '';
  $('form-status').textContent = stale ? '입력이 바뀌었습니다. 아래 결과에 적용하려면 다시 계산하세요.' : lastResult ? '현재 입력과 마지막 계산 입력이 같습니다.' : '입력 후 엔진으로 다시 계산해 주세요.';
}
form.addEventListener('input', event => {
  if (!catalog || busy) return;
  if (event.target.name === 'gap_months') syncGap();
  if (event.target.name && controls.has(event.target.name)) {
    event.target.removeAttribute('aria-invalid');
    $(`${event.target.name}-error`).hidden = true;
  }
  updateStaleness();
});
form.addEventListener('click', event => {
  if (!event.target.closest('[data-focus-gap]')) return;
  event.preventDefault();
  focusGapMonths();
});
function setBusy(value) {
  busy = value; fieldset.disabled = value;
  $('result-panel').setAttribute('aria-busy', String(value));
  $('calculate').firstElementChild.textContent = value ? '계산 중…' : '다시 계산';
  if (!value) syncGap();
}
function addDefinition(target, label, value) {
  const row = text('div', ''); row.append(text('dt', label), text('dd', value)); target.append(row);
}
function renderResult(result) {
  const { verdict, first_shortfall: first } = result;
  $('empty-state').hidden = true; $('results').hidden = false; $('stale-notice').hidden = true;
  $('verdict').dataset.failed = String(verdict.failed);
  $('verdict-label').textContent = verdict.label;
  $('criterion').textContent = verdict.criterion;
  $('result-heading').textContent = first
    ? `${dateLabel(first.month)}, 통장 현금이 처음 부족해집니다.`
    : '은퇴 전까지 통장 현금이 한 번도 부족해지지 않습니다.';
  $('result-heading').dataset.failed = String(verdict.failed);
  $('min-cash').textContent = manWon(verdict.min_cash);
  $('min-cash').classList.toggle('negative', verdict.min_cash < verdict.cash_floor);
  $('min-month').textContent = `${dateLabel(verdict.min_cash_month)} · 정확히 ${won(verdict.min_cash)}`;
  $('first-month').textContent = first ? dateLabel(first.month) : '없음';
  $('first-month').classList.toggle('negative', !!first);
  $('first-cause').textContent = first ? `원인 분류: ${first.cause_label}` :`${dateLabel(result.retirement.retire_month)} 은퇴 전까지`;
  $('margin-note').textContent = `붕괴 지도와 비교하는 최저 현금은 ${dateLabel(verdict.margin_from)}부터입니다: ${won(verdict.margin)} (${dateLabel(verdict.margin_month)}). 위 ‘은퇴 전 최저 현금’과 기준 기간이 다릅니다.`;
  const cause = $('cause-note'); cause.hidden = !first;
  if (first) {
    const details = [];
    if (first.trigger_won !== null) details.push(`그달 가장 크게 나빠진 항목의 전달 대비 변화: ${won(first.trigger_won)}`);
    if (first.recent_event_label) details.push(`직전의 큰 사건: ${first.recent_event_label} (${dateLabel(first.recent_event_month)})`);
    cause.textContent = `${first.cause_label} · 서버의 사건 분류 기준에 따른 원인입니다. ${details.join('. ')}${details.length ? '.' : ''} 한 항목의 변화가 모든 부족액을 설명하는 인과 추정은 아닙니다.`;
  }
  const checks = $('engine-warning'); checks.hidden = result.engine_checks.length === 0;
  checks.textContent = `엔진 검산 경고가 있습니다. 이 결과는 확인이 필요합니다.\n${result.engine_checks.join('\n')}`;
  const applied = $('applied-values'); applied.replaceChildren();
  for (const item of result.applied) {
    if (result.inputs.gap_months === 0 && ['gap_start', 'reemployment_income_ratio', 'gap_extra_spending'].includes(item.key)) continue;
    addDefinition(applied, item.label, displayValue(item.value, item.unit, catalog.display_units));
  }
  const inputs = $('request-values'); inputs.replaceChildren();
  for (const variable of catalog.variables) {
    if (variable.code === 'gap_start' && result.inputs.gap_months === 0) continue;
    addDefinition(inputs, variable.label, displayValue(result.inputs[variable.code], variable.unit, catalog.display_units));
  }
  const metadata = $('metadata'); metadata.replaceChildren();
  addDefinition(metadata, '시나리오', `${result.scenario.code} · ${result.scenario.name}`);
  addDefinition(metadata, '계약 / 엔진', `${result.contract_version} / ${result.meta.engine_version}`);
  addDefinition(metadata, '시험 범위 / 가정', `${result.meta.stress_space_version} / ${result.meta.assumptions_version ?? '미확인'}`);
  addDefinition(metadata, '계산 시각', result.meta.computed_at);
  addDefinition(metadata, 'Git 커밋', result.meta.git_commit ?? '미확인');
  addDefinition(metadata, '커밋 외 변경', result.meta.git_dirty === null ? '미확인' : result.meta.git_dirty ? '있음 · 커밋만으로 재현할 수 없음' : '없음');
  addDefinition(metadata, '서버 계산 시간', `${number(result.meta.elapsed_ms)}ms`);
  $('notice').textContent = result.notice;
  $('result-caption').textContent = `${result.scenario.name} · 서버의 현금흐름 엔진이 이 입력으로 계산한 결과입니다. 큰 숫자는 만 원 단위로 반올림했고, 원 단위 값은 그 아래와 차트의 월별 수치에 있습니다.`;
  $('empty-state').hidden = true;
  chart.update(result);
}
for (const button of document.querySelectorAll('[data-period]')) {
  button.addEventListener('click', () => {
    for (const other of document.querySelectorAll('[data-period]')) other.setAttribute('aria-pressed', String(other === button));
    chart.period(button.dataset.period);
  });
}
form.addEventListener('submit', async event => {
  event.preventDefault();
  if (!catalog || busy) return;
  clearErrors();
  const { values, errors } = readInputs(catalog.variables, controls, catalog.display_units);
  if (errors.length) {
    errors.forEach(error => markField(error.field, error.message));
    $('form-status').textContent = '입력 형식 또는 시험 범위를 확인해 주세요.';
    controls.get(errors[0].field)?.focus();
    updateStaleness();
    return;
  }
  setBusy(true);
  state.textContent = '실제 엔진 계산 중'; state.dataset.state = 'busy';
  $('form-status').textContent = '현재 입력을 서버에 보내 계산하고 있습니다.';
  if (lastResult && !sameInputs(values, lastResult.inputs)) $('stale-notice').hidden = false;
  try {
    const result = await calculate({ contract_version: catalog.contract_version, scenario: '02_base_proposal', inputs: values });
    if (!sameInputs(values, result.inputs)) throw new ServiceError('계산 응답의 입력이 요청과 다릅니다.', 'contract_error');
    renderResult(result);
    lastResult = result;
    // 한 단 화면에서는 결과가 입력 아래에 있으므로 결과로 이동한다.
    const stacked = matchMedia('(max-width: 960px)').matches;
    $('result-heading').focus({ preventScroll: !stacked });
  } catch (error) {
    showError(error);
    $('form-status').textContent = '계산에 실패했습니다. 아래 오류를 확인해 주세요.';
  } finally {
    setBusy(false);
    updateStaleness();
    if (!$('global-error').hidden) {
      state.textContent = '계산 오류 · 마지막 결과 유지'; state.dataset.state = 'stale';
      if (!lastResult) state.textContent = '계산 오류';
      $('form-status').textContent = '계산하지 못했습니다. 오류를 수정한 뒤 다시 시도해 주세요.';
      if (lastResult) {
        $('stale-notice').hidden = false;
        $('stale-notice').textContent = '새 계산에 실패했습니다. 아래는 마지막 성공한 계산의 결과이며 새 조건의 결과가 아닙니다.';
      }
    }
  }
});
async function init() {
  try { catalog = await getCatalog(); buildInputs(catalog); }
  catch (error) { showError(error); $('form-status').textContent = '입력 카탈로그를 불러오지 못했습니다. 서버를 확인하고 페이지를 다시 열어 주세요.'; }
}
init();
