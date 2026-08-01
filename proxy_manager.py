from __future__ import annotations

import logging
import random
import time
from pathlib import Path
from typing import Any

import requests

logger = logging.getLogger(__name__)


def parse_proxy_string(proxy_str: str) -> dict[str, str] | None:
    """
    Chuyển đổi chuỗi proxy dạng text thành dict hợp lệ cho requests.
    Hỗ trợ dạng:
      - ip:port
      - ip:port:user:pass
      - http://user:pass@ip:port
      - socks5://user:pass@ip:port
    """
    if not proxy_str or not proxy_str.strip():
        return None

    raw = proxy_str.strip()
    if "://" not in raw:
        parts = raw.split(":")
        if len(parts) == 2:
            ip, port = parts
            formatted = f"http://{ip}:{port}"
        elif len(parts) == 4:
            ip, port, user, password = parts
            formatted = f"http://{user}:{password}@{ip}:{port}"
        else:
            logger.warning(f"Định dạng proxy không hợp lệ: {raw}")
            return None
    else:
        formatted = raw

    return {
        "http": formatted,
        "https": formatted,
    }


class ProxyManager:
    """Quản lý Proxy và Giao thức Xoay IP."""

    def __init__(
        self,
        proxy_input: str | list[str] | Path | None = None,
        rotate_url: str | None = None,
        change_interval: int = 0,
        strategy: str = "round_robin",
    ) -> None:
        self.proxies_list: list[dict[str, str]] = []
        self.rotate_url: str | None = rotate_url.strip() if rotate_url else None
        self.change_interval = max(0, change_interval)
        self.strategy = strategy
        self.request_count = 0
        self.current_index = 0

        self._load_proxies(proxy_input)

    def _load_proxies(self, proxy_input: str | list[str] | Path | None) -> None:
        if not proxy_input:
            return

        lines: list[str] = []
        if isinstance(proxy_input, Path) or (isinstance(proxy_input, str) and Path(proxy_input).exists() and not proxy_input.startswith("http")):
            path = Path(proxy_input)
            if path.is_file():
                content = path.read_text(encoding="utf-8", errors="ignore")
                lines = [line.strip() for line in content.splitlines() if line.strip() and not line.startswith("#")]
        elif isinstance(proxy_input, list):
            lines = [str(p).strip() for p in proxy_input if str(p).strip()]
        elif isinstance(proxy_input, str):
            lines = [p.strip() for p in proxy_input.split(",") if p.strip()]

        for line in lines:
            parsed = parse_proxy_string(line)
            if parsed:
                self.proxies_list.append(parsed)

        if self.proxies_list:
            logger.info(f"Đã nạp {len(self.proxies_list)} proxy vào ProxyManager.")

    def has_proxy(self) -> bool:
        return len(self.proxies_list) > 0 or bool(self.rotate_url)

    def get_current_proxy(self) -> dict[str, str] | None:
        """Lấy proxy hiện tại cho `requests`."""
        if not self.proxies_list:
            return None

        if self.strategy == "random":
            return random.choice(self.proxies_list)

        idx = self.current_index % len(self.proxies_list)
        return self.proxies_list[idx]

    def trigger_rotate_api(self) -> bool:
        """Gọi API xoay IP (như TMProxy, Tinsoft, WWProxy, KiProxy, VietProxy,...)."""
        if not self.rotate_url:
            return False

        logger.info(f"Đang kích hoạt API xoay IP: {self.rotate_url}")
        try:
            resp = requests.get(self.rotate_url, timeout=15)
            logger.info(f"Phản hồi API xoay IP ({resp.status_code}): {resp.text[:200]}")
            time.sleep(2.0)  # Chờ 2s để IP mới có hiệu lực
            return resp.ok
        except Exception as exc:
            logger.error(f"Lỗi khi gọi API xoay IP: {exc}")
            return False

    def rotate_ip(self, force_api: bool = True) -> dict[str, str] | None:
        """Xoay sang IP / Proxy tiếp theo."""
        if self.rotate_url and force_api:
            self.trigger_rotate_api()

        if self.proxies_list:
            self.current_index = (self.current_index + 1) % len(self.proxies_list)
            new_proxy = self.get_current_proxy()
            logger.info(f"Đã chuyển sang Proxy mới [{self.current_index + 1}/{len(self.proxies_list)}]: {new_proxy}")
            return new_proxy

        return None

    def on_request(self) -> dict[str, str] | None:
        """
        Được gọi mỗi khi thực hiện 1 request tra cứu.
        Tự động xoay IP nếu đạt `change_interval`.
        """
        self.request_count += 1
        if self.change_interval > 0 and self.request_count >= self.change_interval:
            logger.info(f"Đạt ngưỡng {self.change_interval} lượt request, tự động xoay IP...")
            self.request_count = 0
            self.rotate_ip()

        return self.get_current_proxy()

    def apply_to_session(self, session: requests.Session) -> None:
        """Gắn proxy vào `requests.Session`."""
        proxy = self.get_current_proxy()
        if proxy:
            session.proxies.update(proxy)
        else:
            session.proxies.clear()
