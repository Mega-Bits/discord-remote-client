import unittest

from gateway.protocol import (
    INTERNAL_OPCODE,
    InstructionStream,
    ProtocolError,
    complete_prefix_length,
    encode,
    join,
    parse,
)


class EncodeTests(unittest.TestCase):
    def test_encode_counts_code_points(self):
        self.assertEqual(encode("size", 0, 1024, 768), "4.size,1.0,4.1024,3.768;")
        self.assertEqual(encode("clipboard", "äö😀"), "9.clipboard,3.äö😀;")

    def test_encode_internal_opcode(self):
        self.assertEqual(encode(INTERNAL_OPCODE, "ping", 12), "0.,4.ping,2.12;")

    def test_round_trip(self):
        text = encode("select", "rdp") + encode("key", 65307, 1) + encode("", "x,y;z")
        instructions = parse(text)
        self.assertEqual([i.opcode for i in instructions], ["select", "key", ""])
        self.assertEqual(instructions[1].args, ["65307", "1"])
        self.assertEqual(instructions[2].args, ["x,y;z"])
        self.assertEqual(join(instructions), text)


class ParseTests(unittest.TestCase):
    def test_incomplete_instruction_is_rejected(self):
        for text in ("4.size,1.0", "4.size,1.0,", "4.si", "4"):
            with self.subTest(text=text), self.assertRaises(ProtocolError):
                parse(text)

    def test_invalid_length(self):
        for text in ("x.size;", "-1.a;", "4.sizeX", "12345678.a;"):
            with self.subTest(text=text), self.assertRaises(ProtocolError):
                parse(text)

    def test_non_ascii_digits_are_rejected(self):
        with self.assertRaises(ProtocolError):
            parse("٤.size;")

    def test_empty_input(self):
        self.assertEqual(parse(""), [])


class CompletePrefixTests(unittest.TestCase):
    def test_prefix(self):
        first = encode("sync", 1)
        self.assertEqual(complete_prefix_length(first + "4.sy"), len(first))
        self.assertEqual(complete_prefix_length(first + first), 2 * len(first))
        self.assertEqual(complete_prefix_length("4.sync,"), 0)
        self.assertEqual(complete_prefix_length(""), 0)


class InstructionStreamTests(unittest.TestCase):
    def test_reassembles_instructions_split_across_chunks(self):
        text = encode("img", 1, 14, 0, "image/png", 0, 0) + encode("blob", 1, "QUJD" * 100) + encode("end", 1)
        stream = InstructionStream()
        output = ""
        for start in range(0, len(text), 7):
            output += stream.feed(text[start : start + 7])
            # Every emitted piece must consist of complete instructions only.
            parse(output)
        self.assertEqual(output, text)
        self.assertEqual(stream.pending, "")

    def test_keeps_incomplete_tail(self):
        stream = InstructionStream()
        self.assertEqual(stream.feed("4.sync,2.10;4.sy"), "4.sync,2.10;")
        self.assertEqual(stream.pending, "4.sy")
        self.assertEqual(stream.feed("nc,2.11;"), "4.sync,2.11;")

    def test_limits_pending_data(self):
        stream = InstructionStream(max_pending=16)
        with self.assertRaises(ProtocolError):
            stream.feed("100." + "a" * 50)

    def test_rejects_garbage(self):
        with self.assertRaises(ProtocolError):
            InstructionStream().feed("hello world;")


if __name__ == "__main__":
    unittest.main()
