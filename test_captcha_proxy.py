import unittest
from pathlib import Path
from captcha_solver import get_captcha_solver, ManualCaptchaSolver, TwoCaptchaSolver, YesCaptchaSolver, TurnstileLocalSolver
from proxy_manager import ProxyManager, parse_proxy_string


class TestProxyManager(unittest.TestCase):
    def test_parse_proxy_string(self):
        # Test ip:port
        p1 = parse_proxy_string("127.0.0.1:8080")
        self.assertEqual(p1, {"http": "http://127.0.0.1:8080", "https": "http://127.0.0.1:8080"})

        # Test ip:port:user:pass
        p2 = parse_proxy_string("1.2.3.4:8080:user:pass")
        self.assertEqual(p2, {"http": "http://user:pass@1.2.3.4:8080", "https": "http://user:pass@1.2.3.4:8080"})

        # Test full URI
        p3 = parse_proxy_string("socks5://user:pass@5.6.7.8:1080")
        self.assertEqual(p3, {"http": "socks5://user:pass@5.6.7.8:1080", "https": "socks5://user:pass@5.6.7.8:1080"})

    def test_proxy_manager_rotation(self):
        proxies = ["1.1.1.1:8080", "2.2.2.2:8080"]
        pm = ProxyManager(proxy_input=proxies, change_interval=2)
        
        self.assertTrue(pm.has_proxy())
        p_first = pm.get_current_proxy()
        self.assertEqual(p_first["http"], "http://1.1.1.1:8080")

        # Call on_request 1
        pm.on_request()
        # Call on_request 2 (should trigger rotation)
        pm.on_request()
        
        p_second = pm.get_current_proxy()
        self.assertEqual(p_second["http"], "http://2.2.2.2:8080")


class TestCaptchaSolverFactory(unittest.TestCase):
    def test_factory_manual(self):
        solver = get_captcha_solver("manual")
        self.assertIsInstance(solver, ManualCaptchaSolver)

    def test_factory_2captcha(self):
        solver = get_captcha_solver("2captcha", twocaptcha_key="test_key")
        self.assertIsInstance(solver, TwoCaptchaSolver)

    def test_factory_yescaptcha(self):
        solver = get_captcha_solver("yescaptcha", yescaptcha_key="test_key")
        self.assertIsInstance(solver, YesCaptchaSolver)

    def test_factory_turnstile_local(self):
        solver = get_captcha_solver("turnstile_local")
        self.assertIsInstance(solver, TurnstileLocalSolver)


if __name__ == "__main__":
    unittest.main()
