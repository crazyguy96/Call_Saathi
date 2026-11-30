"""Run from the project root with python tests/replay_phone.py."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from test_twilio_bridge import ENV, PhoneTests


if __name__ == '__main__':
    ENV.update(PUBLIC_BASE_URL='http://127.0.0.1', TWILIO_VALIDATE_SIGNATURE='false')
    case = PhoneTests('test_signed_replay_with_wav')
    case.show_result = True
    result = unittest.TextTestRunner(verbosity=2).run(unittest.TestSuite([case]))
    raise SystemExit(0 if result.wasSuccessful() else 1)
