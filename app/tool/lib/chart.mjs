import { number, won, dateLabel, manWon } from './domain.mjs';
const NS = 'http://www.w3.org/2000/svg';
// 차트 위에 이름을 직접 적는 큰 생애 사건. 나머지는 축 표시(차량)나 구간 막대(등록금)로 그린다.
const MAJOR = new Set(['marriage', 'jeonse', 'birth', 'home', 'retirement']);
function svgElement(tag, attrs = {}, text) {
  const element = document.createElementNS(NS, tag);
  for (const [key, value] of Object.entries(attrs)) element.setAttribute(key, String(value));
  if (text !== undefined) element.textContent = text;
  return element;
}
// 눈금 간격은 1·2·2.5·5 × 10ⁿ 원으로 맞춰 0, 2억, 4억처럼 읽히게 한다.
function niceStep(range, count) {
  const raw = Math.max(range, 1) / count;
  const power = 10 ** Math.floor(Math.log10(raw));
  const f = raw / power;
  return (f <= 1 ? 1 : f <= 2 ? 2 : f <= 2.5 ? 2.5 : f <= 5 ? 5 : 10) * power;
}
function axisLabel(value) {
  if (value === 0) return '0';
  const sign = value < 0 ? '−' : '';
  const abs = Math.abs(value);
  if (abs >= 1e8) return `${sign}${number(abs / 1e8, 1)}억`;
  return `${sign}${number(abs / 1e4, 0)}만`;
}
export function chartData(result, period = 'work', size = { width: 780, height: 380 }) {
  const { month, cash } = result.monthly;
  const points = month.map((label, i) => ({ month: label, cash: cash[i], index: i }))
    .filter(p => period === 'all' || p.month < result.retirement.retire_month);
  if (!points.length) throw new Error('판정 기간에 월별 데이터가 없습니다.');
  const values = points.map(p => p.cash);
  const floor = result.verdict.cash_floor;
  const narrow = size.width < 560;
  const step = niceStep(Math.max(floor, ...values) - Math.min(floor, ...values), narrow ? 4 : 5);
  const min = Math.floor(Math.min(floor, ...values) / step) * step;
  const max = Math.ceil(Math.max(floor, ...values) / step) * step;
  const area = { x: 46, y: narrow ? 62 : 68, width: size.width - 46 - 8, height: size.height - (narrow ? 62 : 68) - 40 };
  const x = i => area.x + i / Math.max(1, points.length - 1) * area.width;
  const y = value => area.y + (max - value) / Math.max(1, max - min) * area.height;
  const path = points.map((p, i) => `${i ? 'L' : 'M'}${x(i).toFixed(2)} ${y(p.cash).toFixed(2)}`).join(' ');
  const events = result.events.filter(e => points.some(p => p.month === e.month));
  return { points, events, area, min, max, step, x, y, path, narrow, size };
}
export function createCashChart(container, slider, monthOutput, valueOutput, eventContainer, scopeLabel) {
  let result;
  let period = 'work';
  let model;
  let marker;
  let line;
  let selected = null;
  const inspect = index => {
    if (!model) return;
    selected = Math.max(0, Math.min(model.points.length - 1, Number(index)));
    const point = model.points[selected];
    slider.value = String(selected);
    slider.setAttribute('aria-valuetext', `${dateLabel(point.month)} 월말 현금 ${won(point.cash)}`);
    monthOutput.textContent = dateLabel(point.month);
    const events = model.events.filter(e => e.month === point.month);
    valueOutput.textContent = `월말 현금 ${won(point.cash)}${events.length ? ` · ${events.map(e => e.label).join(', ')}` : ''}`;
    valueOutput.dataset.negative = String(point.cash < result.verdict.cash_floor);
    marker.setAttribute('cx', model.x(selected));
    marker.setAttribute('cy', model.y(point.cash));
    marker.dataset.negative = String(point.cash < result.verdict.cash_floor);
    line.setAttribute('x1', model.x(selected)); line.setAttribute('x2', model.x(selected));
  };
  slider.addEventListener('input', () => inspect(slider.value));
  const draw = () => {
    if (!result) return;
    const width = Math.max(300, Math.round(container.clientWidth || 780));
    const keepMonth = model && selected !== null ? model.points[selected]?.month : null;
    model = chartData(result, period, { width, height: width < 560 ? 300 : 380 });
    const { points, events, area, x, y, path, min, max, step, narrow, size } = model;
    const index = month => points.findIndex(p => p.month === month);
    container.replaceChildren(); eventContainer.replaceChildren();
    const svg = svgElement('svg', { viewBox: `0 0 ${size.width} ${size.height}`, role: 'img', 'aria-labelledby': 'cash-svg-title cash-svg-description' });
    svg.append(svgElement('title', { id: 'cash-svg-title' }, '월말 통장 현금'));
    svg.append(svgElement('desc', { id: 'cash-svg-description' }, `${dateLabel(points[0].month)}부터 ${dateLabel(points.at(-1).month)}까지 실제 엔진 월말 현금. 아래 월 선택 슬라이더로 정확한 원 단위 값을 확인할 수 있습니다.`));
    const bottom = area.y + area.height;
    const floorY = y(result.verdict.cash_floor);
    // 소득 공백 구간 (입력값 그대로)
    const { gap_start: gapStart, gap_months: gapMonths } = result.inputs;
    if (gapMonths > 0 && gapStart && index(gapStart) >= 0) {
      const a = index(gapStart), b = Math.min(a + gapMonths, points.length - 1);
      svg.append(svgElement('rect', { x: x(a), y: area.y, width: Math.max(2, x(b) - x(a)), height: area.height, class: 'gap-band' }));
      svg.append(svgElement('text', { x: x(a) + 4, y: bottom - 8, class: 'chart-note-label' }, `소득 공백 ${gapMonths}개월`));
    }
    // 가로 눈금
    for (let v = min; v <= max + step / 2; v += step) {
      svg.append(svgElement('line', { x1: area.x, x2: area.x + area.width, y1: y(v), y2: y(v), class: v === 0 ? 'chart-zero' : 'chart-grid' }));
      svg.append(svgElement('text', { x: area.x - 8, y: y(v) + 4, 'text-anchor': 'end', class: 'chart-axis-label' }, axisLabel(v)));
    }
    // 세로 눈금: 연도
    const firstYear = Number(points[0].month.slice(0, 4));
    const lastYear = Number(points.at(-1).month.slice(0, 4));
    const every = period === 'work' && !narrow ? 5 : 10;
    for (let year = Math.ceil(firstYear / every) * every; year <= lastYear; year += every) {
      const i = index(`${year}-01`);
      if (i < 0) continue;
      svg.append(svgElement('line', { x1: x(i), x2: x(i), y1: bottom, y2: bottom + 5, class: 'chart-tick' }));
      svg.append(svgElement('text', { x: x(i), y: bottom + 20, 'text-anchor': 'middle', class: 'chart-axis-label' }, year));
    }
    // 자녀 대학 등록금: 구간 막대 하나
    const tuition = events.filter(e => e.kind === 'tuition').map(e => index(e.month));
    if (tuition.length) {
      const a = Math.min(...tuition), b = Math.min(Math.max(...tuition) + 6, points.length - 1);
      svg.append(svgElement('rect', { x: x(a), y: bottom - 4, width: Math.max(2, x(b) - x(a)), height: 4, class: 'tuition-band' }));
      svg.append(svgElement('text', { x: x(a), y: bottom - 10, class: 'chart-note-label' }, '자녀 대학 등록금'));
    }
    // 0원(부족 기준) 아래 영역
    const defs = svgElement('defs');
    const clip = svgElement('clipPath', { id: 'below-floor' });
    clip.append(svgElement('rect', { x: area.x, y: floorY, width: area.width, height: Math.max(0, bottom - floorY) }));
    defs.append(clip); svg.append(defs);
    svg.append(svgElement('path', { d: `${path} L${x(points.length - 1)} ${floorY} L${x(0)} ${floorY} Z`, class: 'negative-area', 'clip-path': 'url(#below-floor)' }));
    // 큰 생애 사건: 세로 점선 + 위쪽 이름표, 겹치면 아랫줄로
    const rows = [-Infinity, -Infinity, -Infinity];
    for (const event of events) {
      const i = index(event.month);
      const group = svgElement('g');
      group.append(svgElement('title', {}, `${dateLabel(event.month)} · ${event.label}${event.won === null ? '' : ` · 사건 지출 ${won(event.won)}`}`));
      if (MAJOR.has(event.kind)) {
        const labelWidth = event.label.length * 13 + 8;
        let row = rows.findIndex(last => x(i) - last > labelWidth);
        if (row < 0) row = rows.length - 1;
        rows[row] = x(i);
        const labelY = 14 + row * 17;
        group.append(svgElement('line', { x1: x(i), x2: x(i), y1: labelY + 5, y2: bottom, class: 'event-line' }));
        group.append(svgElement('text', { x: x(i) + 4, y: labelY, class: 'event-label' }, event.label));
      } else if (event.kind === 'car') {
        group.append(svgElement('path', { d: `M${x(i) - 4} ${bottom}L${x(i)} ${bottom - 7}L${x(i) + 4} ${bottom}Z`, class: 'event-mark' }));
        if (!narrow) group.append(svgElement('text', { x: x(i), y: bottom - 11, 'text-anchor': 'middle', class: 'chart-note-label' }, '차량'));
      }
      svg.append(group);
    }
    svg.append(svgElement('path', { d: path, class: 'cash-path' }));
    svg.append(svgElement('path', { d: path, class: 'negative-path', 'clip-path': 'url(#below-floor)' }));
    // 처음 부족한 달과 최저점 표시
    const first = result.first_shortfall;
    const mark = (i, failed, text) => {
      if (i < 0) return;
      const value = points[i].cash;
      svg.append(svgElement('circle', { cx: x(i), cy: y(value), r: 4, class: failed ? 'mark-dot negative' : 'mark-dot' }));
      const right = x(i) < area.x + area.width * .7;
      svg.append(svgElement('text', { x: x(i) + (right ? 8 : -8), y: y(value) + (value < 0 ? 17 : -10), 'text-anchor': right ? 'start' : 'end', class: failed ? 'mark-label negative' : 'mark-label' }, text));
    };
    if (first) mark(index(first.month), true, `처음 부족 · ${dateLabel(first.month)}`);
    if (!first || result.verdict.min_cash_month !== first.month) {
      mark(index(result.verdict.min_cash_month), !!first, `최저 ${manWon(result.verdict.min_cash)}`);
    }
    line = svgElement('line', { x1: area.x, x2: area.x, y1: area.y, y2: bottom, class: 'focus-line' });
    marker = svgElement('circle', { cx: area.x, cy: area.y, r: 4.5, class: 'focus-dot' });
    svg.append(line, marker);
    const hit = svgElement('rect', { x: area.x, y: 0, width: area.width, height: size.height, class: 'chart-hit' });
    hit.addEventListener('pointermove', event => {
      const screen = svg.getScreenCTM();
      if (!screen) return;
      const point = new DOMPoint(event.clientX, event.clientY).matrixTransform(screen.inverse());
      inspect(Math.round((point.x - area.x) / area.width * (points.length - 1)));
    });
    svg.append(hit); container.append(svg);
    slider.min = '0'; slider.max = String(points.length - 1); slider.disabled = false;
    scopeLabel.textContent = `${dateLabel(points[0].month)} – ${dateLabel(points.at(-1).month)} · ${period === 'work' ? '은퇴 전 판정 기간' : '은퇴 이후 포함 (판정은 은퇴 전만)'}`;
    // 사건으로 바로 이동: 등록금은 한 묶음, 같은 달 사건은 한 버튼
    const byMonth = new Map();
    for (const event of events) {
      const key = event.kind === 'tuition' ? 'tuition' : event.month;
      if (!byMonth.has(key)) byMonth.set(key, { month: event.month, labels: [] });
      const entry = byMonth.get(key);
      if (event.kind === 'tuition') entry.label = `자녀 대학 등록금 ${event.month.slice(0, 4) === entry.month.slice(0, 4) ? entry.month.slice(0, 4) : `${entry.month.slice(0, 4)}–${event.month.slice(0, 4)}`}`;
      else entry.labels.push(event.label);
    }
    for (const { month: eventMonth, labels, label } of byMonth.values()) {
      const button = document.createElement('button'); button.type = 'button';
      button.textContent = label ?? `${labels.join(' / ')} ${eventMonth.slice(0, 4)}`;
      button.addEventListener('click', () => inspect(index(eventMonth)));
      eventContainer.append(button);
    }
    const restore = keepMonth && index(keepMonth) >= 0 ? keepMonth
      : points.some(p => p.month === result.verdict.min_cash_month) ? result.verdict.min_cash_month : points[0].month;
    inspect(index(restore));
  };
  let pending;
  let lastWidth = 0;
  new ResizeObserver(() => {
    if (Math.abs(container.clientWidth - lastWidth) < 1) return;
    lastWidth = container.clientWidth;
    cancelAnimationFrame(pending); pending = requestAnimationFrame(draw);
  }).observe(container);
  return {
    update(data) { result = data; selected = null; model = null; draw(); },
    period(value) { period = value; selected = null; model = null; draw(); }
  };
}
