(() => {
  const el = id => document.getElementById(id)
  const panel = el('diag-panel')
  if (!panel) return
  const fmt = (v, pct = false) => {
    if (v == null || Number.isNaN(v)) return '—'
    return pct ? (v * 100).toFixed(2) + '%' : Number(v).toFixed(2)
  }
  const esc = s => String(s ?? '').replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]))
  let currentData = null
  let tip = el('chart-tip')
  if (!tip) {
    tip = document.createElement('div')
    tip.id = 'chart-tip'
    tip.hidden = true
    document.body.append(tip)
  }
  const showTip = (e, text) => {
    tip.textContent = text
    tip.hidden = false
    const x = Math.min(window.innerWidth - 320, e.clientX + 12)
    const y = Math.min(window.innerHeight - 120, e.clientY + 12)
    tip.style.left = Math.max(8, x) + 'px'
    tip.style.top = Math.max(8, y) + 'px'
  }
  const hideTip = () => { tip.hidden = true }

  function svgHistCdf(box, dist, title, xLabel) {
    if (!dist || !dist.counts || !dist.counts.length) {
      box.innerHTML = `<small>${esc(title)}：样本不足</small>`
      return
    }
    const W = 480, H = 200, pl = 42, pr = 40, pt = 22, pb = 30
    const cw = W - pl - pr, ch = H - pt - pb
    const maxC = Math.max(...dist.counts, 1)
    const n = dist.counts.length
    const bw = cw / n
    let bars = '', pts = ''
    for (let i = 0; i < n; i++) {
      const c = dist.counts[i], cdf = dist.cdf[i]
      const bh = (c / maxC) * ch
      const bx = pl + i * bw
      const by = pt + ch - bh
      const lo = dist.edges[i].toFixed(1), hi = dist.edges[i + 1].toFixed(1)
      const label = `${title}\n区间: [${lo}, ${hi})\n样本数: ${c}\n累积分布: ${(cdf*100).toFixed(1)}%`
      bars += `<rect x="${bx.toFixed(1)}" y="${by.toFixed(1)}" width="${Math.max(1, bw - 1).toFixed(1)}" height="${bh.toFixed(1)}" fill="var(--a)" opacity="0.72" data-t="${esc(label)}"/>`
      pts += `${(bx + bw / 2).toFixed(1)},${(pt + ch - cdf * ch).toFixed(1)} `
    }
    const ticks = [0, Math.floor(n/2), n].map(i => {
      const tx = pl + (i / n) * cw
      return `<text x="${tx.toFixed(1)}" y="${H - 8}" text-anchor="middle">${dist.edges[i].toFixed(1)}</text>`
    }).join('')
    box.innerHTML = `<svg class="series" viewBox="0 0 ${W} ${H}">
      <text x="${pl}" y="13">${esc(title)} (n=${dist.n})</text>
      <text x="${W - pr}" y="13" text-anchor="end">CDF %</text>
      <line x1="${pl}" y1="${pt+ch}" x2="${W-pr}" y2="${pt+ch}" stroke="var(--edge)"/>
      ${bars}
      <polyline points="${pts}" fill="none" stroke="var(--gold)" stroke-width="1.8"/>
      <text x="4" y="${pt+8}">${maxC}</text><text x="4" y="${pt+ch}">0</text>
      <text x="${W-4}" y="${pt+8}" text-anchor="end">100%</text>
      ${ticks}
      <text x="${pl + cw/2}" y="${H-1}" text-anchor="middle" style="font-size:10px">${esc(xLabel)}</text>
    </svg>`
    box.querySelectorAll('[data-t]').forEach(node => {
      node.onmouseenter = e => showTip(e, node.dataset.t)
      node.onmousemove = e => showTip(e, node.dataset.t)
      node.onmouseleave = hideTip
    })
  }

  function svgTimeSeries(box, ts, yrs) {
    if (!ts || !ts.length) { box.innerHTML = '<small>无时间序列</small>'; return }
    const slice = yrs === '10' ? ts : ts.slice(-12 * Number(yrs))
    const vals = slice.flatMap(r => [r.med, r.mw, r.agg_l].filter(v => v != null && v > 0))
    if (!vals.length) { box.innerHTML = '<small>无有效倍数</small>'; return }
    const maxV = Math.min(Math.max(...vals), 200)
    const minV = 0
    const W = 540, H = 220, pl = 42, pr = 16, pt = 22, pb = 28
    const cw = W - pl - pr, ch = H - pt - pb
    const xy = (i, v) => `${(pl + i / Math.max(slice.length - 1, 1) * cw).toFixed(1)},${(pt + ch - Math.min(v, maxV) / (maxV - minV || 1) * ch).toFixed(1)}`
    const line = (key, color) => {
      let d = ''
      slice.forEach((r, i) => {
        if (r[key] != null && r[key] > 0) d += (d ? 'L' : 'M') + xy(i, r[key])
      })
      return d ? `<path d="${d}" fill="none" stroke="${color}" stroke-width="1.8"/>` : ''
    }
    const dots = slice.map((r, i) => {
      if (r.med == null) return ''
      const [cx, cy] = xy(i, r.med).split(',')
      const label = `${r.d}\n有效样本: ${r.n}/${r.n_all}\n中位PE: ${fmt(r.med)}\n市值加权中位PE: ${fmt(r.mw)}\n整体PE(含亏): ${fmt(r.agg_l)}\n营收增速中位: ${fmt(r.g, true)}`
      return `<circle cx="${cx}" cy="${cy}" r="3" fill="var(--a)" opacity="0.2" data-t="${esc(label)}"/>`
    }).join('')
    box.innerHTML = `<svg class="series" viewBox="0 0 ${W} ${H}">
      <text x="${pl}" y="13">历史 PE 走势 · 青=中位 / 金=市值加权 / 灰=整体(含亏)</text>
      <line x1="${pl}" y1="${pt+ch}" x2="${W-pr}" y2="${pt+ch}" stroke="var(--edge)"/>
      <text x="4" y="${pt+8}">${maxV.toFixed(0)}x</text><text x="4" y="${pt+ch}">0x</text>
      ${line('agg_l', '#97abc1')}${line('mw', 'var(--gold)')}${line('med', 'var(--a)')}
      ${dots}
      <text x="${pl}" y="${H-8}">${slice[0].d}</text>
      <text x="${W-pr}" y="${H-8}" text-anchor="end">${slice[slice.length-1].d}</text>
    </svg>`
    box.querySelectorAll('[data-t]').forEach(node => {
      node.onmouseenter = e => showTip(e, node.dataset.t)
      node.onmousemove = e => showTip(e, node.dataset.t)
      node.onmouseleave = hideTip
    })
  }

  function svgScatter(box, pts, xKey, yKey, title, xLbl, yLbl, diagLine = false) {
    const valid = (pts || []).filter(p => p[xKey] != null && p[yKey] != null)
    if (valid.length < 5) { box.innerHTML = `<small>${esc(title)}：样本不足</small>`; return }
    const xs = valid.map(p => p[xKey]), ys = valid.map(p => p[yKey])
    let x0 = Math.min(...xs), x1 = Math.max(...xs), y0 = Math.min(...ys), y1 = Math.max(...ys)
    if (diagLine) { x0 = y0 = Math.min(x0, y0); x1 = y1 = Math.max(x1, y1) }
    const W = 380, H = 200, pl = 42, pr = 14, pt = 22, pb = 28
    const cw = W - pl - pr, ch = H - pt - pb
    const sx = v => pl + (v - x0) / (x1 - x0 || 1) * cw
    const sy = v => pt + ch - (v - y0) / (y1 - y0 || 1) * ch
    const circles = valid.map(p => {
      const label = `代码: ${p.c} (${p.d})\nPE: ${p.pe}x  ROE: ${fmt(p.roe, true)}\n增速: ${fmt(p.g, true)}  市值: ${p.mc ?? '—'}亿\n拟合logPE: ${p.fit}  残差: ${p.res}`
      return `<circle cx="${sx(p[xKey]).toFixed(1)}" cy="${sy(p[yKey]).toFixed(1)}" r="2.6" fill="var(--a)" opacity="0.58" data-t="${esc(label)}"/>`
    }).join('')
    const refLine = diagLine ? `<line x1="${sx(x0)}" y1="${sy(y0)}" x2="${sx(x1)}" y2="${sy(y1)}" stroke="var(--gold)" stroke-dasharray="4 3"/>` : ''
    box.innerHTML = `<svg class="series" viewBox="0 0 ${W} ${H}">
      <text x="${pl}" y="13">${esc(title)} (抽样 ${valid.length})</text>
      <line x1="${pl}" y1="${pt+ch}" x2="${W-pr}" y2="${pt+ch}" stroke="var(--edge)"/>
      <line x1="${pl}" y1="${pt}" x2="${pl}" y2="${pt+ch}" stroke="var(--edge)"/>
      ${refLine}${circles}
      <text x="${pl}" y="${H-8}">${x0.toFixed(2)}</text>
      <text x="${W-pr}" y="${H-8}" text-anchor="end">${x1.toFixed(2)}</text>
      <text x="3" y="${pt+8}">${y1.toFixed(1)}</text><text x="3" y="${pt+ch}">${y0.toFixed(1)}</text>
      <text x="${pl+cw/2}" y="${H-1}" text-anchor="middle" style="font-size:10px">${esc(xLbl)} vs ${esc(yLbl)}</text>
    </svg>`
    box.querySelectorAll('[data-t]').forEach(node => {
      node.onmouseenter = e => showTip(e, node.dataset.t)
      node.onmousemove = e => showTip(e, node.dataset.t)
      node.onmouseleave = hideTip
    })
  }

  function svgLoss(box, trace) {
    if (!trace || !trace.length) { box.innerHTML = '<small>无迭代曲线</small>'; return }
    const W = 380, H = 160, pl = 48, pr = 14, pt = 22, pb = 24
    const cw = W - pl - pr, ch = H - pt - pb
    const mn = Math.min(...trace), mx = Math.max(...trace)
    const pts = trace.map((v, i) => `${(pl + i / Math.max(trace.length - 1, 1) * cw).toFixed(1)},${(pt + ch - (v - mn) / (mx - mn || 1) * ch).toFixed(1)}`).join(' ')
    box.innerHTML = `<svg class="series" viewBox="0 0 ${W} ${H}">
      <text x="${pl}" y="13">Huber IRLS 损失函数收敛曲线 (${trace.length} 步)</text>
      <line x1="${pl}" y1="${pt+ch}" x2="${W-pr}" y2="${pt+ch}" stroke="var(--edge)"/>
      <polyline points="${pts}" fill="none" stroke="var(--a)" stroke-width="2"/>
      <text x="4" y="${pt+8}">${mx.toFixed(0)}</text><text x="4" y="${pt+ch}">${mn.toFixed(0)}</text>
      <text x="${pl}" y="${H-6}">1</text><text x="${W-pr}" y="${H-6}" text-anchor="end">${trace.length}</text>
    </svg>`
  }

  function renderWeightTable(d, winKey) {
    const w = d.windows[winKey]
    if (!w) return '<p>该窗口样本不足</p>'
    const rows = [
      ['公司月等权 Huber', w.equal_month],
      ['每家企业等权 Huber', w.firm_equal],
      ['每月等权 Huber', w.month_equal],
      ['市值加权 Huber', w.mcap_weighted],
      ['正盈利加权 Huber', w.earn_weighted],
      ['营收加权 Huber', w.rev_weighted],
      ['公司 PE 中位数', w.pe_median],
      ['公司 PE 几何平均', w.pe_geom],
      ['公司 PE 算术平均', w.pe_mean],
      ['行业整体 PE (含亏损)', w.agg_incl_loss],
      ['行业整体 PE (仅正盈利)', w.agg_pos_only],
    ]
    return `<p>窗口 ${winKey === '10' ? '全部可用(最长9年)' : winKey + '年'}：${w.firms} 家企业 · ${w.rows} 个有效公司月</p>
      <table><thead><tr><th>权重 / 统计口径</th><th>PE 倍数</th></tr></thead><tbody>
      ${rows.map(([k, v]) => `<tr><td>${k}</td><td>${fmt(v)}</td></tr>`).join('')}</tbody></table>`
  }

  function renderGroupTable(groups) {
    const block = (title, rows) => rows && rows.length
      ? `<div><h4>${title}</h4><table><thead><tr><th>分组</th><th>样本</th><th>绝对误差中位</th><th>方向偏差中位</th></tr></thead><tbody>${rows.map(r => `<tr><td>${esc(r.g)}</td><td>${r.n}</td><td>${fmt(r.mdape, true)}</td><td>${fmt(r.bias, true)}</td></tr>`).join('')}</tbody></table></div>`
      : ''
    return block('按年份', groups.year) + block('按市值', groups.size) + block('按 ROE', groups.roe)
  }

  function downloadBlob(content, name, type) {
    const a = document.createElement('a')
    a.href = URL.createObjectURL(new Blob([content], { type }))
    a.download = name
    a.click()
    URL.revokeObjectURL(a.href)
  }

  function renderPanel(d) {
    currentData = d
    panel.hidden = false
    el('diag-title').textContent = `${d.board}（${d.group}）拟合诊断 · 截至 ${d.asof}`
    const f = d.funnel
    el('diag-funnel').innerHTML = `<table><thead><tr><th>筛选步骤 / 指标</th><th>数量 / 占比</th></tr></thead><tbody>
      <tr><td>近5年总公司月 / 企业数</td><td>${f.rows} / ${f.firms}</td></tr>
      <tr><td>已匹配可见财报</td><td>${f.matched_known}（未匹配 ${f.unmatched_known}）</td></tr>
      <tr><td>亏损排除 (PE &lt; 0)</td><td>${f.pe_neg_loss} (${fmt(f.pe_neg_loss / Math.max(f.rows, 1), true)})</td></tr>
      <tr><td>极端高 PE 排除 (PE &gt; 300)</td><td>${f.pe_gt_300}</td></tr>
      <tr><td>PE ∈ (100, 300] 高估样本</td><td>${f.pe_100_to_300} (占有效 ${fmt(f.pe_100_300_share_of_valid, true)})</td></tr>
      <tr><td>有效训练样本 / 企业数</td><td>${f.final_valid} / ${f.final_firms}</td></tr>
      <tr><td>财报滞后中位 / P90 (天)</td><td>${fmt(f.median_report_lag_days)} / ${fmt(f.p90_report_lag_days)}</td></tr>
    </tbody></table>`

    const names = ['截距 α', 'β_ROE', 'β_Growth']
    el('diag-params').innerHTML = `<table><thead><tr><th>参数</th><th>独立拟合</th><th>收缩后</th><th>市场父级</th><th>企业聚类 SE</th></tr></thead><tbody>
      ${names.map((n, i) => `<tr><td>${n}</td><td>${d.beta_raw[i].toFixed(4)}</td><td>${d.beta_shrunk[i].toFixed(4)}</td><td>${d.beta_parent[i].toFixed(4)}</td><td>${d.se_firm_cluster[i].toFixed(4)}</td></tr>`).join('')}
    </tbody></table>
    <p>企业聚类 Bootstrap 95% PE 区间：[${fmt(d.pe_ci95_cluster[0])}, ${fmt(d.pe_ci95_cluster[1])}]</p>
    <table><thead><tr><th>参数相关矩阵</th>${names.map(n => `<th>${n}</th>`).join('')}</tr></thead><tbody>
      ${names.map((n, i) => `<tr><td>${n}</td>${d.param_corr[i].map(v => `<td>${v.toFixed(3)}</td>`).join('')}</tr>`).join('')}
    </tbody></table>`

    const winSel = el('diag-window')
    const redraw = () => {
      const yrs = winSel.value
      svgTimeSeries(el('diag-ts'), d.timeseries, yrs)
      el('diag-weights').innerHTML = renderWeightTable(d, yrs)
    }
    winSel.onchange = redraw
    redraw()

    svgHistCdf(el('diag-pe-raw'), d.hist.pe_raw, '原始 PE（含亏损与截断尾部）', 'PE (x)')
    svgHistCdf(el('diag-pe-filt'), d.hist.pe_filtered, '筛选后 PE (1–300x)', 'PE (x)')
    svgHistCdf(el('diag-pb'), d.hist.pb, 'PB 分布', 'PB (x)')
    svgHistCdf(el('diag-ps'), d.hist.ps, 'PS 分布', 'PS (x)')
    svgHistCdf(el('diag-res'), d.hist.residual, '对数残差 Residual', 'log(PE)-fit')
    svgHistCdf(el('diag-pull'), d.hist.pull, '稳健 Pull (Residual / MAD_σ)', 'Pull')
    const evBox = el('diag-ev')
    if (d.hist.ev_ebit) svgHistCdf(evBox, d.hist.ev_ebit, '观测 EV/Core EBIT（独立）', 'EV/EBIT')
    else evBox.innerHTML = '<small>观测 EV/Core EBIT：样本不足</small>'

    svgScatter(el('diag-sc-roe'), d.scatter, 'roe', 'lpe', 'log(PE) vs ROE（分母效应诊断）', 'ROE', 'log(PE)')
    svgScatter(el('diag-sc-g'), d.scatter, 'g', 'lpe', 'log(PE) vs 营收同比', 'Growth', 'log(PE)')
    svgScatter(el('diag-sc-fit'), d.scatter, 'fit', 'lpe', '实际 log(PE) vs 拟合值', 'Fitted', 'Actual', true)
    svgScatter(el('diag-sc-m'), d.scatter, 'm', 'lpe', 'log(PE) vs 净利率', 'Margin', 'log(PE)')
    svgLoss(el('diag-loss'), d.loss_trace)

    el('diag-groups').innerHTML = renderGroupTable(d.group_errors)
    el('diag-firms').innerHTML = `<table><thead><tr><th>代码(非池脱敏)</th><th>样本月</th><th>有效权重占比</th><th>中位PE</th><th>中位ROE</th><th>中位市值(亿)</th><th>平均Huber权</th><th>中位残差</th></tr></thead><tbody>
      ${(d.firms || []).map(r => `<tr><td>${esc(r.c)}</td><td>${r.rows}</td><td>${fmt(r.share, true)}</td><td>${fmt(r.med_pe)}</td><td>${fmt(r.med_roe, true)}</td><td>${fmt(r.mcap_yi)}</td><td>${r.mean_w.toFixed(3)}</td><td>${r.med_res.toFixed(3)}</td></tr>`).join('')}
    </tbody></table>`
    const oosRows = Object.entries(d.oos || {})
    el('diag-oos').innerHTML = oosRows.length
      ? `<table><thead><tr><th>留出模型</th><th>样本</th><th>MdAPE</th><th>方向偏差</th></tr></thead><tbody>${oosRows.map(([k, v]) => `<tr><td>${k}</td><td>${v.n}</td><td>${fmt(v.mdape, true)}</td><td>${fmt(v.bias, true)}</td></tr>`).join('')}</tbody></table>`
      : '<p>该板块留出样本不足</p>'

    panel.scrollIntoView({ behavior: 'smooth', block: 'start' })
  }

  el('diag-close').onclick = () => { panel.hidden = true }
  el('diag-dl-json').onclick = () => {
    if (currentData) downloadBlob(JSON.stringify(currentData, null, 2), `${currentData.id}-${currentData.board}.json`, 'application/json')
  }
  el('diag-dl-csv').onclick = () => {
    if (!currentData || !currentData.scatter) return
    const keys = ['c', 'd', 'pe', 'lpe', 'fit', 'res', 'roe', 'g', 'm', 'cash', 'mc']
    const csv = [keys.join(','), ...currentData.scatter.map(r => keys.map(k => r[k] ?? '').join(','))].join('\n')
    downloadBlob(csv, `${currentData.id}-scatter.csv`, 'text/csv')
  }

  document.querySelectorAll('table[data-pick="行业参数"] tbody tr[data-diag]').forEach(tr => {
    tr.style.cursor = 'pointer'
    tr.onclick = async () => {
      const id = tr.dataset.diag
      if (!id) return
      const resp = await fetch(`diagnostics/${id}.json`)
      if (!resp.ok) { alert('诊断数据暂不可用'); return }
      renderPanel(await resp.json())
    }
  })
})()
