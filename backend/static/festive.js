/* 羊年节庆烟花：轻量 Canvas 粒子，仅在顶部区域低频绽放，不拦截交互 */
(function () {
  var canvas = document.getElementById('fireworksCanvas');
  if (!canvas || !canvas.getContext) return;
  if (window.matchMedia && window.matchMedia('(prefers-reduced-motion: reduce)').matches) return;

  var ctx = canvas.getContext('2d');
  var w = 0, h = 0, dpr = 1;
  var particles = [];
  var COLORS = ['#f9e7b6', '#e8c36a', '#ffb85c', '#ff6b4a', '#ffd98a', '#fff4d6'];

  function resize() {
    dpr = Math.min(window.devicePixelRatio || 1, 2);
    w = window.innerWidth;
    h = window.innerHeight;
    canvas.width = Math.floor(w * dpr);
    canvas.height = Math.floor(h * dpr);
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
  }
  resize();
  window.addEventListener('resize', resize);

  function burst() {
    var cx = w * (0.12 + Math.random() * 0.76);
    var cy = h * (0.08 + Math.random() * 0.30);
    var n = 34 + Math.floor(Math.random() * 20);
    var base = COLORS[Math.floor(Math.random() * COLORS.length)];
    for (var i = 0; i < n; i++) {
      var a = (Math.PI * 2 * i) / n + (Math.random() - 0.5) * 0.25;
      var v = 1.1 + Math.random() * 2.7;
      particles.push({
        x: cx, y: cy,
        vx: Math.cos(a) * v, vy: Math.sin(a) * v,
        life: 1, decay: 0.011 + Math.random() * 0.010,
        size: 1.2 + Math.random() * 1.6,
        color: Math.random() < 0.72 ? base : COLORS[Math.floor(Math.random() * COLORS.length)]
      });
    }
    if (particles.length > 360) particles.splice(0, particles.length - 360);
  }

  function frame() {
    ctx.clearRect(0, 0, w, h);
    ctx.globalCompositeOperation = 'lighter';
    for (var i = particles.length - 1; i >= 0; i--) {
      var p = particles[i];
      p.x += p.vx;
      p.y += p.vy;
      p.vx *= 0.982;
      p.vy = p.vy * 0.982 + 0.032;
      p.life -= p.decay;
      if (p.life <= 0) { particles.splice(i, 1); continue; }
      ctx.globalAlpha = Math.max(0, p.life) * 0.72;
      ctx.fillStyle = p.color;
      ctx.beginPath();
      ctx.arc(p.x, p.y, p.size * (0.5 + p.life * 0.5), 0, Math.PI * 2);
      ctx.fill();
    }
    ctx.globalAlpha = 1;
    ctx.globalCompositeOperation = 'source-over';
    requestAnimationFrame(frame);
  }

  var timer = null;
  function schedule() {
    clearTimeout(timer);
    timer = setTimeout(function () {
      if (!document.hidden) burst();
      schedule();
    }, 2400 + Math.random() * 1800);
  }

  document.addEventListener('visibilitychange', function () {
    if (document.hidden) clearTimeout(timer);
    else schedule();
  });

  setTimeout(function () { if (!document.hidden) burst(); schedule(); requestAnimationFrame(frame); }, 900);
})();
