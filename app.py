from __future__ import annotations

import csv
import json
import os
import queue
import re
import subprocess
import sys
import threading
import time
import webbrowser
from pathlib import Path
from typing import Any, Generator

from dotenv import dotenv_values, set_key
from flask import Flask, Response, jsonify, render_template, request

app = Flask(__name__, template_folder="templates", static_folder="static")

BASE_DIR = Path(__file__).parent.resolve()
ENV_PATH = BASE_DIR / ".env"
TRA_CUU_SCRIPT = BASE_DIR / "tra_cuu_diem.py"

# Global Process & Log State Manager
class ToolRunner:
    def __init__(self) -> None:
        self.process: subprocess.Popen[str] | None = None
        self.log_queue: queue.Queue[str] = queue.Queue()
        self.log_history: list[str] = []
        self.status: str = "IDLE"  # IDLE, RUNNING, COMPLETED, FAILED, STOPPED
        self.start_time: float | None = None
        self.end_time: float | None = None
        self.stats = {
            "processed": 0,
            "failed": 0,
            "success": 0,
        }
        self._lock = threading.Lock()

    def is_running(self) -> bool:
        with self._lock:
            return self.process is not None and self.process.poll() is None

    def start(self, cmd_args: list[str]) -> bool:
        with self._lock:
            if self.is_running():
                return False

            self.log_history.clear()
            while not self.log_queue.empty():
                try:
                    self.log_queue.get_nowait()
                except queue.Empty:
                    break

            self.status = "RUNNING"
            self.start_time = time.time()
            self.end_time = None
            self.stats = {"processed": 0, "failed": 0, "success": 0}

            cmd = [sys.executable, str(TRA_CUU_SCRIPT)] + cmd_args
            env = os.environ.copy()
            env["PYTHONUNBUFFERED"] = "1"

            self.process = subprocess.Popen(
                cmd,
                cwd=str(BASE_DIR),
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
                encoding="utf-8",
                errors="replace",
                env=env,
                bufsize=1,
            )

            threading.Thread(target=self._read_output, daemon=True).start()
            return True

    def stop(self) -> bool:
        with self._lock:
            if not self.process or self.process.poll() is not None:
                return False

            self.process.terminate()
            try:
                self.process.wait(timeout=3)
            except subprocess.TimeoutExpired:
                self.process.kill()

            self.status = "STOPPED"
            self.end_time = time.time()
            self._add_log("\n[SYSTEM] Tiến trình đã bị dừng bởi người dùng.")
            return True

    def _add_log(self, text: str) -> None:
        lines = text.splitlines()
        for line in lines:
            if not line:
                continue
            self.log_history.append(line)
            self.log_queue.put(line)
            self._parse_stats(line)

    def _parse_stats(self, line: str) -> None:
        # Match SBD successful score line
        if re.search(r"SBD\s+\d+:\s+\w+=", line):
            self.stats["success"] += 1
            self.stats["processed"] += 1
        elif "Loi SBD" in line or "giai CAPTCHA tu dong thai bai" in line.lower():
            self.stats["failed"] += 1
            self.stats["processed"] += 1
        elif "Hoan tat. Da xu ly" in line:
            match = re.search(r"Da xu ly (\d+) dong", line)
            if match:
                self.stats["processed"] = int(match.group(1))

    def _read_output(self) -> None:
        if not self.process or not self.process.stdout:
            return

        for line in self.process.stdout:
            self._add_log(line.rstrip())

        self.process.wait()
        with self._lock:
            if self.status == "RUNNING":
                if self.process.returncode == 0:
                    self.status = "COMPLETED"
                    self._add_log("\n[SYSTEM] Hoàn tất quá trình tra cứu thành công!")
                else:
                    self.status = "FAILED"
                    self._add_log(f"\n[SYSTEM] Tiến trình kết thúc với mã lỗi: {self.process.returncode}")
            self.end_time = time.time()

runner = ToolRunner()


@app.route("/")
def index():
    return render_template("index.html")


@app.route("/api/config", methods=["GET", "POST"])
def handle_config():
    if request.method == "GET":
        if not ENV_PATH.exists():
            example = BASE_DIR / ".env.example"
            if example.exists():
                ENV_PATH.write_text(example.read_text(encoding="utf-8"), encoding="utf-8")

        vals = dotenv_values(ENV_PATH)
        return jsonify(vals)

    # POST request: Save configuration
    data = request.json or {}
    if not ENV_PATH.exists():
        ENV_PATH.touch()

    for key, val in data.items():
        set_key(str(ENV_PATH), key, str(val or ""))

    return jsonify({"status": "success", "message": "Đã lưu cấu hình thành công!"})


@app.route("/api/start", methods=["POST"])
def start_runner():
    if runner.is_running():
        return jsonify({"status": "error", "message": "Tool đang chạy, không thể khởi chạy thêm!"}), 400

    data = request.json or {}
    args: list[str] = []

    # Map parameters
    if data.get("sheet_id"):
        args.extend(["--sheet-id", str(data["sheet_id"])])
    if data.get("worksheet"):
        args.extend(["--worksheet", str(data["worksheet"])])
    if data.get("lookup_url"):
        args.extend(["--lookup-url", str(data["lookup_url"])])
    if data.get("provider"):
        args.extend(["--provider", str(data["provider"])])
    if data.get("limit"):
        args.extend(["--limit", str(data["limit"])])
    if data.get("start_sbd"):
        args.extend(["--start-sbd", str(data["start_sbd"])])
    if data.get("only_sbd"):
        args.extend(["--only-sbd", str(data["only_sbd"])])
    if data.get("delay"):
        args.extend(["--delay", str(data["delay"])])

    # CAPTCHA options
    if data.get("captcha_solver"):
        args.extend(["--captcha-solver", str(data["captcha_solver"])])
    if data.get("twocaptcha_key"):
        args.extend(["--2captcha-key", str(data["twocaptcha_key"])])
    if data.get("yescaptcha_key"):
        args.extend(["--yescaptcha-key", str(data["yescaptcha_key"])])

    # Proxy options
    if data.get("proxy"):
        args.extend(["--proxy", str(data["proxy"])])
    if data.get("proxy_rotate_url"):
        args.extend(["--proxy-rotate-url", str(data["proxy_rotate_url"])])
    if data.get("proxy_change_interval"):
        args.extend(["--proxy-change-interval", str(data["proxy_change_interval"])])

    # Flags
    if data.get("skip_filled"):
        args.append("--skip-filled")
    if data.get("dry_run"):
        args.append("--dry-run")
    if data.get("allow_insecure_ssl"):
        args.append("--allow-insecure-ssl")

    success = runner.start(args)
    if success:
        return jsonify({"status": "success", "message": "Đã khởi chạy tiến trình tra cứu!"})
    return jsonify({"status": "error", "message": "Khởi chạy thất bại!"}), 500


@app.route("/api/stop", methods=["POST"])
def stop_runner():
    if runner.stop():
        return jsonify({"status": "success", "message": "Đã gửi lệnh dừng tiến trình!"})
    return jsonify({"status": "error", "message": "Tiến trình không hoạt động!"}), 400


@app.route("/api/status", methods=["GET"])
def get_status():
    elapsed = 0.0
    if runner.start_time:
        end = runner.end_time or time.time()
        elapsed = round(end - runner.start_time, 1)

    return jsonify({
        "status": runner.status,
        "is_running": runner.is_running(),
        "stats": runner.stats,
        "elapsed_seconds": elapsed,
    })


@app.route("/api/logs/stream")
def stream_logs():
    def event_stream() -> Generator[str, None, None]:
        # First send existing logs
        for line in list(runner.log_history):
            yield f"data: {json.dumps({'line': line})}\n\n"

        while runner.is_running() or not runner.log_queue.empty():
            try:
                line = runner.log_queue.get(timeout=1.0)
                yield f"data: {json.dumps({'line': line})}\n\n"
            except queue.Empty:
                yield ": keepalive\n\n"

    return Response(event_stream(), mimetype="text/event-stream")


@app.route("/api/results", methods=["GET"])
def get_results():
    results = []
    log_file = BASE_DIR / "lookup_raw_log.csv"
    if log_file.exists():
        try:
            with log_file.open("r", encoding="utf-8-sig") as f:
                reader = csv.DictReader(f)
                results = list(reader)[-100:]  # Last 100 entries
        except Exception:
            pass

    failed = []
    failed_file = BASE_DIR / "failed_sbd.csv"
    if failed_file.exists():
        try:
            with failed_file.open("r", encoding="utf-8") as f:
                reader = csv.DictReader(f)
                failed = list(reader)
        except Exception:
            pass

    return jsonify({"results": results, "failed": failed})


def open_browser():
    time.sleep(1.2)
    webbrowser.open("http://127.0.0.1:5000")


if __name__ == "__main__":
    threading.Thread(target=open_browser, daemon=True).start()
    app.run(host="127.0.0.1", port=5000, debug=False)
