from __future__ import annotations

import base64
import json
import logging
import re
import time
from pathlib import Path
from typing import Any

import requests

logger = logging.getLogger(__name__)


class CaptchaSolverError(Exception):
    """Lỗi xảy ra trong quá trình giải CAPTCHA."""
    pass


class BaseCaptchaSolver:
    """Interface cơ sở cho các hệ thống giải CAPTCHA."""

    def solve_image(self, image_source: bytes | Path | str) -> str:
        """Giải CAPTCHA hình ảnh (Image-to-Text)."""
        raise NotImplementedError

    def solve_turnstile(self, sitekey: str, page_url: str) -> str:
        """Giải Cloudflare Turnstile CAPTCHA và trả về token cf-turnstile-response."""
        raise NotImplementedError


class ManualCaptchaSolver(BaseCaptchaSolver):
    """Giải CAPTCHA thủ công bằng cách nhắc người dùng nhập từ terminal."""

    def solve_image(self, image_source: bytes | Path | str) -> str:
        if isinstance(image_source, (str, Path)):
            path_str = str(image_source)
            print(f"\n[Manual Solver] Mở ảnh CAPTCHA tại: {path_str}")
        else:
            print("\n[Manual Solver] Đã tải ảnh CAPTCHA mới.")

        code = input("Nhập mã xác nhận CAPTCHA: ").strip()
        if not code:
            raise CaptchaSolverError("Hủy giải CAPTCHA thủ công do không nhập mã.")
        return code

    def solve_turnstile(self, sitekey: str, page_url: str) -> str:
        print(f"\n[Manual Solver] Vui lòng vượt qua Turnstile tại {page_url} (Sitekey: {sitekey})")
        token = input("Dán mã cf-turnstile-response thu được: ").strip()
        if not token:
            raise CaptchaSolverError("Hủy giải Turnstile thủ công do không dán token.")
        return token


class TwoCaptchaSolver(BaseCaptchaSolver):
    """Giải CAPTCHA tự động bằng dịch vụ 2Captcha API."""

    def __init__(self, api_key: str, timeout: int = 60, poll_interval: float = 3.0) -> None:
        if not api_key:
            raise ValueError("2Captcha API key không được để trống.")
        self.api_key = api_key
        self.timeout = timeout
        self.poll_interval = poll_interval
        self.in_url = "https://2captcha.com/in.php"
        self.res_url = "https://2captcha.com/res.php"

    def _get_image_base64(self, image_source: bytes | Path | str) -> str:
        if isinstance(image_source, bytes):
            raw_bytes = image_source
        else:
            raw_bytes = Path(image_source).read_bytes()
        return base64.b64encode(raw_bytes).decode("utf-8")

    def solve_image(self, image_source: bytes | Path | str) -> str:
        b64_img = self._get_image_base64(image_source)
        payload = {
            "key": self.api_key,
            "method": "base64",
            "body": b64_img,
            "json": 1,
        }

        logger.info("Đang gửi yêu cầu giải CAPTCHA hình ảnh đến 2Captcha...")
        try:
            resp = requests.post(self.in_url, data=payload, timeout=20)
            data = resp.json()
        except Exception as exc:
            raise CaptchaSolverError(f"Không thể kết nối đến 2Captcha: {exc}") from exc

        if data.get("status") != 1:
            error_text = data.get("request", "UNKNOWN_ERROR")
            raise CaptchaSolverError(f"2Captcha gửi task thất bại: {error_text}")

        task_id = data.get("request")
        return self._poll_result(task_id)

    def solve_turnstile(self, sitekey: str, page_url: str) -> str:
        payload = {
            "key": self.api_key,
            "method": "turnstile",
            "sitekey": sitekey,
            "pageurl": page_url,
            "json": 1,
        }

        logger.info("Đang gửi yêu cầu giải Cloudflare Turnstile đến 2Captcha...")
        try:
            resp = requests.post(self.in_url, data=payload, timeout=20)
            data = resp.json()
        except Exception as exc:
            raise CaptchaSolverError(f"Không thể kết nối đến 2Captcha Turnstile: {exc}") from exc

        if data.get("status") != 1:
            error_text = data.get("request", "UNKNOWN_ERROR")
            raise CaptchaSolverError(f"2Captcha tạo Turnstile task thất bại: {error_text}")

        task_id = data.get("request")
        return self._poll_result(task_id)

    def _poll_result(self, task_id: str) -> str:
        deadline = time.time() + self.timeout
        params = {
            "key": self.api_key,
            "action": "get",
            "id": task_id,
            "json": 1,
        }

        while time.time() < deadline:
            time.sleep(self.poll_interval)
            try:
                resp = requests.get(self.res_url, params=params, timeout=15)
                data = resp.json()
            except Exception as exc:
                logger.warning(f"Lỗi khi polling 2Captcha task {task_id}: {exc}")
                continue

            if data.get("status") == 1:
                solution = data.get("request")
                logger.info("2Captcha giải CAPTCHA thành công.")
                return str(solution)

            req_val = data.get("request", "")
            if req_val != "CAPCHA_NOT_READY":
                raise CaptchaSolverError(f"2Captcha trả về lỗi trong quá trình chờ: {req_val}")

        raise CaptchaSolverError(f"Quá thời gian ({self.timeout}s) chờ 2Captcha giải CAPTCHA.")


class YesCaptchaSolver(BaseCaptchaSolver):
    """Giải CAPTCHA tự động bằng dịch vụ YesCaptcha API."""

    def __init__(self, client_key: str, timeout: int = 60, poll_interval: float = 2.5) -> None:
        if not client_key:
            raise ValueError("YesCaptcha clientKey không được để trống.")
        self.client_key = client_key
        self.timeout = timeout
        self.poll_interval = poll_interval
        self.create_task_url = "https://api.yescaptcha.com/createTask"
        self.get_result_url = "https://api.yescaptcha.com/getTaskResult"

    def _get_image_base64(self, image_source: bytes | Path | str) -> str:
        if isinstance(image_source, bytes):
            raw_bytes = image_source
        else:
            raw_bytes = Path(image_source).read_bytes()
        return base64.b64encode(raw_bytes).decode("utf-8")

    def solve_image(self, image_source: bytes | Path | str) -> str:
        b64_img = self._get_image_base64(image_source)
        payload = {
            "clientKey": self.client_key,
            "task": {
                "type": "ImageToTextTask",
                "body": b64_img,
            },
        }

        logger.info("Đang gửi yêu cầu giải CAPTCHA hình ảnh đến YesCaptcha...")
        try:
            resp = requests.post(self.create_task_url, json=payload, timeout=20)
            data = resp.json()
        except Exception as exc:
            raise CaptchaSolverError(f"Không thể kết nối đến YesCaptcha: {exc}") from exc

        if data.get("errorId", 0) != 0:
            error_desc = data.get("errorDescription", "UNKNOWN_ERROR")
            raise CaptchaSolverError(f"YesCaptcha tạo task thất bại: {error_desc}")

        task_id = data.get("taskId")
        return self._poll_result(task_id)

    def solve_turnstile(self, sitekey: str, page_url: str) -> str:
        payload = {
            "clientKey": self.client_key,
            "task": {
                "type": "TurnstileTaskProxyless",
                "websiteURL": page_url,
                "websiteKey": sitekey,
            },
        }

        logger.info("Đang gửi yêu cầu giải Turnstile đến YesCaptcha...")
        try:
            resp = requests.post(self.create_task_url, json=payload, timeout=20)
            data = resp.json()
        except Exception as exc:
            raise CaptchaSolverError(f"Không thể kết nối đến YesCaptcha Turnstile: {exc}") from exc

        if data.get("errorId", 0) != 0:
            error_desc = data.get("errorDescription", "UNKNOWN_ERROR")
            raise CaptchaSolverError(f"YesCaptcha tạo Turnstile task thất bại: {error_desc}")

        task_id = data.get("taskId")
        return self._poll_result(task_id)

    def _poll_result(self, task_id: Any) -> str:
        deadline = time.time() + self.timeout
        payload = {
            "clientKey": self.client_key,
            "taskId": task_id,
        }

        while time.time() < deadline:
            time.sleep(self.poll_interval)
            try:
                resp = requests.post(self.get_result_url, json=payload, timeout=15)
                data = resp.json()
            except Exception as exc:
                logger.warning(f"Lỗi khi polling YesCaptcha task {task_id}: {exc}")
                continue

            if data.get("status") == "ready":
                solution = data.get("solution", {})
                token = solution.get("token") or solution.get("text") or solution.get("gRecaptchaResponse")
                if token:
                    logger.info("YesCaptcha giải CAPTCHA thành công.")
                    return str(token)
                raise CaptchaSolverError(f"YesCaptcha báo ready nhưng không tìm thấy token/text: {solution}")

            if data.get("errorId", 0) != 0:
                error_desc = data.get("errorDescription", "UNKNOWN_ERROR")
                raise CaptchaSolverError(f"YesCaptcha báo lỗi: {error_desc}")

        raise CaptchaSolverError(f"Quá thời gian ({self.timeout}s) chờ YesCaptcha giải CAPTCHA.")


class TurnstileLocalSolver(BaseCaptchaSolver):
    """
    Giải Cloudflare Turnstile cục bộ thông qua trình duyệt headless (CDP / Chrome).
    Mở trang web trong trình duyệt tự động và trích xuất `cf-turnstile-response`.
    """

    def __init__(self, chrome_path: str | None = None, timeout: int = 30) -> None:
        self.chrome_path = chrome_path
        self.timeout = timeout

    def solve_image(self, image_source: bytes | Path | str) -> str:
        raise CaptchaSolverError("TurnstileLocalSolver chỉ dùng để giải Turnstile widget, không dùng cho captcha hình ảnh tĩnh.")

    def solve_turnstile(self, sitekey: str, page_url: str) -> str:
        import subprocess
        import websocket

        logger.info(f"Đang chạy Local Turnstile Solver cho URL: {page_url}...")
        
        profile_dir = Path("chrome_turnstile_profile").resolve()
        profile_dir.mkdir(exist_ok=True)
        
        from tra_cuu_diem import find_chrome_exe, find_free_port, wait_for_chrome
        chrome_exe = self.chrome_path or find_chrome_exe()
        port = find_free_port(9555)

        proc = subprocess.Popen(
            [
                chrome_exe,
                f"--remote-debugging-port={port}",
                "--remote-allow-origins=*",
                f"--user-data-dir={profile_dir}",
                "--headless=new",
                "--no-first-run",
                "--no-default-browser-check",
                page_url,
            ],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )

        try:
            wait_for_chrome(port, proc, timeout_seconds=15)
            
            tabs_resp = requests.get(f"http://127.0.0.1:{port}/json", timeout=5)
            tabs = tabs_resp.json()
            ws_url = None
            for tab in tabs:
                if tab.get("type") == "page" and "webSocketDebuggerUrl" in tab:
                    ws_url = tab["webSocketDebuggerUrl"]
                    break

            if not ws_url:
                raise CaptchaSolverError("Không lấy được WebSocket Debugger URL của Chrome Turnstile solver.")

            deadline = time.time() + self.timeout
            script = """
            (() => {
                const el = document.querySelector('[name="cf-turnstile-response"]') || 
                           document.querySelector('textarea[name="cf-turnstile-response"]') ||
                           document.querySelector('input[name="cf-turnstile-response"]');
                return el ? el.value : '';
            })()
            """

            ws = websocket.create_connection(ws_url, timeout=5, suppress_origin=True)
            try:
                msg_id = 1
                while time.time() < deadline:
                    msg_id += 1
                    ws.send(json.dumps({
                        "id": msg_id,
                        "method": "Runtime.evaluate",
                        "params": {"expression": script, "returnByValue": True}
                    }))
                    payload = json.loads(ws.recv())
                    token = payload.get("result", {}).get("result", {}).get("value", "")
                    if token and len(token) > 10:
                        logger.info("Local Turnstile Solver giải thành công token!")
                        return token
                    time.sleep(1.0)
            finally:
                ws.close()

            raise CaptchaSolverError(f"Hết thời gian ({self.timeout}s) chờ Turnstile token trên trang local solver.")

        finally:
            proc.terminate()
            try:
                proc.wait(timeout=3)
            except Exception:
                proc.kill()


class LocalOcrSolver(BaseCaptchaSolver):
    """
    Giai CAPTCHA hinh anh MIEN PHI 100% bang model OCR cuc bo (ddddocr / pytesseract).
    Khong ton chi phi API, chay cuc nhanh (~0.05 giay/anh).
    """

    def __init__(self) -> None:
        self._ocr = None
        try:
            import ddddocr
            self._ocr = ddddocr.DdddOcr(show_ad=False)
            logger.info("Da khoi tao thanh cong model Local OCR (ddddocr).")
        except Exception:
            logger.info("Chua nap model ddddocr, se dung fallback OCR.")

    def solve_image(self, image_source: bytes | Path | str) -> str:
        if isinstance(image_source, (str, Path)):
            raw_bytes = Path(image_source).read_bytes()
        else:
            raw_bytes = image_source

        if self._ocr:
            try:
                res = self._ocr.classification(raw_bytes)
                if res and isinstance(res, str):
                    code = re.sub(r"[^a-zA-Z0-9]", "", res.strip())
                    if code:
                        logger.info(f"Local OCR gia thanh cong: {code}")
                        return code
            except Exception as exc:
                logger.warning(f"Local OCR loi: {exc}")

        try:
            import io
            from PIL import Image
            import pytesseract

            img = Image.open(io.BytesIO(raw_bytes))
            code = pytesseract.image_to_string(img, config="--psm 7 -c tessedit_char_whitelist=ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789")
            code = code.strip()
            if code:
                return code
        except Exception:
            pass

        raise CaptchaSolverError("Chua cai dat model Local OCR mien phi (ddddocr/pytesseract). Ban co the cai ddddocr hoac chon 2Captcha/YesCaptcha/Manual.")

    def solve_turnstile(self, sitekey: str, page_url: str) -> str:
        raise CaptchaSolverError("LocalOcrSolver chi dung cho CAPTCHA hinh anh. Dung turnstile_local cho Turnstile widget.")


def get_captcha_solver(
    solver_type: str = "manual",
    twocaptcha_key: str | None = None,
    yescaptcha_key: str | None = None,
    timeout: int = 60,
) -> BaseCaptchaSolver:
    """Factory function tao bo giai CAPTCHA tuong ung."""
    stype = (solver_type or "manual").lower().strip()

    if stype in ("local_ocr", "ocr", "free"):
        return LocalOcrSolver()

    if stype == "2captcha":
        if not twocaptcha_key:
            raise ValueError("Thieu 2CAPTCHA_API_KEY khi chon solver=2captcha.")
        return TwoCaptchaSolver(api_key=twocaptcha_key, timeout=timeout)

    if stype == "yescaptcha":
        if not yescaptcha_key:
            raise ValueError("Thieu YESCAPTCHA_CLIENT_KEY khi chon solver=yescaptcha.")
        return YesCaptchaSolver(client_key=yescaptcha_key, timeout=timeout)

    if stype == "turnstile_local":
        return TurnstileLocalSolver(timeout=timeout)

    if stype in ("manual", "cli"):
        return ManualCaptchaSolver()

    raise ValueError(f"Loai solver CAPTCHA khong hop le: '{solver_type}'. Ho tro: manual, local_ocr, 2captcha, yescaptcha, turnstile_local.")
