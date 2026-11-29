import unittest

from decision import parse_decision


class DecisionTest(unittest.TestCase):
    def test_prose_and_action_policy(self):
        self.assertEqual(parse_decision("I noticed."), ("I noticed.", None))
        choice = '{"response":"A sound woke me.","action":{"name":"led_rgb","args":{"red":4,"green":0,"blue":0}}}'
        self.assertEqual(parse_decision(choice)[1]["name"], "led_rgb")
        self.assertIsNone(parse_decision(choice, allow_action=False)[1])
        self.assertIsNone(parse_decision('{"response":"No.","action":{"name":"led_rgb","args":{"red":255,"green":0,"blue":0}}}')[1])
        self.assertIsNone(parse_decision('{"response":"No.","action":{"name":"vm_load","args":{}}}')[1])


if __name__ == "__main__":
    unittest.main()
