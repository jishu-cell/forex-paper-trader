#!/usr/bin/env python3
"""
Real-Time 5-Second Live Price, Execution & GitHub Sync Watcher for 2-Week India Forex Portfolio.
- Every 5s (during Mon-Fri 09:00-17:00 IST): updates MTM, SL/BE/Trail/T1/T2 & 16:50 IST square-off.
- Every 3m (during NSE market hours): scans all 4 accounts (ORB, Scalp, Swing, Options) for entries.
- Outside market hours: runs offline catch-up if needed, sleeps cleanly, and auto-exits after 14-day campaign.
"""

from __future__ import annotations

import os
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

ROOT_DIR = Path(__file__).resolve().parent
LOGS_DIR = ROOT_DIR / "logs"
LOG_FILE = LOGS_DIR / "watcher.log"

if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

import forex_paper_trader as fp  # noqa: E402
import market_data as md  # noqa: E402
import portfolio_render as pr  # noqa: E402


def log(msg: str) -> None:
    LOGS_DIR.mkdir(parents=True, exist_ok=True)
    line = f"[{md.fmt_ist(md.now_ist())}] {msg}"
    print(line, flush=True)
    try:
        with LOG_FILE.open("a", encoding="utf-8") as fh:
            fh.write(line + "\n")
    except Exception:
        pass


def _hidden_startupinfo() -> Any:
    if os.name != "nt":
        return None
    si = subprocess.STARTUPINFO()
    si.dwFlags |= subprocess.STARTF_USESHOWWINDOW
    si.wShowWindow = 0
    return si


def run_git(args: list[str], timeout: int = 20) -> subprocess.CompletedProcess[str]:
    env = os.environ.copy()
    env["GCM_INTERACTIVE"] = "never"
    env["GIT_TERMINAL_PROMPT"] = "0"
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    return subprocess.run(
        ["git", *args],
        cwd=ROOT_DIR,
        env=env,
        stdin=subprocess.DEVNULL,
        capture_output=True,
        text=True,
        check=False,
        timeout=timeout,
        creationflags=flags,
        startupinfo=_hidden_startupinfo(),
    )


def git_sync_push(reason: str) -> None:
    try:
        if not (ROOT_DIR / ".git").exists():
            return
        remotes = run_git(["remote"], timeout=10)
        if not remotes.stdout.strip():
            return
        run_git(["add", "state/", "reports/", "README.md"], timeout=15)
        diff = run_git(["diff", "--staged", "--quiet"], timeout=15)
        if diff.returncode != 0:
            run_git(["commit", "-m", f"Forex 2w live sync ({reason})"], timeout=15)
            push = run_git(["push", "origin", "main"], timeout=30)
            if push.returncode == 0:
                log(f"GitHub synced ({reason})")
            else:
                log(f"GitHub push warn: {push.stderr.strip()[:120]}")
    except Exception as exc:
        log(f"Git sync error: {exc}")


def main() -> None:
    log("India Forex 2-Week Watcher started (5s live ticks during NSE Mon-Fri 09:00-17:00 IST).")
    last_full_scan = 0.0
    last_render = 0.0
    last_git_push = 0.0

    while True:
        now_ts = time.time()
        t_dt = md.now_ist()
        try:
            st = fp.load_state(reset=False)
            if st.get("campaign_completed"):
                pr.render_all(st, fp.REPORTS_DIR)
                git_sync_push("2w_campaign_complete")
                log(f"2-Week Campaign completed! Final Equity: {pr.fmt_inr(st['equity'])}")
                break

            market_open = md.is_nse_fx_open(t_dt)
            prev_open = {tr["id"] for tr in st.get("open_trades", [])}
            prev_closed = len(st.get("closed_trades", []))

            if market_open:
                if now_ts - last_full_scan >= 180.0:
                    st = fp.evaluate_and_trade(st, allow_new_entries=True)
                    last_full_scan = time.time()
                    last_render = time.time()
                elif st.get("open_trades"):
                    live = md.fetch_live_fx_prices()
                    if live:
                        fp.manage_open_trades(st, live, t_dt, st.get("india_vix", 15.0))
                        fp._recalc_totals(st, t_dt)
                        fp.save_state(st)
                if now_ts - last_render >= 15.0:
                    pr.render_all(st, fp.REPORTS_DIR)
                    last_render = time.time()
            else:
                # Off-market: run catch-up + single status refresh every 5 minutes
                if now_ts - last_full_scan >= 300.0:
                    st = fp.evaluate_and_trade(st, allow_new_entries=False)
                    pr.render_all(st, fp.REPORTS_DIR)
                    last_full_scan = time.time()
                    last_render = time.time()

            curr_open = {tr["id"] for tr in st.get("open_trades", [])}
            curr_closed = len(st.get("closed_trades", []))
            trade_event = (curr_open != prev_open) or (curr_closed != prev_closed)
            if trade_event or (now_ts - last_git_push >= 180.0):
                if trade_event:
                    pr.render_all(st, fp.REPORTS_DIR)
                git_sync_push("trade_event" if trade_event else "periodic_sync")
                last_git_push = time.time()

        except Exception as exc:
            log(f"Watcher tick error: {exc}")

        time.sleep(5.0 if md.is_nse_fx_open(md.now_ist()) else 30.0)


if __name__ == "__main__":
    main()
