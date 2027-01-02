/* 证保经营分析看板前端：展示与交互，不实现任何指标公式（全部由后端计算） */
const state = {
  meta: null,
  board: null,
  expense: null,
  granularity: 'month',
  unit: 'wan',
  view: 'board',
  productData: null,
  payChartData: null,
  topChartData: null,
  hrTrend: null,
  hrHonor: null,
  outletTrend: null,
  outletHonor: null,
  marketShare: null,
};

const $ = (id) => document.getElementById(id);
// 趋势下拉仅作用于「业务趋势」板块；达成口径与截至日为全局控制
const TREND_FILTER_IDS = ['fYear', 'fBranch', 'fProject', 'fBroker', 'fKind', 'fCategory', 'fValueType'];
const GLOBAL_FILTER_IDS = ['fMetric', 'fAsOf'];

function esc(v) {
  return String(v ?? '').replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
}
function fmtMoney(yuan) {
  if (yuan === null || yuan === undefined || Number.isNaN(yuan)) return '<span class="na">—</span>';
  const v = state.unit === 'wan' ? yuan / 10000 : yuan;
  return v.toLocaleString('zh-CN', {minimumFractionDigits: 2, maximumFractionDigits: 2});
}
function fmtRate(r) {
  if (r === null || r === undefined) return '<span class="na">—</span>';
  return (r * 100).toFixed(1) + '%';
}
function fmtYoY(r) {
  if (r === null || r === undefined) return '<span class="na">—</span>';
  const pct = r * 100;
  const cls = pct > 0 ? 'up' : pct < 0 ? 'down' : '';
  return `<span class="${cls}">${pct > 0 ? '+' : ''}${pct.toFixed(1)}%</span>`;
}
function fmtPP(r) {
  if (r === null || r === undefined) return '<span class="na">—</span>';
  const cls = r > 0 ? 'up' : r < 0 ? 'down' : '';
  return `<span class="${cls}">${r > 0 ? '+' : ''}${r.toFixed(1)}%</span>`;
}
function cell(html, cls = '') {
  return `<td class="num ${cls}">${html}</td>`;
}
function th(text, colspan = 1, rowspan = 1) {
  // 防止 Array.map(x => th(x)) 将 index / array 误当作 colspan / rowspan
  const cs = Number.isInteger(colspan) && colspan > 0 ? colspan : 1;
  const rs = Number.isInteger(rowspan) && rowspan > 0 ? rowspan : 1;
  return `<th colspan="${cs}" rowspan="${rs}">${esc(text)}</th>`;
}
function buildTable(headRows, bodyHtml) {
  return `<table><thead>${headRows.map(r => '<tr>' + r.join('') + '</tr>').join('')}</thead><tbody>${bodyHtml || '<tr><td colspan="30" class="empty">暂无数据</td></tr>'}</tbody></table>`;
}
function rowClass(row) {
  if (row.summary === '证保合计') return 'grand-row';
  if (row.summary) return 'summary-row';
  if (row.project === '总计') return 'total-row';
  if (row.project === '小计') return 'subtotal';
  return '';
}

async function api(url, opts) {
  const res = await fetch(url, opts);
  const j = await res.json();
  if (!res.ok) throw new Error(j.detail || '请求失败');
  return j;
}

function getVal(id) {
  return ($(id)?.value || '').trim();
}
function boardFilters() {
  return {
    as_of: getVal('fAsOf') || state.meta?.asOf || '',
    metric: getVal('fMetric'),
  };
}
function trendFilters() {
  const f = {as_of: getVal('fAsOf') || state.meta?.asOf || '', granularity: state.granularity};
  const map = {fYear: 'year', fBranch: 'branch', fProject: 'project', fBroker: 'broker',
               fKind: 'product_kind', fCategory: 'product_category', fValueType: 'product_value_type'};
  TREND_FILTER_IDS.forEach(id => { f[map[id]] = getVal(id); });
  return f;
}

async function loadMeta() {
  state.meta = await api('/api/meta');
  const m = state.meta;
  const pl = m.periodLabels || {};
  $('asOf').textContent = `数据截至 ${m.asOf || '—'} · 当前口径 ${pl.month || ''} / ${pl.quarter || ''}`;
  $('dataCount').textContent = `业务 ${m.counts.business} 条 · 人力 ${m.counts.hr} 条 · 费用 ${m.counts.expense} 条`;
  // 当前年月/当前年季以系统当前真实日期为准，默认随年月自动滚动
  $('fAsOf').value = m.today || m.asOf || '';
  const fill = (id, values, labels) => {
    const el = $(id);
    const cur = el.value;
    el.innerHTML = '<option value="">全部</option>' +
      values.map((v, i) => `<option value="${esc(v)}">${esc(labels ? labels[i] : v)}</option>`).join('');
    el.value = cur;
  };
  fill('fYear', m.years);
  fill('fBranch', m.branches);
  fill('fProject', ['广州广发','东莞广发','广州中信','东莞中信','山东中信','浙江中信','北京中信','北京银河']);
  fill('fBroker', ['中信证券','广发证券','银河证券']);
  fill('fKind', m.productKinds);
  fill('fCategory', m.productCategories);
  fill('fValueType', m.productValueTypes);
  fillProductMonthSelects(m.months || []);
  fillHrSelects(m);
  fillOutletSelects(m);
  state.targets = (await api('/api/targets')).data;
  state.outletConfig = (await api('/api/outlet-config')).data;
  renderImportLogs();
  renderTargetList();
  renderTargetForm();
  renderOutletForm();
  renderOutletList();
}

function qsOf(f) {
  return new URLSearchParams(Object.entries(f).filter(([,v]) => v !== '')).toString();
}

async function loadBoard() {
  $('btnRefresh').textContent = '加载中…';
  try {
    state.board = await api('/api/board?' + qsOf(boardFilters()));
    renderAll();
    await loadTrend();
  } catch (e) {
    alert('加载失败：' + e.message);
  } finally {
    $('btnRefresh').textContent = '刷新';
  }
}

async function loadTrend() {
  try {
    state.trend = await api('/api/trend?' + qsOf(trendFilters()));
    renderTrend(state.trend);
  } catch (e) {
    alert('趋势加载失败：' + e.message);
  }
}

function renderAll() {
  const b = state.board;
  if (!b) return;
  renderKeyMetrics(b.keyMetrics);
  renderAchievement(b.achievement);
  renderOpening(b.opening);
  renderHR(b.hr);
  renderOutlet(b.outlet);
  renderSupervision(b.opening, b.alerts);
}

async function loadExpense() {
  try {
    const asOf = getVal('fAsOf') || state.meta?.asOf || '';
    state.expense = await api('/api/expense?as_of=' + encodeURIComponent(asOf));
    renderExpense(state.expense);
  } catch (e) {
    alert('费用数据加载失败：' + e.message);
  }
}

/* ============ 一、当年证保关键指标 ============ */
function renderKeyMetrics(d) {
  const items = (d && d.data && d.data.items) || [];
  const fmt = (it) => {
    const v = it.value;
    if (v === null || v === undefined || Number.isNaN(v)) return '<span class="na">—</span>';
    if (it.kind === 'money') {
      return (v / 10000).toLocaleString('zh-CN', {minimumFractionDigits: 2, maximumFractionDigits: 2});
    }
    if (it.kind === 'rate1') return (v * 100).toFixed(1) + '%';
    if (it.kind === 'rate2') return (v * 100).toFixed(2) + '%';
    return Number(v).toLocaleString('zh-CN', {maximumFractionDigits: 2});
  };
  const unitOf = (kind) => ({money: '万元', int: '个'}[kind] || '');
  const groups = d.data.groups || [{title: '', items: items}];
  const cardsHtml = (its) => its.map(it => {
    const hasVal = it.value !== null && it.value !== undefined && !Number.isNaN(it.value);
    return `<div class="kpi"><div class="k-label">${esc(it.name)}</div>` +
      `<div class="k-val">${fmt(it)}${hasVal ? `<span class="k-unit">${unitOf(it.kind)}</span>` : ''}</div></div>`;
  }).join('');
  $('keyKpiGrid').innerHTML = groups.map(g => {
    const subs = [...new Set(g.items.map(it => it.sub).filter(Boolean))];
    const body = subs.length
      ? subs.map(sub => {
          const its = g.items.filter(it => it.sub === sub);
          return `<div class="key-kpi-sub"><div class="key-kpi-sub-title">${esc(sub)}</div>` +
            `<div class="kpi-grid key-kpi-grid" style="grid-template-columns:repeat(${its.length},minmax(120px,1fr))">${cardsHtml(its)}</div></div>`;
        }).join('')
      : `<div class="kpi-grid key-kpi-grid" style="grid-template-columns:repeat(${g.items.length},minmax(120px,1fr))">${cardsHtml(g.items)}</div>`;
    return `<div class="kpi-group"><div class="kpi-group-title">${esc(g.title)}</div>${body}</div>`;
  }).join('');
}

/* ============ 二、业务趋势 ============ */
let _trendResizeBound = false;
function _bindTrendResize() {
  if (_trendResizeBound) return;
  _trendResizeBound = true;
  const doResize = () => {
    const c = echarts.getInstanceByDom($('trendChart'));
    if (c) c.resize();
  };
  if (typeof ResizeObserver !== 'undefined') {
    new ResizeObserver(doResize).observe($('trendChart'));
  }
  window.addEventListener('resize', doResize);
}
function renderTrend(d) {
  const k = d.data.kpi;
  const order = ['当日期交','当日规保','当周期交','当周规保','当季期交','当季规保','当年期交','当年规保'];
  $('trendKpi').innerHTML = order.map(name =>
    `<div class="kpi"><div class="k-label">${name}</div><div class="k-val">${fmtMoney(k[name])}</div></div>`
  ).join('');
  const unitLabel = state.unit === 'wan' ? '万元' : '元';
  const div = state.unit === 'wan' ? 10000 : 1;
  const s = d.data.series;
  const chart = echarts.getInstanceByDom($('trendChart')) || echarts.init($('trendChart'));
  chart.setOption({
    tooltip: {trigger: 'axis', axisPointer: {type: 'shadow'},
      valueFormatter: v => Number(v).toLocaleString('zh-CN', {maximumFractionDigits: 2}) + ' ' + unitLabel},
    legend: {data: ['期交保费', '年化规保'], top: 0},
    grid: {left: 72, right: 24, top: 36, bottom: 48},
    xAxis: {type: 'category', data: s.map(x => x.period), axisLabel: {fontSize: 11}},
    yAxis: {type: 'value', name: unitLabel, nameTextStyle: {fontSize: 11},
      axisLabel: {formatter: v => v >= 10000 ? (v/10000).toFixed(0)+'万' : v}},
    dataZoom: [{type: 'inside'}, {type: 'slider', height: 16, bottom: 8}],
    series: [
      {name: '期交保费', type: 'bar', barMaxWidth: 28, data: s.map(x => +(x.qijiao / div).toFixed(2)), itemStyle: {color: '#b91c1c'}},
      {name: '年化规保', type: 'bar', barMaxWidth: 28, data: s.map(x => +(x.guibao / div).toFixed(2)), itemStyle: {color: '#e88a8a'}},
    ],
  }, true);
  _bindTrendResize();
  chart.resize();
  requestAnimationFrame(() => chart.resize());
}

/* ============ 三、业务达成情况 ============ */
function renderAchievement(d) {
  const pl = d.data.periodLabels || {};
  const head = [
    [th('机构',1,2), th('项目',1,2),
     th(pl.month || '当前年月',4), th(pl.quarter || '当前年季',4), th(pl.year || '当年',4)],
    Array(3).fill(['目标','达成','达成率','同比']).flat().map(x => th(x)),
  ];
  const rows = d.data.rows.map(r => {
    const p = (k) => {
      const x = r.periods[k];
      return cell(fmtMoney(x.target)) + cell(fmtMoney(x.achieved)) +
             cell(fmtRate(x.rate), x.rate === null ? 'na' : '') + cell(fmtYoY(x.yoy));
    };
    return `<tr class="${rowClass(r)}"><td>${esc(r.branch)}</td><td>${esc(r.project)}</td>` +
      p('month') + p('quarter') + p('year') + '</tr>';
  }).join('');
  $('achTable').innerHTML = buildTable(head, rows);
  $('achTip').textContent = d.data.targetConfigured
    ? `已配置 ${d.data.targetConfigured} 项目标 · 口径：${d.meta.metric.replace(/（.*）/, '')}`
    : '目标待配置，可在「目标配置」页按机构×项目录入（达成率不默认 0%）';
}

/* ============ 四、27年首季业务达成情况 ============ */
function renderOpening(d) {
  // 严格对齐 Excel 第16–17行：机构(A)、项目(B) + 3 个窗口各 4 列(C~N)，共 14 列
  const head = [
    [th('机构',1,2), th('项目',1,2), th('2027年首爆周',4), th('2027年首战阶段',4), th('2027年决战阶段',4)],
    Array(3).fill(['目标','达成','达成率','同比']).flat().map(x => th(x)),
  ];
  const wins = ['2027年首爆周','2027年首战阶段','2027年决战阶段'];
  const s = d.data.summary;
  const get = (w, br) => s.find(x => x.window === w && x.branch === br);
  const cells = (w, br) => {
    const x = get(w, br);
    if (!x) return Array(4).fill(cell('')).join('');
    return cell(fmtMoney(x.target)) + cell(fmtMoney(x.achieved)) +
      cell(fmtRate(x.rate), x.rate === null ? 'na' : '') + cell(fmtYoY(x.yoy));
  };
  const branches = ['广东','浙江','山东','北京'];
  let rows = branches.map(br =>
    `<tr class="subtotal"><td>${esc(br)}</td><td>合计</td>` +
    wins.map(w => cells(w, br)).join('') + '</tr>'
  ).join('');
  if (get(wins[0], '总计')) {
    rows += `<tr class="total-row"><td>总计</td><td>合计</td>` +
      wins.map(w => cells(w, '总计')).join('') + '</tr>';
  }
  $('openingTable').innerHTML = buildTable(head, rows);
  renderStages(d.data.stages, 'stageTable');
  renderPrerecord(d.data.prerecord);
}

function renderPrerecord(p) {
  const tableEl = $('prerecordTable'), conclEl = $('prerecordConclusion');
  if (!tableEl || !conclEl) return;
  if (!p || !p.rows || !p.rows.length) {
    tableEl.innerHTML = buildTable([[th('机构',1,2), th('项目',1,2), th('预录件数',1,2),
      th('预录保费',1,2), th('承保件数',1,2), th('承保期交保费',1,2),
      th('件数转化率',1,2), th('保费转化率',1,2)]], '');
    conclEl.innerHTML = '<div class="muted">暂无预录数据</div>';
    return;
  }
  const head = [[th('机构',1,2), th('项目',1,2), th('预录件数',1,2), th('预录保费',1,2),
                 th('承保件数',1,2), th('承保期交保费',1,2),
                 th('件数转化率',1,2), th('保费转化率',1,2)]];
  const cells = r => cell(r.preCount) + cell(fmtMoney(r.premium)) +
    cell(r.underCount) + cell(fmtMoney(r.underPremium)) +
    cell(fmtRate(r.countRate), r.countRate === null ? 'na' : '') +
    cell(fmtRate(r.premiumRate), r.premiumRate === null ? 'na' : '');
  let rows = p.rows.map(r =>
    `<tr><td>${esc(r.branch)}</td><td>${esc(r.project)}</td>${cells(r)}</tr>`
  ).join('');
  const totalCls = {'证券合计': 'grand-row', '广发证券小计': 'subtotal', '中信证券小计': 'subtotal'};
  rows += (p.totals || []).map(t =>
    `<tr class="${totalCls[t.label] || 'total-row'}"><td>${esc(t.label)}</td><td>合计</td>${cells(t)}</tr>`
  ).join('');
  tableEl.innerHTML = buildTable(head, rows);
  conclEl.innerHTML = '<div class="prerecord-conclusion-title">对比分析结论</div>' +
    '<ul>' + (p.conclusion || []).map(c => `<li>${esc(c)}</li>`).join('') + '</ul>';
}

function renderStages(stages, elId) {
  const head = [
    [th('阶段',1,2), th('子阶段',1,2), th('起止日期',1,2), th('目标',1,2), th('达成',1,2),
     th('达成率',1,2), th('同比',1,2), th('累计目标',1,2), th('累计达成',1,2), th('累计达成率',1,2)],
  ];
  const rows = stages.flatMap(st => [
    `<tr class="total-row"><td>${esc(st.stage)}</td><td>小计</td><td></td>` +
      cell(fmtMoney(st.target)) + cell(fmtMoney(st.achieved)) +
      cell(fmtRate(st.rate), st.rate === null ? 'na' : '') + cell('') +
      cell(fmtMoney(st.target)) + cell(fmtMoney(st.achieved)) +
      cell(fmtRate(st.rate), st.rate === null ? 'na' : '') + '</tr>',
    ...st.phases.map(p => `<tr><td>${esc(st.stage)}</td><td>${esc(p.phase)}</td><td>${esc(p.start)} ~ ${esc(p.end)}</td>` +
      cell(fmtMoney(p.target)) + cell(fmtMoney(p.achieved)) +
      cell(fmtRate(p.rate), p.rate === null ? 'na' : '') + cell(fmtYoY(p.yoy)) +
      cell(fmtMoney(p.cumTarget)) + cell(fmtMoney(p.cumAchieved)) +
      cell(fmtRate(p.cumRate), p.cumRate === null ? 'na' : '') + '</tr>')
  ]).join('');
  $(elId).innerHTML = buildTable(head, rows);
}

/* ============ 五、人员分析 ============ */
function renderHR(d) {
  const metrics = ['人力数','开单人力','开单率','开单率同比','人均产能','人均产能同比','开单人产'];
  const pl = d.data.periodLabels || {};
  const head = [
    [th('机构',1,2), th('项目',1,2),
     th(pl.month || '当前年月',7), th(pl.quarter || '当前年季',7), th(pl.year || '当年',7)],
    [...Array(3).fill(metrics).flat().map(x => th(x))],
  ];
  $('hrTip').textContent = '人力数：当前年月=当月月末在职人力，当前年季/当年=期间各月(月初+月末)/2的平均值；开单率/人均产能分母统一用月均在职人力=(月初+月末)/2，当季/当年=Σ各月开单人力(期交)/Σ各月平均在职人力';
  const rows = d.data.rows.map(r => {
    const p = (k) => {
      const x = r.periods[k];
      return cell(x.headcount === null ? '<span class="na">—</span>' : x.headcount) +
        cell(x.activeStaff) + cell(fmtRate(x.activeRate)) + cell(fmtPP(x.activeRateYoY)) +
        cell(fmtMoney(x.perCapita)) + cell(fmtYoY(x.perCapitaYoY)) +
        cell(fmtMoney(x.activePerCapita));
    };
    return `<tr class="${rowClass(r)}" title="${esc(r.note || '')}"><td>${esc(r.branch)}</td><td>${esc(r.project)}</td>` +
      p('month') + p('quarter') + p('year') + '</tr>';
  }).join('');
  $('hrTable').innerHTML = buildTable(head, rows);
}

/* ============ 六、网点分析 ============ */
function renderOutlet(d) {
  const metrics = ['活动网点','网点活动率','网点活动率同比','活动网点产能','网均产能','网均产能同比','百万网点数'];
  const pl = d.data.periodLabels || {};
  const head = [
    [th('机构',1,2), th('项目',1,2), th('网点数',1,2),
     th(pl.month || '当前年月',7), th(pl.quarter || '当前年季',7), th(pl.year || '当年',7)],
    [...Array(3).fill(metrics).flat().map(x => th(x))],
  ];
  $('outletTip').textContent = (d.data.outletConfigured
    ? `网点数已按「网点数配置」页口径（${d.data.outletConfigured} 项）`
    : '网点数默认取全量去重网点，可在「网点数配置」页按机构×项目修正') +
    '；当季/当年网点活动率=各月活动网点之和/各月网点数之和，当季/当年网均产能=期间期交之和/各月网点数之和；百万网点=期交保费≥100万元';
  const rows = d.data.rows.map(r => {
    const p = (k) => {
      const x = r.periods[k];
      return cell(x.activeOutlets) + cell(fmtRate(x.activeRate)) + cell(fmtPP(x.activeRateYoY)) +
        cell(fmtMoney(x.activeOutletProd)) + cell(fmtMoney(x.avgOutletProd)) +
        cell(fmtYoY(x.avgOutletProdYoY)) + cell(x.millionOutlets);
    };
    return `<tr class="${rowClass(r)}"><td>${esc(r.branch)}</td><td>${esc(r.project)}</td>` +
      cell(r.outletCount) + p('month') + p('quarter') + p('year') + '</tr>';
  }).join('');
  $('outletTable').innerHTML = buildTable(head, rows);
}

/* ============ 五、人员分析：趋势 + 荣誉榜 ============ */
const SECTION_PROJECTS = ['广州广发','东莞广发','广州中信','东莞中信','山东中信','浙江中信','北京中信','北京银河'];

function fillSectionSelects(prefix, m) {
  const months = m.months || [];
  const opts = months.map(x => `<option value="${esc(x)}">${esc(x)}</option>`).join('');
  const y = new Date().getFullYear();
  const inYear = months.filter(x => x.startsWith(`${y}-`));
  const from = inYear[0] || months[0] || '';
  const to = inYear[inYear.length - 1] || months[months.length - 1] || '';
  [`${prefix}MonthFrom`, `${prefix}MonthTo`].forEach(id => {
    const el = $(id);
    if (!el) return;
    el.innerHTML = opts;
    el.value = id === `${prefix}MonthFrom` ? from : to;
  });
  const fill = (id, values, label) => {
    const el = $(id);
    if (!el) return;
    const cur = el.value;
    el.innerHTML = `<option value="">${label}</option>` +
      values.map(v => `<option value="${esc(v)}">${esc(v)}</option>`).join('');
    el.value = cur;
  };
  fill(`${prefix}Branch`, m.branches || [], '所有机构');
  fill(`${prefix}Project`, SECTION_PROJECTS, '所有项目');
  fill(`${prefix}Broker`, m.brokers || [], '所有证券公司');
}
function fillHrSelects(m) { fillSectionSelects('hr', m); }
function fillOutletSelects(m) { fillSectionSelects('outlet', m); }

function sectionRange(prefix) {
  let a = getVal(`${prefix}MonthFrom`), b = getVal(`${prefix}MonthTo`);
  if (a && b && a > b) [a, b] = [b, a];
  return {from: a, to: b};
}
function hrRange() { return sectionRange('hr'); }
function outletRange() { return sectionRange('outlet'); }

async function loadHrSections() {
  const {from, to} = hrRange();
  const asOf = getVal('fAsOf') || state.meta?.asOf || '';
  const f = {
    as_of: asOf, date_from: from, date_to: to,
    branch: getVal('hrBranch'), project: getVal('hrProject'),
    broker: getVal('hrBroker'),
  };
  $('hrRangeHint').textContent = from && to ? `${from} ~ ${to}` : '—';
  try {
    const [trend, honor] = await Promise.all([
      api('/api/hr-trend?' + qsOf(f)),
      api('/api/hr-honor?' + qsOf({as_of: asOf})),
    ]);
    state.hrTrend = trend;
    state.hrHonor = honor;
    renderHrTrend(trend);
    renderHrHonor(honor);
  } catch (e) { alert('人员分析加载失败：' + e.message); }
}

function _avgMarkLine(value, text, color, pos) {
  if (value === null || value === undefined) return undefined;
  return {
    silent: true, symbol: 'none', animation: false,
    lineStyle: {type: 'dashed', width: 1.5, color, opacity: .85},
    label: {show: true, position: pos, distance: 3, formatter: text,
      color, fontSize: 11, fontWeight: 600,
      backgroundColor: 'rgba(255,255,255,.88)', padding: [2, 5], borderRadius: 3},
    data: [{yAxis: value}],
  };
}

let _hrChartResizeBound = false;
function renderHrTrend(d) {
  const el = $('hrTrendChart');
  if (!el) return;
  const data = (d && d.data) || {};
  const months = data.months || [];
  const avg = data.avg || {};
  const avgRate = avg.activeRate, avgProd = avg.perCapita;
  const avgHtml =
    (avgRate === null || avgRate === undefined ? '' : `<br/>均值 · 人员开单率：${(avgRate * 100).toFixed(2)}%`) +
    (avgProd === null || avgProd === undefined ? '' : `<br/>均值 · 人均产能：${fmtChartMoney(avgProd)}`);
  const unitLabel = state.unit === 'wan' ? '万元' : '元';
  const div = state.unit === 'wan' ? 10000 : 1;
  const chart = echarts.getInstanceByDom(el) || echarts.init(el);
  chart.setOption({
    tooltip: {trigger: 'axis', axisPointer: {type: 'line'},
      formatter: ps => {
        const m = months[ps[0].dataIndex] || {};
        return `${esc(m.month)}<br/>人员开单率：${m.activeRate === null ? '—' : (m.activeRate * 100).toFixed(2) + '%'}` +
          `<br/>人均产能：${m.perCapita === null || m.perCapita === undefined ? '—' : fmtChartMoney(m.perCapita)}` +
          `<br/>开单人力：${m.activeStaff ?? '—'} / 月均在职人力：${m.headcount ?? '—'}` +
          `<br/>月末在职人力：${m.monthEndHc ?? '—'}` + avgHtml;
      }},
    legend: {data: ['人员开单率', '人均产能'], top: 0},
    grid: {left: 64, right: 76, top: 46, bottom: 48},
    xAxis: {type: 'category', data: months.map(x => x.month), axisLabel: {fontSize: 11}},
    yAxis: [
      {type: 'value', name: '人员开单率', min: 0, nameTextStyle: {fontSize: 11},
       axisLabel: {formatter: v => v.toFixed(0) + '%'}},
      {type: 'value', name: `人均产能（${unitLabel}）`, min: 0, nameTextStyle: {fontSize: 11},
       axisLabel: {formatter: v => v >= 10000 ? (v / 10000).toFixed(0) + '万' : v}},
    ],
    dataZoom: [{type: 'inside'}, {type: 'slider', height: 16, bottom: 8}],
    series: [
      {name: '人员开单率', type: 'line', smooth: true, symbolSize: 6, yAxisIndex: 0,
       data: months.map(x => x.activeRate === null ? null : +(x.activeRate * 100).toFixed(2)),
       itemStyle: {color: '#b91c1c'}, lineStyle: {width: 2.5},
       markLine: avgRate === null || avgRate === undefined ? undefined :
         _avgMarkLine(+(avgRate * 100).toFixed(2), `均值 ${(avgRate * 100).toFixed(2)}%`, '#b91c1c', 'insideEndTop'),
       label: {show: true, position: 'top', distance: 5, fontSize: 10, color: '#b91c1c',
               formatter: p => p.value === null || p.value === undefined ? '' : Number(p.value).toFixed(1) + '%'}},
      {name: '人均产能', type: 'line', smooth: true, symbolSize: 6, yAxisIndex: 1,
       data: months.map(x => x.perCapita === null ? null : +(x.perCapita / div).toFixed(2)),
       itemStyle: {color: '#c4901e'}, lineStyle: {width: 2.5},
       markLine: avgProd === null || avgProd === undefined ? undefined :
         _avgMarkLine(+(avgProd / div).toFixed(2), `均值 ${fmtChartMoney(avgProd)}`, '#c4901e', 'insideEndBottom'),
       label: {show: true, position: 'bottom', distance: 5, fontSize: 10, color: '#a47618',
               formatter: p => p.value === null || p.value === undefined ? '' : Number(p.value).toLocaleString('zh-CN', {maximumFractionDigits: state.unit === 'wan' ? 1 : 0})}},
    ],
  }, true);
  if (!_hrChartResizeBound) {
    _hrChartResizeBound = true;
    const doResize = () => {
      const c = echarts.getInstanceByDom(el);
      if (c) c.resize();
    };
    if (typeof ResizeObserver !== 'undefined') new ResizeObserver(doResize).observe(el);
    window.addEventListener('resize', doResize);
  }
  chart.resize();
  requestAnimationFrame(() => chart.resize());
}

function staffHonorTableHtml(items) {
  if (!items || !items.length) {
    return '<div class="top5-empty">当期暂无人员期交保费数据</div>';
  }
  const rows = items.map(it =>
    `<tr class="${it.rank <= 3 ? 'top3' : ''}">` +
    `<td class="honor-rank">${it.rank <= 3 ? medalSvg(it.rank, true) : `<span class="rank-num">${it.rank}</span>`}</td>` +
    `<td class="honor-branch">${esc(it.branch)}</td>` +
    `<td class="honor-project">${esc(it.project)}</td>` +
    `<td class="honor-name">${esc(it.staff_name)} <span class="muted">${esc(it.staff_id)}</span></td>` +
    `<td class="honor-tenure">${esc(it.tenure || '—')}</td>` +
    cell(fmtMoney(it.qijiao), 'honor-money') + '</tr>'
  ).join('');
  return '<table class="honor-table"><thead><tr><th>名次</th><th>所属机构</th><th>所属项目</th><th>人员（工号）</th><th>司龄</th><th>期交保费</th></tr></thead><tbody>' +
    rows + '</tbody></table>';
}

function renderHrHonor(d) {
  const data = (d && d.data) || {};
  $('hrHonorSub').textContent = '';
  $('hrHonorTable').innerHTML =
    '<div class="honor-grid">' +
      `<div class="honor-col"><h4 class="honor-col-title">当月${data.month ? `（${esc(data.month)}）` : ''}</h4>` +
        staffHonorTableHtml(data.monthItems || data.items || []) + '</div>' +
      `<div class="honor-col"><h4 class="honor-col-title">当年${data.year ? `（${esc(data.year)}年）` : ''}</h4>` +
        staffHonorTableHtml(data.yearItems || []) + '</div>' +
    '</div>';
}

/* ============ 六、网点分析：趋势 + 荣誉榜 ============ */
async function loadOutletSections() {
  const {from, to} = outletRange();
  const asOf = getVal('fAsOf') || state.meta?.asOf || '';
  const f = {
    as_of: asOf, date_from: from, date_to: to,
    branch: getVal('outletBranch'), project: getVal('outletProject'),
    broker: getVal('outletBroker'),
  };
  $('outletRangeHint').textContent = from && to ? `${from} ~ ${to}` : '—';
  try {
    const [trend, honor] = await Promise.all([
      api('/api/outlet-trend?' + qsOf(f)),
      api('/api/outlet-honor?' + qsOf({as_of: asOf})),
    ]);
    state.outletTrend = trend;
    state.outletHonor = honor;
    renderOutletTrend(trend);
    renderOutletHonor(honor);
  } catch (e) { alert('网点分析加载失败：' + e.message); }
}

let _outletChartResizeBound = false;
function renderOutletTrend(d) {
  const el = $('outletTrendChart');
  if (!el) return;
  const data = (d && d.data) || {};
  const months = data.months || [];
  const avg = data.avg || {};
  const avgRate = avg.activeRate, avgProd = avg.avgOutletProd;
  const avgHtml =
    (avgRate === null || avgRate === undefined ? '' : `<br/>均值 · 网点活动率：${(avgRate * 100).toFixed(2)}%`) +
    (avgProd === null || avgProd === undefined ? '' : `<br/>均值 · 网均产能：${fmtChartMoney(avgProd)}`);
  const unitLabel = state.unit === 'wan' ? '万元' : '元';
  const div = state.unit === 'wan' ? 10000 : 1;
  const chart = echarts.getInstanceByDom(el) || echarts.init(el);
  chart.setOption({
    tooltip: {trigger: 'axis', axisPointer: {type: 'line'},
      formatter: ps => {
        const m = months[ps[0].dataIndex] || {};
        return `${esc(m.month)}<br/>网点活动率：${m.activeRate === null ? '—' : (m.activeRate * 100).toFixed(2) + '%'}` +
          `<br/>网均产能：${m.avgOutletProd === null || m.avgOutletProd === undefined ? '—' : fmtChartMoney(m.avgOutletProd)}` +
          `<br/>活动网点：${m.activeOutlets ?? '—'} / ${data.outletCount ?? '—'}` + avgHtml;
      }},
    legend: {data: ['网点活动率', '网均产能'], top: 0},
    grid: {left: 64, right: 76, top: 46, bottom: 48},
    xAxis: {type: 'category', data: months.map(x => x.month), axisLabel: {fontSize: 11}},
    yAxis: [
      {type: 'value', name: '网点活动率', min: 0, nameTextStyle: {fontSize: 11},
       axisLabel: {formatter: v => v.toFixed(0) + '%'}},
      {type: 'value', name: `网均产能（${unitLabel}）`, min: 0, nameTextStyle: {fontSize: 11},
       axisLabel: {formatter: v => v >= 10000 ? (v / 10000).toFixed(0) + '万' : v}},
    ],
    dataZoom: [{type: 'inside'}, {type: 'slider', height: 16, bottom: 8}],
    series: [
      {name: '网点活动率', type: 'line', smooth: true, symbolSize: 6, yAxisIndex: 0,
       data: months.map(x => x.activeRate === null ? null : +(x.activeRate * 100).toFixed(2)),
       itemStyle: {color: '#b91c1c'}, lineStyle: {width: 2.5},
       markLine: avgRate === null || avgRate === undefined ? undefined :
         _avgMarkLine(+(avgRate * 100).toFixed(2), `均值 ${(avgRate * 100).toFixed(2)}%`, '#b91c1c', 'insideEndTop'),
       label: {show: true, position: 'top', distance: 5, fontSize: 10, color: '#b91c1c',
               formatter: p => p.value === null || p.value === undefined ? '' : Number(p.value).toFixed(1) + '%'}},
      {name: '网均产能', type: 'line', smooth: true, symbolSize: 6, yAxisIndex: 1,
       data: months.map(x => x.avgOutletProd === null ? null : +(x.avgOutletProd / div).toFixed(2)),
       itemStyle: {color: '#c4901e'}, lineStyle: {width: 2.5},
       markLine: avgProd === null || avgProd === undefined ? undefined :
         _avgMarkLine(+(avgProd / div).toFixed(2), `均值 ${fmtChartMoney(avgProd)}`, '#c4901e', 'insideEndBottom'),
       label: {show: true, position: 'bottom', distance: 5, fontSize: 10, color: '#a47618',
               formatter: p => p.value === null || p.value === undefined ? '' : Number(p.value).toLocaleString('zh-CN', {maximumFractionDigits: state.unit === 'wan' ? 1 : 0})}},
    ],
  }, true);
  if (!_outletChartResizeBound) {
    _outletChartResizeBound = true;
    const doResize = () => {
      const c = echarts.getInstanceByDom(el);
      if (c) c.resize();
    };
    if (typeof ResizeObserver !== 'undefined') new ResizeObserver(doResize).observe(el);
    window.addEventListener('resize', doResize);
  }
  chart.resize();
  requestAnimationFrame(() => chart.resize());
}

function honorTableHtml(items) {
  if (!items || !items.length) {
    return '<div class="top5-empty">当期暂无营业网点期交保费数据</div>';
  }
  const rows = items.map(it =>
    `<tr class="${it.rank <= 3 ? 'top3' : ''}">` +
    `<td class="honor-rank">${it.rank <= 3 ? medalSvg(it.rank, true) : `<span class="rank-num">${it.rank}</span>`}</td>` +
    `<td class="honor-branch">${esc(it.branch)}</td>` +
    `<td class="honor-project">${esc(it.project)}</td>` +
    `<td class="honor-name">${esc(it.outlet)}</td>` +
    cell(fmtMoney(it.qijiao), 'honor-money') + '</tr>'
  ).join('');
  return '<table class="honor-table"><thead><tr><th>名次</th><th>所属机构</th><th>所属项目</th><th>券商营业部名称</th><th>期交保费</th></tr></thead><tbody>' +
    rows + '</tbody></table>';
}

function renderOutletHonor(d) {
  const data = (d && d.data) || {};
  $('honorSub').textContent = '';
  $('honorTable').innerHTML =
    '<div class="honor-grid">' +
      `<div class="honor-col"><h4 class="honor-col-title">当月${data.month ? `（${esc(data.month)}）` : ''}</h4>` +
        honorTableHtml(data.monthItems || data.items || []) + '</div>' +
      `<div class="honor-col"><h4 class="honor-col-title">当年${data.year ? `（${esc(data.year)}年）` : ''}</h4>` +
        honorTableHtml(data.yearItems || []) + '</div>' +
    '</div>';
}

/* ============ 七、产品分析 ============ */
function renderProduct(d) {
  const valBuckets = d.data.valueBuckets || ['趸交','3年','5年','6年','10年','15年及以上'];
  const allBuckets = d.data.allBuckets || valBuckets;
  const head = [
    [th('机构',1,2), th('项目',1,2), th('资源型',3), th('价值型',valBuckets.length),
     th('产品合计',allBuckets.length + 1)],
    [th('趸交'), th('3年'), th('全品计'), ...valBuckets.map(x => th(x)),
     ...allBuckets.map(x => th(x)), th('全品计')],
  ];
  const rows = d.data.rows.map(r =>
    `<tr class="${rowClass(r)}"><td>${esc(r.branch)}</td><td>${esc(r.project)}</td>` +
      cell(fmtMoney(r.resource['趸交'])) + cell(fmtMoney(r.resource['3年'])) + cell(fmtMoney(r.resourceTotal)) +
      valBuckets.map(k => cell(fmtMoney(r.value[k]))).join('') +
      allBuckets.map(k => cell(fmtRate(r.total?.share?.[k]))).join('') +
      cell(fmtRate(r.total?.total ? 1 : null)) + '</tr>'
  ).join('');
  $('productTable').innerHTML = buildTable(head, rows);
}

/* ============ 七、产品分析：统一区间 + 表格/饼图/前五 ============ */
const PIE_COLORS = ['#b91c1c','#e8c36a','#c0392b','#d9aa4e','#e88a8a','#f2d089',
  '#8a1c1c','#c98a3c','#a63737','#e0b462','#7c0f14','#d46b6b','#bf953f','#dc6f6f'];

function fillProductMonthSelects(months) {
  const opts = months.map(m => `<option value="${esc(m)}">${esc(m)}</option>`).join('');
  const now = new Date();
  const curMonth = `${now.getFullYear()}-${String(now.getMonth() + 1).padStart(2, '0')}`;
  const cur = months.includes(curMonth) ? curMonth : (months[months.length - 1] || '');
  ['productMonthFrom', 'productMonthTo'].forEach(id => {
    const el = $(id);
    if (!el) return;
    el.innerHTML = opts;
    el.value = cur;
  });
}

function productRange() {
  let a = getVal('productMonthFrom'), b = getVal('productMonthTo');
  if (a && b && a > b) [a, b] = [b, a];
  return {from: a, to: b};
}

async function loadProductSections() {
  const {from, to} = productRange();
  const qs = new URLSearchParams();
  if (from) qs.set('date_from', from);
  if (to) qs.set('date_to', to);
  $('productRangeHint').textContent = from && to ? `${from} ~ ${to}` : '—';
  try {
    const [prod, charts] = await Promise.all([
      api('/api/product?' + qs.toString()),
      api('/api/product-charts?' + qs.toString()),
    ]);
    state.productData = prod;
    state.payChartData = charts.data.payTerm;
    state.topChartData = charts.data.productShare;
    renderProduct(state.productData);
    renderPayTermCharts(state.payChartData);
    renderTopProducts(state.topChartData);
  } catch (e) { alert('产品分析加载失败：' + e.message); }
}

function fmtChartMoney(yuan) {
  const v = state.unit === 'wan' ? yuan / 10000 : yuan;
  return v.toLocaleString('zh-CN', {minimumFractionDigits: 2, maximumFractionDigits: 2}) +
    (state.unit === 'wan' ? ' 万元' : ' 元');
}

function bindPieResize(elId) {
  const el = $(elId);
  if (!el || el._resizeBound) return;
  el._resizeBound = true;
  const doResize = () => {
    const c = echarts.getInstanceByDom(el);
    if (c) c.resize();
  };
  if (typeof ResizeObserver !== 'undefined') new ResizeObserver(doResize).observe(el);
  window.addEventListener('resize', doResize);
}

function renderPie(elId, items, total, labelMode) {
  const el = $(elId);
  if (!el) return;
  const div = state.unit === 'wan' ? 10000 : 1;
  const data = (items || []).map(x => ({
    name: x.name, value: +(x.value / div).toFixed(2), share: x.share, raw: x.value,
  }));
  const hasData = data.length > 0 && total > 0;
  const isProduct = labelMode === 'product';
  const chart = echarts.getInstanceByDom(el) || echarts.init(el);
  chart.setOption({
    color: PIE_COLORS,
    tooltip: {
      trigger: 'item',
      formatter: p => `${esc(p.name)}<br/>规模保费：${fmtChartMoney(p.data.raw)}<br/>占比：${p.data.share === null ? '—' : (p.data.share * 100).toFixed(2) + '%'}`,
    },
    title: hasData ? {show: false} : {
      text: '所选年月暂无正数数据', left: 'center', top: 'middle',
      textStyle: {color: '#8a6a6a', fontSize: 13, fontWeight: 'normal'},
    },
    series: [{
      type: 'pie',
      radius: isProduct ? ['30%', '56%'] : ['38%', '68%'],
      center: isProduct ? ['38%', '52%'] : ['50%', '52%'],
      avoidLabelOverlap: true,
      itemStyle: {borderColor: '#fff', borderWidth: 1.5},
      label: {
        show: true, fontSize: isProduct ? 10.5 : 11, color: '#3a1f1f',
        formatter: p => isProduct
          ? `${p.name} ${p.percent.toFixed(1)}%`
          : (p.percent >= 2 ? `${p.name} ${p.percent.toFixed(1)}%` : ''),
      },
      labelLayout: isProduct ? {hideOverlap: true} : undefined,
      labelLine: {show: true, length: isProduct ? 6 : 7, length2: isProduct ? 8 : 9},
      data,
    }],
  }, true);
  bindPieResize(elId);
  chart.resize();
}

function renderPayTermCharts(d) {
  if (!d) return;
  renderPie('piePayResource', d.resource.items, d.resource.total, 'term');
  renderPie('piePayValue', d.value.items, d.value.total, 'term');
  renderPie('piePayAll', d.all.items, d.all.total, 'term');
}

function medalSvg(rank, large = false) {
  const cfg = {1: ['#f9dc85', '#c48f1d', '1'], 2: ['#e2e6eb', '#8d97a3', '2'],
               3: ['#e8b487', '#a15f2c', '3']}[rank];
  return `<svg class="medal" width="${large ? 20 : 16}" height="${large ? 22 : 18}" viewBox="0 0 16 18" aria-hidden="true">` +
    `<path d="M4 0 L7 7 L5 8 L2 1 Z" fill="${cfg[1]}" opacity=".85"/>` +
    `<path d="M12 0 L9 7 L11 8 L14 1 Z" fill="${cfg[1]}" opacity=".85"/>` +
    `<circle cx="8" cy="12" r="5.6" fill="${cfg[0]}" stroke="${cfg[1]}" stroke-width="1"/>` +
    `<text x="8" y="14.5" text-anchor="middle" font-size="7" font-weight="700" fill="#5b3208">${cfg[2]}</text></svg>`;
}

function renderTopProducts(d) {
  renderPie('pieProductShare', (d && d.items) || [], (d && d.total) || 0, 'product');
  const items = (d && d.top5) || [];
  if (!items.length) {
    $('top5Table').innerHTML = '<div class="top5-empty">所选年月暂无正数规模保费数据</div>';
    return;
  }
  const rows = items.map((it, i) =>
    `<tr><td class="top5-name">${i < 3 ? medalSvg(i + 1) : `<span class="rank-num">${i + 1}</span>`}${esc(it.name)}</td>` +
    cell(fmtMoney(it.value)) + cell(fmtRate(it.share)) + '</tr>'
  ).join('');
  $('top5Table').innerHTML = '<table class="top5-table"><thead><tr><th>产品名称</th><th>规模保费</th><th>规模保费占比</th></tr></thead><tbody>' +
    rows + '</tbody></table>';
}

/* ============ 费用概况（独立视图） ============ */
function fmtCnDate(iso) {
  if (!iso) return '';
  const m = String(iso).match(/^(\d{4})-(\d{1,2})-(\d{1,2})/);
  return m ? `${Number(m[1])}年${Number(m[2])}月${Number(m[3])}日` : String(iso);
}
function renderExpenseMonthTrend(monthly) {
  const el = $('expenseMonthChart');
  if (!el) return;
  const rows = monthly || [];
  if (!rows.length) {
    el.innerHTML = '<div class="expense-hero-empty">当年暂无费用数据</div>';
    return;
  }
  const unit = state.unit === 'wan' ? '万元' : '元';
  const div = state.unit === 'wan' ? 10000 : 1;
  const chart = echarts.getInstanceByDom(el) || echarts.init(el);
  chart.setOption({
    animationDuration: 300,
    tooltip: {trigger: 'axis', axisPointer: {type: 'shadow'},
      valueFormatter: v => Number(v).toLocaleString('zh-CN', {maximumFractionDigits: 2}) + ' ' + unit},
    legend: {data: ['当月费用', '累计费用'], right: 0, top: 0, itemWidth: 10, itemHeight: 8,
      textStyle: {fontSize: 11}},
    grid: {left: 58, right: 12, top: 28, bottom: 22},
    xAxis: {type: 'category', data: rows.map(r => r.month), axisLabel: {fontSize: 11},
      axisTick: {show: false}},
    yAxis: {type: 'value', name: unit, nameTextStyle: {fontSize: 10},
      axisLabel: {fontSize: 10, formatter: v => v >= 10000 ? (v / 10000).toFixed(0) + '万' : v},
      splitLine: {lineStyle: {color: '#f3e2e2'}}},
    series: [
      {name: '当月费用', type: 'bar', barMaxWidth: 26,
       data: rows.map(r => +(r.fee / div).toFixed(2)),
       itemStyle: {color: '#b91c1c', borderRadius: [3, 3, 0, 0]}},
      {name: '累计费用', type: 'line', smooth: true, symbolSize: 6,
       data: rows.map(r => +(r.cumFee / div).toFixed(2)),
       lineStyle: {color: '#c8922f', width: 2}, itemStyle: {color: '#c8922f'}},
    ],
  }, true);
  if (typeof ResizeObserver !== 'undefined' && !el.__ro) {
    el.__ro = new ResizeObserver(() => chart.resize());
    el.__ro.observe(el);
  }
  chart.resize();
}
function renderExpenseHero(s) {
  const oldChart = $('expenseMonthChart');
  if (oldChart && oldChart.__ro) oldChart.__ro.disconnect();
  const unit = state.unit === 'wan' ? '万元' : '元';
  const asOfTip = s.asOf ? `（截至${esc(fmtCnDate(s.asOf))}）` : '';
  const monthCn = s.month
    ? `${Number(String(s.month).slice(0, 4))}年${Number(String(s.month).slice(5, 7))}月`
    : '';
  const cards = [
    {title: `当月总公司费用${asOfTip}`,
     total: s.curHqTotal, sal: s.curHqSalary, svc: s.curHqService,
     sub: `${monthCn ? `${monthCn} · ` : ''}薪酬激励 ${fmtMoney(s.curHqSalary)} + 客服培训 ${fmtMoney(s.curHqService)} ${unit}`},
    {title: `当年总公司累计费用${asOfTip}`,
     total: s.yearHqTotal, sal: s.yearHqSalary, svc: s.yearHqService,
     sub: `按自然月结余费用之和 · 薪酬激励 ${fmtMoney(s.yearHqSalary)} + 客服培训 ${fmtMoney(s.yearHqService)} ${unit}`,
     chart: true},
  ];
  $('expenseHero').innerHTML = cards.map(c =>
    `<div class="expense-hero"><div class="expense-hero-title">${c.title}</div>` +
    `<div class="expense-hero-val">${fmtMoney(c.total)}<span class="expense-hero-unit">${unit}</span></div>` +
    `<div class="expense-hero-sub">${c.sub}</div>` +
    (c.chart ? '<div class="expense-hero-chart" id="expenseMonthChart"></div>' : '') +
    '</div>'
  ).join('');
  if (s.monthly) renderExpenseMonthTrend(s.monthly);
  else {
    const el = $('expenseMonthChart');
    if (el) el.innerHTML = '<div class="expense-hero-empty">当年暂无费用数据</div>';
  }
}

function renderExpense(d) {
  const data = (d && d.data) || {};
  renderExpenseHero(data.summary || {});
  const all = data.rows || [];
  const payModes = data.payModes || [];
  const sel = $('expPayMode');
  if (sel) {
    const cur = sel.value;
    sel.innerHTML = '<option value="">全部缴费方式</option>' +
      payModes.map(m => `<option value="${esc(m)}">${esc(m)}</option>`).join('');
    sel.value = payModes.includes(cur) ? cur : '';
  }
  const kw = ($('expSearch')?.value || '').trim().toLowerCase();
  const mode = $('expPayMode')?.value || '';
  const rows = all.filter(r =>
    (!mode || r.pay_mode === mode) &&
    (!kw || (r.product_name || '').toLowerCase().includes(kw) ||
     (r.product_code || '').toLowerCase().includes(kw))
  );
  const head = [
    [th('产品名称',1,2), th('产品代码',1,2), th('缴费方式',1,2), th('总费用率',1,2),
     th('固定费用率',1,2), th('变动费用率',3), th('下发费用率',5), th('结余费用率',3),
     th('当前年月总公司结余费用（万元）',2), th('年总公司结余费用（万元）',2)],
    ['手续费率','薪酬激励','客服培训',
     '起始时间','终止时间','手续费率','薪酬激励','客服培训',
     '手续费率','薪酬激励','客服培训',
     '薪酬激励','客服培训','薪酬激励','客服培训'].map(x => th(x)),
  ];
  const fmtPct = v => cell(typeof v === 'number' ? (v * 100).toFixed(2) + '%' : '');
  const fmtTxt = v => cell(esc(v ?? ''));
  const body = rows.map(r =>
    `<tr><td>${esc(r.product_name)}</td><td>${esc(r.product_code)}</td>` +
    cell(esc(r.pay_mode)) +
    [r.total_rate, r.fixed_rate, r.var_fee_rate, r.var_salary_rate,
     r.var_service_rate].map(fmtPct).join('') +
    [r.issue_start, r.issue_end].map(fmtTxt).join('') +
    [r.issue_fee_rate, r.issue_salary_rate, r.issue_service_rate,
     r.surplus_fee_rate, r.surplus_salary_rate, r.surplus_service_rate].map(fmtPct).join('') +
    [r.cur_hq_surplus_salary, r.cur_hq_surplus_service,
     r.year_hq_surplus_salary, r.year_hq_surplus_service].map(v => cell(fmtMoney(v))).join('') +
    '</tr>'
  ).join('');
  const emptyMsg = all.length
    ? '当前筛选条件下无匹配数据'
    : '费用数据待导入：请在「数据导入」页按「费用台账导入模版」上传，或放入 excel/ 目录后本地导入。';
  $('expenseTable').innerHTML = buildTable(head, body ||
    `<tr><td colspan="20" class="empty">${emptyMsg}</td></tr>`);
  if ($('expenseCount')) $('expenseCount').textContent =
    `共 ${all.length} 条产品×缴期记录${rows.length !== all.length ? `，当前显示 ${rows.length} 条` : ''}`;
  if ($('expenseNotes')) $('expenseNotes').innerHTML = (data.notes || [])
    .map(x => `<div>${esc(x)}</div>`).join('');
}

/* ============ 八、市场份额 ============ */
const MS_COLORS = {
  '太平': '#b91c1c', '信诚': '#c4901e', '中意': '#2563eb', '中宏': '#0d9488',
  '泰康': '#7c3aed', '同方': '#ea580c', '友邦': '#475569', '太保': '#db2777',
};
const MS_PALETTE = ['#b91c1c','#c4901e','#2563eb','#0d9488','#7c3aed','#ea580c','#475569','#db2777'];

function _msChart(id) {
  const el = $(id);
  if (!el) return null;
  const chart = echarts.getInstanceByDom(el) || echarts.init(el);
  if (!el._msResizeBound) {
    el._msResizeBound = true;
    const doResize = () => { const c = echarts.getInstanceByDom(el); if (c) c.resize(); };
    if (typeof ResizeObserver !== 'undefined') new ResizeObserver(doResize).observe(el);
    window.addEventListener('resize', doResize);
  }
  chart.resize();
  requestAnimationFrame(() => chart.resize());
  return chart;
}

async function loadMarketShare() {
  try {
    const q = new URLSearchParams();
    const f = getVal('msFrom'), t = getVal('msTo');
    if (f) q.set('date_from', f);
    if (t) q.set('date_to', t);
    state.marketShare = await api('/api/market-share' + (q.toString() ? '?' + q : ''));
    renderMarketShare(state.marketShare);
  } catch (e) {
    $('msRangeHint').textContent = '加载失败：' + e.message;
  }
}

function renderMarketShare(resp) {
  const d = (resp && resp.data) || {};
  const bounds = d.dateBounds || {}, range = d.range || {};
  ['msFrom', 'msTo'].forEach(id => {
    const el = $(id);
    if (!el) return;
    if (bounds.min) el.min = bounds.min;
    if (bounds.max) el.max = bounds.max;
  });
  if (range.default) {
    $('msFrom').value = '';
    $('msTo').value = '';
  } else {
    if (!getVal('msFrom') && range.from) $('msFrom').value = range.from;
    if (!getVal('msTo') && range.to) $('msTo').value = range.to;
  }
  const b = bounds.min && bounds.max ? `${bounds.min} ~ ${bounds.max}` : '暂无数据';
  $('msRangeHint').textContent = `当前：${range.from || '—'} ~ ${range.to || '—'}${range.default ? '（默认当年最新）' : ''}｜数据覆盖：${b}`;
  const ch = $('msChannel');
  const channels = d.channels || [];
  if (ch) {
    const cur = ch.value;
    ch.innerHTML = channels.map(c => `<option value="${esc(c)}">${esc(c)}</option>`).join('');
    ch.value = channels.includes(cur) ? cur : (channels[0] || '');
  }
  renderMsHero(d);
  renderMsOurTable(d);
  renderMsOurChart(d);
  renderMsPeerChart(d);
  renderMsPeerTable(d);
}

function renderMsHero(d) {
  const el = $('msHero');
  if (!el) return;
  const l = d.latest;
  if (!l) { el.innerHTML = '<div class="market-hero-empty">所选区间暂无我司市占数据</div>'; return; }
  const card = (title, share, rank, own, ind, color) => `
    <div class="market-hero" style="--ms-accent:${color}">
      <div class="market-hero-title">${title}<span class="market-hero-date">（截至${fmtCnDate(l.stat_date)}）</span></div>
      <div class="market-hero-val">${fmtRate(share)}</div>
      <div class="market-hero-sub">排名 ${esc(rank || '—')}　·　我司 ${Number(own ?? 0).toLocaleString('zh-CN', {maximumFractionDigits: 2})} 万 / 行业 ${ind === null || ind === undefined ? '—' : Number(ind).toLocaleString('zh-CN', {maximumFractionDigits: 2})} 万</div>
    </div>`;
  el.innerHTML =
    card('我司期交市占', l.qijiao_share, l.qijiao_rank, l.qijiao_wan, l.industry_qijiao_wan, '#b91c1c') +
    card('我司总保费市占', l.total_share, l.total_rank, l.total_wan, l.industry_total_wan, '#c4901e');
}

function renderMsOurTable(d) {
  const rows = d.ourShare || [];
  const head = [[th('统计日期'), th('我司期交（万）'), th('行业总期交（万）'), th('期交排名'), th('期交市占'),
                 th('我司总保费（万）'), th('行业总保费（万）'), th('总保费排名'), th('总保费市占')]];
  const body = rows.map(r => `<tr class="${r.stat_date === d.latest?.stat_date ? 'grand-row' : ''}">
    <td>${esc(r.stat_date)}</td>
    ${cell(r.qijiao_wan === null || r.qijiao_wan === undefined ? '—' : Number(r.qijiao_wan).toLocaleString('zh-CN', {minimumFractionDigits: 2, maximumFractionDigits: 2}))}
    ${cell(r.industry_qijiao_wan === null || r.industry_qijiao_wan === undefined ? '—' : Number(r.industry_qijiao_wan).toLocaleString('zh-CN', {minimumFractionDigits: 2, maximumFractionDigits: 2}))}
    ${cell(esc(r.qijiao_rank || '—'))}
    ${cell(fmtRate(r.qijiao_share))}
    ${cell(r.total_wan === null || r.total_wan === undefined ? '—' : Number(r.total_wan).toLocaleString('zh-CN', {minimumFractionDigits: 2, maximumFractionDigits: 2}))}
    ${cell(r.industry_total_wan === null || r.industry_total_wan === undefined ? '—' : Number(r.industry_total_wan).toLocaleString('zh-CN', {minimumFractionDigits: 2, maximumFractionDigits: 2}))}
    ${cell(esc(r.total_rank || '—'))}
    ${cell(fmtRate(r.total_share))}
  </tr>`).join('');
  $('msOurTable').innerHTML = buildTable(head, body);
}

function renderMsOurChart(d) {
  const chart = _msChart('msOurChart');
  if (!chart) return;
  const rows = d.ourShare || [];
  const dates = rows.map(r => r.stat_date);
  chart.setOption({
    tooltip: {trigger: 'axis', valueFormatter: v => v === null || v === undefined ? '—' : Number(v).toFixed(2) + '%'},
    legend: {data: ['期交市占', '总保费市占'], top: 0},
    grid: {left: 56, right: 24, top: 46, bottom: rows.length > 12 ? 62 : 36},
    xAxis: {type: 'category', data: dates, axisLabel: {fontSize: 11, rotate: dates.length > 10 ? 35 : 0}},
    yAxis: {type: 'value', name: '市占率', min: 0, max: 100,
            axisLabel: {formatter: v => v + '%'}},
    dataZoom: rows.length > 20 ? [{type: 'inside'}, {type: 'slider', height: 16, bottom: 4}] : [],
    series: [
      {name: '期交市占', type: 'line', smooth: true, symbolSize: 7,
       data: rows.map(r => r.qijiao_share === null ? null : +(r.qijiao_share * 100).toFixed(2)),
       itemStyle: {color: '#b91c1c'}, lineStyle: {width: 2.5},
       label: {show: true, position: 'top', fontSize: 10, color: '#b91c1c',
               formatter: p => p.value === null || p.value === undefined ? '' : Number(p.value).toFixed(1) + '%'}},
      {name: '总保费市占', type: 'line', smooth: true, symbolSize: 7,
       data: rows.map(r => r.total_share === null ? null : +(r.total_share * 100).toFixed(2)),
       itemStyle: {color: '#c4901e'}, lineStyle: {width: 2.5},
       label: {show: true, position: 'bottom', fontSize: 10, color: '#a47618',
               formatter: p => p.value === null || p.value === undefined ? '' : Number(p.value).toFixed(1) + '%'}},
    ],
  }, true);
}

function renderMsPeerChart(d) {
  const chart = _msChart('msPeerChart');
  if (!chart) return;
  const channel = $('msChannel')?.value || (d.channels || [])[0] || '';
  const metric = $('msMetric')?.value || '期交';
  const dates = d.dates || [];
  const rows = (d.trend || []).filter(r => r.channel === channel && r.metric === metric);
  const insurers = [...new Set(rows.map(r => r.insurer))].sort((a, b) =>
    (a === '太平' ? -1 : b === '太平' ? 1 : a.localeCompare(b, 'zh-CN')));
  const byKey = {};
  rows.forEach(r => { byKey[r.insurer + '|' + r.stat_date] = +(r.share * 100).toFixed(2); });
  $('msTrendHint').textContent = `${channel}渠道 · ${metric}占比 · ${dates.length} 个时间点${dates.length ? `（${dates[0]} ~ ${dates[dates.length - 1]}）` : ''}`;
  chart.setOption({
    tooltip: {trigger: 'axis', valueFormatter: v => v === null || v === undefined ? '—' : Number(v).toFixed(2) + '%'},
    legend: {data: insurers, top: 0, type: 'scroll'},
    grid: {left: 56, right: 24, top: 46, bottom: dates.length > 12 ? 62 : 36},
    xAxis: {type: 'category', data: dates, axisLabel: {fontSize: 11, rotate: dates.length > 10 ? 35 : 0}},
    yAxis: {type: 'value', name: '占比', min: 0, axisLabel: {formatter: v => v + '%'}},
    dataZoom: dates.length > 20 ? [{type: 'inside'}, {type: 'slider', height: 16, bottom: 4}] : [],
    series: insurers.map((name, i) => ({
      name, type: 'line', smooth: true, symbolSize: name === '太平' ? 7 : 4,
      data: dates.map(dt => byKey[name + '|' + dt] ?? null),
      connectNulls: false,
      itemStyle: {color: MS_COLORS[name] || MS_PALETTE[i % MS_PALETTE.length]},
      lineStyle: {width: name === '太平' ? 3 : 1.8,
                  color: MS_COLORS[name] || MS_PALETTE[i % MS_PALETTE.length]},
      z: name === '太平' ? 10 : 2,
    })),
  }, true);
}

function renderMsPeerTable(d) {
  const rows = d.rank || [];
  const dates = [...new Set(rows.map(r => r.stat_date))].sort();
  const latest = dates[dates.length - 1];
  const sel = rows.filter(r => r.stat_date === latest).sort((a, b) =>
    (a.qijiao_rank || 99) - (b.qijiao_rank || 99));
  const head = [[th('统计日期'), th('保司'), th('期交（万）'), th('期交排名'), th('期交占比'),
                 th('总保费（万）'), th('总保费排名'), th('总保费占比'), th('合作渠道')]];
  const body = sel.map(r => `<tr class="${r.insurer === '太平' ? 'grand-row' : ''}">
    <td>${esc(latest || '—')}</td><td>${esc(r.insurer)}</td>
    ${cell(r.qijiao_wan === null ? '—' : Number(r.qijiao_wan).toLocaleString('zh-CN', {maximumFractionDigits: 2}))}
    ${cell(r.qijiao_rank === null ? '—' : '第' + r.qijiao_rank + '名')}
    ${cell(fmtRate(r.qijiao_share))}
    ${cell(r.total_wan === null ? '—' : Number(r.total_wan).toLocaleString('zh-CN', {maximumFractionDigits: 2}))}
    ${cell(r.total_rank === null ? '—' : '第' + r.total_rank + '名')}
    ${cell(fmtRate(r.total_share))}
    <td>${esc(r.channel || '—')}</td>
  </tr>`).join('');
  $('msPeerTable').innerHTML = buildTable(head, body);
}

/* ============ 27年督导追踪 ============ */
function renderSupervision(opening, alerts) {
  renderStages(opening.data.stages, 'supStageTable');
  $('alertCount').textContent = `（${alerts.data.alerts.length} 条）`;
  const aHead = [[th('阶段'), th('子阶段'), th('机构'), th('目标'), th('达成'), th('达成率'), th('督导提示')]];
  const aRows = alerts.data.alerts.map(a =>
    `<tr><td>${esc(a.stage)}</td><td>${esc(a.phase)}</td><td>${esc(a.branch)}</td>` +
    cell(fmtMoney(a.target)) + cell(fmtMoney(a.achieved)) +
    cell(fmtRate(a.rate), 'warn') + `<td>${esc(a.rule)}</td></tr>`
  ).join('');
  $('alertTable').innerHTML = buildTable(aHead, aRows || '<tr><td colspan="7" class="empty">当前无未达成预警</td></tr>');
  const rHead = [[th('阶段'), th('述职级别'), th('触发条件')]];
  const rRows = opening.data.rules.map(r =>
    `<tr><td>${esc(r.stage)}</td><td>${esc(r.level)}</td><td style="text-align:left">${esc(r.rule)}</td></tr>`
  ).join('');
  $('ruleTable').innerHTML = buildTable(rHead, rRows);
}

/* ============ 数据导入 ============ */
function renderImportLogs() {
  const logs = state.meta?.imports || [];
  const head = [[th('ID'), th('文件'), th('类型'), th('模式'), th('读取行'), th('写入行'), th('时间'), th('备注')]];
  const rows = logs.map(l =>
    `<tr><td>${l.id}</td><td style="text-align:left">${esc(l.file_name)}</td><td>${esc(l.file_type)}</td>` +
    `<td>${esc(l.mode)}</td><td>${l.rows_read}</td><td>${l.rows_written}</td>` +
    `<td>${esc(l.imported_at)}</td><td style="text-align:left">${esc(l.note || '')}</td></tr>`
  ).join('');
  $('logTable').innerHTML = buildTable(head, rows || '<tr><td colspan="8" class="empty">暂无导入记录</td></tr>');
}

async function doImport(file, type, mode) {
  const fd = new FormData();
  fd.append('file', file);
  fd.append('file_type', type);
  fd.append('mode', mode);
  return api('/api/import', {method: 'POST', body: fd});
}

/* ============ 目标配置 ============ */
const ORG_PROJECTS = {
  '广东': ['合计', '广州广发', '东莞广发', '广州中信', '东莞中信'],
  '浙江': ['合计', '浙江中信'],
  '山东': ['合计', '山东中信'],
  '北京': ['合计', '北京中信', '北京银河'],
};

const FALLBACK_TARGET_STAGES = [
  {type: 'shoubao_week', label: '首爆周目标', period_key: '2027-01-01~2027-01-10', start: '2027-01-01', end: '2027-01-10'},
  {type: 'shouzhan', label: '首战目标', period_key: '2027-01-01~2027-01-31', start: '2027-01-01', end: '2027-01-31'},
  {type: 'juedzhan', label: '决战目标', period_key: '2027-02-01~2027-03-31', start: '2027-02-01', end: '2027-03-31'},
  {type: 'q1_2027', label: '2027年一季度目标', period_key: '2027-01-01~2027-03-31', start: '2027-01-01', end: '2027-03-31'},
];
function targetStages() { return state.meta?.targetStages || FALLBACK_TARGET_STAGES; }
function targetStage(type) { return targetStages().find(s => s.type === type); }
function defaultPeriodKey() {
  const s = targetStage($('tPeriodType').value);
  return s ? s.period_key : '';
}
function currentTargetSelection() {
  return {pt: $('tPeriodType').value, pk: $('tPeriodKey').value.trim(), metric: $('tMetric').value};
}
function renderTargetForm() {
  const pt = $('tPeriodType').value;
  const st = targetStage(pt);
  $('tPeriodKey').value = st ? st.period_key : '';
  $('tCurMonth').textContent = state.meta?.periodLabels?.month || '';
  const {pk, metric} = currentTargetSelection();
  const existing = new Map((state.targets || [])
    .filter(r => r.period_type === pt && r.period_key === pk && r.metric === metric)
    .map(r => [`${r.branch}|${r.project_name}`, r.target_fen / 1e6]));
  const win = st ? `${st.start} 至 ${st.end}` : '';
  const head = [[th('机构'), th('项目'), th('目标（万元）'), th('口径说明')]];
  const rows = [];
  for (const [b, projects] of Object.entries(ORG_PROJECTS)) {
    projects.forEach((p, idx) => {
      const val = existing.has(`${b}|${p}`) ? existing.get(`${b}|${p}`) : '';
      const desc = p === '合计'
        ? `机构合计目标（窗口 ${win}；已配置项目目标时可留空，自动汇总）`
        : `项目维度目标（${st ? st.label : ''} · ${win}）`;
      rows.push(`<tr class="${p === '合计' ? 'subtotal' : ''}">` +
        (idx === 0 ? `<td rowspan="${projects.length}">${esc(b)}</td>` : '') +
        `<td>${esc(p)}</td>` +
        `<td><input class="target-input" data-branch="${esc(b)}" data-project="${esc(p)}" type="number" step="0.01" value="${val}" placeholder="留空不设置"></td>` +
        `<td style="text-align:left" class="muted">${desc}</td></tr>`);
    });
  }
  $('targetFormTable').innerHTML = buildTable(head, rows);
}
function renderTargetList() {
  const legacyLabels = {month: '当前年月', quarter: '当前年季', year: '当年'};
  const rows = (state.targets || []).map(r => {
    const st = targetStage(r.period_type);
    const ptLabel = st ? st.label : (legacyLabels[r.period_type] || r.period_type);
    const pkLabel = st ? st.period_key : r.period_key;
    return `<tr><td>${esc(ptLabel)}</td><td>${esc(pkLabel)}</td><td>${esc(r.branch)}</td>` +
      `<td>${esc(r.project_name)}</td><td>${esc(r.metric)}</td>` +
      cell((r.target_fen / 1e6).toFixed(2)) + `<td>${esc(r.updated_at)}</td></tr>`;
  }).join('');
  $('targetListTable').innerHTML = buildTable(
    [[th('目标档位'), th('对应窗口'), th('机构'), th('项目'), th('口径'), th('目标（万元）'), th('更新时间')]],
    rows || '<tr><td colspan="7" class="empty">尚未配置目标（27年开局督导目标已预置）</td></tr>');
}

/* ============ 网点数配置 ============ */
function renderOutletForm() {
  const existing = new Map((state.outletConfig || [])
    .map(r => [`${r.branch}|${r.project_name}`, r.outlet_count]));
  const head = [[th('机构'), th('项目'), th('网点数（个）'), th('口径说明')]];
  const rows = [];
  for (const [b, projects] of Object.entries(ORG_PROJECTS)) {
    projects.forEach((p, idx) => {
      const val = existing.has(`${b}|${p}`) ? existing.get(`${b}|${p}`) : '';
      const desc = p === '合计'
        ? '机构合计网点数（已配置项目网点数时可留空，自动汇总）'
        : '项目维度网点数';
      rows.push(`<tr class="${p === '合计' ? 'subtotal' : ''}">` +
        (idx === 0 ? `<td rowspan="${projects.length}">${esc(b)}</td>` : '') +
        `<td>${esc(p)}</td>` +
        `<td><input class="outlet-input" data-branch="${esc(b)}" data-project="${esc(p)}" type="number" step="1" min="0" value="${val}" placeholder="留空不设置"></td>` +
        `<td style="text-align:left" class="muted">${desc}</td></tr>`);
    });
  }
  $('outletConfigFormTable').innerHTML = buildTable(head, rows);
}
function renderOutletList() {
  const rows = (state.outletConfig || []).map(r =>
    `<tr><td>${esc(r.branch)}</td><td>${esc(r.project_name)}</td>` +
    cell(r.outlet_count) + `<td>${esc(r.updated_at)}</td></tr>`
  ).join('');
  $('outletConfigListTable').innerHTML = buildTable(
    [[th('机构'), th('项目'), th('网点数（个）'), th('更新时间')]],
    rows || '<tr><td colspan="4" class="empty">尚未配置网点数（默认按全量去重网点计算）</td></tr>');
}

/* ============ 顶部时间进度（自然日 / 当年天数，按当天自动更新） ============ */
function renderTimeProgress() {
  const el = $('timeProgress');
  if (!el) return;
  const now = new Date();
  const y = now.getFullYear();
  const dayOfYear = Math.round((Date.UTC(y, now.getMonth(), now.getDate()) - Date.UTC(y, 0, 0)) / 86400000);
  const daysInYear = ((y % 4 === 0 && y % 100 !== 0) || y % 400 === 0) ? 366 : 365;
  const pct = (dayOfYear / daysInYear * 100).toFixed(1);
  el.textContent = `时间进度 ${pct}%`;
  el.title = `${y}年第${dayOfYear}天 / 全年${daysInYear}天（按当天自然日自动更新）`;
}

/* ============ 视图切换 ============ */
const VIEW_IDS = ['board','marketShare','supervision','expense','import','targets','outletConfig'];
function switchView(v) {
  state.view = v;
  document.querySelectorAll('.tab').forEach(t => t.classList.toggle('active', t.dataset.view === v));
  VIEW_IDS.forEach(id => $('view' + id[0].toUpperCase() + id.slice(1)).classList.toggle('hidden', id !== v));
  if (v === 'expense') loadExpense();
  if (v === 'marketShare') {
    loadMarketShare();
    requestAnimationFrame(() => {
      ['msOurChart', 'msPeerChart'].forEach(id => {
        const c = $(id) && echarts.getInstanceByDom($(id));
        if (c) c.resize();
      });
    });
  }
  if (v === 'targets') { renderTargetForm(); renderTargetList(); }
  if (v === 'outletConfig') { renderOutletForm(); renderOutletList(); }
}

/* ============ 事件绑定 ============ */
function bind() {
  renderTimeProgress();
  let _lastDay = new Date().toDateString();
  setInterval(() => {
    const cur = new Date().toDateString();
    if (cur !== _lastDay) { _lastDay = cur; renderTimeProgress(); }
  }, 60000);
  $('mainTabs').addEventListener('click', e => {
    const btn = e.target.closest('.tab');
    if (!btn) return;
    switchView(btn.dataset.view);
  });
  // 趋势下拉与时间粒度只刷新业务趋势；达成口径/截至日刷新全看板
  TREND_FILTER_IDS.forEach(id => $(id).addEventListener('change', loadTrend));
  GLOBAL_FILTER_IDS.forEach(id => $(id).addEventListener('change', () => {
    loadBoard();
    if (id === 'fAsOf') { loadHrSections(); loadOutletSections(); }
  }));
  $('productMonthFrom').addEventListener('change', loadProductSections);
  $('productMonthTo').addEventListener('change', loadProductSections);
  ['hrMonthFrom', 'hrMonthTo', 'hrBranch', 'hrProject', 'hrBroker']
    .forEach(id => $(id).addEventListener('change', loadHrSections));
  $('btnHrReset').addEventListener('click', () => {
    fillHrSelects(state.meta || {});
    ['hrBranch', 'hrProject', 'hrBroker'].forEach(id => { $(id).value = ''; });
    loadHrSections();
  });
  ['outletMonthFrom', 'outletMonthTo', 'outletBranch', 'outletProject', 'outletBroker']
    .forEach(id => $(id).addEventListener('change', loadOutletSections));
  $('btnOutletReset').addEventListener('click', () => {
    fillOutletSelects(state.meta || {});
    ['outletBranch', 'outletProject', 'outletBroker'].forEach(id => { $(id).value = ''; });
    loadOutletSections();
  });
  $('btnReset').addEventListener('click', () => {
    TREND_FILTER_IDS.forEach(id => { $(id).value = ''; });
    loadTrend();
  });
  ['msFrom', 'msTo'].forEach(id => $(id).addEventListener('change', loadMarketShare));
  ['msChannel', 'msMetric'].forEach(id => $(id).addEventListener('change', () => {
    if (state.marketShare) renderMarketShare(state.marketShare);
  }));
  $('btnMsDefault').addEventListener('click', () => {
    $('msFrom').value = ''; $('msTo').value = '';
    loadMarketShare();
  });
  $('btnMsAll').addEventListener('click', () => {
    const b = state.marketShare?.data?.dateBounds || {};
    if (b.min) $('msFrom').value = b.min;
    if (b.max) $('msTo').value = b.max;
    loadMarketShare();
  });
  $('unitSelect').addEventListener('change', e => {
    state.unit = e.target.value;
    renderAll();
    if (state.trend) renderTrend(state.trend);
    if (state.productData) renderProduct(state.productData);
    if (state.payChartData) renderPayTermCharts(state.payChartData);
    if (state.topChartData) renderTopProducts(state.topChartData);
    if (state.hrTrend) renderHrTrend(state.hrTrend);
    if (state.hrHonor) renderHrHonor(state.hrHonor);
    if (state.outletTrend) renderOutletTrend(state.outletTrend);
    if (state.outletHonor) renderOutletHonor(state.outletHonor);
    if (state.view === 'expense') renderExpense(state.expense);
  });
  $('expSearch').addEventListener('input', () => renderExpense(state.expense));
  $('expPayMode').addEventListener('change', () => renderExpense(state.expense));
  $('btnExpenseRefresh').addEventListener('click', loadExpense);
  $('btnRefresh').addEventListener('click', async () => { await loadMeta(); await loadBoard(); await loadHrSections(); await loadOutletSections(); await loadExpense(); await loadMarketShare(); });
  $('granSeg').addEventListener('click', e => {
    const b = e.target.closest('button');
    if (!b) return;
    state.granularity = b.dataset.g;
    document.querySelectorAll('#granSeg button').forEach(x => x.classList.toggle('active', x === b));
    loadTrend();
  });
  $('btnImport').addEventListener('click', async () => {
    const f = $('impFile').files[0];
    if (!f) { $('impResult').textContent = '请先选择文件'; return; }
    $('impResult').textContent = '导入中…';
    try {
      const r = await doImport(f, $('impType').value, $('impMode').value);
      $('impResult').textContent = `导入成功：${r.file_type} 读取 ${r.rows_read} 行，写入 ${r.rows_written} 行`;
      await loadMeta(); await loadBoard(); await loadHrSections(); await loadOutletSections(); await loadExpense();
    } catch (e) { $('impResult').textContent = '导入失败：' + e.message; }
  });
  $('btnLocalImport').addEventListener('click', async () => {
    $('localResult').textContent = '导入中…';
    try {
      const r = await api('/api/import-local?file_type=' + $('localType').value + '&mode=replace', {method: 'POST'});
      $('localResult').textContent = `导入成功：${r.path} 读取 ${r.rows_read} 行，写入 ${r.rows_written} 行`;
      await loadMeta(); await loadBoard(); await loadHrSections(); await loadOutletSections(); await loadExpense();
    } catch (e) { $('localResult').textContent = '导入失败：' + e.message; }
  });
  $('tPeriodType').addEventListener('change', () => { $('tPeriodKey').value = defaultPeriodKey(); renderTargetForm(); });
  $('tPeriodKey').addEventListener('change', renderTargetForm);
  $('tMetric').addEventListener('change', renderTargetForm);
  $('btnSaveTargets').addEventListener('click', async () => {
    const pt = $('tPeriodType').value, pk = $('tPeriodKey').value.trim(), metric = $('tMetric').value;
    if (!pk) { $('targetResult').textContent = '请填写期间'; return; }
    const rows = [...document.querySelectorAll('#targetFormTable input.target-input')]
      .filter(i => i.value !== '').map(i => ({
        period_type: pt, period_key: pk, metric,
        branch: i.dataset.branch, project_name: i.dataset.project,
        target_wan: Number(i.value),
      }));
    if (!rows.length) { $('targetResult').textContent = '请至少填写一个机构/项目目标'; return; }
    try {
      const r = await api('/api/targets', {method: 'PUT', headers: {'Content-Type': 'application/json'},
        body: JSON.stringify({rows})});
      $('targetResult').textContent = `已保存 ${r.count} 项目标`;
      await loadMeta(); await loadBoard();
    } catch (e) { $('targetResult').textContent = '保存失败：' + e.message; }
  });
  $('btnSaveOutletConfig').addEventListener('click', async () => {
    const rows = [...document.querySelectorAll('#outletConfigFormTable input.outlet-input')]
      .filter(i => i.value !== '').map(i => ({
        branch: i.dataset.branch, project_name: i.dataset.project,
        outlet_count: Number(i.value),
      }));
    if (!rows.length) { $('outletConfigResult').textContent = '请至少填写一个机构/项目网点数'; return; }
    try {
      const r = await api('/api/outlet-config', {method: 'PUT', headers: {'Content-Type': 'application/json'},
        body: JSON.stringify({rows})});
      $('outletConfigResult').textContent = `已保存 ${r.count} 项网点数配置`;
      await loadMeta(); await loadBoard();
    } catch (e) { $('outletConfigResult').textContent = '保存失败：' + e.message; }
  });
}

(async function init() {
  bind();
  await loadMeta();
  await loadBoard();
  await loadProductSections();
  await loadHrSections();
  await loadOutletSections();
  await loadExpense();
  await loadMarketShare();
})();
