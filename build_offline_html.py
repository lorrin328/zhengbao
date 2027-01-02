import json, os, re, sys
sys.path.insert(0, "/storage/Users/currentUser/Documents/coding/gongzuotai")
from backend import config
from backend.metrics import queries
from backend.api import routes
from backend.config import STATIC_DIR

ROOT = "/storage/Users/currentUser/Documents/coding/gongzuotai"
OUT = os.path.join(ROOT, "证保经营分析工作台-v1.33-离线版.html")

meta = routes.meta()
as_of = meta["asOf"]  # 数据基准日；today 仍为系统真实日期，驱动当前年月自动滚动

def make_board(metric):
    return {
        "meta": {"asOf": as_of, "dataSource": "SQLite + Excel 导入管道"},
        "keyMetrics": queries.key_metrics({}, as_of),
        "trend": queries.trend({}, as_of, "month"),
        "achievement": queries.achievement({}, as_of, metric),
        "opening": queries.opening({}, as_of),
        "hr": queries.hr_analysis({}, as_of),
        "outlet": queries.outlet_analysis({}, as_of),
        "product": queries.product_analysis({}, as_of),
        "alerts": queries.supervision_alerts({}, as_of),
    }

with routes.db_session() as conn:
    targets = {"meta": {"metric": "目标配置", "unit": "元", "dataSource": "target_config"},
               "data": [dict(r) for r in conn.execute("SELECT * FROM target_config ORDER BY period_type,period_key,branch").fetchall()]}
    outlet_config = {"meta": {"metric": "网点数配置", "unit": "个", "dataSource": "outlet_config"},
                     "data": [dict(r) for r in conn.execute("SELECT * FROM outlet_config ORDER BY branch, project_name").fetchall()]}
    fields = ["business_date","year","branch","project_name","broker_company","outlet_name",
              "staff_id","product_kind","product_category","product_value_type","pay_bucket",
              "product_name","qijiao_fen","zhesuan_fen","nianhua_guibao_fen","policies"]
    raw_rows = [[r[k] for k in fields] for r in conn.execute(
        "SELECT " + ",".join(fields) + " FROM raw_business").fetchall()]
    hr_fields = ["stat_month","branch","staff_id","staff_name","month_start_hc","month_end_hc","tenure_bucket"]
    hr_rows = [[r[k] for k in hr_fields] for r in conn.execute(
        "SELECT " + ",".join(hr_fields) + " FROM raw_hr "
        "ORDER BY stat_month, id").fetchall()]

snapshot = {
    "meta": meta,
    "board": {"qijiao": make_board("qijiao"), "guibao": make_board("guibao")},
    "expense": queries.expense_analysis(meta["asOf"]),
    "targets": targets,
    "outletConfig": outlet_config,
    "cfg": {"projects": config.PROJECTS, "projectBranch": config.PROJECT_BRANCH,
            "summaryGroups": config.SUMMARY_GROUPS},
    "fields": fields,
    "rows": raw_rows,
    "hrFields": hr_fields,
    "hrRows": hr_rows,
    "marketShare": json.loads((STATIC_DIR.parent / "data" / "market_share_seed.json").read_text(encoding="utf-8")),
}

html = (STATIC_DIR / "index.html").read_text(encoding="utf-8")
css = (STATIC_DIR / "style.css").read_text(encoding="utf-8")
echarts = (STATIC_DIR / "echarts.min.js").read_text(encoding="utf-8")
appjs = (STATIC_DIR / "app.js").read_text(encoding="utf-8")
festive = (STATIC_DIR / "festive.js").read_text(encoding="utf-8")

html = re.sub(r'<link rel="stylesheet" href="/static/style\.css\?v=\d+">',
              "<style>\n" + css + "\n</style>", html)
html = html.replace('<script src="/static/echarts.min.js"></script>',
                    "<script>\n" + echarts + "\n</script>")

old_api = """async function api(url, opts) {
  const res = await fetch(url, opts);
  const j = await res.json();
  if (!res.ok) throw new Error(j.detail || '请求失败');
  return j;
}"""
assert old_api in appjs, "api() 实现未匹配"
offline_api = r"""async function api(url, opts) {
  const [path, query] = String(url).split('?');
  if (opts && opts.method && opts.method !== 'GET') {
    throw new Error('离线版为只读预览，不支持保存；请启动服务版后录入并保存');
  }
  const q = new URLSearchParams(query || '');
  const S = window.__OFFLINE__;
  if (path === '/api/meta') return S.meta;
  if (path === '/api/board') return S.board[q.get('metric') || 'qijiao'] || S.board.qijiao;
  if (path === '/api/trend') return offlineTrend(q);
  if (path === '/api/hr-trend') return offlineHrTrend(q);
  if (path === '/api/hr-honor') return offlineHrHonor(q);
  if (path === '/api/outlet-trend') return offlineOutletTrend(q);
  if (path === '/api/outlet-honor') return offlineOutletHonor(q);
  if (path === '/api/product') return offlineProduct(q);
  if (path === '/api/product-charts') return offlineProductCharts(q);
  if (path === '/api/expense') return S.expense;
  if (path === '/api/market-share') return offlineMarketShare(q);
  if (path === '/api/targets') return S.targets;
  if (path === '/api/outlet-config') return S.outletConfig;
  throw new Error('离线快照不支持该接口：' + url);
}
function offlineMarketShare(q) {
  const M = window.__OFFLINE__.marketShare || {trend: [], rank: [], status: []};
  const allDates = [...new Set([...M.trend, ...M.rank, ...M.status].map(r => r.stat_date))].sort(_cmp);
  if (!allDates.length) return _offlineWrap('市场份额', '%',
    {dateBounds: {min: '', max: ''}, range: {}, latest: null, ourShare: [], trend: [], rank: [],
     dates: [], channels: [], insurers: []});
  const bounds = {min: allDates[0], max: allDates[allDates.length - 1]};
  const defaultFrom = bounds.max.slice(0, 4) + '-01-01', defaultTo = bounds.max;
  const isDefault = !q.get('date_from') && !q.get('date_to');
  let from = q.get('date_from') || defaultFrom, to = q.get('date_to') || defaultTo;
  if (from > to) [from, to] = [to, from];
  const inR = r => r.stat_date >= from && r.stat_date <= to;
  const strip = r => Object.fromEntries(Object.entries(r).filter(([k]) => k !== 'source'));
  const byDate = {};
  M.status.filter(inR).forEach(r => { byDate[r.stat_date] = strip(r); });
  M.rank.filter(r => r.insurer === '太平' && inR(r) && !byDate[r.stat_date]).forEach(r => {
    byDate[r.stat_date] = {stat_date: r.stat_date, qijiao_wan: r.qijiao_wan,
      industry_qijiao_wan: r.qijiao_wan && r.qijiao_share ? r.qijiao_wan / r.qijiao_share : null,
      qijiao_rank: r.qijiao_rank ? `${Math.round(r.qijiao_rank)}/${Math.round(r.qijiao_rank) + 4}` : '',
      qijiao_share: r.qijiao_share, total_wan: r.total_wan,
      industry_total_wan: r.total_wan && r.total_share ? r.total_wan / r.total_share : null,
      total_rank: r.total_rank ? `${Math.round(r.total_rank)}/${Math.round(r.total_rank) + 4}` : '',
      total_share: r.total_share};
  });
  const ourShare = Object.keys(byDate).sort(_cmp).map(d => byDate[d]);
  const trend = M.trend.filter(inR).map(strip), rank = M.rank.filter(inR).map(strip);
  return _offlineWrap('市场份额', '%', {
    dateBounds: bounds, range: {from, to, default: isDefault},
    latest: ourShare.length ? ourShare[ourShare.length - 1] : null,
    ourShare, trend, rank,
    dates: [...new Set(trend.map(r => r.stat_date))].sort(_cmp),
    channels: [...new Set(trend.map(r => r.channel))].sort(_cmp),
    insurers: [...new Set([...trend, ...rank].map(r => r.insurer))].sort(_cmp),
  });
}
function _offlineRows(q) {
  const S = window.__OFFLINE__, F = S.fields;
  const idx = {}; F.forEach((f, i) => idx[f] = i);
  const map = {year:'year', branch:'branch', project:'project_name', broker:'broker_company',
               product_kind:'product_kind', product_category:'product_category',
               product_value_type:'product_value_type'};
  const conds = Object.entries(map).map(([k, col]) => {
    const v = (q.get(k) || '').trim();
    return v ? [idx[col], new Set(v.split(',').filter(Boolean))] : null;
  }).filter(Boolean);
  return S.rows.filter(r => conds.every(([i, set]) => set.has(String(r[i]))));
}
function _offlineWrap(metric, unit, data) {
  return {meta: {metric, unit, dataSource: '离线快照（SQLite + Excel 导入管道）', asOf: window.__OFFLINE__.meta.today}, data};
}
function _cmp(a, b) { return a < b ? -1 : a > b ? 1 : 0; }
function _mean(rows, key) {
  const vs = rows.map(x => x[key]).filter(v => v !== null && v !== undefined && isFinite(Number(v)));
  return vs.length ? Math.round(vs.reduce((a, b) => a + Number(b), 0) / vs.length * 1e6) / 1e6 : null;
}
function offlineTrend(q) {
  const S = window.__OFFLINE__, F = S.fields, idx = {};
  F.forEach((f, i) => idx[f] = i);
  const rows = _offlineRows(q);
  const asOf = q.get('as_of') || S.meta.today;
  const dt = new Date(asOf + 'T00:00:00');
  const fmt = d => d.toISOString().slice(0, 10);
  const monStart = d => fmt(new Date(d.getFullYear(), d.getMonth(), 1));
  const qStart = d => fmt(new Date(d.getFullYear(), Math.floor(d.getMonth() / 3) * 3, 1));
  const weekStart = d => { const x = new Date(d); x.setDate(x.getDate() - ((x.getDay() + 6) % 7)); return fmt(x); };
  const ws = weekStart(dt), we = fmt(new Date(new Date(ws + 'T00:00:00').getTime() + 6 * 864e5)) < asOf
    ? fmt(new Date(new Date(ws + 'T00:00:00').getTime() + 6 * 864e5)) : asOf;
  const wins = {'当日': [asOf, asOf], '当周': [ws, we],
                '当季': [qStart(dt), asOf], '当年': [dt.getFullYear() + '-01-01', asOf]};
  const kpi = {};
  for (const [label, [s, e]] of Object.entries(wins)) {
    let j = 0, g = 0;
    for (const r of rows) if (r[idx.business_date] >= s && r[idx.business_date] <= e) {
      j += r[idx.qijiao_fen]; g += r[idx.nianhua_guibao_fen];
    }
    kpi[label + '期交'] = j / 100; kpi[label + '规保'] = g / 100;
  }
  const gran = q.get('granularity') || 'month';
  const agg = {};
  for (const r of rows) {
    const ds = r[idx.business_date], d = new Date(ds + 'T00:00:00');
    let k = ds;
    if (gran === 'week') k = weekStart(d);
    else if (gran === 'quarter') k = d.getFullYear() + '-' + (Math.floor(d.getMonth() / 3) + 1);
    else if (gran === 'year') k = String(d.getFullYear());
    else if (gran === 'month') k = ds.slice(0, 7);
    if (!agg[k]) agg[k] = [0, 0];
    agg[k][0] += r[idx.qijiao_fen]; agg[k][1] += r[idx.nianhua_guibao_fen];
  }
  const series = Object.keys(agg).sort().map(k => ({period: k, qijiao: agg[k][0] / 100, guibao: agg[k][1] / 100}));
  return _offlineWrap('业务趋势（期交/年化规保）', '元', {kpi, series, granularity: gran});
}
function offlineHrTrend(q) {
  const S = window.__OFFLINE__, F = S.fields, idx = {};
  F.forEach((f, i) => idx[f] = i);
  const HF = S.hrFields, hi = {};
  HF.forEach((f, i) => hi[f] = i);
  const asOf = q.get('as_of') || S.meta.today;
  const [start, end] = (q.get('date_from') || q.get('date_to'))
    ? _offlineRange(q) : [asOf.slice(0, 4) + '-01-01', asOf];
  const rows = _offlineRows(q);
  const branches = [...new Set(rows.filter(r => r[idx.branch] && r[idx.project_name] && r[idx.project_name] !== '其他')
    .map(r => r[idx.branch]))].sort(_cmp);
  const bset = new Set(branches);
  let y = Number(start.slice(0, 4)), m = Number(start.slice(5, 7));
  const ey = end === '9999-12-31' ? Number(asOf.slice(0, 4)) : Number(end.slice(0, 4));
  const em = end === '9999-12-31' ? 12 : Number(end.slice(5, 7));
  const months = [];
  while (y < ey || (y === ey && m <= em)) {
    const ms = y + '-' + String(m).padStart(2, '0');
    const sel = rows.filter(r => String(r[idx.business_date]).slice(0, 7) === ms);
    const active = new Set(sel.filter(r => r[idx.staff_id] && r[idx.policies] > 0 && r[idx.zhesuan_fen] > 0)
      .map(r => r[idx.staff_id])).size;
    const hcRows = S.hrRows.filter(r => r[hi.stat_month] === ms && bset.has(r[hi.branch]));
    const hc = hcRows.length ? hcRows.reduce((s, r) => s + (r[hi.month_start_hc] + r[hi.month_end_hc]) / 2, 0) : null;
    const hcEnd = hcRows.length ? hcRows.reduce((s, r) => s + r[hi.month_end_hc], 0) : null;
    const fen = sel.reduce((s, r) => s + r[idx.qijiao_fen], 0);
    months.push({month: ms, activeStaff: active,
      headcount: hc === null ? null : Math.round(hc * 100) / 100,
      monthEndHc: hcEnd === null ? null : Math.round(hcEnd * 100) / 100,
      activeRate: hc ? Math.round(active / hc * 1e4) / 1e4 : null,
      qijiao: fen / 100,
      perCapita: hc ? Math.round(fen / hc) / 100 : null});
    m++; if (m > 12) { m = 1; y++; }
  }
  return _offlineWrap('人员开单率与人均产能趋势', '% / 元', {months, branches,
    avg: {activeRate: _mean(months, 'activeRate'), perCapita: _mean(months, 'perCapita')},
    dateFrom: q.get('date_from') || '', dateTo: q.get('date_to') || ''});
}
function _offlineStaffTop(rows, idx, names, tenures, start, end, limit) {
  const agg = {};
  for (const r of rows) {
    const sid = r[idx.staff_id], ds = String(r[idx.business_date]);
    if (!sid || ds < start || ds > end) continue;
    const k = (r[idx.branch] || '—') + '\u0001' + (r[idx.project_name] || '—') + '\u0001' + sid;
    agg[k] = (agg[k] || 0) + r[idx.qijiao_fen];
  }
  const top = Object.entries(agg).sort((a, b) => (b[1] - a[1]) || _cmp(a[0], b[0])).slice(0, limit);
  return {items: top.map(([k, fen], i) => {
      const [branch, project, staff_id] = k.split('\u0001');
      return {rank: i + 1, branch, project, staff_id,
        staff_name: names.get(staff_id) || '—', tenure: tenures.get(staff_id) || '—',
        qijiao: fen / 100};
    }), total: Object.keys(agg).length};
}
function offlineHrHonor(q) {
  const S = window.__OFFLINE__, F = S.fields, idx = {}, HF = S.hrFields, hi = {};
  F.forEach((f, i) => idx[f] = i);
  HF.forEach((f, i) => hi[f] = i);
  const asOf = q.get('as_of') || S.meta.today, ym = asOf.slice(0, 7), yr = asOf.slice(0, 4);
  const rows = _offlineRows(q);
  const names = new Map(), tenures = new Map(), labels = S.meta.tenureLabels || {};
  for (const r of S.hrRows) {
    if (r[hi.staff_id] && r[hi.staff_name]) names.set(r[hi.staff_id], r[hi.staff_name]);
    if (r[hi.staff_id] && r[hi.tenure_bucket]) {
      const b = r[hi.tenure_bucket];
      tenures.set(r[hi.staff_id], labels[b] || b);
    }
  }
  const m = _offlineStaffTop(rows, idx, names, tenures, ym + '-01', asOf, 10);
  const y = _offlineStaffTop(rows, idx, names, tenures, yr + '-01-01', asOf, 10);
  return _offlineWrap('人员荣誉榜', '元', {month: ym, year: yr, asOf, limit: 10,
    monthItems: m.items, yearItems: y.items, monthStaff: m.total, yearStaff: y.total,
    items: m.items, totalStaff: m.total});
}
function _offlineRange(q) {
  const df = q.get('date_from') || '', dt = q.get('date_to') || '';
  const start = df ? df + '-01' : '0000-01-01';
  let end = '9999-12-31';
  if (dt) {
    const [y, m] = dt.split('-').map(Number);
    end = y + '-' + String(m).padStart(2, '0') + '-' + String(new Date(y, m, 0).getDate()).padStart(2, '0');
  }
  return [start, end];
}
function _offlineResolveOne(cfg, b, p, rs, idx) {
  if (cfg.has(b + '|' + p)) return cfg.get(b + '|' + p);
  if (cfg.has(b + '|合计')) return cfg.get(b + '|合计');
  const vals = [...cfg.entries()].filter(([k]) => k.startsWith(b + '|') && k !== b + '|合计').map(([, v]) => v);
  if (vals.length) return vals.reduce((a, x) => a + x, 0);
  return new Set(rs.map(r => r[idx.outlet_name]).filter(Boolean)).size;
}
function _offlineResolveGroup(cfg, pairs, groups, idx) {
  const byB = {};
  for (const [b, p] of pairs) (byB[b] = byB[b] || []).push(p);
  let total = 0;
  for (const b of Object.keys(byB).sort(_cmp)) {
    if (cfg.has(b + '|合计')) { total += cfg.get(b + '|合计'); continue; }
    const ps = byB[b];
    const vals = ps.filter(p => cfg.has(b + '|' + p)).map(p => cfg.get(b + '|' + p));
    if (vals.length) total += vals.reduce((a, x) => a + x, 0);
    else {
      const all = ps.flatMap(p => groups[b + '\\u0001' + p] || []);
      total += new Set(all.map(r => r[idx.outlet_name]).filter(Boolean)).size;
    }
  }
  return total;
}
function offlineOutletTrend(q) {
  const S = window.__OFFLINE__, F = S.fields, idx = {};
  F.forEach((f, i) => idx[f] = i);
  const [start, end] = _offlineRange(q);
  const asOf = q.get('as_of') || S.meta.today;
  const rows = _offlineRows(q).filter(r => r[idx.business_date] >= start && r[idx.business_date] <= end);
  const cfg = new Map((S.outletConfig.data || []).map(r => [r.branch + '|' + r.project_name, r.outlet_count]));
  const groups = {};
  for (const r of rows) {
    const b = r[idx.branch], p = r[idx.project_name];
    if (!b || !p || p === '其他') continue;
    const k = b + '\\u0001' + p;
    (groups[k] = groups[k] || []).push(r);
  }
  const pairs = Object.keys(groups).sort().map(k => k.split('\\u0001'));
  const count = pairs.length === 1
    ? _offlineResolveOne(cfg, pairs[0][0], pairs[0][1], groups[pairs[0][0] + '\\u0001' + pairs[0][1]], idx)
    : _offlineResolveGroup(cfg, pairs, groups, idx);
  let y = Number(start.slice(0, 4)), m = Number(start.slice(5, 7));
  const ey = end === '9999-12-31' ? Number(asOf.slice(0, 4)) : Number(end.slice(0, 4));
  const em = end === '9999-12-31' ? 12 : Number(end.slice(5, 7));
  const months = [];
  while (y < ey || (y === ey && m <= em)) {
    const ms = y + '-' + String(m).padStart(2, '0');
    const sel = rows.filter(r => String(r[idx.business_date]).slice(0, 7) === ms);
    const active = new Set(sel.filter(r => r[idx.policies] > 0).map(r => r[idx.outlet_name]).filter(Boolean)).size;
    const fen = sel.reduce((s, r) => s + r[idx.qijiao_fen], 0);
    months.push({month: ms, activeOutlets: active,
      activeRate: count ? Math.round(active / count * 1e4) / 1e4 : null,
      qijiao: fen / 100,
      avgOutletProd: count ? Math.round(fen / count) / 100 : null});
    m++; if (m > 12) { m = 1; y++; }
  }
  return _offlineWrap('网点活动率与网均产能趋势', '% / 元', {months, outletCount: count,
    avg: {activeRate: _mean(months, 'activeRate'), avgOutletProd: _mean(months, 'avgOutletProd')},
    dateFrom: q.get('date_from') || '', dateTo: q.get('date_to') || ''});
}
function _offlineHonorTop(rows, idx, start, end, limit) {
  const agg = {};
  for (const r of rows) {
    const o = r[idx.outlet_name], ds = String(r[idx.business_date]);
    if (!o || ds < start || ds > end) continue;
    const k = (r[idx.branch] || '—') + '\\u0001' + (r[idx.project_name] || '—') + '\\u0001' + o;
    agg[k] = (agg[k] || 0) + r[idx.qijiao_fen];
  }
  const top = Object.entries(agg).sort((a, b) => (b[1] - a[1]) || _cmp(a[0], b[0])).slice(0, limit);
  return {items: top.map(([k, fen], i) => {
      const [branch, project, outlet] = k.split('\\u0001');
      return {rank: i + 1, branch, project, outlet, qijiao: fen / 100};
    }), total: Object.keys(agg).length};
}
function offlineOutletHonor(q) {
  const S = window.__OFFLINE__, F = S.fields, idx = {};
  F.forEach((f, i) => idx[f] = i);
  const asOf = q.get('as_of') || S.meta.today, ym = asOf.slice(0, 7), yr = asOf.slice(0, 4);
  const rows = _offlineRows(q);
  const m = _offlineHonorTop(rows, idx, ym + '-01', asOf, 10);
  const y = _offlineHonorTop(rows, idx, yr + '-01-01', asOf, 10);
  return _offlineWrap('网点荣誉榜', '元', {month: ym, year: yr, asOf, limit: 10,
    monthItems: m.items, yearItems: y.items, monthOutlets: m.total, yearOutlets: y.total,
    items: m.items, totalOutlets: m.total});
}
function _offlinePie(agg, order) {
  const pos = Object.entries(agg).filter(([, v]) => v > 0);
  const keys = order ? order.filter(k => agg[k] > 0) : pos.sort((a, b) => b[1] - a[1]).map(x => x[0]);
  const total = keys.reduce((s, k) => s + (agg[k] || 0), 0);
  return {items: keys.map(k => ({name: k, value: (agg[k] || 0) / 100, share: total ? (agg[k] || 0) / total : null})),
          total: total / 100};
}
function offlineProductCharts(q) {
  const S = window.__OFFLINE__, F = S.fields, idx = {};
  F.forEach((f, i) => idx[f] = i);
  const [start, end] = _offlineRange(q);
  const months = S.meta.months.filter(m => m >= start.slice(0, 7) && m <= (end === '9999-12-31' ? '9999-12' : end.slice(0, 7)));
  const set = new Set(months);
  const rows = S.rows.filter(r => set.has(String(r[idx.business_date]).slice(0, 7)));
  const buckets = ['趸交','3年','5年','6年','10年','15年及以上','其他'];
  const bs = {resource: {}, value: {}, all: {}};
  const byProd = {};
  for (const r of rows) {
    const b = r[idx.pay_bucket] || '其他', v = r[idx.nianhua_guibao_fen], vt = r[idx.product_value_type];
    bs.all[b] = (bs.all[b] || 0) + v;
    if (vt === '资源型') bs.resource[b] = (bs.resource[b] || 0) + v;
    else bs.value[b] = (bs.value[b] || 0) + v;
    const pn = String(r[idx.product_name] || '未命名产品').trim();
    byProd[pn] = (byProd[pn] || 0) + v;
  }
  const pie = _offlinePie(byProd);
  return _offlineWrap('产品分析图表（年化规保 / 规模保费占比）', '元 / %', {
    months,
    payTerm: {buckets,
      resource: _offlinePie(bs.resource, buckets),
      value: _offlinePie(bs.value, buckets),
      all: _offlinePie(bs.all, buckets)},
    productShare: {...pie, top5: pie.items.slice(0, 5)},
  });
}
function offlineProduct(q) {
  const S = window.__OFFLINE__, F = S.fields, idx = {}, C = S.cfg;
  F.forEach((f, i) => idx[f] = i);
  const [start, end] = _offlineRange(q);
  const groups = {};
  for (const r of S.rows) {
    const b = r[idx.branch] || '其他', p = r[idx.project_name] || '其他', k = b + '\u0001' + p;
    if (!groups[k]) groups[k] = {b, p, rs: []};
    groups[k].rs.push(r);
  }
  let items = Object.values(groups).filter(g => g.p !== '其他');
  const have = new Set(items.map(g => g.b + '\u0001' + g.p));
  const present = new Set(Object.values(groups).filter(g => g.b !== '其他').map(g => g.b));
  for (const p of C.projects) {
    const b = C.projectBranch[p];
    if (present.has(b) && !have.has(b + '\u0001' + p)) items.push({b, p, rs: []});
  }
  items.sort((a, b) => _cmp(a.b, b.b) || _cmp(a.p, b.p));
  const byBranch = {};
  for (const g of items) (byBranch[g.b] = byBranch[g.b] || []).push(g);
  const display = [];
  for (const b of Object.keys(byBranch).sort(_cmp)) {
    const gs = byBranch[b];
    display.push({b, p: '小计', rs: gs.flatMap(g => g.rs)});
    for (const g of gs) display.push({b, p: g.p, rs: g.rs});
  }
  const proj = items.filter(g => g.p !== '小计');
  for (const [label, kw] of C.summaryGroups) {
    const sel = proj.filter(g => kw === null || g.p.includes(kw));
    if (kw !== null && !sel.length) continue;
    display.push({b: label, p: '', rs: sel.flatMap(g => g.rs), summary: label});
  }
  const resBuckets = ['趸交', '3年'], valBuckets = ['趸交', '3年', '5年', '6年', '10年', '15年及以上'];
  const rows = display.map(d => {
    const res = {}, val = {};
    for (const r of d.rs) {
      const ds = r[idx.business_date];
      if (ds < start || ds > end) continue;
      const bucket = r[idx.pay_bucket] || '其他', v = r[idx.nianhua_guibao_fen];
      if (r[idx.product_value_type] === '资源型') res[bucket] = (res[bucket] || 0) + v;
      else val[bucket] = (val[bucket] || 0) + v;
    }
    const byBucket = {}, amount = {};
    let totalFen = 0;
    for (const k of valBuckets) { byBucket[k] = (res[k] || 0) + (val[k] || 0); amount[k] = byBucket[k] / 100; totalFen += byBucket[k]; }
    const item = {branch: d.b, project: d.p,
      resource: Object.fromEntries(resBuckets.map(k => [k, (res[k] || 0) / 100])),
      resourceTotal: Object.values(res).reduce((a, b) => a + b, 0) / 100,
      value: Object.fromEntries(valBuckets.map(k => [k, (val[k] || 0) / 100])),
      total: {amount, total: totalFen / 100,
        share: Object.fromEntries(valBuckets.map(k => [k, totalFen ? byBucket[k] / totalFen : null]))}};
    if (d.summary) item.summary = d.summary;
    return item;
  });
  return _offlineWrap('产品分析（年化规保 / 产品合计占比）', '元 / %',
    {rows, resourceBuckets: resBuckets, valueBuckets: valBuckets, allBuckets: valBuckets});
}"""
appjs = appjs.replace(old_api, offline_api)
# 离线快照以数据基准日为准加载，避免当前年月已滚动但数据未导入导致图表空白
appjs = appjs.replace("$('fAsOf').value = m.today || m.asOf || '';",
                      "$('fAsOf').value = m.asOf || m.today || '';")
old_init = """(async function init() {
  bind();
  await loadMeta();
  await loadBoard();
  await loadProductSections();
  await loadHrSections();
  await loadOutletSections();
  await loadExpense();
  await loadMarketShare();
})();"""
assert old_init in appjs, "init() 未匹配"
appjs = appjs.replace(old_init, "/* init 由离线引导脚本调用 */")

data_json = json.dumps(snapshot, ensure_ascii=False, separators=(",", ":")).replace("</", "<\\/")
bootstrap = "<script>window.__OFFLINE__=" + data_json + ";\n(async function init(){\n  bind();\n  await loadMeta();\n  await loadBoard();\n  await loadProductSections();\n  await loadHrSections();\n  await loadOutletSections();\n  await loadExpense();\n  await loadMarketShare();\n})();\n</script>"

html = html.replace('<button class="btn btn-primary" id="btnSaveTargets">保存目标</button>',
                    '<button class="btn btn-primary" id="btnSaveTargets" disabled>保存目标（离线只读）</button>')
html = html.replace('<span id="targetResult" class="muted"></span>',
                    '<span id="targetResult" class="muted">离线预览只读，目标保存请启动服务版</span>')
html = html.replace('<button class="btn btn-primary" id="btnSaveOutletConfig">保存网点数</button>',
                    '<button class="btn btn-primary" id="btnSaveOutletConfig" disabled>保存网点数（离线只读）</button>')
html = html.replace('<span id="outletConfigResult" class="muted"></span>',
                    '<span id="outletConfigResult" class="muted">离线预览只读，网点数配置请启动服务版</span>')
html = html.replace('<script src="/static/app.js?v=31"></script>',
                    "<script>\n" + appjs + "\n</script>\n" + bootstrap)
assert '<script src="/static/app.js' not in html, "app.js 替换失败"
html = html.replace('<script src="/static/festive.js?v=1"></script>',
                    "<script>\n" + festive + "\n</script>")

with open(OUT, "w", encoding="utf-8") as f:
    f.write(html)
print("生成:", OUT, "大小", round(os.path.getsize(OUT) / 1024 / 1024, 2), "MB", "底表", len(raw_rows), "行")
