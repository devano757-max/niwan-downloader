import socket
import unittest
from unittest.mock import patch, MagicMock

from networking.safe_socket import (
    create_public_connection,
    _create_validated_socket,
)
from networking.url_policy import NetworkPolicyError


class TestSafeSocket(unittest.TestCase):

    @patch("networking.safe_socket.socket.socket")
    @patch("networking.safe_socket.socket.getaddrinfo")
    def test_connects_using_validated_ip(self, mock_dns, mock_socket):
        mock_dns.return_value = [
            (socket.AF_INET, socket.SOCK_STREAM, 6, "", ("8.8.8.8", 443))
        ]

        fake_sock = MagicMock()
        mock_socket.return_value = fake_sock

        result = create_public_connection(("example.com", 443))

        self.assertIs(result, fake_sock)
        mock_dns.assert_called_once_with(
            "example.com",
            443,
            type=socket.SOCK_STREAM,
        )
        fake_sock.connect.assert_called_once_with(("8.8.8.8", 443))

    @patch("networking.safe_socket.socket.socket")
    @patch("networking.safe_socket.socket.getaddrinfo")
    def test_rejects_private_dns_before_socket_creation(
        self, mock_dns, mock_socket
    ):
        mock_dns.return_value = [
            (socket.AF_INET, socket.SOCK_STREAM, 6, "", ("127.0.0.1", 443))
        ]

        with self.assertRaises(NetworkPolicyError):
            create_public_connection(("example.com", 443))

        mock_socket.assert_not_called()

    @patch("networking.safe_socket.socket.socket")
    @patch("networking.safe_socket.socket.getaddrinfo")
    def test_rejects_mixed_dns_before_socket_creation(
        self, mock_dns, mock_socket
    ):
        mock_dns.return_value = [
            (socket.AF_INET, socket.SOCK_STREAM, 6, "", ("8.8.8.8", 443)),
            (socket.AF_INET, socket.SOCK_STREAM, 6, "", ("192.168.1.1", 443)),
        ]

        with self.assertRaises(NetworkPolicyError):
            create_public_connection(("example.com", 443))

        mock_socket.assert_not_called()

    @patch("networking.safe_socket.socket.socket")
    @patch("networking.safe_socket.socket.getaddrinfo")
    def test_rejects_empty_dns(self, mock_dns, mock_socket):
        mock_dns.return_value = []

        with self.assertRaises(NetworkPolicyError):
            create_public_connection(("example.com", 443))

        mock_socket.assert_not_called()

    @patch("networking.safe_socket.socket.socket")
    @patch("networking.safe_socket.socket.getaddrinfo")
    def test_dns_failure(self, mock_dns, mock_socket):
        mock_dns.side_effect = OSError("DNS failure")

        with self.assertRaises(NetworkPolicyError):
            create_public_connection(("example.com", 443))

        mock_socket.assert_not_called()

    @patch("networking.safe_socket.socket.socket")
    def test_socket_uses_validated_sockaddr(self, mock_socket):
        fake_sock = MagicMock()
        mock_socket.return_value = fake_sock

        address_info = (
            socket.AF_INET,
            socket.SOCK_STREAM,
            6,
            "",
            ("8.8.8.8", 443),
        )

        result = _create_validated_socket(address_info, timeout=10)

        self.assertIs(result, fake_sock)
        fake_sock.settimeout.assert_called_once_with(10)
        fake_sock.connect.assert_called_once_with(("8.8.8.8", 443))

    @patch("networking.safe_socket.socket.socket")
    def test_socket_closed_when_connect_fails(self, mock_socket):
        fake_sock = MagicMock()
        fake_sock.connect.side_effect = OSError("Connection failed")
        mock_socket.return_value = fake_sock

        address_info = (
            socket.AF_INET,
            socket.SOCK_STREAM,
            6,
            "",
            ("8.8.8.8", 443),
        )

        with self.assertRaises(OSError):
            _create_validated_socket(address_info)

        fake_sock.close.assert_called_once()

    @patch("networking.safe_socket.socket.socket")
    @patch("networking.safe_socket.socket.getaddrinfo")
    def test_source_address_filters_address_family(
        self, mock_dns, mock_socket
    ):
        mock_dns.return_value = [
            (socket.AF_INET6, socket.SOCK_STREAM, 6, "", ("2606:4700:4700::1111", 443, 0, 0)),
            (socket.AF_INET, socket.SOCK_STREAM, 6, "", ("8.8.8.8", 443)),
        ]

        fake_sock = MagicMock()
        mock_socket.return_value = fake_sock

        create_public_connection(
            ("example.com", 443),
            source_address=("192.0.2.10", 0),
        )

        fake_sock.connect.assert_called_once_with(("8.8.8.8", 443))
        fake_sock.bind.assert_called_once_with(("192.0.2.10", 0))


if __name__ == "__main__":
    unittest.main()
