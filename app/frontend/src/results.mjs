import { dateLabel, number, won } from './domain.mjs';

const RESULTS_URL = '../static-data/results.json';
const $ = id => document.getElementById(id);
const fmt = new Intl.NumberFormat('ko-KR', { maximumFractionDigits: 1 });
const planOrder = new Map([
  ['02a_home_2034', 'A'],
  ['02_base_proposal', 'B'],
  ['02c_home_2034_360m', 'C']
]);
const ratio = value => value === null || value === undefined ? '—' : `${fmt.format(value * 100)}%`;
const safeText = value => value === null || value === undefined || value === '' ? '없음' : String(value);
const text = (tag, value, className = '') => {
  const element = document.createElement(tag);
  if (className) element.className = className;
  element.textContent = safeText(value);
  return element;
};
const append = (parent, ...children) => children.flat().filter(Boolean).forEach(child => parent.append(child));
const cell = (value, className = '') => text('td', value, className);

function formatByCode(value, code) {
  if (value === null || value === undefined) return '—';
  if (code === 'gap_start') return dateLabel(value);
  if (code === 'gap_months') return `${number(value, 0)}개월`;
  if (code === 'gap_extra_spending') return won(value);
  if (code === 'real_income_gap') return `${value >= 0 ? '+' : ''}${fmt.format(value * 100)}%p`;
  return ratio(value);
}

function signedWon(value) {
  if (value === null || value === undefined) return '—';
  return `${value > 0 ? '+' : ''}${won(value)}`;
}

function renderRangeNote(target, note) {
  target.replaceChildren(text('strong', '시험 범위 안내 · '), document.createTextNode(note));
}

function planNameMap(plans) {
  return new Map(plans.map(plan => [plan.code, plan.name]));
}

function planDisplayCode(plan) {
  return `${planOrder.get(plan.code) || plan.code} · ${plan.name}`;
}

function emergencyCard(title, emergency) {
  const card = document.createElement('section');
  card.className = 'emergency-card';
  append(card, text('h4', title));
  if (!emergency) {
    append(card, text('p', '이동 시점 데이터가 없습니다.', 'muted-copy'));
    return card;
  }
  const isShort = emergency.gap_after_move > 0;
  const status = text('p', isShort ? '비상자금 부족' : '비상자금 부족 없음', isShort ? 'risk-label' : 'hold-label');
  const rows = document.createElement('dl');
  rows.className = 'compact-metadata';
  const values = [
    ['이전 월', dateLabel(emergency.month)],
    ['목표 비상자금', won(emergency.emergency_target)],
    ['이전 직후 현금', won(emergency.cash)],
    [isShort ? '부족액' : '목표와 차이', won(emergency.gap_after_move)],
    ['회복 월', emergency.restored_month ? dateLabel(emergency.restored_month) : '회복 시점 없음']
  ];
  values.forEach(([label, value]) => {
    const row = document.createElement('div');
    append(row, text('dt', label), text('dd', value));
    rows.append(row);
  });
  append(card, status, rows);
  return card;
}

function renderPlans(data) {
  const target = $('plan-cards');
  target.replaceChildren();
  data.plans.forEach(plan => {
    const base = plan.base;
    const article = document.createElement('article');
    article.className = `plan-card ${base.failed ? 'plan-failed' : 'plan-holds'}`;
    const state = text('p', base.failed ? '기본 가정 · 고객 계획이 깨짐' : '기본 가정 · 고객 계획 유지', 'plan-state');
    const heading = document.createElement('div');
    append(heading, text('span', planDisplayCode(plan), 'plan-code'), text('h3', plan.name), text('p', plan.description, 'plan-description'));
    const summary = document.createElement('dl');
    summary.className = 'plan-summary';
    [['2027년 이후 최저 현금', signedWon(base.margin)], ['해당 월', dateLabel(base.margin_month)], ['전체 기간 최저 현금', signedWon(base.min_cash)], ['연금 소진 나이', base.pension_depleted_age === null ? '소진 없음' : `${base.pension_depleted_age}세`]].forEach(([label, value]) => {
      const row = document.createElement('div');
      append(row, text('dt', label), text('dd', value));
      summary.append(row);
    });
    const emergencies = document.createElement('div');
    emergencies.className = 'emergency-grid';
    append(emergencies, emergencyCard('전세 이전 뒤', base.emergency_after_move.jeonse), emergencyCard('자가 이전 뒤', base.emergency_after_move.home));
    append(article, state, heading, summary, emergencies);
    target.append(article);
  });
}

function causeList(items) {
  const list = document.createElement('ul');
  list.className = 'cause-list';
  items.forEach(item => {
    const row = document.createElement('li');
    append(row, text('span', item.label), text('strong', number(item.count, 0)));
    list.append(row);
  });
  return list;
}

function renderStress(data, names) {
  $('stress-note').textContent = data.stress_map.note;
  renderRangeNote($('stress-range-note'), data.range_note);
  const cards = $('stress-cards'); cards.replaceChildren();
  data.stress_map.plans.forEach(item => {
    const card = document.createElement('article');
    card.className = 'stress-card';
    const planTitle = names.get(item.code) || item.code;
    append(card, text('h3', planTitle), text('p', `${number(item.n, 0)}개 시험점 중`, 'muted-copy'));
    const total = document.createElement('div'); total.className = 'stress-total';
    append(total, text('strong', number(item.fail, 0)), text('span', `깨짐 · ${ratio(item.fail_share)}`));
    const causes = document.createElement('details');
    causes.open = item.code === data.stress_map.plans[0].code;
    append(causes, text('summary', '처음 깨진 이유 보기'), causeList(item.by_cause));
    append(card, total, causes);
    cards.append(card);
  });
  const pairs = $('pair-cards'); pairs.replaceChildren();
  data.stress_map.pairs.forEach(pair => {
    const card = document.createElement('article'); card.className = 'pair-card';
    append(card, text('h3', `${names.get(pair.a) || pair.a} ↔ ${names.get(pair.b) || pair.b}`));
    const list = document.createElement('dl'); list.className = 'pair-summary';
    [[`${names.get(pair.a) || pair.a}만 깨짐`, pair.only_a_fails], [`${names.get(pair.b) || pair.b}만 깨짐`, pair.only_b_fails], ['둘 다 깨짐', pair.both_fail], ['둘 다 유지', pair.both_hold]].forEach(([label, value]) => {
      const row = document.createElement('div'); append(row, text('dt', label), text('dd', number(value, 0))); list.append(row);
    });
    append(card, list); pairs.append(card);
  });
}

function renderMaps(data) {
  $('maps-note').textContent = data.maps.note;
  renderRangeNote($('maps-range-note'), data.range_note);
  const figures = $('map-figures'); figures.replaceChildren();
  data.maps.maps.forEach(map => {
    const figure = document.createElement('figure'); figure.className = 'map-figure';
    const image = document.createElement('img');
    image.src = `../static-data/${map.image}`;
    image.loading = 'lazy';
    image.alt = `${map.x.label}와 ${map.y.label}를 함께 바꾼 붕괴 지도`;
    const caption = document.createElement('figcaption');
    append(caption, text('strong', `${map.x.label} × ${map.y.label}`), text('span', `${map.margin.length} × ${map.margin[0].length} 엔진 격자 · 대리모형-엔진 격자 일치 ${ratio(map.surrogate_agreement)}`));
    append(figure, image, caption); figures.append(figure);
  });
  const importance = $('importance'); importance.replaceChildren();
  const max = Math.max(...data.maps.importance.map(item => item.value));
  data.maps.importance.forEach(item => {
    const row = document.createElement('div'); row.className = 'importance-row';
    const label = text('span', item.label);
    const bar = document.createElement('span'); bar.className = 'importance-bar';
    const fill = document.createElement('i'); fill.style.width = `${(item.value / max) * 100}%`; bar.append(fill);
    append(row, label, bar, text('strong', ratio(item.value)));
    importance.append(row);
  });
}

function renderThresholds(data) {
  const threshold = data.thresholds;
  $('thresholds-note').textContent = threshold.note;
  $('base-margin').textContent = signedWon(threshold.base_margin);
  renderRangeNote($('threshold-range-note'), data.range_note);
  const tbody = $('threshold-table').querySelector('tbody'); tbody.replaceChildren();
  threshold.one_at_a_time.forEach(item => {
    const row = document.createElement('tr');
    const change = `${formatByCode(item.base, item.code)} → ${formatByCode(item.end, item.code)}`;
    const breaking = item.fails_within_range ? formatByCode(item.threshold, item.code) : '범위 안 붕괴 없음';
    const first = item.fails_within_range ? `${dateLabel(item.first_fail_month)} · ${item.cause_label}` : '—';
    append(row, cell(item.label), cell(item.direction === 'high' ? '높이는 방향' : '낮추는 방향'), cell(change), cell(breaking, item.fails_within_range ? 'risk-cell' : ''), cell(first));
    tbody.append(row);
  });
  const nearest = $('nearest-list'); nearest.replaceChildren();
  threshold.nearest.forEach(item => {
    const row = document.createElement('li');
    append(row, text('strong', `거리 ${number(item.distance, 3)} · ${item.cause_label}`), text('p', item.changes), text('span', `처음 부족: ${dateLabel(item.first_fail_month)} · 2027년 이후 최저 현금 ${signedWon(item.margin)}`, 'muted-copy'));
    nearest.append(row);
  });
  const grid = $('gap-profile'); grid.className = 'gap-range-list'; grid.replaceChildren();
  groupGapProfile(threshold.gap_profile).forEach(group => {
    const cellElement = document.createElement('div'); cellElement.className = 'gap-range';
    append(cellElement, text('span', monthRangeLabel(group.start, group.end)), text('strong', group.value === null ? '범위 내 없음' : `${number(group.value, 0)}개월`));
    grid.append(cellElement);
  });
  const rules = $('rules-list'); rules.replaceChildren();
  threshold.rules.items.forEach(item => {
    const card = document.createElement('article'); card.className = `rule-card ${item.predict_fail ? 'rule-fail' : 'rule-hold'}`;
    append(card, text('p', item.predict_fail ? '규칙상 깨짐 신호' : '규칙상 유지 신호', 'rule-state'), text('h4', item.text), text('p', `${number(item.n, 0)}개 시험점 · 실제 깨짐 ${ratio(item.fail_share)}`, 'muted-copy'));
    rules.append(card);
  });
  const fidelity = $('fidelity-body'); fidelity.replaceChildren();
  threshold.fidelity.forEach(item => {
    const row = document.createElement('tr');
    append(row, cell(item.method), cell(ratio(item.accuracy)), cell(ratio(item.missed_fail_rate), 'risk-cell'), cell(ratio(item.false_alarm_rate)));
    fidelity.append(row);
  });
}

function nextMonth(month) {
  const [year, value] = month.split('-').map(Number);
  return `${value === 12 ? year + 1 : year}-${String(value === 12 ? 1 : value + 1).padStart(2, '0')}`;
}

function groupGapProfile(profile) {
  const groups = [];
  profile.forEach(item => {
    const previous = groups[groups.length - 1];
    if (previous && previous.value === item.min_fail_months && nextMonth(previous.end) === item.gap_start) {
      previous.end = item.gap_start;
      return;
    }
    groups.push({ start: item.gap_start, end: item.gap_start, value: item.min_fail_months });
  });
  return groups;
}

function monthRangeLabel(start, end) {
  return start === end ? dateLabel(start) : `${dateLabel(start)} ~ ${dateLabel(end)}`;
}

function rangeText(range, metric) {
  const value = item => metric.unit === 'won' ? won(item) : metric.unit === 'ratio' ? ratio(item) : number(item, 0);
  return `${value(range.mean)} (${value(range.min)} ~ ${value(range.max)}, ${number(range.n, 0)}회)`;
}

function renderCompare(data) {
  const compare = data.compare;
  $('compare-note').textContent = compare.note;
  renderRangeNote($('compare-range-note'), data.range_note);
  $('compare-image').src = `../static-data/${compare.image}`;
  $('compare-caption').textContent = `${compare.repeats}회 반복한 엔진 호출 예산 비교. 괄호 안은 반복의 최저~최고 범위입니다.`;
  const budgetRow = $('compare-budgets');
  const spacer = document.createElement('th'); spacer.colSpan = 2; spacer.setAttribute('aria-label', '지표와 방법');
  budgetRow.replaceChildren(spacer);
  compare.budgets.forEach(budget => budgetRow.append(text('th', `${number(budget, 0)}회`)));
  const body = $('compare-body'); body.replaceChildren();
  const worseFor = (metric, budget) => compare.ai_worse.filter(item => item.metric === metric && item.budget === budget);
  compare.metrics.forEach(metric => {
    compare.methods.forEach((method, index) => {
      const row = document.createElement('tr');
      if (index === 0) {
        const metricCell = cell(metric.label, 'metric-label'); metricCell.rowSpan = compare.methods.length; row.append(metricCell);
      }
      row.append(cell(method.label));
      compare.budgets.forEach(budget => {
        const value = compare.values[method.code][String(budget)][metric.code];
        const warnings = method.code === 'active' ? worseFor(metric.code, budget) : [];
        const td = document.createElement('td');
        td.className = warnings.length ? 'ai-worse-cell' : '';
        append(td, text('span', rangeText(value, metric), 'metric-range'));
        warnings.forEach(warning => {
          const flag = document.createElement('span'); flag.className = 'ai-worse-flag';
          flag.textContent = `AI가 ${warning.versus_label}보다 불리${warning.ranges_overlap ? ' · 차이가 우연일 수 있음' : ''}`;
          td.append(flag);
        });
        row.append(td);
      });
      body.append(row);
    });
  });
  const worse = $('ai-worse'); worse.replaceChildren();
  compare.ai_worse.forEach(item => {
    const row = document.createElement('article'); row.className = 'ai-worse-item';
    const heading = `${number(item.budget, 0)}회 · ${item.metric_label}`;
    const detail = `AI 능동 탐색 ${formatMetricValue(item.active_mean, item.metric, compare.metrics)} / ${item.versus_label} ${formatMetricValue(item.other_mean, item.metric, compare.metrics)}`;
    append(row, text('h4', heading), text('p', detail), text('span', item.ranges_overlap ? '반복 범위가 겹쳐 차이가 우연일 수 있음' : '반복 범위가 겹치지 않음', item.ranges_overlap ? 'overlap-note' : 'non-overlap-note'));
    worse.append(row);
  });
}

function formatMetricValue(value, code, metrics) {
  const metric = metrics.find(item => item.code === code);
  if (!metric) return number(value);
  if (metric.unit === 'won') return won(value);
  if (metric.unit === 'ratio') return ratio(value);
  return number(value, 0);
}

function renderLimits(data) {
  const failure = $('failure-definition'); failure.replaceChildren(text('span', '판정 기준', 'eyebrow'), text('p', data.failure_definition));
  const notice = $('notice-box'); notice.replaceChildren(text('span', '해석하기 전에', 'eyebrow'), text('p', data.notice));
  const metadata = $('metadata'); metadata.replaceChildren();
  [['생성 시각', data.meta.generated_at], ['결과 데이터 버전', data.results_version], ['엔진 버전', data.meta.engine_version], ['시험 공간 버전', data.meta.stress_space_version], ['생성 시점 Git', data.meta.git_commit || '미확인'], ['작업 트리 변경 상태', data.meta.git_dirty === null ? '미확인' : data.meta.git_dirty ? '변경 있음' : '변경 없음'], ['manifest', data.meta.manifest]].forEach(([label, value]) => {
    const row = document.createElement('div'); append(row, text('dt', label), text('dd', value)); metadata.append(row);
  });
  const sources = $('run-sources'); sources.replaceChildren();
  Object.entries(data.meta.runs).forEach(([role, run]) => {
    const row = document.createElement('article'); row.className = 'run-source';
    append(row, text('h4', role), text('p', run.path, 'run-path'), text('p', `실행 시각 ${run.run_at} · Git ${run.git_commit || '미확인'} · 엔진 호출 ${number(run.engine_calls, 0)}회`, 'muted-copy'));
    sources.append(row);
  });
}

function validate(data) {
  const required = ['plans', 'stress_map', 'maps', 'thresholds', 'compare', 'meta', 'range_note', 'notice'];
  const missing = required.filter(key => !(key in data));
  if (missing.length) throw new Error(`결과 데이터 계약 필드가 없습니다: ${missing.join(', ')}`);
}

async function start() {
  const error = $('global-error');
  try {
    const response = await fetch(RESULTS_URL, { cache: 'no-store' });
    if (!response.ok) throw new Error(`결과 데이터를 불러오지 못했습니다 (HTTP ${response.status}).`);
    const data = await response.json();
    validate(data);
    const names = planNameMap(data.plans);
    renderPlans(data);
    renderStress(data, names);
    renderMaps(data);
    renderThresholds(data);
    renderCompare(data);
    renderLimits(data);
    $('loading').hidden = true;
    $('result-content').hidden = false;
  } catch (cause) {
    $('loading').hidden = true;
    error.textContent = `${cause.message} 계약·생성기·정적 데이터는 화면에서 고치지 않았습니다.`;
    error.hidden = false;
  }
}

start();
