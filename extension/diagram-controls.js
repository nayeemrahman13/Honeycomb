(() => {
  let svgSequence = 0;
  function scopeLabels(svg) {
    if (!svg) return;
    const prefix = `hc-svg-${++svgSequence}-`;
    const nodes = [...svg.querySelectorAll('title[id], desc[id]')];
    const ids = new Map(nodes.map(node => [node.id, prefix + node.id]));
    nodes.forEach(node => { node.id = ids.get(node.id); });
    const labels = svg.getAttribute('aria-labelledby');
    if (labels) svg.setAttribute('aria-labelledby', labels.split(/\s+/).map(id => ids.get(id) || id).join(' '));
  }
  function canonicalCommand(command, value) {
    if (command === 'mode') return ({ heating: 'heating', cooling: 'cooling',
      motor_on: 'run_motor', cutaway: 'stop_motor' })[value] || '';
    if (command === 'state') return ['deep_torpor', 'arousal'].includes(value) ? value : '';
    if (command === 'step_delta') return value === -1 ? 'prev' : value === 1 ? 'next' : '';
    return command;
  }

  function drawPhase(stage, phase) {
    const inv = stage.querySelector('[data-role="wave-inv"][data-plot]');
    const sum = stage.querySelector('[data-role="wave-sum"]');
    if (!inv || !sum) return false;
    const bounds = inv.getAttribute('data-plot').split(' ').map(Number);
    if (bounds.length !== 4 || !bounds.every(Number.isFinite) || bounds[1] <= 0) return false;
    const [x, width, center, amp] = bounds;
    const phi = phase * Math.PI / 180;
    const shifted = [], combined = [];
    for (let i = 0; i <= 56; i++) {
      const t = i / 56;
      const angle = t * 4 * Math.PI;
      const a = Math.sin(angle + phi);
      const point = (v) => `${i ? 'L' : 'M'}${(x + t * width).toFixed(1)} ${(center - amp * v).toFixed(1)}`;
      shifted.push(point(a));
      combined.push(point((Math.sin(angle) + a) / 2));
    }
    inv.setAttribute('d', shifted.join(' '));
    sum.setAttribute('d', combined.join(' '));
    const readout = stage.querySelector('[data-role="phase-readout"]');
    if (readout) readout.textContent = `DEMO PHASE ${phase}°`;
    return true;
  }

  globalThis.honeycombControls = { canonicalCommand, drawPhase, scopeLabels };
})();
