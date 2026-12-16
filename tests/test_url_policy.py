import unittest
from unittest.mock import patch

from networking.url_policy import (
    NetworkPolicyError,
    validate_http_url,
    is_public_ip,
    validate_resolved_addresses,
    resolve_public_addresses,
)


class TestURLPolicy(unittest.TestCase):

    def test_valid_https_url(self):
        parsed = validate_http_url("https://example.com/video.mp4")
        self.assertEqual(parsed.hostname, "example.com")

    def test_valid_http_url(self):
        parsed = validate_http_url("http://example.com/video.mp4")
        self.assertEqual(parsed.scheme, "http")

    def test_reject_invalid_schemes(self):
        for url in (
            "ftp://example.com/file",
            "file:///etc/passwd",
            "javascript:alert(1)",
        ):
            with self.subTest(url=url):
                with self.assertRaises(NetworkPolicyError):
                    validate_http_url(url)

    def test_reject_credentials(self):
        with self.assertRaises(NetworkPolicyError):
            validate_http_url("https://user:password@example.com/")

    def test_reject_nonstandard_ports(self):
        for url in (
            "https://example.com:8080/",
            "http://example.com:443/",
            "https://example.com:0/",
        ):
            with self.subTest(url=url):
                with self.assertRaises(NetworkPolicyError):
                    validate_http_url(url)

    def test_reject_local_hostnames(self):
        for url in (
            "http://localhost/",
            "http://server.local/",
            "http://printer.localhost/",
        ):
            with self.subTest(url=url):
                with self.assertRaises(NetworkPolicyError):
                    validate_http_url(url)

    def test_reject_empty_or_invalid_urls(self):
        for url in ("", None, " example.com ", "https://"):
            with self.subTest(url=url):
                with self.assertRaises(NetworkPolicyError):
                    validate_http_url(url)

    def test_public_ipv4(self):
        self.assertTrue(is_public_ip("8.8.8.8"))

    def test_public_ipv6(self):
        self.assertTrue(is_public_ip("2606:4700:4700::1111"))

    def test_reject_private_and_local_ips(self):
        for address in (
            "127.0.0.1",
            "10.0.0.1",
            "172.16.0.1",
            "192.168.1.1",
            "169.254.1.1",
            "::1",
            "fe80::1",
            "fc00::1",
            "not-an-ip",
        ):
            with self.subTest(address=address):
                self.assertFalse(is_public_ip(address))

    def test_reject_mixed_public_and_private_dns(self):
        with self.assertRaises(NetworkPolicyError):
            validate_resolved_addresses(["8.8.8.8", "127.0.0.1"])

    def test_accept_public_dns_addresses(self):
        result = validate_resolved_addresses(
            ["8.8.8.8", "2606:4700:4700::1111", "8.8.8.8"]
        )
        self.assertEqual(len(result), 2)

    def test_reject_empty_dns_results(self):
        with self.assertRaises(NetworkPolicyError):
            validate_resolved_addresses([])

    @patch("networking.url_policy.socket.getaddrinfo")
    def test_resolve_public_dns(self, mock_dns):
        mock_dns.return_value = [
            (2, 1, 6, "", ("8.8.8.8", 443))
        ]

        result = resolve_public_addresses("example.com", 443)

        self.assertEqual(result, ("8.8.8.8",))
        mock_dns.assert_called_once()

    @patch("networking.url_policy.socket.getaddrinfo")
    def test_reject_private_dns_result(self, mock_dns):
        mock_dns.return_value = [
            (2, 1, 6, "", ("127.0.0.1", 443))
        ]

        with self.assertRaises(NetworkPolicyError):
            resolve_public_addresses("example.com", 443)

    @patch("networking.url_policy.socket.getaddrinfo")
    def test_dns_failure(self, mock_dns):
        mock_dns.side_effect = OSError("DNS unavailable")

        with self.assertRaises(NetworkPolicyError):
            resolve_public_addresses("example.com", 443)


if __name__ == "__main__":
    unittest.main()
