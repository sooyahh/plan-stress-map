// 계산기가 준비되기 전에도 보이는 15초 사용법. 접지 않고 본문에 두며, 화면에 들어오면 저절로 재생한다.
(function setupGuideMotion() {
  const $ = id => document.getElementById(id);
  const fig = $('guide-motion');
  if (!fig) return;
  const intro = $('intro-video');
  const reducedMotion = matchMedia('(prefers-reduced-motion: reduce)');
  let frame, autoplayed = false;
  const scenes = [...fig.querySelectorAll('.gm-scene')], seek = $('gm-seek'), play = $('gm-play');
  const LEN = 15, PER = 5;
  let t = 0, running = false, last = 0, shown = -1;
  const paint = () => {
    const idx = Math.min(scenes.length - 1, Math.floor(t / PER));
    if (idx !== shown) {
      scenes.forEach((scene, index) => {
        scene.classList.remove('on');
        scene.setAttribute('aria-hidden', String(index !== idx));
      });
      void fig.offsetWidth; // 장면이 바뀌면 그 장면의 움직임을 처음부터
      scenes[idx].classList.add('on');
      shown = idx;
    }
    seek.value = t;
    // 끝에서는 마지막 장면을 남기려고 t를 LEN−0.01에 두므로, 표시는 끝까지 간 것으로 올린다.
    $('gm-time').textContent = `${t >= LEN - 0.01 ? LEN : Math.floor(t)}초 / ${LEN}초`;
    play.textContent = running ? '일시정지' : '재생';
    fig.classList.toggle('paused', !running);
  };
  const tick = now => {
    if (!running) return;
    t += Math.max(0, now - last) / 1000;
    last = Math.max(last, now);
    if (t >= LEN - 0.01) { t = LEN - 0.01; running = false; }
    paint();
    if (running) frame = requestAnimationFrame(tick);
  };
  const stop = () => { running = false; cancelAnimationFrame(frame); paint(); };
  const start = () => {
    cancelAnimationFrame(frame);
    running = true;
    last = performance.now();
    paint();
    frame = requestAnimationFrame(tick);
  };
  play.addEventListener('click', () => { if (running) { stop(); } else { if (t >= LEN - 0.01) { t = 0; shown = -1; } start(); } });
  $('gm-reset').addEventListener('click', () => { t = 0; shown = -1; start(); });
  seek.addEventListener('input', () => { t = Number(seek.value); shown = -1; paint(); });
  // 처음 화면에 절반 이상 보이면 한 번 저절로 재생하고, 화면 밖으로 나가면 멈춘다.
  if ('IntersectionObserver' in window) {
    new IntersectionObserver(entries => {
      for (const entry of entries) {
        if (entry.isIntersecting && !autoplayed && !reducedMotion.matches) { autoplayed = true; t = 0; shown = -1; start(); }
        else if (!entry.isIntersecting && running) stop();
      }
    }, { threshold: 0.5 }).observe(fig);
  }
  intro.addEventListener('ended', () => {
    const heading = $('about-heading');
    if (heading.getBoundingClientRect().top < window.innerHeight / 2) return;
    heading.scrollIntoView({ behavior: reducedMotion.matches ? 'instant' : 'smooth', block: 'start' });
  }, { once: true });
  reducedMotion.addEventListener('change', event => { if (event.matches) intro.pause(); });
  if (!reducedMotion.matches) intro.play().catch(() => {});
  paint();
})();
