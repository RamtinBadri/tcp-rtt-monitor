#!/usr/bin/env python3
"""Serve a live, local dashboard for an RTT statistics CSV."""
import argparse
import csv
import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

FIELDS = ("client_id", "session_id", "total_pings", "successful_pings", "lost_pings",
          "total_attempts", "retransmissions", "packet_loss_rate", "valid_rtt_samples",
          "avg_rtt_ms", "min_rtt_ms", "max_rtt_ms", "jitter_ms", "estimated_rtt_ms",
          "dev_rtt_ms", "timeout_ms")

HTML = r'''<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>RTT dashboard</title><style>
:root { color-scheme: light dark; --bg:#f4f6f9; --panel:#fff; --ink:#192332; --muted:#526174; --line:#ccd5df; --bar:#316ca5; }
@media (prefers-color-scheme:dark) { :root { --bg:#111820; --panel:#1b2632; --ink:#edf3f9; --muted:#c0cbd7; --line:#536577; --bar:#8cbbe5; } }
* { box-sizing:border-box } body { margin:0; background:var(--bg); color:var(--ink); font:15px/1.5 system-ui,sans-serif }
main { max-width:1400px; margin:auto; padding:24px 16px } h1 { margin:0; font-size:1.8rem } h2 { font-size:1.15rem; margin:0 0 8px }
.sub, .note { color:var(--muted) } .controls { display:flex; flex-wrap:wrap; gap:16px; align-items:end; margin:20px 0 }
label { display:block; font-weight:600 } input, select { font:inherit; color:var(--ink); background:var(--panel); border:1px solid var(--line); border-radius:4px; padding:8px; max-width:100% }
.stats, .charts { display:grid; grid-template-columns:repeat(auto-fit,minmax(min(100%,240px),1fr)); gap:12px; margin:16px 0 }
.card, section { background:var(--panel); border:1px solid var(--line); border-radius:8px; padding:16px; min-width:0 }
.stat { display:block; font-size:1.6rem; font-weight:700 } .chart { max-height:430px; overflow:auto }
.row { display:grid; grid-template-columns:minmax(90px, 30%) minmax(0,1fr) auto; gap:8px; align-items:center; margin:8px 0 }
.row-label { overflow-wrap:anywhere } .track { height:14px; border-left:1px solid var(--muted); background:var(--bg) } .bar { height:100%; background:var(--bar); border-radius:0 4px 4px 0; min-width:0 }
.table-wrap { overflow:auto; max-height:600px } table { border-collapse:collapse; width:100%; font-size:.875rem } th,td { text-align:left; border-bottom:1px solid var(--line); padding:8px; white-space:nowrap } th { position:sticky; top:0; background:var(--panel) }
:focus-visible { outline:3px solid var(--bar); outline-offset:2px } @media (forced-colors:active) { .bar { background:Highlight; forced-color-adjust:none } }
</style></head><body><main><h1>RTT dashboard</h1><p class="sub">Session statistics from the configured CSV. Refreshes every 5 seconds.</p>
<div class="controls"><div><label for="filter">Filter client ID</label><input id="filter" type="search" placeholder="All clients"></div><div><label for="sort">Sort by average RTT</label><select id="sort"><option value="none">CSV order</option><option value="asc">Lowest first</option><option value="desc">Highest first</option></select></div></div>
<p id="status" role="status" aria-live="polite">Loading data…</p>
<div class="stats"><div class="card">Clients <span class="stat" id="clients">—</span></div><div class="card">Sessions (rows) <span class="stat" id="sessions">—</span></div><div class="card">Retransmissions <span class="stat" id="retransmissions">—</span></div><div class="card">Successful <span class="stat" id="successful">—</span></div><div class="card">Average jitter <span class="stat" id="jitter">—</span><span class="note">Mean of available row jitter values</span></div></div>
<div class="charts"><section><h2>Average RTT by session</h2><p class="note">Milliseconds; bars start at zero. Missing values are omitted.</p><div id="rtt" class="chart"></div></section><section><h2>Packet loss rate by session</h2><p class="note">Values as recorded in the CSV; bars start at zero. Missing values are omitted.</p><div id="loss" class="chart"></div></section></div>
<section><h2>Session data</h2><p class="note">All fields from the CSV; chart values are also available in this table.</p><div class="table-wrap"><table><thead><tr id="head"></tr></thead><tbody id="body"></tbody></table></div></section>
</main><script>
const fields = ["client_id","session_id","total_pings","successful_pings","lost_pings","total_attempts","retransmissions","packet_loss_rate","valid_rtt_samples","avg_rtt_ms","min_rtt_ms","max_rtt_ms","jitter_ms","estimated_rtt_ms","dev_rtt_ms","timeout_ms"];
const $ = id => document.getElementById(id);
let data = [], loaded = false;
const number = v => v == null || String(v).trim() === '' || !Number.isFinite(Number(v)) ? null : Number(v);
const format = n => new Intl.NumberFormat(undefined, {maximumFractionDigits: 3}).format(n);
for (const field of fields) { const th = document.createElement('th'); th.scope = 'col'; th.textContent = field; $('head').appendChild(th); }
function drawChart(id, rows, field, unit) {
  const target = $(id); target.replaceChildren();
  const items = rows.map(r => ({row:r, value:number(r[field])})).filter(x => x.value !== null && x.value >= 0);
  if (!items.length) { target.textContent = 'No valid values to display.'; return; }
  const max = Math.max(...items.map(x => x.value));
  for (const {row, value} of items) {
    const line = document.createElement('div'); line.className = 'row';
    const name = document.createElement('span'); name.className = 'row-label'; name.textContent = `${row.client_id} / ${row.session_id}`;
    const track = document.createElement('div'); track.className = 'track'; track.setAttribute('aria-hidden', 'true');
    const bar = document.createElement('div'); bar.className = 'bar'; bar.style.width = (max ? value / max * 100 : 0) + '%'; track.appendChild(bar);
    const val = document.createElement('span'); val.textContent = format(value) + unit;
    line.title = `${name.textContent}: ${value}${unit}`; line.tabIndex = 0;
    line.append(name, track, val); target.appendChild(line);
  }
}
function render() {
  if (!loaded) return;
  const query = $('filter').value.toLocaleLowerCase();
  const rows = data.filter(r => (r.client_id || '').toLocaleLowerCase().includes(query));
  const sort = $('sort').value;
  if (sort !== 'none') rows.sort((a,b) => { const x=number(a.avg_rtt_ms), y=number(b.avg_rtt_ms); return x === null ? (y === null ? 0 : 1) : y === null ? -1 : (sort === 'asc' ? x-y : y-x); });
  $('clients').textContent = new Set(rows.map(r => r.client_id).filter(Boolean)).size;
  $('sessions').textContent = rows.length;
  $('retransmissions').textContent = format(rows.reduce((sum, r) => sum + (number(r.retransmissions) ?? 0), 0));
  $('successful').textContent = format(rows.reduce((sum, r) => sum + (number(r.successful_pings) ?? 0), 0));
  const jitter = rows.map(r => number(r.jitter_ms)).filter(n => n !== null);
  $('jitter').textContent = jitter.length ? format(jitter.reduce((a,b) => a+b,0)/jitter.length) + ' ms' : '—';
  drawChart('rtt', rows, 'avg_rtt_ms', ' ms'); drawChart('loss', rows, 'packet_loss_rate', '');
  const body = $('body'); body.replaceChildren();
  for (const row of rows) { const tr = document.createElement('tr'); for (const field of fields) { const td = document.createElement('td'); td.textContent = row[field] || '—'; tr.appendChild(td); } body.appendChild(tr); }
}
async function refresh() {
  try { const response = await fetch('/data', {cache:'no-store'}); const result = await response.json(); if (!response.ok) throw new Error(result.error || 'Could not load CSV'); data = result.rows; loaded = true; render(); $('status').textContent = `Updated ${new Date().toLocaleTimeString()} · ${data.length} CSV rows`; }
  catch (error) { $('status').textContent = `Update failed: ${error.message}` + (loaded ? ' · Showing last successful data.' : ''); }
}
$('filter').addEventListener('input', render); $('sort').addEventListener('change', render); refresh(); setInterval(refresh, 5000);
</script></body></html>'''


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--csv', type=Path, default=Path('results.csv'), help='CSV path (default: results.csv in the current directory)')
    parser.add_argument('--port', type=int, default=8000, help='Local HTTP port (default: 8000)')
    args = parser.parse_args()

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            if self.path == '/':
                self.respond(200, 'text/html; charset=utf-8', HTML.encode('utf-8'))
            elif self.path == '/data':
                try:
                    with args.csv.open(newline='', encoding='utf-8-sig') as file:
                        reader = csv.DictReader(file)
                        missing = [field for field in FIELDS if field not in (reader.fieldnames or [])]
                        if missing:
                            raise ValueError('Missing CSV columns: ' + ', '.join(missing))
                        rows = [{field: row.get(field) for field in FIELDS} for row in reader]
                    self.respond(200, 'application/json; charset=utf-8', json.dumps({'rows': rows}).encode('utf-8'))
                except (OSError, UnicodeError, csv.Error, ValueError) as error:
                    self.respond(500, 'application/json; charset=utf-8', json.dumps({'error': str(error)}).encode('utf-8'))
            else:
                self.respond(404, 'text/plain; charset=utf-8', b'Not found')

        def respond(self, status, content_type, body):
            self.send_response(status)
            self.send_header('Content-Type', content_type)
            self.send_header('Content-Length', str(len(body)))
            self.send_header('Cache-Control', 'no-store')
            self.send_header('X-Content-Type-Options', 'nosniff')
            self.end_headers()
            self.wfile.write(body)

    server = ThreadingHTTPServer(('127.0.0.1', args.port), Handler)
    print(f'Dashboard: http://127.0.0.1:{server.server_port}/ (CSV: {args.csv})', flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()


if __name__ == '__main__':
    main()
