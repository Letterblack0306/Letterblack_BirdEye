import unittest

from source.control import app_gateway


class AppGatewayTests(unittest.TestCase):
    def test_internal_ports_are_dynamic(self):
        port = app_gateway._free_port()
        self.assertGreater(port, 0)
        self.assertNotEqual(port, 8766)


if __name__ == "__main__":
    unittest.main()
