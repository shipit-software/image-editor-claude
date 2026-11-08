"""Synthetic image and stdio protocol tests."""

import base64
import json
from pathlib import Path
import struct
import subprocess
import sys
import unittest
import zlib

import server


def png_chunk(kind, data):
    return (struct.pack(">I", len(data)) + kind + data
            + struct.pack(">I", zlib.crc32(kind + data)))


def png(width, height):
    header = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)
    row = b"\x00" + b"\xF0\x00\x00" * width
    return (b"\x89PNG\r\n\x1a\n" + png_chunk(b"IHDR", header)
            + png_chunk(b"IDAT", zlib.compress(row * height))
            + png_chunk(b"IEND", b""))


def arguments(data, target="png", **kwargs):
    return {"base64": base64.b64encode(data).decode("ascii"),
            "inputFormat": "png", "outputFormat": target, **kwargs}


class ImageTests(unittest.TestCase):
    def test_crop_and_resize(self):
        call = arguments(png(3, 2), crop={"x": 1, "y": 0, "width": 2, "height": 2},
                         resize={"width": 4, "height": 3})
        content = server.edit(call)["content"][0]
        output = base64.b64decode(content["data"])
        self.assertEqual(content["mimeType"], "image/png")
        self.assertEqual(struct.unpack(">II", output[16:24]), (4, 3))

    def test_convert_roundtrip(self):
        content = server.edit(arguments(png(3, 2), "jpeg"))["content"][0]
        self.assertEqual(content["mimeType"], "image/jpeg")
        self.assertTrue(base64.b64decode(content["data"]).startswith(b"\xff\xd8\xff"))
        result = server.edit({"base64": content["data"], "inputFormat": "jpeg", "outputFormat": "png"})
        output = base64.b64decode(result["content"][0]["data"])
        self.assertEqual(struct.unpack(">II", output[16:24]), (3, 2))

    def test_rejects_incomplete_jpeg_and_trailing_bytes(self):
        content = server.edit(arguments(png(16, 16), "jpeg"))["content"][0]
        jpeg = base64.b64decode(content["data"])
        self.assertTrue(jpeg.endswith(b"\xff\xd9"))
        for invalid in (jpeg[:-2], jpeg + jpeg, jpeg + b"junk"):
            with self.subTest(length=len(invalid)):
                with self.assertRaisesRegex(ValueError, "complete, single-image JPEG"):
                    server.edit(arguments(invalid, inputFormat="jpeg"))

    def test_accepts_progressive_jpeg(self):
        jpeg = server.convert(png(16, 16), "png", "jpeg", ["-interlace", "Plane"])
        self.assertGreater(jpeg.count(b"\xff\xda"), 1)
        result = server.edit(arguments(jpeg, inputFormat="jpeg"))["content"][0]
        self.assertEqual(struct.unpack(">II", base64.b64decode(result["data"])[16:24]), (16, 16))

    def test_invalid_authority_and_geometry(self):
        image = png(3, 2)
        for invalid in (
            arguments(image, path="/etc/passwd"),
            arguments(image, url="https://example.com/image.png"),
            arguments(image, crop={"x": 2, "y": 0, "width": 2, "height": 2}),
            arguments(image, resize={"width": True, "height": 2}),
            arguments(b"https://example.com/image.png"),
            {**arguments(image), "base64": "Zh=="},
        ):
            with self.subTest(fields=tuple(invalid)):
                with self.assertRaises(ValueError):
                    server.edit(invalid)

    def test_oversize_dimensions_and_malformed_image(self):
        for invalid in (arguments(png(2049, 1)), arguments(b"\x89PNG\r\n\x1a\nmalformed")):
            with self.assertRaises(ValueError):
                server.edit(invalid)

    def test_animated_png_is_refused(self):
        image = png(1, 1)
        animated = image[:33] + png_chunk(b"acTL", struct.pack(">II", 2, 0)) + image[33:]
        with self.assertRaisesRegex(ValueError, "single-frame"):
            server.edit(arguments(animated))

    def test_undocumented_output_coder_is_denied(self):
        with self.assertRaises(ValueError):
            server.convert(png(1, 1), "png", "miff", [])

    def test_invalid_rpc_id_is_not_reflected(self):
        response = server.respond({"jsonrpc": "2.0", "method": "ping", "id": {"private": "value"}})
        self.assertIsNone(response["id"])
        self.assertEqual(response["error"]["code"], -32600)

    def test_stdio_protocol(self):
        def call(method, params, id_):
            return {"jsonrpc": "2.0", "method": method, "params": params, "id": id_}

        requests = [
            call("initialize", {"protocolVersion": "2025-06-18"}, 1),
            {"jsonrpc": "2.0", "method": "notifications/initialized"},
            call("tools/list", {}, 2),
            call("tools/call", {"name": "edit_image", "arguments": arguments(png(1, 1))}, 3),
        ]
        result = subprocess.run(
            [sys.executable, "-B", str(Path(server.__file__).resolve())],
            input="".join(json.dumps(request) + "\n" for request in requests),
            text=True, capture_output=True, timeout=5, check=True,
        )
        responses = [json.loads(line) for line in result.stdout.splitlines()]
        self.assertEqual([item["id"] for item in responses], [1, 2, 3])
        self.assertEqual(responses[0]["result"]["protocolVersion"], "2025-06-18")
        self.assertEqual(len(responses[1]["result"]["tools"]), 2)
        self.assertEqual(responses[2]["result"]["content"][0]["mimeType"], "image/png")
        self.assertEqual(result.stderr, "")
