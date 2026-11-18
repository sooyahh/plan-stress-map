// 붕괴 지도를 등고선 지도로 그린다. 격자 값은 엔진 계산 결과(results.json의 margin[y][x]·fail[y][x],
// 또는 이 브라우저에서 방금 엔진으로 다시 계산한 값)를 그대로 쓰고, 칸 사이만 선형 보간해 선과 색을 정한다.
// 깨짐 판정은 margin < 0과 같다(데이터 3장 모두 확인). 그래서 0원 등고선이 곧 붕괴선이다.
const NS = 'http://www.w3.org/2000/svg';
const el = (tag, attrs = {}) => {
  const e = document.createElementNS(NS, tag);
  for (const [k, v] of Object.entries(attrs)) e.setAttribute(k, String(v));
  return e;
};

// 등고선 높이(원). 0은 붕괴선. 양수 쪽 최대값이 약 1,480만이라 위쪽은 촘촘하게 둔다.
export const LEVELS = [-1e8, -3e7, -1e7, 0, 5e6, 1e7];
// 띠 색: 낮은 쪽부터 LEVELS 사이 구간마다 한 색 (길이 = LEVELS.length + 1)
// 0원 아래 빨강 4단계, 위 파랑 3단계 (DESIGN.md 2절)
const BANDS = ['#eea3a7', '#f4bfc2', '#f8d7d9', '#fcebec', '#eaf0fb', '#d5e1f6', '#bccfef'];
export const BAND_LABELS = ['−1억 원 아래', '−1억 ~ −3,000만', '−3,000만 ~ −1,000만', '−1,000만 ~ 0', '0 ~ 500만', '500만 ~ 1,000만', '1,000만 원 이상'];
export const bandColors = () => BANDS.slice();
const bandOf = v => { let k = 0; while (k < LEVELS.length && v >= LEVELS[k]) k++; return k; };

const monthIndex = s => Number(s.slice(0, 4)) * 12 + Number(s.slice(5, 7)) - 1;
const numeric = values => typeof values[0] === 'string' ? monthIndex : Number;
// 축 값 → 0~1 위치 (칸 가운데 기준). 범위 밖이면 null.
export function axisPosition(values, value) {
  if (value === null || value === undefined) return null;
  const num = numeric(values);
  const xs = values.map(num), v = num(value);
  const lo = xs[0], hi = xs.at(-1);
  if (v < Math.min(lo, hi) - 1e-12 || v > Math.max(lo, hi) + 1e-12) return null;
  const f = (v - lo) / (hi - lo) * (xs.length - 1);
  return (f + .5) / xs.length;
}
// 0~1 위치 → 축 값. 월 축은 가장 가까운 칸의 월, 숫자 축은 칸 사이 선형 보간.
export function axisValue(values, pos) {
  const f = Math.min(values.length - 1, Math.max(0, pos * values.length - .5));
  if (typeof values[0] === 'string') return values[Math.round(f)];
  const i = Math.min(values.length - 2, Math.floor(f)), t = f - i;
  return values[i] + (values[i + 1] - values[i]) * t;
}

// 칸 가운데 점들 위에서 선형 보간한 값. 비어 있는 칸(null)이 섞이면 null.
function sampler(grid) {
  const nx = grid.x.values.length, ny = grid.y.values.length;
  return (u, v) => {
    const fx = Math.min(nx - 1, Math.max(0, u * nx - .5)), fy = Math.min(ny - 1, Math.max(0, v * ny - .5));
    const i = Math.min(nx - 2, Math.floor(fx)), j = Math.min(ny - 2, Math.floor(fy));
    const tx = fx - i, ty = fy - j;
    const a = grid.margin[j]?.[i], b = grid.margin[j]?.[i + 1], c = grid.margin[j + 1]?.[i], d = grid.margin[j + 1]?.[i + 1];
    if ([a, b, c, d].some(x => x === null || x === undefined)) return null;
    return (a * (1 - tx) + b * tx) * (1 - ty) + (c * (1 - tx) + d * tx) * ty;
  };
}

// 지도 위 한 점(0~1 좌표)의 잔고 값 — 그 점이 지도에서 빨강(0 미만)인지 파랑인지 읽을 때 쓴다.
export const marginAt = (grid, u, v) => sampler(grid)(u, v);

// 띠 색을 칠한 그림(데이터 URL). 픽셀마다 보간 값의 띠를 골라 경계가 또렷하다.
function bandImage(grid, w, h) {
  const canvas = document.createElement('canvas');
  canvas.width = w; canvas.height = h;
  const ctx = canvas.getContext('2d');
  const img = ctx.createImageData(w, h);
  const rgb = BANDS.map(c => [1, 3, 5].map(k => parseInt(c.slice(k, k + 2), 16)));
  const at = sampler(grid);
  for (let py = 0; py < h; py++) {
    for (let px = 0; px < w; px++) {
      const v = at((px + .5) / w, 1 - (py + .5) / h);
      const o = (py * w + px) * 4;
      if (v === null) { img.data[o + 3] = 0; continue; }
      const c = rgb[bandOf(v)];
      img.data[o] = c[0]; img.data[o + 1] = c[1]; img.data[o + 2] = c[2]; img.data[o + 3] = 255;
    }
  }
  ctx.putImageData(img, 0, 0);
  return canvas.toDataURL();
}

// 마칭 스퀘어: 한 높이의 등고선 조각들을 0~1 좌표(u 오른쪽, v 위쪽)로 돌려준다.
export function contour(grid, level) {
  const nx = grid.x.values.length, ny = grid.y.values.length, m = grid.margin;
  const segs = [];
  const P = (i, j) => [(i + .5) / nx, (j + .5) / ny];
  const lerp = (p, q, a, b) => { const t = (level - a) / (b - a); return [p[0] + (q[0] - p[0]) * t, p[1] + (q[1] - p[1]) * t]; };
  for (let j = 0; j < ny - 1; j++) {
    for (let i = 0; i < nx - 1; i++) {
      const a = m[j][i], b = m[j][i + 1], c = m[j + 1][i + 1], d = m[j + 1][i];
      if ([a, b, c, d].some(x => x === null || x === undefined)) continue;
      const pa = P(i, j), pb = P(i + 1, j), pc = P(i + 1, j + 1), pd = P(i, j + 1);
      const edges = [];
      if ((a < level) !== (b < level)) edges.push(lerp(pa, pb, a, b));
      if ((b < level) !== (c < level)) edges.push(lerp(pb, pc, b, c));
      if ((c < level) !== (d < level)) edges.push(lerp(pc, pd, c, d));
      if ((d < level) !== (a < level)) edges.push(lerp(pd, pa, d, a));
      if (edges.length === 2) segs.push(edges);
      else if (edges.length === 4) { segs.push([edges[0], edges[1]]); segs.push([edges[2], edges[3]]); }
    }
  }
  return segs;
}

// 점 p(0~1 좌표)에서 붕괴선까지 가장 가까운 점. 축마다 시험 범위를 같은 길이로 본 거리다.
export function nearestOnLine(segs, p) {
  let best = null;
  for (const [a, b] of segs) {
    const dx = b[0] - a[0], dy = b[1] - a[1];
    const t = Math.max(0, Math.min(1, ((p[0] - a[0]) * dx + (p[1] - a[1]) * dy) / (dx * dx + dy * dy || 1)));
    const q = [a[0] + dx * t, a[1] + dy * t];
    const d = Math.hypot(q[0] - p[0], q[1] - p[1]);
    if (!best || d < best.d) best = { q, d };
  }
  return best;
}

// 지도 한 장을 svg에 그린다. point = { x, y, exact } (축 값). 돌려주는 값: 점 위치와 붕괴선까지 가장 가까운 점.
export function drawMap(svg, grid, point, { width = 600, height = 400, resolution = 2, thin = false } = {}) {
  const W = width, H = height;
  svg.setAttribute('viewBox', `0 0 ${W} ${H}`);
  // 같은 격자면 바탕(띠·선)을 다시 그리지 않고 점만 옮긴다 — 점이 미끄러지는 움직임이 이어지게.
  if (svg.__grid !== grid || svg.__ver !== grid.version || svg.__size !== `${W}x${H}`) {
    svg.__grid = grid; svg.__ver = grid.version; svg.__size = `${W}x${H}`;
    svg.replaceChildren();
    const image = el('image', { x: 0, y: 0, width: W, height: H, preserveAspectRatio: 'none' });
    image.setAttribute('href', bandImage(grid, Math.round(W / resolution), Math.round(H / resolution)));
    svg.append(image);
    const toXY = ([u, v]) => `${(u * W).toFixed(1)} ${((1 - v) * H).toFixed(1)}`;
    for (const level of LEVELS) {
      const segs = contour(grid, level);
      if (!segs.length) continue;
      const d = segs.map(([a, b]) => `M${toXY(a)}L${toXY(b)}`).join('');
      const crash = level === 0;
      svg.append(el('path', { d, class: crash ? 'crash-line' : 'contour', 'stroke-width': crash ? (thin ? 2 : 3) : 1, 'vector-effect': 'non-scaling-stroke' }));
    }
    svg.__crash = contour(grid, 0);
    if (!thin) svg.append(el('g', { class: 'leader' }), el('g', { class: 'here' }));
  }
  const here = svg.querySelector('.here'), leader = svg.querySelector('.leader');
  const out = { onMap: false, near: null, pos: null };
  if (!here) return out;
  const px = point && axisPosition(grid.x.values, point.x), py = point && axisPosition(grid.y.values, point.y);
  leader.replaceChildren();
  if (px === null || py === null || px === undefined || py === undefined) { here.style.opacity = '0'; return out; }
  out.onMap = true; out.pos = [px, py];
  if (!here.children.length) {
    here.append(el('circle', { r: 11, class: 'here-halo' }), el('circle', { r: 6, class: 'here-dot' }));
  }
  here.style.opacity = '1';
  here.dataset.exact = String(!!point.exact);
  here.style.transform = `translate(${(px * W).toFixed(1)}px, ${((1 - py) * H).toFixed(1)}px)`;
  const near = nearestOnLine(svg.__crash, [px, py]);
  if (near && near.d > 1e-3) {
    out.near = near;
    const [qx, qy] = [near.q[0] * W, (1 - near.q[1]) * H];
    leader.append(
      el('line', { x1: px * W, y1: (1 - py) * H, x2: qx, y2: qy, class: 'leader-line', 'vector-effect': 'non-scaling-stroke' }),
      el('circle', { cx: qx, cy: qy, r: 4, class: 'leader-end' }),
    );
  }
  return out;
}
