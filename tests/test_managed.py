"""Exercise the real child entry point without a game or LAN listener."""
import socket
import subprocess
import sys
import unittest


def free_port(kind):
    with socket.socket(type=kind) as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


class ManagedTest(unittest.TestCase):
    def test_route_swap_and_rollback(self):
        from tempfile import TemporaryDirectory
        from tests.test_core import make_provider
        from server.app.route_worker import LegacyRoute, RouteWorker
        with TemporaryDirectory() as root:
            worker = RouteWorker(make_provider(root))
            try:
                query = LegacyRoute("white", "SU", "A", "SU", "C", None)
                result = worker.plan(query)
                self.assertEqual(result["rooms"], ["A", "B", "C"])
                before = worker.revision
                with self.assertRaises(ValueError):
                    worker.replace(None, "invalid")
                self.assertEqual(before, worker.revision)
                self.assertEqual(result, worker.plan(query))
                worker.replace(None, None)
                self.assertNotEqual(before, worker.revision)
                self.assertEqual(result, worker.plan(query))
            finally:
                worker.close()

    def test_parent_pipe_and_external_owner(self):
        port = free_port(socket.SOCK_STREAM)
        args = [sys.executable, "-m", "server.app.main", "--managed", "--port", str(port),
                "--udp-port", str(free_port(socket.SOCK_DGRAM))]
        child = subprocess.Popen(args, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        try:
            import time
            deadline = time.monotonic() + 12
            while child.poll() is None and time.monotonic() < deadline:
                try:
                    with socket.create_connection(("127.0.0.1", port), timeout=.2):
                        break
                except OSError:
                    time.sleep(.05)
            other = subprocess.run(args, input=b"", capture_output=True, timeout=12)
            self.assertIn(b"EXTERNAL http://127.0.0.1", other.stdout, other.stderr)
            self.assertIsNone(child.poll())
            out, err = child.communicate(b"", timeout=12)
            self.assertEqual(child.returncode, 0, err)
            self.assertIn(b"READY http://127.0.0.1", out)
            self.assertIn(b"QR ", out)
        finally:
            if child.poll() is None:
                child.kill()
                child.communicate()
