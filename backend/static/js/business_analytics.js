// Business analytics charts (/staff/admin/analytics/, ANA-02). Loaded only by
// administration/analytics.html, after static/js/vendor/chart.umd.min.js (Chart.js, MIT; allowed
// on the two analytics pages, docs/07). The data is the view's json_script copy; this file only draws it.
'use strict';

(() => {
  const source = document.getElementById('business-chart-data');
  if (!source || !window.Chart) return;
  const data = JSON.parse(source.textContent);

  const plural = (n, word) => `${n} ${word}${n === 1 ? '' : 's'}`;
  const pct = (part, whole) => (whole ? Math.round((100 * part) / whole) : 0);

  // Teal for booked / used, the line token for what is still free, navy for packages (care.css tokens).
  const TEAL = '#087e84';
  const FREE = '#dce5eb';
  const NAVY = '#132e43';

  Chart.defaults.font.family = 'system-ui, -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif';
  Chart.defaults.color = '#627585';

  // Horizontal stacked bar: one bar per row, filled part vs the rest.
  const filled = (chart, filledLabel, restLabel, unit) => ({
    type: 'bar',
    data: {
      labels: chart.labels,
      datasets: [
        { label: filledLabel, data: chart.filled, backgroundColor: TEAL, maxBarThickness: 28 },
        { label: restLabel, data: chart.rest, backgroundColor: FREE, maxBarThickness: 28 },
      ],
    },
    options: {
      indexAxis: 'y',
      maintainAspectRatio: false,
      plugins: {
        legend: { position: 'bottom' },
        tooltip: {
          callbacks: {
            label: (c) => {
              const i = c.dataIndex;
              const total = chart.filled[i] + chart.rest[i];
              const n = c.datasetIndex === 0 ? chart.filled[i] : chart.rest[i];
              return ` ${n} of ${plural(total, unit)} ${c.dataset.label.toLowerCase()} (${pct(n, total)}%)`;
            },
          },
        },
      },
      scales: {
        x: { stacked: true, beginAtZero: true, ticks: { precision: 0 } },
        y: { stacked: true },
      },
    },
  });

  const configs = {
    occupancy: () =>
      filled({ labels: data.occupancy.labels, filled: data.occupancy.booked, rest: data.occupancy.free }, 'Booked', 'Free', 'room'),
    beds: () => filled({ labels: data.beds.labels, filled: data.beds.used, rest: data.beds.empty }, 'Used', 'Empty', 'bed'),
    packages: () => ({
      type: 'bar',
      data: {
        labels: data.packages.labels,
        datasets: [{ label: 'Sold', data: data.packages.sold, backgroundColor: NAVY, borderRadius: 4, maxBarThickness: 28 }],
      },
      options: {
        indexAxis: 'y',
        maintainAspectRatio: false,
        plugins: {
          legend: { display: false },
          tooltip: {
            callbacks: {
              label: (c) => ` ${c.parsed.x} sold · ${data.packages.basis[c.dataIndex]}`,
            },
          },
        },
        scales: { x: { beginAtZero: true, ticks: { precision: 0 } } },
      },
    }),
  };

  document.querySelectorAll('canvas[data-chart]').forEach((canvas) => {
    new Chart(canvas, configs[canvas.dataset.chart]());
  });

  // Expand: the same chart, larger, in a <dialog>. Closed by × or Esc.
  const dialog = document.getElementById('chart-dialog');
  let expanded = null;
  document.querySelectorAll('[data-chart-expand]').forEach((button) => {
    button.addEventListener('click', () => {
      dialog.querySelector('h2').textContent = button.closest('.card').querySelector('h3').textContent;
      dialog.showModal();
      expanded = new Chart(dialog.querySelector('canvas'), configs[button.dataset.chartExpand]());
    });
  });
  dialog.querySelector('[data-chart-close]').addEventListener('click', () => dialog.close());
  dialog.addEventListener('close', () => {
    if (expanded) expanded.destroy();
    expanded = null;
  });
})();
