"""Lynx's boundary in code: air capture keeps only her own traffic (no promiscuous mode, unicast only)."""

from pathlib import Path
import sys
import unittest
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
import lynx_capture_air_traffic as cap  # noqa: E402


class OwnTrafficOnly(unittest.TestCase):
    def test_tcpdump_is_not_promiscuous_and_filters_to_unicast(self):
        ip = mock.Mock(stdout="3: wlan0    inet 192.168.100.107/24 brd 192.168.100.255 scope global wlan0\n")
        with mock.patch.object(cap.subprocess, "Popen") as popen, \
                mock.patch.object(cap.subprocess, "run", return_value=ip), \
                mock.patch.object(cap, "PCAP_PATH", Path("/nonexistent/air.pcap")), \
                mock.patch.object(Path, "mkdir"):
            popen.return_value.poll.return_value = 0
            cap.capture_packets(seconds=3, max_packets=5)
        argv = popen.call_args[0][0]
        self.assertIn("-p", argv)
        self.assertEqual(argv[argv.index("-p") + 1:], cap.OWN_TRAFFIC_BASE + ["and", "not", "dst", "host", "192.168.100.255"])


if __name__ == "__main__":
    unittest.main()
