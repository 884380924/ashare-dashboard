/* A股情绪复盘 · 前端渲染 */
(function () {
  'use strict';

  var D = window.ASHARE;
  var H = window.ASHARE_HISTORY || [];
  var main = document.getElementById('main');

  if (!D) {
    main.innerHTML = '<div class="empty"><h2>还没有数据</h2>' +
      '<p>请先在项目文件夹里双击 <code>update.bat</code>，或在命令行运行：</p>' +
      '<p><code>python collect.py</code></p>' +
      '<p>生成数据后刷新本页面即可。</p></div>';
    document.getElementById('subtitle').textContent = '等待首次生成';
    return;
  }

  /* ---------------- helpers ---------------- */
  function esc(s) {
    return String(s == null ? '' : s).replace(/[&<>"']/g, function (c) {
      return { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c];
    });
  }
  function cls(v) { return v > 0 ? 'up' : v < 0 ? 'down' : 'flat'; }
  function num(v, d) {
    if (v == null || v === '' || isNaN(v)) return '—';
    d = d == null ? 0 : d;
    return Number(v).toLocaleString('zh-CN', { minimumFractionDigits: d, maximumFractionDigits: d });
  }
  function sgn(v, d, suffix) {
    if (v == null || v === '' || isNaN(v)) return '—';
    d = d == null ? 2 : d;
    return (v > 0 ? '+' : '') + Number(v).toFixed(d) + (suffix || '');
  }
  function pctCell(v) {
    return '<span class="' + cls(v) + '">' + sgn(v, 2, '%') + '</span>';
  }
  function scoreColor(s) {
    if (s >= 80) return '#f04438';
    if (s >= 60) return '#f79009';
    if (s >= 40) return '#f5b544';
    if (s >= 20) return '#84cc16';
    return '#12b76a';
  }
  function stageClass(s) { return 'stage-' + (s || '发酵'); }
  function descText(stage) {
    return {
      '冰点': '涨停少、跌停多、连板断层。策略：空仓或极轻仓，等跌停收敛。',
      '修复': '跌停收敛、首板增多，但高度未打开。策略：低吸主线首板，快进快出。',
      '发酵': '主线清晰、连板梯队完整。策略：围绕核心龙头，分歧买、一致卖。',
      '高潮': '涨停家数多、高度板加速。策略：兑现为主，不接最后一棒。',
      '过热': '情绪极值，炸板率上升。策略：降仓防守，等一次分歧。'
    }[stage] || '';
  }

  /* ---------------- header ---------------- */
  document.getElementById('title').textContent = D.title || 'A股情绪复盘';
  document.getElementById('subtitle').textContent = D.date + ' ' + D.weekday + ' · 数据生成 ' + D.generated_at;
  document.getElementById('headRight').innerHTML =
    '<div class="pos-box"><div class="lab">建议仓位</div><div class="val">' + esc(D.advice.position) + '</div></div>' +
    '<span class="badge ' + stageClass(D.sentiment.stage) + '">' + esc(D.sentiment.stage) + '期</span>';

  /* ---------------- builders ---------------- */
  function metric(k, v, unit, color, sub) {
    var val;
    if (v == null || v === '') val = '—';
    else if (typeof v === 'number') val = isNaN(v) ? '—' : num(v, Number.isInteger(v) ? 0 : 1);
    else val = v;
    var u = unit ? '<span style="font-size:12px;color:var(--muted);font-weight:600"> ' + unit + '</span>' : '';
    return '<div class="metric"><div class="k">' + k + '</div><div class="v ' + (color || '') + '">' + val + u +
      '</div><div class="s">' + (sub || '') + '</div></div>';
  }

  function barList(arr, field, color, signed) {
    if (!arr || !arr.length) return '<div style="color:var(--dim);font-size:12px">暂无数据</div>';
    var max = Math.max.apply(null, arr.map(function (x) { return Math.abs(x[field] || 0); }).concat([0.0001]));
    return arr.map(function (x) {
      var v = x[field] || 0;
      var w = Math.max(2, Math.abs(v) / max * 100);
      var c = color === 'green' ? 'green' : color === 'blue' ? 'blue' : '';
      return '<div class="bar-row"><span class="nm" title="' + esc(x.name) + '">' + esc(x.name) + '</span>' +
        '<div class="bar-track"><div class="bar-fill ' + c + '" style="width:' + w + '%"></div></div>' +
        '<span class="val ' + (signed ? cls(v) : '') + '">' + sgn(v, 2) + '</span></div>';
    }).join('');
  }

  function table(headers, rows) {
    if (!rows || !rows.length) return '<div style="color:var(--dim);font-size:12px">暂无数据</div>';
    var th = headers.map(function (h) { return '<th>' + h + '</th>'; }).join('');
    var tr = rows.map(function (r) {
      return '<tr>' + r.map(function (c) { return '<td>' + c + '</td>'; }).join('') + '</tr>';
    }).join('');
    return '<div style="overflow-x:auto"><table class="tbl"><thead><tr>' + th + '</tr></thead><tbody>' + tr + '</tbody></table></div>';
  }

  function leaderCols(list) {
    var groups = {};
    (list || []).forEach(function (x) {
      var k = x.board >= 4 ? x.board + '板' : (x.board === 3 ? '3板' : (x.board === 2 ? '2板' : '首板'));
      (groups[k] = groups[k] || []).push(x);
    });
    var order = Object.keys(groups).sort(function (a, b) {
      var va = a === '首板' ? 0 : parseInt(a, 10);
      var vb = b === '首板' ? 0 : parseInt(b, 10);
      return vb - va;
    });
    if (!order.length) return '<div style="color:var(--dim)">暂无涨停数据</div>';
    return order.map(function (k) {
      var items = groups[k].map(function (x) {
        return '<div class="leader"><div><div class="ln">' + esc(x.name) + '</div>' +
          '<div class="ls" title="' + esc(x.sector || '') + '">' + esc(x.reason || x.sector || '') + '</div></div>' +
          '<div class="lr"><div class="lp up">' + sgn(x.pct, 1, '%') + '</div>' +
          '<div class="lseal">封单 ' + num(x.seal, 2) + ' 亿</div></div></div>';
      }).join('');
      return '<div class="board-col"><h4>' + k + '（' + groups[k].length + '）</h4>' + items + '</div>';
    }).join('');
  }

  /* ---------------- sections ---------------- */
  var idxHtml = (D.indices || []).map(function (x) {
    return '<div class="card idx"><div class="name">' + esc(x.name) + '</div>' +
      '<div class="close ' + cls(x.pct) + '">' + num(x.close, 2) + '</div>' +
      '<div class="row"><span class="pct ' + cls(x.pct) + '">' + sgn(x.pct, 2, '%') + '</span>' +
      '<span class="amt">成交 ' + (x.amount == null ? '—' : num(x.amount, 0) + ' 亿') + '</span></div></div>';
  }).join('');

  var b = D.breadth;
  var flags = (D.sentiment.flags || []).map(function (f) {
    return '<span class="flag">' + esc(f) + '</span>';
  }).join('');

  var overview = '<section id="overview"><div class="sec-head"><h2>市场概览</h2>' +
    '<span class="hint">' + esc(D.date) + ' ' + esc(D.weekday) + '</span></div>' +
    '<div class="grid g4">' + idxHtml + '</div></section>';

  var sentiment = '<section id="sentiment"><div class="sec-head"><h2>情绪温度</h2>' +
    '<span class="hint">涨停 / 跌停 / 炸板 / 连板高度综合打分</span></div>' +
    '<div class="card"><div class="gauge-wrap">' +
    '<div class="gauge" style="--gs:' + D.sentiment.score + ';--gc:' + scoreColor(D.sentiment.score) + '">' +
    '<div class="inner"><div class="score" style="color:' + scoreColor(D.sentiment.score) + '">' + D.sentiment.score + '</div>' +
    '<div class="lab">情绪温度 / 100</div></div></div>' +
    '<div class="gauge-side"><div class="stage-line">' + esc(D.sentiment.stage) + '期' +
    '<span class="badge ' + stageClass(D.sentiment.stage) + '" style="margin-left:10px;font-size:11px;padding:3px 10px">' +
    esc(D.sentiment.stage) + '</span></div>' +
    '<div class="desc">' + descText(D.sentiment.stage) + '</div>' +
    '<div class="flags">' + flags + '</div></div></div>' +
    '<div class="metrics">' +
    metric('涨停', b.limit_up, '家', 'up', '昨日 ' + (b.prev_limit_up || '—') + ' 家') +
    metric('跌停', b.limit_down, '家', 'down', '亏钱效应') +
    metric('炸板率', b.broken_rate, '%', b.broken_rate >= 35 ? 'down' : '', b.broken + ' 家炸板') +
    metric('最高板', b.max_board, '板', 'up', '连板 ' + b.lianban + ' 家') +
    metric('连板晋级率', b.promotion_rate, '%', '', '昨涨停→今连板') +
    metric('涨跌家数', num(b.up, 0) + ' / ' + num(b.down, 0), '', '', (b.stale ? ('缓存 ' + (b.breadth_date || '')) : ('平盘 ' + b.flat + ' 家'))) +
    '</div></div></section>';

  var futuresHtml = (D.futures || []).map(function (f) {
    return '<div class="kv"><span class="k">' + esc(f.name) + '（' + esc(f.spot_name) + '）</span>' +
      '<span class="v ' + cls(f.basis) + '">' + sgn(f.basis, 1, ' 点') + ' / ' + sgn(f.basis_pct, 2, '%') + '</span></div>';
  }).join('');

  var money = '<section id="money"><div class="sec-head"><h2>资金与杠杆</h2>' +
    '<span class="hint">成交额 / 两融 / 期指基差</span></div><div class="grid g4">' +
    '<div class="card"><h3>两市成交额</h3><div class="money-row"><span class="big">' +
    (D.money.total_amount == null ? '—' : num(D.money.total_amount, 0)) + '</span>' +
    '<span class="chg ' + cls(D.money.amount_chg) + '">' +
    (D.money.amount_chg == null ? '' : sgn(D.money.amount_chg, 0, ' 亿') +
      (D.money.amount_chg_pct == null ? '' : ' / ' + sgn(D.money.amount_chg_pct, 1, '%'))) + '</span></div>' +
    '<div class="watch-note">沪 + 深，单位：亿元</div></div>' +
    '<div class="card"><h3>两融余额</h3><div class="money-row"><span class="big">' +
    (D.money.margin_balance == null ? '—' : num(D.money.margin_balance, 0)) + '</span></div>' +
    '<div class="watch-note">' + esc(D.money.margin_date || '') + ' · 单位：亿元</div></div>' +
    '<div class="card"><h3>融资净买入</h3><div class="money-row"><span class="big ' + cls(D.money.fin_net_buy) + '">' +
    (D.money.fin_net_buy == null ? '—' : sgn(D.money.fin_net_buy, 1, ' 亿')) + '</span></div>' +
    '<div class="watch-note">杠杆资金当日净流入</div></div>' +
    '<div class="card"><h3>股指期货基差</h3>' + futuresHtml +
    '<div class="watch-note">负值=贴水，越大越谨慎</div></div></div></section>';

  var sectors = '<section id="sectors"><div class="sec-head"><h2>热点板块</h2>' +
    '<span class="hint">同花顺行业 / 概念，按涨幅与主力净额</span></div>' +
    '<div class="grid g23">' +
    '<div class="card"><h3>行业涨幅 TOP10</h3><div class="bar-list">' + barList(D.sectors.slice(0, 10), 'pct', 'red') + '</div></div>' +
    '<div class="card"><h3>行业主力净流入</h3><div style="color:var(--dim);font-size:11.5px;margin:2px 0 8px">TOP5</div>' +
    '<div class="bar-list">' + barList(D.sectors_net_top.slice(0, 5), 'net', 'blue') + '</div>' +
    '<div style="color:var(--dim);font-size:11.5px;margin:14px 0 8px">流出前5</div>' +
    '<div class="bar-list">' + barList(D.sectors_net_bottom.slice(0, 5), 'net', 'green', true) + '</div></div></div>' +
    '<div class="grid g2" style="margin-top:14px">' +
    '<div class="card"><h3>概念涨幅 TOP10</h3>' + table(
      ['概念', '涨幅', '净额(亿)', '领涨股'],
      D.concepts.slice(0, 10).map(function (x) {
        return ['<span class="nm">' + esc(x.name) + '</span>', pctCell(x.pct), sgn(x.net, 1), esc(x.leader)];
      })
    ) + '</div>' +
    '<div class="card"><h3>概念主力净流入 TOP8</h3>' + table(
      ['概念', '净额(亿)', '涨幅', '领涨股'],
      D.concepts_net_top.slice(0, 8).map(function (x) {
        return ['<span class="nm">' + esc(x.name) + '</span>', sgn(x.net, 1), pctCell(x.pct), esc(x.leader)];
      })
    ) + '</div></div></section>';

  var stocks = '<section id="stocks"><div class="sec-head"><h2>个股主力净流入 TOP10</h2>' +
    '<span class="hint">同花顺资金流，单位：亿元</span></div><div class="card">' + table(
      ['股票', '涨跌幅', '主力净额', '成交额', '换手'],
      (D.stock_flows || []).map(function (x) {
        return ['<span class="nm">' + esc(x.name) + '</span><span class="code">' + esc(x.code) + '</span>',
          pctCell(x.pct), sgn(x.net, 2), num(x.amount, 1), num(x.turnover, 1) + '%'];
      })
    ) + '</div></section>';

  var ldHtml = (D.limit_down_list && D.limit_down_list.length) ?
    '<div class="card" style="margin-top:14px"><h3>跌停股（' + D.limit_down_list.length + '）</h3>' +
    D.limit_down_list.map(function (x) {
      return '<span class="chip" style="background:rgba(18,183,106,.1);border-color:rgba(18,183,106,.3);color:#6ee7b7">' +
        esc(x.name) + ' ' + sgn(x.pct, 1, '%') + '</span>';
    }).join('') + '</div>' : '';

  var leaders = '<section id="leaders"><div class="sec-head"><h2>龙头梯队</h2>' +
    '<span class="hint">按连板高度排序，封单单位：亿元</span></div>' +
    '<div class="card"><div class="leader-grid">' + leaderCols(D.leaders || []) + '</div></div>' + ldHtml + '</section>';

  var rn = D.reason_news || {};
  function newsLine(n) {
    var txt = n.url ? '<a href="' + esc(n.url) + '" target="_blank" rel="noopener">' + esc(n.text) + '</a>'
      : '<span>' + esc(n.text) + '</span>';
    var k = n.kind === '催化' ? '<span class="nk k1">催化</span>' : (n.kind === '盘面' ? '<span class="nk">盘面</span>' : '');
    return '<div class="news-line"><span class="nt">' + esc(String(n.time || '').slice(5, 16)) + '</span>' + k + txt + '</div>';
  }
  function supLine(s, signal) {
    var parts = [];
    if (s.pct != null) parts.push('板块 ' + (s.pct >= 0 ? '+' : '') + Number(s.pct).toFixed(2) + '%');
    if (s.net != null) parts.push('主力' + (s.net >= 0 ? '净流入 ' : '净流出 ') + Math.abs(s.net) + ' 亿');
    if (s.up != null && s.down != null) parts.push('涨跌 ' + s.up + ':' + s.down);
    if (s.n_up) parts.push('板块涨停 ' + s.n_up + ' 家');
    if (s.cont) parts.push('连板 ' + s.cont + ' 家');
    var cls = signal === '共振' ? 's1' : (signal === '走弱' ? 's3' : 's2');
    var sig = signal ? '<span class="sg ' + cls + '">' + esc(signal) + '</span>' : '';
    return '<div class="sup"><span class="bd">' + esc(s.board) + '</span>' +
      parts.map(function (p) { return '<span>' + p + '</span>'; }).join('') + sig + '</div>';
  }
  function clip(t, n) { t = String(t || ''); return t.length > n ? t.slice(0, n - 2) + '…' : t; }
  var reasonRows = (rn.groups || []).slice(0, 10).map(function (g) {
    var s = g.support || {};
    var facts = ['涨停 ' + (s.n || 0) + ' 家'];
    if ((s.max_board || 1) > 1) facts.push('最高 ' + s.max_board + ' 板');
    if (s.seal) facts.push('封单 ' + s.seal + ' 亿');
    return '<div class="reason-row"><div class="reason-head"><span class="chip">' + esc(g.name) + '</span>' +
      '<span class="facts">' + facts.join(' · ') + '</span>' +
      '<span class="stocks">' + esc((g.stocks || []).join('、')) + '</span></div>' +
      (s.board ? supLine(s, g.signal) : '') +
      (g.logic ? '<div class="logic">' + esc(g.logic) + '</div>' : '') +
      (g.driver && g.driver.text ? '<div class="drv"><b>' + esc(g.driver.name) + '</b> ' +
        esc(clip(g.driver.text, 120)) + '</div>' : '') +
      ((g.news || []).length ? (g.news || []).map(newsLine).join('')
        : '<div class="none">今天没有找到有事实或资金支撑的催化</div>') + '</div>';
  }).join('');
  var feedRows = (rn.news || []).slice(0, 12).map(newsLine).join('');
  var newsSec = '<section id="news"><div class="sec-head"><h2>消息面</h2><span class="hint">' +
    esc(rn.window || '涨停原因 × 新浪 7×24 快讯') + '</span></div>' +
    '<div class="grid g2"><div class="card"><h3>涨停原因 TOP10</h3>' +
    (reasonRows || '<div style="color:var(--dim);font-size:12px">暂无涨停原因数据</div>') + '</div>' +
    '<div class="card"><h3>相关快讯</h3>' +
    (feedRows || '<div style="color:var(--dim);font-size:12px">暂无匹配快讯</div>') + '</div></div></section>';

  var lhb = '<section id="lhb"><div class="sec-head"><h2>龙虎榜</h2>' +
    '<span class="hint">' + ((D.lhb && D.lhb.date) ? esc(D.lhb.date) + ' · ' : '') + '机构 / 游资席位，单位：亿元</span></div><div class="grid g2">' +
    '<div class="card"><h3>净买入前列</h3>' + table(
      ['股票', '涨跌幅', '净买入', '上榜原因'],
      ((D.lhb && D.lhb.top_buy) || []).map(function (x) {
        return ['<span class="nm">' + esc(x.name) + '</span><span class="code">' + esc(x.code) + '</span>',
          pctCell(x.pct), '<span class="up">' + sgn(x.net, 2) + '</span>',
          '<span style="color:var(--muted);font-size:11.5px">' + esc(x.reason) + '</span>'];
      })
    ) + '</div>' +
    '<div class="card"><h3>净卖出前列</h3>' + table(
      ['股票', '涨跌幅', '净卖出', '上榜原因'],
      ((D.lhb && D.lhb.top_sell) || []).map(function (x) {
        return ['<span class="nm">' + esc(x.name) + '</span><span class="code">' + esc(x.code) + '</span>',
          pctCell(x.pct), '<span class="down">' + sgn(x.net, 2) + '</span>',
          '<span style="color:var(--muted);font-size:11.5px">' + esc(x.reason) + '</span>'];
      })
    ) + '</div></div></section>';

  var watch = '<section id="watch"><div class="sec-head"><h2>自选股</h2>' +
    '<span class="hint">可在 config.json 中增删</span></div><div class="card">' + table(
      ['股票', '收盘', '涨跌幅', 'MA5', 'MA10', '信号', '关键位'],
      (D.watchlist || []).map(function (x) {
        var tag = x.signal === '强势' ? 'strong' : (x.signal === '走弱' ? 'weak' : 'mid');
        return ['<span class="nm">' + esc(x.name) + '</span><span class="code">' + esc(x.code) + '</span>',
          num(x.close, 2), pctCell(x.pct), num(x.ma5, 2), num(x.ma10, 2),
          '<span class="tag ' + tag + '">' + esc(x.signal) + '</span>',
          '<span style="color:var(--muted);font-size:11.5px">' + esc(x.level) + '</span>'];
      })
    ) + '<div class="watch-note">信号规则：跌破 MA5 且当日下跌=走弱；跌破 MA5=转弱；站上 MA5 且上涨=强势。仅作纪律提醒，不构成买卖建议。</div></div></section>';

  var advice = '<section id="advice"><div class="sec-head"><h2>次日策略</h2>' +
    '<span class="hint">规则引擎生成，可自行修正</span></div><div class="card"><div class="advice">' +
    '<div><div class="pos-big">' + esc(D.advice.position) + '</div><div class="pos-lab">建议总仓位</div></div>' +
    '<div><div style="color:var(--muted);font-size:12px">关注方向</div><div class="chips">' +
    (D.advice.focus || []).map(function (f) { return '<span class="chip">' + esc(f) + '</span>'; }).join('') +
    '</div><div style="color:var(--muted);font-size:12px">风险提示</div><ul class="risks">' +
    (D.advice.risks || []).map(function (r) { return '<li>' + esc(r) + '</li>'; }).join('') +
    '</ul><blockquote>' + esc(D.advice.summary) + '</blockquote></div></div></div></section>';

  var history = '<section id="history"><div class="sec-head"><h2>历史趋势</h2>' +
    '<span class="hint">柱顶数字为涨停/跌停家数，黄线为情绪温度</span></div><div class="card">' +
    '<div class="chart-box"><canvas id="histChart"></canvas></div>' +
    '<div class="legend"><span><i style="background:#f04438"></i>涨停家数</span>' +
    '<span><i style="background:#12b76a"></i>跌停家数</span>' +
    '<span><i style="background:#f5b544"></i>情绪温度</span></div></div></section>';

  var M = window.ASHARE_MORNING;
  var morning = '';
  if (M && M.themes) {
    var pv = M.prev || {};
    var meta = '<div class="m-meta">' +
      '<span>上一交易日 <b>' + esc(pv.date) + '</b></span>' +
      '<span>情绪 <b>' + num(pv.score) + '</b> ' + esc(pv.stage || '') + '</span>' +
      '<span>涨停 <b>' + num(pv.limit_up) + '</b> / 跌停 <b>' + num(pv.limit_down) + '</b></span>' +
      '<span>最高板 <b>' + num(pv.max_board) + '</b></span>' +
      (pv.amount ? '<span>成交额 <b>' + num(pv.amount) + '</b> 亿' +
        (pv.amount_chg_pct != null ? '（' + sgn(pv.amount_chg_pct, 1, '%') + '）' : '') + '</span>' : '') +
      (pv.position ? '<span>参考仓位 <b>' + esc(pv.position) + '</b></span>' : '') +
      '</div>';
    var morningCards = (M.themes || []).map(function (t) {
      var lv = t.level === '强' ? 'l1' : (t.level === '中' ? 'l2' : 'l3');
      var news = (t.news || []).map(function (n) {
        return '<div class="news-line"><span class="nt">' + esc(n.time) + '</span>' +
          (n.url ? '<a href="' + esc(n.url) + '" target="_blank" rel="noreferrer">' + esc(n.text) + '</a>'
                 : '<span>' + esc(n.text) + '</span>') + '</div>';
      }).join('');
      var stocks = (t.stocks || []).map(function (s) {
        return '<span class="m-stock">' + esc(s.name) + '<i>' + esc(s.code) + '</i></span>';
      }).join('');
      return '<div class="m-card"><div class="m-head"><b>' + esc(t.name) + '</b>' +
        '<span class="m-lvl ' + lv + '">' + esc(t.level) + '预期</span>' +
        '<span class="m-stage">' + esc(t.stage) + '</span></div>' +
        news + (stocks ? '<div class="m-stocks">' + stocks + '</div>' : '') +
        '<div class="logic">' + esc(t.logic) + '</div>' +
        '<div class="drv"><b>观察点</b>：' + esc(t.watch) + '</div></div>';
    }).join('');
    var planRows = (M.plan || []).map(function (x) {
      return '<div class="row"><b>' + esc(x.title) + '</b>' + esc(x.text) + '</div>';
    }).join('');
    var riskRows = (M.risks || []).map(function (r) { return '<li>' + esc(r) + '</li>'; }).join('');
    morning = '<section id="morning"><div class="sec-head"><h2>早盘策略</h2><span class="hint">' +
      esc(M.date + ' ' + (M.weekday || '')) + ' · 生成 ' + esc(M.generated_at) +
      ' · 窗口 ' + esc(M.window || '') + '</span></div>' +
      '<div class="card" style="margin-bottom:12px">' + meta + '</div>' +
      '<div class="m-grid">' + morningCards + '</div>' +
      '<div class="grid g2" style="margin-top:12px">' +
      '<div class="card"><h3>今日操作计划</h3><div class="m-plan">' + planRows + '</div></div>' +
      '<div class="card"><h3>风险提示</h3><ul class="risks">' + riskRows + '</ul></div></div></section>';
  } else {
    morning = '<section id="morning"><div class="sec-head"><h2>早盘策略</h2>' +
      '<span class="hint">尚未生成</span></div>' +
      '<div class="card"><p>还没有早盘数据。运行 <code>python collect.py --morning</code>，' +
      '或等工作日 08:45 的自动任务（云端为 GitHub Actions）生成后再刷新。</p></div></section>';
  }

  main.innerHTML = [morning, overview, sentiment, money, sectors, stocks, leaders, newsSec, lhb, watch, advice, history].join('');

  document.getElementById('footer').innerHTML =
    '<div>数据来源：东方财富（涨停 / 跌停 / 炸板池、龙虎榜、两融）、同花顺（涨停原因、行业 / 概念 / 个股资金流）、新浪财经（指数、K线、期指、7×24 快讯）。</div>' +
    '<div>情绪温度 = 涨停 35% + 跌停 25% + 最高板 25% + 连板家数 15%，为简化打分，仅用于横向比较。</div>' +
    '<div>本页面由本地脚本生成，数据可能存在延迟或缺失；所有内容不构成投资建议，据此操作风险自负。</div>' +
    '<div id="toolbar" style="margin-top:10px"><button class="btn" onclick="window.print()">打印 / 另存 PDF</button> ' +
    '<button class="btn" onclick="exportSingle()">导出单文件 HTML</button></div>';

  /* ---------------- export single file ---------------- */
  window.exportSingle = function () {
    try {
      var clone = document.documentElement.cloneNode(true);
      var srcCanvas = document.getElementById('histChart');
      var dstCanvas = clone.querySelector('#histChart');
      if (srcCanvas && dstCanvas && srcCanvas.toDataURL) {
        var img = document.createElement('img');
        img.src = srcCanvas.toDataURL('image/png');
        img.style.width = '100%';
        img.style.display = 'block';
        dstCanvas.parentNode.replaceChild(img, dstCanvas);
      }
      var toolbar = clone.querySelector('#toolbar');
      if (toolbar) toolbar.parentNode.removeChild(toolbar);
      Array.prototype.forEach.call(clone.querySelectorAll('script'), function (s) { s.remove(); });
      var html = '<!DOCTYPE html>\n' + clone.outerHTML;
      var blob = new Blob([html], { type: 'text/html;charset=utf-8' });
      var a = document.createElement('a');
      a.href = URL.createObjectURL(blob);
      a.download = 'A股复盘_' + D.date + '.html';
      document.body.appendChild(a);
      a.click();
      document.body.removeChild(a);
      setTimeout(function () { URL.revokeObjectURL(a.href); }, 2000);
    } catch (e) {
      alert('导出失败：' + e.message);
    }
  };

  /* ---------------- history chart ---------------- */
  function drawHistory() {
    var cv = document.getElementById('histChart');
    if (!cv) return;
    var dpr = window.devicePixelRatio || 1;
    var W = cv.clientWidth || 800, Ht = 280;
    // 窄屏少画几天，保证柱顶数字不重叠
    var rows = (H || []).slice(W < 520 ? -10 : -20);
    if (rows.length < 2) {
      cv.parentNode.innerHTML = '<div style="color:var(--dim);font-size:12px;padding:30px 0;text-align:center">历史数据不足，明日起自动累积</div>';
      return;
    }
    cv.width = W * dpr;
    cv.height = Ht * dpr;
    cv.style.height = Ht + 'px';
    var g = cv.getContext('2d');
    g.scale(dpr, dpr);
    g.clearRect(0, 0, W, Ht);

    var padL = 38, padR = 14, padT = 16, padB = 26;
    var innerW = W - padL - padR;
    var lineH = (Ht - padT - padB) * 0.62;
    var barTop = padT + lineH + 16;
    var barH = Ht - padB - barTop;
    var n = rows.length;
    var step = innerW / n;

    g.strokeStyle = 'rgba(29,41,64,.7)';
    g.lineWidth = 1;
    [0, 25, 50, 75, 100].forEach(function (v) {
      var y = padT + lineH * (1 - v / 100);
      g.beginPath();
      g.moveTo(padL, y);
      g.lineTo(W - padR, y);
      g.stroke();
      g.fillStyle = '#5f708c';
      g.font = '10px sans-serif';
      g.textAlign = 'right';
      g.fillText(String(v), padL - 6, y + 3);
    });

    var maxCnt = Math.max.apply(null, rows.map(function (r) {
      return Math.max(r.limit_up || 0, r.limit_down || 0);
    }).concat([1]));

    rows.forEach(function (r, i) {
      var x = padL + step * i + step * 0.22;
      var w = Math.max(2, step * 0.22);
      var up = r.limit_up || 0, dn = r.limit_down || 0;
      var uh = up / maxCnt * barH;
      var dh = dn / maxCnt * barH;
      g.fillStyle = 'rgba(240,68,56,.55)';
      g.fillRect(x, Ht - padB - uh, w, uh);
      g.fillStyle = 'rgba(18,183,106,.7)';
      g.fillRect(x + w + 1, Ht - padB - dh, w, dh);

      // 柱顶标“涨停/跌停”家数，红绿与图例一致
      if (up || dn) {
        var fs = W < 520 ? 9 : 10;
        g.font = '600 ' + fs + 'px -apple-system,"Segoe UI",sans-serif';
        var uT = String(up), dT = String(dn);
        var wu = g.measureText(uT).width, wd = g.measureText(dT).width;
        var total = wu + 3 + wd;
        var cx = x + w + 0.5;
        var ty = Ht - padB - Math.max(uh, dh) - 4;
        g.textAlign = 'left';
        g.fillStyle = '#ff8b80';
        g.fillText(uT, cx - total / 2, ty);
        g.fillStyle = '#8b9ab5';
        g.fillText('/', cx - total / 2 + wu + 1.5, ty);
        g.fillStyle = '#4bd08e';
        g.fillText(dT, cx - total / 2 + wu + 3, ty);
      }
    });

    var pts = rows.map(function (r, i) {
      return [padL + step * i + step * 0.5, padT + lineH * (1 - (r.score || 0) / 100)];
    });
    g.beginPath();
    pts.forEach(function (p, i) { i ? g.lineTo(p[0], p[1]) : g.moveTo(p[0], p[1]); });
    g.strokeStyle = '#f5b544';
    g.lineWidth = 2;
    g.stroke();
    pts.forEach(function (p) {
      g.beginPath();
      g.arc(p[0], p[1], 2.6, 0, Math.PI * 2);
      g.fillStyle = '#f5b544';
      g.fill();
    });

    var every = Math.ceil(n / 6);
    var shownIdx = [];
    for (var i = 0; i < n; i++) {
      if (i % every === 0 && n - 1 - i >= Math.min(2, every)) shownIdx.push(i);
    }
    shownIdx.push(n - 1);
    g.fillStyle = '#5f708c';
    g.font = '10px sans-serif';
    g.textAlign = 'center';
    shownIdx.forEach(function (i) {
      g.fillText(String(rows[i].date || '').slice(5), padL + step * i + step * 0.5, Ht - 8);
    });
  }

  drawHistory();
  var rt;
  window.addEventListener('resize', function () {
    clearTimeout(rt);
    rt = setTimeout(drawHistory, 200);
  });
})();
