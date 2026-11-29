import unittest
from vm_backup import parse_chunk, read_snapshot


class VmBackupTest(unittest.TestCase):
    def test_read_valid_snapshot(self):
        replies = iter([
            "NRP/1 x OK value=1 detail=stored=1 bytes=1 autorun=1 state=ready",
            "NRP/1 x OK value=1 detail=path=/programs/runtime_last.nvm offset=0 size=1 data=00 eof=1",
            "NRP/1 x OK state=WAITING bytes=1",
        ])
        self.assertEqual(read_snapshot(lambda _: next(replies)), b"\x00")

    def test_reject_incomplete_read(self):
        with self.assertRaises(ValueError):
            parse_chunk("NRP/1 x OK detail=path=/programs/runtime_last.nvm "
                        "offset=0 size=2 data=00 eof=1", 0)


if __name__ == "__main__":
    unittest.main()
