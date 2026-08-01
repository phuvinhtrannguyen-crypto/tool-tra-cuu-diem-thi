from __future__ import annotations

import argparse
import concurrent.futures
import csv
import json
import os
import re
import shutil
import socket
import subprocess
import sys
import threading
import time
import unicodedata
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import gspread
import requests
import websocket
from bs4 import BeautifulSoup
from dotenv import load_dotenv

from captcha_solver import BaseCaptchaSolver, CaptchaSolverError, ManualCaptchaSolver, get_captcha_solver
from proxy_manager import ProxyManager


DEFAULT_SHEET_ID = ""
DEFAULT_LOOKUP_URL = ""
BAOCHINHPHU_API_URL = "https://hotroapi.baochinhphu.vn/api-timdiemthi"

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
if hasattr(sys.stderr, "reconfigure"):
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")


SUBJECT_ALIASES = {
    "toan": "toan",
    "mon toan": "toan",
    "ngu van": "van",
    "van": "van",
    "mon van": "van",
    "vat li": "ly",
    "vat ly": "ly",
    "ly": "ly",
    "hoa hoc": "hoa",
    "hoa": "hoa",
    "sinh hoc": "sinh",
    "sinh": "sinh",
    "lich su": "su",
    "su": "su",
    "dia li": "dia",
    "dia ly": "dia",
    "dia": "dia",
    "ngoai ngu": "ngoai ngu",
    "ngoai ngu tieng anh": "ngoai ngu",
    "tieng anh": "ngoai ngu",
    "tieng anh n1": "ngoai ngu",
    "anh": "ngoai ngu",
    "n1": "ngoai ngu",
    "gdktpl": "kinh te phap luat",
    "gdkt pl": "kinh te phap luat",
    "gd ktpl": "kinh te phap luat",
    "gd kt pl": "kinh te phap luat",
    "ktpl": "kinh te phap luat",
    "kt pl": "kinh te phap luat",
    "gdcd": "kinh te phap luat",
    "giao duc cong dan": "kinh te phap luat",
    "giao duc kinh te va phap luat": "kinh te phap luat",
    "kinh te phap luat": "kinh te phap luat",
    "tin hoc": "tin",
    "tin": "tin",
    "cong nghe": "cong nghe",
}


SCORE_PATTERN = re.compile(
    r"(?P<subject>"
    r"toan|ngu\s*van|van|vat\s*li|vat\s*ly|ly|"
    r"hoa(?:\s*hoc)?|sinh(?:\s*hoc)?|lich\s*su|su|"
    r"dia(?:\s*li|\s*ly)?|ngoai\s*ngu(?:\s*tieng\s*anh)?|tieng\s*anh(?:\s*n1)?|anh|n1|"
    r"gdkt\s*&?\s*pl|gd\s*ktpl|kt\s*&?\s*pl|ktpl|gdcd|giao\s*duc\s*cong\s*dan|giao\s*duc\s*kinh\s*te\s*va\s*phap\s*luat|"
    r"kinh\s*te\s*phap\s*luat|tin(?:\s*hoc)?|cong\s*nghe"
    r")\s*[:：]\s*"
    r"(?P<score>[0-9]{1,2}(?:[,.][0-9]{1,2})?\*?)",
    re.IGNORECASE,
)


@dataclass
class SheetContext:
    worksheet: Any
    headers: list[str]
    sbd_col: int
    subject_cols: dict[str, int]


def strip_accents(value: str) -> str:
    normalized = unicodedata.normalize("NFD", value)
    no_marks = "".join(ch for ch in normalized if unicodedata.category(ch) != "Mn")
    no_marks = no_marks.replace("đ", "d").replace("Đ", "D")
    return no_marks


def normalize_key(value: str) -> str:
    value = strip_accents(value or "").lower()
    value = re.sub(r"[^a-z0-9]+", " ", value)
    return re.sub(r"\s+", " ", value).strip()


def canonical_subject(value: str) -> str | None:
    key = normalize_key(value)
    return SUBJECT_ALIASES.get(key)


def configure_windows_cert_store() -> bool:
    try:
        import truststore

        truststore.inject_into_ssl()
        return True
    except ImportError:
        return False


def find_sbd_column(headers: list[str]) -> int:
    candidates = {"sbd", "so bao danh", "sobao danh", "so bd"}
    for idx, header in enumerate(headers, start=1):
        if normalize_key(header) in candidates:
            return idx
    raise RuntimeError("Khong tim thay cot SBD/So bao danh trong hang tieu de.")


def connect_sheet(sheet_id: str, worksheet_name: str | None) -> SheetContext:
    credentials_path = os.getenv("GOOGLE_APPLICATION_CREDENTIALS")
    local_credentials = Path(__file__).with_name("service_account.json")
    if credentials_path:
        gc = gspread.service_account(filename=credentials_path)
    elif local_credentials.exists():
        gc = gspread.service_account(filename=str(local_credentials))
    else:
        gc = gspread.service_account()
    spreadsheet = gc.open_by_key(sheet_id)
    worksheet = spreadsheet.worksheet(worksheet_name) if worksheet_name else spreadsheet.sheet1
    headers = worksheet.row_values(1)

    sbd_col = find_sbd_column(headers)
    subject_cols: dict[str, int] = {}
    for idx, header in enumerate(headers, start=1):
        subject = canonical_subject(header)
        if subject:
            subject_cols[subject] = idx

    if not subject_cols:
        raise RuntimeError("Khong tim thay cot mon hoc nao trong Google Sheet.")

    return SheetContext(
        worksheet=worksheet,
        headers=headers,
        sbd_col=sbd_col,
        subject_cols=subject_cols,
    )


def describe_exception(exc: Exception) -> str:
    parts = [str(exc).strip()]
    cause = exc.__cause__
    while cause:
        text = str(cause).strip()
        if text and text not in parts:
            parts.append(text)
        cause = cause.__cause__
    return " | ".join(part for part in parts if part) or exc.__class__.__name__


def local_service_account_email() -> str | None:
    credentials_path = os.getenv("GOOGLE_APPLICATION_CREDENTIALS")
    path = Path(credentials_path) if credentials_path else Path(__file__).with_name("service_account.json")
    if not path.exists():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return data.get("client_email")
    except (OSError, json.JSONDecodeError):
        return None


def parse_score_text(score_text: str) -> dict[str, str]:
    scores: dict[str, str] = {}
    clean = BeautifulSoup(score_text or "", "html.parser").get_text(" ")
    clean = strip_accents(clean).lower()
    clean = re.sub(r"\s+", " ", clean)
    for match in SCORE_PATTERN.finditer(clean):
        subject = canonical_subject(match.group("subject"))
        if subject:
            scores[subject] = match.group("score").replace(",", ".")
    return scores


def normalize_score(value: Any) -> str | None:
    if value is None or value == "":
        return None
    if isinstance(value, str):
        stripped = value.strip()
        if not stripped or stripped == "---":
            return None
        value = stripped.replace(",", ".")
    try:
        return str(round(float(value), 2)).rstrip("0").rstrip(".")
    except (TypeError, ValueError):
        return str(value)


def first_present(record: dict[str, Any], *keys: str) -> Any:
    for key in keys:
        if key in record and record[key] not in (None, ""):
            return record[key]
    return None


def extract_baochinhphu_record(payload: Any) -> dict[str, Any] | None:
    if isinstance(payload, dict) and payload.get("found") is True and isinstance(payload.get("_source"), dict):
        return payload["_source"]
    if isinstance(payload, list) and payload and isinstance(payload[0], dict):
        return payload[0]
    if isinstance(payload, dict) and any(key in payload for key in ("SOBAODANH", "Sobaodanh", "TOAN", "Toan")):
        return payload
    return None


def scores_from_baochinhphu_record(record: dict[str, Any]) -> dict[str, str]:
    pairs = {
        "toan": first_present(record, "TOAN", "Toan"),
        "van": first_present(record, "VA", "Van"),
        "ly": first_present(record, "LI", "Li"),
        "hoa": first_present(record, "HO", "Hoa"),
        "sinh": first_present(record, "SI", "Sinh"),
        "tin": first_present(record, "TI", "Tinhoc"),
        "su": first_present(record, "SU", "Su"),
        "dia": first_present(record, "DI", "Dia"),
        "kinh te phap luat": first_present(record, "KTPL", "GDKTPL"),
        "ngoai ngu": first_present(record, "NN", "Ngoaingu"),
    }

    cong_nghe = first_present(record, "CNCN", "CNNN")
    if cong_nghe is not None:
        pairs["cong nghe"] = cong_nghe

    scores: dict[str, str] = {}
    for subject, value in pairs.items():
        score = normalize_score(value)
        if score is not None:
            scores[subject] = score
    return scores


def baochinhphu_raw_text(record: dict[str, Any]) -> str:
    labels = [
        ("Số báo danh", first_present(record, "SOBAODANH", "Sobaodanh")),
        ("Toán", first_present(record, "TOAN", "Toan")),
        ("Văn", first_present(record, "VA", "Van")),
        ("Lý", first_present(record, "LI", "Li")),
        ("Hóa", first_present(record, "HO", "Hoa")),
        ("Sinh", first_present(record, "SI", "Sinh")),
        ("Tin học", first_present(record, "TI", "Tinhoc")),
        ("CNCN", first_present(record, "CNCN")),
        ("CNNN", first_present(record, "CNNN")),
        ("Sử", first_present(record, "SU", "Su")),
        ("Địa", first_present(record, "DI", "Dia")),
        ("GD KTPL", first_present(record, "KTPL", "GDKTPL")),
        ("Ngoại ngữ", first_present(record, "NN", "Ngoaingu")),
        ("Mã môn ngoại ngữ", first_present(record, "MON_NN", "Mangoaingu")),
    ]
    return " | ".join(f"{label}: {value}" for label, value in labels if value not in (None, ""))


def make_session(verify_tls: bool) -> requests.Session:
    session = requests.Session()
    session.verify = verify_tls
    session.headers.update(
        {
            "User-Agent": (
                "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                "AppleWebKit/537.36 (KHTML, like Gecko) "
                "Chrome/126.0 Safari/537.36"
            ),
            "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
        }
    )
    return session


def check_lookup_site(session: requests.Session, base_url: str) -> None:
    response = session.get(base_url.rstrip("/"), timeout=30)
    response.raise_for_status()


def save_captcha(session: requests.Session, base_url: str, captcha_dir: Path, label: str) -> Path:
    captcha_dir.mkdir(parents=True, exist_ok=True)
    captcha_url = f"{base_url.rstrip('/')}/TraCuu/GetCaptcha"
    response = session.get(captcha_url, params={"time": int(time.time() * 1000), "choose": "1"}, timeout=30)
    response.raise_for_status()
    safe_label = re.sub(r"[^A-Za-z0-9_-]+", "_", label).strip("_") or "captcha"
    out = captcha_dir / f"{safe_label}.png"
    out.write_bytes(response.content)
    shutil.copyfile(out, captcha_dir / "captcha_latest.png")
    return out


def open_captcha_image(captcha_path: Path) -> None:
    try:
        if hasattr(os, "startfile"):
            os.startfile(str(captcha_path))  # type: ignore[attr-defined]
        else:
            print("May khong ho tro mo anh tu dong; hay mo file CAPTCHA thu cong.")
    except OSError as exc:
        print(f"Khong mo duoc anh CAPTCHA tu dong: {exc}")


def lookup_one(
    session: requests.Session,
    base_url: str,
    sbd: str,
    captcha_dir: Path,
    max_attempts: int,
    open_captcha: bool,
    solver: BaseCaptchaSolver | None = None,
    proxy_manager: ProxyManager | None = None,
) -> tuple[dict[str, str], str]:
    base_url = base_url.rstrip("/")
    if proxy_manager:
        proxy_manager.on_request()
        proxy_manager.apply_to_session(session)

    session.get(base_url, timeout=30).raise_for_status()

    for attempt in range(1, max_attempts + 1):
        if proxy_manager:
            proxy_manager.apply_to_session(session)

        captcha_path = save_captcha(session, base_url, captcha_dir, f"{sbd}_lan_{attempt}_{int(time.time())}")

        if solver and not isinstance(solver, ManualCaptchaSolver):
            print(f"\nSBD {sbd} (lan {attempt}/{max_attempts}) - dang tu dong giai CAPTCHA bang {solver.__class__.__name__}...")
            try:
                confirm_code = solver.solve_image(captcha_path)
                print(f"Ma CAPTCHA gia duoc: {confirm_code}")
            except Exception as exc:
                print(f"Giai CAPTCHA tu dong thai bai: {exc}")
                if proxy_manager and proxy_manager.has_proxy():
                    proxy_manager.rotate_ip()
                if attempt < max_attempts:
                    continue
                raise RuntimeError(f"Giai CAPTCHA tu dong thai bai cho SBD {sbd}: {exc}") from exc
        else:
            print(f"\nSBD {sbd} - mo anh CAPTCHA: {captcha_path}")
            if open_captcha:
                open_captcha_image(captcha_path)
            confirm_code = input("Nhap ma xac nhan: ").strip()
            if not confirm_code:
                raise RuntimeError("Da huy vi khong nhap CAPTCHA.")

        try:
            response = session.post(
                f"{base_url}/TraCuu/TraCuu",
                data={"SOBAODANH": sbd, "ConfirmCode": confirm_code},
                headers={"X-Requested-With": "XMLHttpRequest", "Referer": base_url},
                timeout=30,
            )
            response.raise_for_status()
        except requests.RequestException as exc:
            print(f"Loi mang/proxy khi truy van SBD {sbd}: {exc}")
            if proxy_manager and proxy_manager.has_proxy():
                proxy_manager.rotate_ip()
            if attempt < max_attempts:
                continue
            raise

        try:
            payload = response.json()
        except ValueError:
            raise RuntimeError(f"Phan hoi khong phai JSON cho SBD {sbd}: {response.text[:300]}")

        message = payload.get("Message")
        if message:
            print(f"Trang bao loi: {message}")
            if proxy_manager and proxy_manager.has_proxy() and ("ma xac nhan" in message.lower() or "sai" in message.lower()):
                proxy_manager.rotate_ip()
            if attempt < max_attempts:
                continue
            raise RuntimeError(f"Khong tra duoc SBD {sbd}: {message}")

        raw_scores = payload.get("DIEM_THI", "")
        scores = parse_score_text(raw_scores)
        if not scores:
            raise RuntimeError(f"Khong tach duoc diem tu phan hoi SBD {sbd}: {raw_scores}")
        return scores, raw_scores

    raise RuntimeError(f"Khong tra duoc SBD {sbd}.")


def lookup_one_baochinhphu(session: requests.Session, sbd: str) -> tuple[dict[str, str], str]:
    response = session.get(
        BAOCHINHPHU_API_URL,
        params={"keywords": sbd, "captchaToken": ""},
        headers={
            "Accept": "application/json, text/javascript, */*; q=0.01",
            "Referer": "https://baochinhphu.vn/tra-cuu-diem-thi.htm",
            "X-Requested-With": "XMLHttpRequest",
        },
        timeout=30,
        allow_redirects=False,
    )

    if response.status_code in (301, 302, 303, 307, 308):
        location = response.headers.get("location", "")
        if "404" in location:
            raise RuntimeError(
                "API Bao Chinh phu dang yeu cau reCAPTCHA v3 an. "
                "Trang khong bat nhap captcha, nhung server khong cho goi API truc tiep tu requests."
            )
        raise RuntimeError(f"API Bao Chinh phu redirect bat thuong: {location}")

    response.raise_for_status()
    try:
        payload = response.json()
    except ValueError:
        raise RuntimeError(f"Phan hoi Bao Chinh phu khong phai JSON cho SBD {sbd}: {response.text[:300]}")

    record = extract_baochinhphu_record(payload)
    if not record:
        raise RuntimeError(f"Khong co ket qua tim kiem cho SBD {sbd}")

    scores = scores_from_baochinhphu_record(record)
    if not scores:
        raise RuntimeError(f"Khong tach duoc diem tu phan hoi Bao Chinh phu cho SBD {sbd}: {payload}")

    raw_text = baochinhphu_raw_text(record)
    return scores, raw_text


class ManualSkip(Exception):
    pass


class BrowserReadTimeout(Exception):
    pass


def set_clipboard_text(text: str) -> None:
    subprocess.run(
        ["powershell", "-NoProfile", "-Command", "Set-Clipboard -Value $input"],
        input=text,
        text=True,
        encoding="utf-8",
        check=True,
    )


def get_clipboard_text() -> str:
    result = subprocess.run(
        ["powershell", "-NoProfile", "-Command", "Get-Clipboard -Raw"],
        text=True,
        encoding="utf-8",
        capture_output=True,
        check=False,
    )
    return result.stdout.strip()


def parse_manual_score_text(text: str) -> dict[str, str]:
    scores = parse_score_text(text)
    if scores:
        return scores

    lines = [line.strip() for line in BeautifulSoup(text or "", "html.parser").get_text("\n").splitlines()]
    lines = [line for line in lines if line]
    for idx, line in enumerate(lines[:-1]):
        subject = canonical_subject(line)
        if not subject:
            continue
        next_value = lines[idx + 1].strip()
        if re.fullmatch(r"[0-9]{1,2}(?:[,.][0-9]{1,2})?\*?", next_value):
            scores[subject] = next_value.replace(",", ".")

    if scores:
        return scores

    clean = strip_accents(text or "").lower()
    clean = re.sub(r"\s+", " ", clean)
    subject_pattern = (
        r"toan|ngu\s*van|van|vat\s*li|vat\s*ly|ly|hoa(?:\s*hoc)?|sinh(?:\s*hoc)?|"
        r"lich\s*su|su|dia(?:\s*li|\s*ly)?|ngoai\s*ngu(?:\s*tieng\s*anh)?|"
        r"tieng\s*anh(?:\s*n1)?|anh|n1|gdkt\s*&?\s*pl|gd\s*ktpl|kt\s*&?\s*pl|"
        r"ktpl|gdcd|giao\s*duc\s*cong\s*dan|giao\s*duc\s*kinh\s*te\s*va\s*phap\s*luat|"
        r"kinh\s*te\s*phap\s*luat|tin(?:\s*hoc)?|cong\s*nghe"
    )
    pattern = re.compile(
        rf"(?P<subject>{subject_pattern})\s*[:=\-]?\s+(?P<score>[0-9]{{1,2}}(?:[,.][0-9]{{1,2}})?\*?)",
        re.IGNORECASE,
    )
    for match in pattern.finditer(clean):
        subject = canonical_subject(match.group("subject"))
        if subject:
            scores[subject] = match.group("score").replace(",", ".")
    return scores


def extract_result_block_for_sbd(text: str, sbd: str) -> str:
    if not text or sbd not in text:
        return ""

    for match in re.finditer(re.escape(sbd), text):
        start = max(0, match.start() - 80)
        end = min(len(text), match.end() + 700)
        block = text[start:end]
        lower_block = normalize_key(block)
        if not any(subject in lower_block for subject in ("toan", "van", "ly", "hoa", "ngoai ngu", "ktpl")):
            continue
        if parse_manual_score_text(block):
            return block

    return ""


def lookup_one_manual(sbd: str) -> tuple[dict[str, str], str]:
    set_clipboard_text(sbd)
    print(f"\nDa copy SBD {sbd} vao clipboard.")
    print("Ban paste SBD vao web, bam Tim kiem, roi copy phan ket qua diem.")

    while True:
        raw = input("Nhan Enter de tool doc clipboard ket qua, hoac paste diem vao day (skip/q): ").strip()
        command = raw.lower()
        if command in {"q", "quit", "exit"}:
            raise KeyboardInterrupt
        if command in {"skip", "bo qua", "bỏ qua"}:
            raise ManualSkip(f"Bo qua SBD {sbd}")

        if not raw:
            raw = get_clipboard_text()

        if not raw or raw == sbd:
            print("Clipboard chua co ket qua diem. Hay copy ket qua tren web roi nhan Enter lai.")
            continue

        scores = parse_manual_score_text(raw)
        if scores:
            return scores, raw

        print("Chua tach duoc diem. Ban co the paste dang: Toan: 8 Van: 7.75 KTPL: 7.25 N1: 4")


def find_free_port(preferred: int) -> int:
    if is_chrome_debug_port(preferred):
        return preferred

    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        if sock.connect_ex(("127.0.0.1", preferred)) != 0:
            return preferred

    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def is_chrome_debug_port(port: int) -> bool:
    try:
        response = requests.get(f"http://127.0.0.1:{port}/json/version", timeout=1)
        return response.ok and "webSocketDebuggerUrl" in response.text
    except Exception:
        return False


def find_chrome_exe() -> str:
    candidates = [
        os.getenv("CHROME_PATH", ""),
        str(Path(os.getenv("PROGRAMFILES", "")) / "Google/Chrome/Application/chrome.exe"),
        str(Path(os.getenv("PROGRAMFILES(X86)", "")) / "Google/Chrome/Application/chrome.exe"),
        str(Path(os.getenv("LOCALAPPDATA", "")) / "Google/Chrome/Application/chrome.exe"),
        str(Path(os.getenv("PROGRAMFILES", "")) / "Microsoft/Edge/Application/msedge.exe"),
        str(Path(os.getenv("PROGRAMFILES(X86)", "")) / "Microsoft/Edge/Application/msedge.exe"),
        str(Path(os.getenv("LOCALAPPDATA", "")) / "Microsoft/Edge/Application/msedge.exe"),
    ]
    for candidate in candidates:
        if candidate and Path(candidate).exists():
            return candidate
    raise RuntimeError("Khong tim thay Chrome/Edge. Co the set bien CHROME_PATH toi chrome.exe.")


def wait_for_chrome(port: int, process: subprocess.Popen[Any], timeout_seconds: int = 25) -> None:
    deadline = time.time() + timeout_seconds
    last_error: Exception | None = None
    while time.time() < deadline:
        if process.poll() is not None:
            raise RuntimeError(f"Chrome/Edge da thoat som voi ma {process.returncode}.")
        try:
            response = requests.get(f"http://127.0.0.1:{port}/json/version", timeout=1)
            if response.ok:
                return
        except Exception as exc:
            last_error = exc
        time.sleep(0.4)
    raise RuntimeError(f"Chrome remote-debug khong san sang tren port {port}: {last_error}")


def launch_reader_browser(url: str, port: int) -> int:
    port = find_free_port(port)
    if is_chrome_debug_port(port):
        ensure_reader_page(port, url)
        return port

    profile_dir = Path(f"chrome_reader_profile_{port}").resolve()
    profile_dir.mkdir(exist_ok=True)
    chrome = find_chrome_exe()
    process = subprocess.Popen(
        [
            chrome,
            f"--remote-debugging-port={port}",
            "--remote-allow-origins=*",
            f"--user-data-dir={profile_dir}",
            "--new-window",
            "--no-first-run",
            "--no-default-browser-check",
            url,
        ],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    wait_for_chrome(port, process)
    return port


def ensure_reader_page(port: int, url: str) -> None:
    try:
        tabs = requests.get(f"http://127.0.0.1:{port}/json", timeout=3).json()
        for tab in tabs:
            if tab.get("type") == "page" and "baochinhphu.vn/tra-cuu-diem-thi" in tab.get("url", ""):
                return
        requests.put(f"http://127.0.0.1:{port}/json/new?{url}", timeout=3)
    except Exception:
        return


def get_reader_tab_ws_url(port: int, url_hint: str) -> str:
    tabs = requests.get(f"http://127.0.0.1:{port}/json", timeout=3).json()
    for tab in tabs:
        if tab.get("type") == "page" and "webSocketDebuggerUrl" in tab:
            if "tra-cuu-diem-thi" in tab.get("url", "") or "baochinhphu.vn" in tab.get("url", ""):
                return tab["webSocketDebuggerUrl"]
    for tab in tabs:
        if tab.get("type") == "page" and "webSocketDebuggerUrl" in tab:
            return tab["webSocketDebuggerUrl"]
    response = requests.put(f"http://127.0.0.1:{port}/json/new?{url_hint}", timeout=3)
    return response.json()["webSocketDebuggerUrl"]


def get_reader_tab_ws_urls(port: int) -> list[str]:
    tabs = requests.get(f"http://127.0.0.1:{port}/json", timeout=3).json()
    return [
        tab["webSocketDebuggerUrl"]
        for tab in tabs
        if tab.get("type") == "page" and "webSocketDebuggerUrl" in tab
    ]


def cdp_evaluate(ws_url: str, expression: str) -> Any:
    ws = websocket.create_connection(ws_url, timeout=5, suppress_origin=True)
    try:
        message_id = int(time.time() * 1000) % 1_000_000
        ws.send(
            json.dumps(
                {
                    "id": message_id,
                    "method": "Runtime.evaluate",
                    "params": {
                        "expression": expression,
                        "returnByValue": True,
                        "awaitPromise": True,
                    },
                }
            )
        )
        while True:
            payload = json.loads(ws.recv())
            if payload.get("id") == message_id:
                if "exceptionDetails" in payload:
                    raise RuntimeError(payload["exceptionDetails"].get("text", "Loi evaluate DOM"))
                return payload.get("result", {}).get("result", {}).get("value")
    finally:
        ws.close()


def clear_browser_result(ws_url: str) -> None:
    cdp_evaluate(
        ws_url,
        "(() => { const sr = document.querySelector('#searchresult'); if (sr) sr.innerHTML = ''; return true; })()",
    )


def clear_browser_results(port: int) -> None:
    for ws_url in get_reader_tab_ws_urls(port):
        try:
            clear_browser_result(ws_url)
        except Exception:
            continue


def read_browser_result_text(ws_url: str) -> str:
    body_text = cdp_evaluate(ws_url, "document.body ? document.body.innerText : ''")
    return str(body_text or "").strip()

    value = cdp_evaluate(
        ws_url,
        """
        (() => {
            const sr = document.querySelector('#searchresult') || document;
            const card = sr.querySelector('.score-card') || sr;
            const sbd = card.querySelector('.score-sbd-value')?.innerText?.trim() || '';
            const items = Array.from(card.querySelectorAll('.score-item')).map((item) => {
                const subject = item.querySelector('.score-subject')?.innerText?.trim() || '';
                const score = item.querySelector('.score-value')?.innerText?.trim() || '';
                return subject && score ? `${subject}: ${score}` : '';
            }).filter(Boolean);
            if (items.length) {
                return (sbd ? `Số báo danh: ${sbd}\n` : '') + items.join('\n');
            }
            return sr.innerText || document.body?.innerText || '';
        })()
        """,
    )
    return str(value or "").strip()


def read_browser_result_text_from_port(port: int) -> str:
    best_text = ""
    for ws_url in get_reader_tab_ws_urls(port):
        try:
            text = read_browser_result_text(ws_url)
        except Exception:
            continue
        if not text:
            continue
        if parse_manual_score_text(text):
            return text
        if not best_text:
            best_text = text
    return best_text


def scroll_browser_pages_for_result(port: int) -> None:
    expression = """
    (() => {
        const sr = document.querySelector('#searchresult');
        if (sr) {
            sr.scrollIntoView({ block: 'center', behavior: 'instant' });
        } else {
            window.scrollBy(0, Math.max(400, Math.floor(window.innerHeight * 0.7)));
        }
        return true;
    })()
    """
    for ws_url in get_reader_tab_ws_urls(port):
        try:
            cdp_evaluate(ws_url, expression)
        except Exception:
            continue


def lookup_one_browser_manual(sbd: str, port: int, timeout_seconds: int) -> tuple[dict[str, str], str]:
    set_clipboard_text(sbd)
    clear_browser_results(port)
    print(f"\nDa copy SBD {sbd} vao clipboard.")
    print(f"Ban paste vao o tim kiem tren Chrome va bam Tim kiem. Tool se doi {timeout_seconds}s roi tu doc diem.")

    deadline = time.time() + timeout_seconds
    last_text = ""
    while time.time() < deadline:
        scroll_browser_pages_for_result(port)
        result_text = read_browser_result_text_from_port(port)
        if result_text and result_text != last_text:
            last_text = result_text
            result_block = extract_result_block_for_sbd(result_text, sbd)
            scores = parse_manual_score_text(result_block) if result_block else {}
            if scores:
                return scores, result_block
            if "khong co ket qua" in normalize_key(result_text):
                raise RuntimeError(f"Khong co ket qua tim kiem cho SBD {sbd}")
        time.sleep(0.8)

    result_text = read_browser_result_text_from_port(port)
    raise BrowserReadTimeout(f"Qua {timeout_seconds}s van chua doc duoc diem dung SBD {sbd}. Text hien co: {result_text[:160]}")


def build_update_cells(row_idx: int, scores: dict[str, str], subject_cols: dict[str, int]) -> list[gspread.Cell]:
    cells: list[gspread.Cell] = []
    for subject, score in scores.items():
        col_idx = subject_cols.get(subject)
        if col_idx:
            cells.append(gspread.Cell(row_idx, col_idx, score))
    return cells


def append_raw_log(row_idx: int, sbd: str, raw_scores: str, scores: dict[str, str]) -> None:
    log_path = Path("lookup_raw_log.csv")
    is_new = not log_path.exists()
    clean_raw = BeautifulSoup(raw_scores or "", "html.parser").get_text(" ")
    clean_raw = re.sub(r"\s+", " ", clean_raw).strip()
    with log_path.open("a", newline="", encoding="utf-8-sig") as fh:
        writer = csv.writer(fh)
        if is_new:
            writer.writerow(["row", "SBD", "raw_from_site", "parsed_subjects", "parsed_count"])
        writer.writerow(
            [
                row_idx,
                sbd,
                clean_raw,
                "; ".join(f"{subject}={score}" for subject, score in sorted(scores.items())),
                len(scores),
            ]
        )


def existing_subject_values(row: list[str], subject_cols: dict[str, int]) -> list[str]:
    values = []
    for col_idx in subject_cols.values():
        if col_idx <= len(row):
            values.append(row[col_idx - 1].strip())
    return values


def export_public_csv(sheet_id: str, out_path: Path) -> None:
    url = f"https://docs.google.com/spreadsheets/d/{sheet_id}/export"
    response = requests.get(url, params={"format": "csv", "gid": "0"}, timeout=30)
    response.raise_for_status()
    out_path.write_bytes(response.content)


def detect_provider(provider: str, lookup_url: str) -> str:
    if provider != "auto":
        return provider
    if "baochinhphu.vn" in lookup_url or "hotroapi.baochinhphu.vn" in lookup_url:
        return "browser"
    return "tayninh"


def main() -> int:
    load_dotenv()
    parser = argparse.ArgumentParser(description="Tra diem TN THPT 2026 va cap nhat Google Sheet.")
    parser.add_argument("--sheet-id", default=os.getenv("GOOGLE_SHEET_ID", DEFAULT_SHEET_ID))
    parser.add_argument("--worksheet", default=os.getenv("GOOGLE_WORKSHEET_NAME") or None)
    parser.add_argument("--lookup-url", default=os.getenv("LOOKUP_URL", DEFAULT_LOOKUP_URL))
    parser.add_argument("--provider", choices=["auto", "browser", "manual", "baochinhphu", "tayninh"], default="auto")
    parser.add_argument("--limit", type=int, default=None, help="So dong toi da can xu ly.")
    parser.add_argument("--only-sbd", default=None, help="Chi xu ly dung mot SBD de test.")
    parser.add_argument("--start-sbd", default=None, help="Bo qua cac dong truoc SBD nay.")
    parser.add_argument("--start-row", type=int, default=2, help="Dong bat dau trong Google Sheet, mac dinh la 2.")
    parser.add_argument("--delay", type=float, default=float(os.getenv("REQUEST_DELAY_SECONDS", "1.5")))
    parser.add_argument("--browser-port", type=int, default=9222, help="Port remote-debug cho Chrome/Edge reader.")
    parser.add_argument("--browser-timeout", type=int, default=15, help="So giay cho ban nhap SBD va bam Tim kiem.")
    parser.add_argument("--max-captcha-attempts", type=int, default=3)
    parser.add_argument("--open-captcha", action="store_true", help="Tu dong mo anh CAPTCHA bang trinh xem anh mac dinh.")
    parser.add_argument(
        "--allow-insecure-ssl",
        action="store_true",
        help="Bo qua xac minh SSL cho trang tra cuu neu may bi loi chung chi. Chi dung khi can thiet.",
    )
    parser.add_argument("--skip-filled", action="store_true", help="Bo qua dong da co it nhat mot diem.")
    parser.add_argument("--dry-run", action="store_true", help="Chi tra cuu/in ket qua, khong ghi vao Google Sheet.")
    parser.add_argument("--export-public-csv", action="store_true", help="Chi tai ban CSV cong khai cua sheet ve local.")
    parser.add_argument("--show-service-email", action="store_true", help="In email service account can share quyen Editor.")
    parser.add_argument("--captcha-solver", choices=["manual", "local_ocr", "2captcha", "yescaptcha", "turnstile_local"], default=os.getenv("CAPTCHA_SOLVER", "manual"), help="He thong giai CAPTCHA tu dong.")
    parser.add_argument("--2captcha-key", default=os.getenv("TWOCAPTCHA_API_KEY") or os.getenv("2CAPTCHA_API_KEY"), help="API Key cho 2Captcha.")
    parser.add_argument("--yescaptcha-key", default=os.getenv("YESCAPTCHA_CLIENT_KEY"), help="Client Key cho YesCaptcha.")
    parser.add_argument("--turnstile-sitekey", default=os.getenv("TURNSTILE_SITEKEY"), help="Sitekey Cloudflare Turnstile.")
    parser.add_argument("--proxy", default=os.getenv("PROXY_LIST") or os.getenv("PROXY"), help="Proxy (IP:PORT hoac file chua danh sach proxy).")
    parser.add_argument("--proxy-rotate-url", default=os.getenv("PROXY_ROTATE_URL"), help="URL API de doi IP proxy.")
    parser.add_argument("--proxy-change-interval", type=int, default=int(os.getenv("PROXY_CHANGE_INTERVAL", "0")), help="Tu dong doi IP sau N luot tra cuu (0 = tat).")
    parser.add_argument("--threads", "--workers", type=int, default=int(os.getenv("WORKERS", "4")), help="So luong luong xu ly dong thoi (multithreading), mac dinh 4.")
    args = parser.parse_args()

    if args.show_service_email:
        email = local_service_account_email()
        if email:
            print(email)
            return 0
        print("Khong doc duoc client_email tu service_account.json.", file=sys.stderr)
        return 2

    provider = detect_provider(args.provider, args.lookup_url)
    cert_store_ok = configure_windows_cert_store()

    if args.export_public_csv:
        out_path = Path("sheet_public_export.csv")
        export_public_csv(args.sheet_id, out_path)
        print(f"Da tai CSV: {out_path.resolve()}")
        return 0

    try:
        sheet = connect_sheet(args.sheet_id, args.worksheet)
    except Exception as exc:
        print(
            "Khong ket noi duoc Google Sheet de ghi. "
            "Hay kiem tra GOOGLE_APPLICATION_CREDENTIALS va quyen Editor cua service account.",
            file=sys.stderr,
        )
        print(f"Chi tiet: {describe_exception(exc)}", file=sys.stderr)
        return 2

    rows = sheet.worksheet.get_all_values()
    if len(rows) < args.start_row:
        print("Khong co dong du lieu nao de xu ly.")
        return 0

    if args.allow_insecure_ssl:
        import urllib3

        urllib3.disable_warnings(urllib3.exceptions.InsecureRequestWarning)
        print("Canh bao: dang bo qua xac minh SSL cho trang tra cuu theo tuy chon --allow-insecure-ssl.")

    proxy_manager = ProxyManager(
        proxy_input=args.proxy,
        rotate_url=args.proxy_rotate_url,
        change_interval=args.proxy_change_interval,
    )
    twocaptcha_key = getattr(args, "2captcha_key", None)
    solver = get_captcha_solver(
        solver_type=args.captcha_solver,
        twocaptcha_key=twocaptcha_key,
        yescaptcha_key=args.yescaptcha_key,
    )

    session = make_session(verify_tls=not args.allow_insecure_ssl)
    if proxy_manager.has_proxy():
        proxy_manager.apply_to_session(session)

    if not args.lookup_url and provider not in ("baochinhphu", "manual"):
        print("Loi: Vui long cung cap Trang Tra Cuu Tinh (--lookup-url hoac bien LOOKUP_URL trong .env/Web UI).", file=sys.stderr)
        return 2

    try:
        check_lookup_site(session, args.lookup_url)
    except requests.exceptions.SSLError as exc:
        print("Khong ket noi duoc trang tra cuu vi loi chung chi SSL.", file=sys.stderr)
        if not cert_store_ok:
            print("Goi truststore chua duoc cai. Hay chay: .\\.venv\\Scripts\\python.exe -m pip install -r requirements.txt", file=sys.stderr)
        print(f"Chi tiet: {exc}", file=sys.stderr)
        print("Neu trang van mo binh thuong tren trinh duyet va ban tin dung trang nay, chay lai voi --allow-insecure-ssl.", file=sys.stderr)
        return 3
    except Exception as exc:
        print(f"Khong ket noi duoc trang tra cuu: {exc}", file=sys.stderr)
        return 3

    captcha_dir = Path("captcha").resolve()
    reader_port: int | None = None
    if provider == "browser":
        reader_port = launch_reader_browser(args.lookup_url, args.browser_port)
        print(f"Da mo Chrome/Edge reader tren port {reader_port}. Dung dung cua so do de tra SBD theo tool.")

    tasks: list[tuple[int, str, list[str]]] = []
    start_sbd_seen = args.start_sbd is None

    for row_idx in range(args.start_row, len(rows) + 1):
        if args.limit is not None and len(tasks) >= args.limit:
            break

        row = rows[row_idx - 1]
        sbd = row[sheet.sbd_col - 1].strip() if sheet.sbd_col <= len(row) else ""
        if not sbd:
            continue
        if args.only_sbd and sbd != args.only_sbd:
            continue
        if not start_sbd_seen:
            if sbd == args.start_sbd:
                start_sbd_seen = True
            else:
                continue

        if args.skip_filled and any(existing_subject_values(row, sheet.subject_cols)):
            continue

        tasks.append((row_idx, sbd, row))

    processed = 0
    failed: list[tuple[str, str]] = []
    sheet_lock = threading.Lock()
    failed_lock = threading.Lock()

    def worker_task(item: tuple[int, str, list[str]]) -> None:
        nonlocal processed
        row_idx, sbd, row = item
        worker_session = make_session(verify_tls=not args.allow_insecure_ssl)
        try:
            if provider == "browser":
                if reader_port is None:
                    raise RuntimeError("Chrome reader chua san sang.")
                scores, raw_scores = lookup_one_browser_manual(
                    sbd=sbd,
                    port=reader_port,
                    timeout_seconds=args.browser_timeout,
                )
            elif provider == "manual":
                scores, raw_scores = lookup_one_manual(sbd=sbd)
            elif provider == "baochinhphu":
                scores, raw_scores = lookup_one_baochinhphu(session=worker_session, sbd=sbd)
            else:
                scores, raw_scores = lookup_one(
                    session=worker_session,
                    base_url=args.lookup_url,
                    sbd=sbd,
                    captcha_dir=captcha_dir,
                    max_attempts=args.max_captcha_attempts,
                    open_captcha=args.open_captcha,
                    solver=solver,
                    proxy_manager=proxy_manager,
                )

            with sheet_lock:
                processed += 1
                append_raw_log(row_idx, sbd, raw_scores, scores)
                printable = ", ".join(f"{subject}={score}" for subject, score in sorted(scores.items()))
                print(f"SBD {sbd}: {printable}")
                if len(scores) < 4:
                    print("Luu y: trang chi tra ve it hon 4 diem cho SBD nay. Da ghi raw vao lookup_raw_log.csv de doi chieu.")

                cells = build_update_cells(row_idx, scores, sheet.subject_cols)
                if not cells:
                    print(f"Khong co cot phu hop de ghi diem cho SBD {sbd}.")
                elif args.dry_run:
                    print(f"Dry-run: se cap nhat {len(cells)} o o dong {row_idx}.")
                else:
                    sheet.worksheet.update_cells(cells, value_input_option="USER_ENTERED")
                    print(f"Da cap nhat dong {row_idx}.")

        except KeyboardInterrupt:
            print("\nDa dung theo yeu cau nguoi dung.")
        except ManualSkip as exc:
            print(str(exc))
        except BrowserReadTimeout as exc:
            with failed_lock:
                failed.append((sbd, str(exc)))
            print(f"Loi SBD {sbd}: {exc}", file=sys.stderr)
        except Exception as exc:
            with failed_lock:
                failed.append((sbd, str(exc)))
            print(f"Loi SBD {sbd}: {exc}", file=sys.stderr)

        if args.delay > 0:
            time.sleep(args.delay)

    num_threads = min(args.threads, len(tasks)) if tasks else 1
    if num_threads > 1 and provider not in ("browser", "manual"):
        print(f"Khoi chay {num_threads} luong xu ly song song (multithreading) cho {len(tasks)} SBD...")
        with concurrent.futures.ThreadPoolExecutor(max_workers=num_threads) as executor:
            list(executor.map(worker_task, tasks))
    else:
        for item in tasks:
            worker_task(item)

    if failed:
        with Path("failed_sbd.csv").open("w", newline="", encoding="utf-8") as fh:
            writer = csv.writer(fh)
            writer.writerow(["SBD", "error"])
            writer.writerows(failed)
        print(f"Co {len(failed)} SBD loi. Da ghi failed_sbd.csv")

    print(f"Hoan tat. Da xu ly {processed} dong.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
