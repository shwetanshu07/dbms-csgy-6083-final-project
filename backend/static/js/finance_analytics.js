// Finance analytics charts (/staff/finance/analytics/, ANA-02). Loaded only by
// finance/analytics.html, after static/js/vendor/chart.umd.min.js (Chart.js, MIT; the one
// page allowed a chart library, docs/07). The data is the view's json_script copy of the
// same FIN_MONTHLY_CASH and FIN_PAYMENT_STATUS rows; this file only draws it.
'use strict';

(() => {
  const source = document.getElementById('finance-chart-data');
  if (!source || !window.Chart) return;
  const data = JSON.parse(source.textContent);

  const money = (n, cents = 2) =>
    '$' + Number(n).toLocaleString('en-US', { minimumFractionDigits: cents, maximumFractionDigits: cents });
  const plural = (n, word) => `${n} ${word}${n === 1 ? '' : 's'}`;

  // Red / amber / green follow the status tags in care.css; the rest use the navy and muted tokens.
  const STATUS_COLORS = {
    UNPAID: '#ac3337',
    PARTIAL: '#d4912a',
    'FULLY PAID': '#147455',
    OVERPAID: '#132e43',
    INVALID: '#9aa8b3',
  };

  Chart.defaults.font.family = 'system-ui, -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif';
  Chart.defaults.color = '#627585';

  const configs = {
    monthly: () => ({
      type: 'bar',
      data: {
        labels: data.monthly.labels,
        datasets: [{ label: 'Cash collected', data: data.monthly.values, backgroundColor: '#087e84', borderRadius: 4, maxBarThickness: 56 }],
      },
      options: {
        maintainAspectRatio: false,
        plugins: {
          legend: { display: false },
          tooltip: {
            callbacks: {
              label: (c) => `${money(c.parsed.y)} · ${plural(data.monthly.payments[c.dataIndex], 'payment')}`,
            },
          },
        },
        scales: { y: { beginAtZero: true, ticks: { callback: (v) => money(v, 0) } } },
      },
    }),
    status: () => ({
      type: 'pie',
      data: {
        labels: data.status.labels,
        datasets: [{
          data: data.status.counts,
          backgroundColor: data.status.keys.map((s) => STATUS_COLORS[s] || '#627585'),
          borderWidth: data.status.counts.length > 1 ? 2 : 0, // no seam on a one-slice pie
        }],
      },
      options: {
        maintainAspectRatio: false,
        plugins: {
          legend: { position: 'bottom' },
          tooltip: {
            callbacks: {
              label: (c) =>
                ` ${plural(c.parsed, 'reservation')} · ${money(data.status.outstanding[c.dataIndex])} outstanding`,
            },
          },
        },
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
