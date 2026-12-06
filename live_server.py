#!/usr/bin/env python3
"""
Real-Time India Forex 2-Week Live Dashboard Web Server (http://127.0.0.1:8767).
- Polls /api/state every 2 seconds without page reload
- Displays Combined ₹4,00,000 KPI + 4 Separate ₹1,00,000 Strategy Accounts
  (INTRADAY_ORB, SCALP_15M, SWING_1H_1D, OPTIONS)
- Flashes Green/Red on live FX ticks and offers instant Refresh Now button
"""

from __future__ import annotations

import json
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, Dict

ROOT_DIR = Path(__file__).resolve().parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

import forex_paper_trader as fp  # noqa: E402
import market_data as md  # noqa: E402
import portfolio_render as pr  # noqa: E402

REFRESH_LOCK = threading.Lock()


def safe_read_state() -> Dict[str, Any]:
    for _ in range(5):
        try:
            return json.loads(fp.STATE_FILE.read_text(encoding="utf-8"))
        except Exception:
            time.sleep(0.08)
    return fp.load_state(reset=False)


LIVE_HTML = r"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>India Forex 2-Week Live Paper Portfolio</title>
<style>
  :root { --bg:#0b1120; --card:#111827; --border:#1f2937; --text:#e2e8f0; --muted:#94a3b8; --green:#22c55e; --red:#ef4444; --blue:#38bdf8; }
  * { box-sizing:border-box; }
  body { margin:0; font-family:-apple-system,BlinkMacSystemFont,"Segoe UI",Roboto,sans-serif; background:var(--bg); color:var(--text); }
  .wrap { max-width:1280px; margin:0 auto; padding:20px; }
  .topbar { display:flex; justify-content:space-between; align-items:center; flex-wrap:wrap; gap:12px; border-bottom:1px solid #1e293b; padding-bottom:14px; margin-bottom:18px; }
  .title { font-size:21px; font-weight:700; color:#f8fafc; display:flex; align-items:center; gap:10px; flex-wrap:wrap; }
  .live-dot { width:10px; height:10px; border-radius:50%; background:var(--green); box-shadow:0 0 8px var(--green); animation:pulse 1.5s infinite; display:inline-block; }
  @keyframes pulse { 0%,100%{opacity:1;transform:scale(1)} 50%{opacity:.45;transform:scale(1.25)} }
  .sub { font-size:12.5px; color:var(--muted); margin-top:4px; }
  .controls { display:flex; align-items:center; gap:10px; flex-wrap:wrap; }
  .pill { background:#1e293b; color:var(--blue); padding:6px 12px; border-radius:999px; font-size:12px; font-weight:600; }
  .btn { background:#0ea5e9; color:#0b1120; border:none; padding:8px 15px; border-radius:8px; font-size:13px; font-weight:700; cursor:pointer; display:inline-flex; align-items:center; gap:6px; transition:all .15s; }
  .btn:hover { background:#38bdf8; transform:translateY(-1px); }
  .btn:disabled { opacity:0.6; cursor:wait; }
  .grid4 { display:grid; grid-template-columns:repeat(auto-fit, minmax(230px, 1fr)); gap:14px; margin-bottom:16px; }
  .card { background:var(--card); border:1px solid var(--border); border-radius:12px; padding:15px; }
  .acct-card { border-top:3px solid #38bdf8; }
  .kpi-label { font-size:11px; color:var(--muted); text-transform:uppercase; letter-spacing:0.05em; font-weight:700; }
  .big-num { font-size:23px; font-weight:700; margin:5px 0 3px; color:#f8fafc; }
  .pos { color:var(--green); }
  .neg { color:var(--red); }
  .flash-up { animation:flashUp .7s; }
  .flash-dn { animation:flashDn .7s; }
  @keyframes flashUp { 0%{background:rgba(34,197,94,.28)} 100%{background:transparent} }
  @keyframes flashDn { 0%{background:rgba(239,68,68,.28)} 100%{background:transparent} }
  .side { padding:2px 7px; border-radius:4px; font-size:10.5px; font-weight:700; }
  .s-long { background:#14532d; color:#86efac; }
  .s-short { background:#7f1d1d; color:#fca5a5; }
  .s-opt { background:#1e3a8a; color:#93c5fd; }
  .be-tag { background:#064e3b; color:#6ee7b7; padding:2px 6px; border-radius:4px; font-size:10px; font-weight:700; margin-left:6px; }
  .section-hdr { display:flex; justify-content:space-between; align-items:center; margin:18px 0 10px; }
  h2 { font-size:15.5px; margin:0; color:#f1f5f9; }
  table { width:100%; border-collapse:collapse; background:var(--card); border:1px solid var(--border); border-radius:10px; overflow:hidden; font-size:13px; }
  th, td { padding:10px 12px; text-align:left; border-bottom:1px solid #1e293b; }
  th { background:#0f172a; color:var(--muted); font-size:11px; text-transform:uppercase; letter-spacing:0.04em; }
  .bar-bg { width:135px; height:6px; background:#1e293b; border-radius:4px; position:relative; margin:4px 0; }
  .bar-dot { width:10px; height:10px; border-radius:50%; position:absolute; top:-2px; transform:translateX(-50%); border:1.5px solid #0b1120; }
  .pnl-box { display:inline-block; padding:5px 10px; border-radius:7px; font-weight:700; text-align:right; min-width:110px; }
  .pnl-pos { background:#052e16; border:1px solid #166534; color:var(--green); }
  .pnl-neg { background:#450a0a; border:1px solid #991b1b; color:var(--red); }
  ul.logs { margin:0; padding-left:18px; font-size:12.5px; color:#cbd5e1; line-height:1.6; max-height:240px; overflow-y:auto; }
  svg { width:100%; height:auto; display:block; }
</style>
</head>
<body>
<div class="wrap">
  <div class="topbar">
    <div>
      <div class="title"><span class="live-dot"></span> India Forex 2-Week Paper Portfolio (4 × ₹1,00,000) <span class="pill" id="dayBadge">DAY 1/14</span></div>
      <div class="sub" id="metaLine">Connecting to live 2s feed...</div>
    </div>
    <div class="controls">
      <span class="pill" id="regimeBadge">REGIME</span>
      <span class="pill" id="countdownBadge">Live tick: 2s</span>
      <button class="btn" id="refreshBtn" onclick="forceRefresh()">🔄 Refresh Live Now</button>
    </div>
  </div>

  <div class="grid4" id="kpiRow"></div>
  <div class="section-hdr"><h2>4 Strategy Accounts (₹1,00,000 Each)</h2></div>
  <div class="grid4" id="acctRow"></div>
  <div class="card" style="margin-bottom:18px;" id="chartBox"></div>

  <div class="section-hdr">
    <h2 id="openHdr">Active Open Positions</h2>
    <span class="sub" id="openSummary"></span>
  </div>
  <table>
    <thead><tr><th>Account &amp; Pair</th><th>Lots &amp; Margin</th><th>Entry</th><th>Live Price</th><th>SL vs T1/T2</th><th>Unrealized P&amp;L</th></tr></thead>
    <tbody id="openBody"></tbody>
  </table>

  <div class="section-hdr"><h2 id="closedHdr">Closed Trades History</h2></div>
  <table>
    <thead><tr><th>Account</th><th>Instrument &amp; Side</th><th>Entry → Exit</th><th>Exit Reason</th><th>Fees</th><th>Net P&amp;L</th><th>Closed At</th></tr></thead>
    <tbody id="closedBody"></tbody>
  </table>

  <div class="section-hdr"><h2>Risk Manager &amp; Execution Log</h2></div>
  <div class="card"><ul class="logs" id="logList"></ul></div>
</div>

<script>
let prevPrices = {};
let timerSec = 2;

function fmtInr(v) {
  const n = Number(v || 0);
  const s = n < 0 ? '-' : '';
  return s + '₹' + Math.abs(n).toLocaleString('en-IN', {minimumFractionDigits:2, maximumFractionDigits:2});
}
function fmtSignedInr(v) {
  const n = Number(v || 0);
  if (n > 0) return '+₹' + n.toLocaleString('en-IN', {minimumFractionDigits:2, maximumFractionDigits:2});
  if (n < 0) return '-₹' + Math.abs(n).toLocaleString('en-IN', {minimumFractionDigits:2, maximumFractionDigits:2});
  return '₹0.00';
}
function fmtPct(v) {
  const n = Number(v || 0);
  return (n > 0 ? '+' : '') + n.toFixed(2) + '%';
}
function renderChart(hist, startCap) {
  if (!hist || hist.length === 0) return '';
  const pts = hist.length === 1 ? [hist[0], hist[0]] : hist.slice(-60);
  const vals = pts.map(p => p.equity);
  const w = 960, h = 190, pl = 80, pr = 24, pt = 28, pb = 22;
  let lo = Math.min(...vals, startCap) * 0.997, hi = Math.max(...vals, startCap) * 1.003;
  if (hi - lo < 800) { lo -= 400; hi += 400; }
  const xy = vals.map((v, i) => [
    pl + (i / Math.max(vals.length - 1, 1)) * (w - pl - pr),
    h - pb - ((v - lo) / (hi - lo)) * (h - pt - pb)
  ]);
  const linePts = xy.map(p => p[0].toFixed(1)+','+p[1].toFixed(1)).join(' ');
  const areaPts = `${xy[0][0].toFixed(1)},${h-pb} ${linePts} ${xy[xy.length-1][0].toFixed(1)},${h-pb}`;
  const baseY = h - pb - ((startCap - lo) / (hi - lo)) * (h - pt - pb);
  const last = vals[vals.length - 1];
  const col = last >= startCap ? '#22c55e' : '#ef4444';
  const fill = last >= startCap ? 'rgba(34,197,94,0.16)' : 'rgba(239,68,68,0.16)';
  return `<svg viewBox="0 0 ${w} ${h}">
    <text x="${pl}" y="17" fill="#e2e8f0" font-size="12" font-weight="700">COMBINED ₹4.00L EQUITY CURVE | Current: ${fmtInr(last)} | Min: ${fmtInr(Math.min(...vals))} | Max: ${fmtInr(Math.max(...vals))}</text>
    <line x1="${pl}" y1="${baseY.toFixed(1)}" x2="${w-pr}" y2="${baseY.toFixed(1)}" stroke="#475569" stroke-dasharray="5 5"/>
    <text x="6" y="${(baseY+4).toFixed(1)}" fill="#94a3b8" font-size="10">₹4.00L</text>
    <polygon fill="${fill}" points="${areaPts}"/>
    <polyline fill="none" stroke="${col}" stroke-width="2.5" points="${linePts}"/>
    <circle cx="${xy[xy.length-1][0].toFixed(1)}" cy="${xy[xy.length-1][1].toFixed(1)}" r="4.5" fill="${col}"/>
  </svg>`;
}

function renderState(s) {
  const start = Number(s.starting_capital || 400000);
  const eq = Number(s.equity || start);
  const netPnl = eq - start;
  const netPct = start ? (netPnl / start * 100) : 0;
  const wins = Number(s.wins || 0), losses = Number(s.losses || 0);
  const wr = (wins + losses) ? (wins / (wins + losses) * 100) : 0;

  document.getElementById('dayBadge').textContent = `DAY ${s.day_number || 1}/${s.duration_days || 14} (${s.start_date_ist} → ${s.end_date_ist})`;
  document.getElementById('regimeBadge').textContent = s.shock_mode ? '⚡ SHOCK MODE (0.6% Risk)' : 'NORMAL MODE (1.0% Risk)';
  document.getElementById('metaLine').textContent = `Updated: ${s.last_updated_ist} | ${s.macro_regime} | Browser: ${new Date().toLocaleTimeString()}`;

  const pnlCls = netPnl >= 0 ? 'pos' : 'neg';
  document.getElementById('kpiRow').innerHTML = `
    <div class="card"><div class="kpi-label">Total Equity</div><div class="big-num">${fmtInr(eq)}</div><div class="sub">Initial: ${fmtInr(start)}</div></div>
    <div class="card"><div class="kpi-label">Combined Net P&amp;L</div><div class="big-num ${pnlCls}">${fmtSignedInr(netPnl)}</div><div class="${pnlCls}">${fmtPct(netPct)} (Fees: ₹${Number(s.total_fees_inr||0).toFixed(0)})</div></div>
    <div class="card"><div class="kpi-label">Free Cash / Margin</div><div class="big-num">${fmtInr(s.cash_inr)}</div><div class="sub">Margin Locked: ${fmtInr(s.margin_used_inr)}</div></div>
    <div class="card"><div class="kpi-label">Win Rate &amp; Max DD</div><div class="big-num" style="color:#38bdf8">${wr.toFixed(1)}%</div><div class="sub">${wins}W / ${losses}L | Max DD: ${Number(s.max_drawdown_pct||0).toFixed(2)}%</div></div>
  `;

  const accts = s.accounts || {};
  document.getElementById('acctRow').innerHTML = Object.entries(accts).map(([name, a]) => {
    const apnl = Number(a.equity) - Number(a.starting_capital);
    const apct = Number(a.starting_capital) ? (apnl / Number(a.starting_capital) * 100) : 0;
    const cls = apnl >= 0 ? 'pos' : 'neg';
    return `<div class="card acct-card">
      <div class="kpi-label">${name}</div>
      <div class="big-num">${fmtInr(a.equity)}</div>
      <div class="${cls}" style="font-weight:700;font-size:13px">${fmtSignedInr(apnl)} (${fmtPct(apct)})</div>
      <div class="sub">Cash: ${fmtInr(a.cash_inr)} | ${a.wins}W/${a.losses}L | DD ${Number(a.max_drawdown_pct||0).toFixed(2)}%</div>
    </div>`;
  }).join('');

  document.getElementById('chartBox').innerHTML = renderChart(s.equity_history || [], start);

  const opens = s.open_trades || [];
  const totMargin = opens.reduce((a,t)=>a+Number(t.margin_locked_inr||0), 0);
  const totUpnl = opens.reduce((a,t)=>a+Number(t.unrealized_pnl_inr||0), 0);
  document.getElementById('openHdr').textContent = `Active Open Positions (${opens.length})`;
  document.getElementById('openSummary').textContent = opens.length ? `Margin: ${fmtInr(totMargin)} | Unrealized: ${fmtSignedInr(totUpnl)}` : 'No open positions';

  document.getElementById('openBody').innerHTML = opens.length === 0
    ? `<tr><td colspan="6" style="text-align:center;color:#94a3b8;padding:18px;">Capital protected in cash — scanning NSE INR pairs every 3 minutes during 09:00–17:00 IST.</td></tr>`
    : opens.map(t => {
        const prev = prevPrices[t.id];
        let flash = '';
        if (prev !== undefined && t.live_price !== prev) flash = t.live_price > prev ? 'flash-up' : 'flash-dn';
        prevPrices[t.id] = t.live_price;
        const sideCls = t.side === 'LONG' ? 's-long' : (t.side === 'SHORT' ? 's-short' : 's-opt');
        const upnl = Number(t.unrealized_pnl_inr || 0);
        const lo = Math.min(t.sl_price, t.t1_price), hi = Math.max(t.sl_price, t.t1_price);
        const pct = hi > lo ? Math.max(0, Math.min(100, (t.live_price - lo)/(hi - lo)*100)) : 50;
        const tags = (t.breakeven_armed ? '<span class="be-tag">BE</span>' : '') + (t.t1_hit ? '<span class="be-tag">T1 TRAIL</span>' : '');
        return `<tr>
          <td><b>[${t.account}] ${t.instrument}</b> <span class="side ${sideCls}">${t.side}</span>${tags}<div class="sub">${t.reason || ''}</div></td>
          <td>x${t.remaining_lots}<div class="sub">${fmtInr(t.margin_locked_inr)}</div></td>
          <td>${Number(t.entry_price).toFixed(4)}<div class="sub">${t.opened_at_ist}</div></td>
          <td class="${flash}"><b>${Number(t.live_price).toFixed(4)}</b><div class="sub">Spot: ${Number(t.live_spot||t.live_price).toFixed(4)}</div></td>
          <td><div class="sub">SL ${Number(t.sl_price).toFixed(4)} | T1 ${Number(t.t1_price).toFixed(4)}</div><div class="bar-bg"><div class="bar-dot" style="left:${pct.toFixed(1)}%;background:${upnl>=0?'#22c55e':'#ef4444'}"></div></div></td>
          <td><div class="pnl-box ${upnl>=0?'pnl-pos':'pnl-neg'}">${fmtSignedInr(upnl)}</div></td>
        </tr>`;
      }).join('');

  const closed = (s.closed_trades || []).slice().reverse().slice(0, 20);
  document.getElementById('closedHdr').textContent = `Closed Trades History (${(s.closed_trades||[]).length})`;
  document.getElementById('closedBody').innerHTML = closed.length === 0
    ? `<tr><td colspan="7" style="text-align:center;color:#94a3b8;padding:16px;">No closed trades yet.</td></tr>`
    : closed.map(t => {
        const np = Number(t.net_pnl_inr || 0);
        return `<tr>
          <td><b>${t.account}</b></td>
          <td>${t.instrument} ${t.side} x${t.lots}</td>
          <td>${Number(t.entry_price).toFixed(4)} → ${Number(t.exit_price).toFixed(4)}</td>
          <td>${t.exit_reason}</td>
          <td>${fmtInr(t.fees_inr)}</td>
          <td class="${np>=0?'pos':'neg'}"><b>${fmtSignedInr(np)}</b></td>
          <td>${t.closed_at_ist}</td>
        </tr>`;
      }).join('');

  const logs = (s.decision_logs || []).slice().reverse().slice(0, 20);
  document.getElementById('logList').innerHTML = logs.map(l => `<li><b>[${l.time_ist}]</b> ${l.message}</li>`).join('');
}

async function pollState() {
  try {
    const r = await fetch('/api/state?_=' + Date.now());
    const data = await r.json();
    renderState(data);
  } catch (e) {}
}

async function forceRefresh() {
  const btn = document.getElementById('refreshBtn');
  btn.disabled = true; btn.textContent = '⏳ Refreshing...';
  try {
    const r = await fetch('/api/refresh', {method:'POST'});
    const data = await r.json();
    renderState(data);
  } finally {
    btn.disabled = false; btn.textContent = '🔄 Refresh Live Now';
  }
}

pollState();
setInterval(() => {
  timerSec -= 1;
  if (timerSec <= 0) { timerSec = 2; pollState(); }
  document.getElementById('countdownBadge').textContent = `Live tick: ${timerSec}s`;
}, 1000);
</script>
</body>
</html>
"""


class Handler(BaseHTTPRequestHandler):
    def log_message(self, format: str, *args: Any) -> None:
        return

    def _send(self, code: int, body: bytes, ctype: str) -> None:
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self) -> None:
        if self.path.startswith("/api/state"):
            st = safe_read_state()
            self._send(200, json.dumps(st, ensure_ascii=False).encode("utf-8"), "application/json; charset=utf-8")
            return
        self._send(200, LIVE_HTML.encode("utf-8"), "text/html; charset=utf-8")

    def do_POST(self) -> None:
        if self.path.startswith("/api/refresh"):
            with REFRESH_LOCK:
                st = safe_read_state()
                live = md.fetch_live_fx_prices()
                if live:
                    fp.manage_open_trades(st, live, md.now_ist(), st.get("india_vix", 15.0))
                    fp._recalc_totals(st, md.now_ist())
                    fp.save_state(st)
                    pr.render_all(st, fp.REPORTS_DIR)
            self._send(200, json.dumps(st, ensure_ascii=False).encode("utf-8"), "application/json; charset=utf-8")
            return
        self._send(404, b"Not found", "text/plain")


def main() -> None:
    server = ThreadingHTTPServer(("127.0.0.1", 8767), Handler)
    print("India Forex 2-Week Live Dashboard running at http://127.0.0.1:8767", flush=True)
    server.serve_forever()


if __name__ == "__main__":
    main()
