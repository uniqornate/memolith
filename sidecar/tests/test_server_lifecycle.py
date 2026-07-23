from __future__ import annotations

import sys
import unittest
from pathlib import Path
from unittest.mock import patch

SIDECAR = Path(__file__).resolve().parents[1]
if str(SIDECAR) not in sys.path:
    sys.path.insert(0, str(SIDECAR))

import server


class SidecarLifecycleTests(unittest.TestCase):
    def test_local_port_has_a_single_owner(self):
        first = server.SidecarHTTPServer(("127.0.0.1", 0), server.Handler)
        port = first.server_address[1]
        try:
            with self.assertRaises(OSError):
                duplicate = server.SidecarHTTPServer(
                    ("127.0.0.1", port),
                    server.Handler,
                )
                duplicate.server_close()
        finally:
            first.server_close()

    def test_duplicate_process_exits_without_an_unhandled_error(self):
        duplicate_error = OSError(10048, "address already in use")
        with patch.object(
            server,
            "SidecarHTTPServer",
            side_effect=duplicate_error,
        ):
            self.assertIsNone(server.main())


if __name__ == "__main__":
    unittest.main()
