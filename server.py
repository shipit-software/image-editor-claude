"""Explicit-byte PNG and JPEG editing over local MCP stdio."""

import base64
import fcntl
import json
import os
from pathlib import Path
import subprocess
import sys

MAX_INPUT = 1 << 20
MAX_OUTPUT = 2 << 20
MAX_LINE = 2 << 20
MAX_SIDE = 2048
ROOT = Path(__file__).resolve().parent
MIME = {"png": "image/png", "jpeg": "image/jpeg"}
DIMENSION = {"type": "integer", "minimum": 1, "maximum": MAX_SIDE}
COORDINATE = {"type": "integer", "minimum": 0, "maximum": MAX_SIDE - 1}
CROP_KEYS = ("x", "y", "width", "height")
RESIZE_KEYS = ("width", "height")
EDIT_SCHEMA = {
    "type": "object",
    "properties": {
        "base64": {"type": "string", "maxLength": 4 * ((MAX_INPUT + 2) // 3)},
        "inputFormat": {"enum": list(MIME)},
        "outputFormat": {"enum": list(MIME)},
        "crop": {
            "type": "object",
            "properties": {
                "x": COORDINATE, "y": COORDINATE,
                "width": DIMENSION, "height": DIMENSION,
            },
            "required": list(CROP_KEYS),
            "additionalProperties": False,
        },
        "resize": {
            "type": "object",
            "properties": {"width": DIMENSION, "height": DIMENSION},
            "required": list(RESIZE_KEYS),
            "additionalProperties": False,
        },
    },
    "required": ["base64", "inputFormat", "outputFormat"],
    "additionalProperties": False,
}
TOOLS = [
    {
        "name": "image_capabilities",
        "description": "Describe the formats, limits and explicit-byte image editing workflow.",
        "inputSchema": {"type": "object", "additionalProperties": False},
    },
    {
        "name": "edit_image",
        "description": "Crop, resize or convert one explicitly supplied PNG or JPEG image.",
        "inputSchema": EDIT_SCHEMA,
    },
]


def valid_keys(obj, required, optional=()):
    return (isinstance(obj, dict) and set(required) <= obj.keys()
            and obj.keys() <= set(required) | set(optional))


def box(obj, keys):
    if not valid_keys(obj, keys):
        raise ValueError("Image geometry must use the documented fields.")
    for key in keys:
        minimum = 0 if key in ("x", "y") else 1
        maximum = MAX_SIDE - 1 if minimum == 0 else MAX_SIDE
        if type(obj[key]) is not int or not minimum <= obj[key] <= maximum:
            raise ValueError("Image geometry exceeds the supported bounds.")
    return tuple(obj[key] for key in keys)


def image_bytes(value, fmt):
    if not isinstance(value, str) or len(value) > EDIT_SCHEMA["properties"]["base64"]["maxLength"]:
        raise ValueError("Supply bounded canonical base64 image bytes.")
    try:
        data = base64.b64decode(value, validate=True)
    except ValueError:
        raise ValueError("Supply bounded canonical base64 image bytes.") from None
    if not 0 < len(data) <= MAX_INPUT or base64.b64encode(data).decode("ascii") != value:
        raise ValueError("Supply bounded canonical base64 image bytes.")
    signature = b"\x89PNG\r\n\x1a\n" if fmt == "png" else b"\xff\xd8\xff"
    if not data.startswith(signature):
        raise ValueError("The image bytes do not match the supplied format.")
    if fmt == "png":
        check_png(data)
    else:
        check_jpeg(data)
    return data


def check_png(data):
    offset = 8
    while offset + 12 <= len(data):
        length = int.from_bytes(data[offset:offset + 4], "big")
        kind = data[offset + 4:offset + 8]
        next_offset = offset + 12 + length
        if next_offset > len(data) or kind == b"acTL":
            break
        if kind == b"IEND" and length == 0 and next_offset == len(data):
            return
        offset = next_offset
    raise ValueError("Supply a complete, single-frame PNG.")


def check_jpeg(data):
    """Require one marker stream ending exactly at EOI."""
    offset = 2
    in_scan = False
    saw_scan = False
    while offset < len(data):
        if in_scan:
            offset = data.find(b"\xff", offset)
            if offset == -1:
                break
        if data[offset] != 0xff:
            break
        while offset < len(data) and data[offset] == 0xff:
            offset += 1
        if offset == len(data):
            break
        marker = data[offset]
        offset += 1

        if marker == 0xd9:  # End of image
            if saw_scan and offset == len(data):
                return
            break
        if in_scan and (marker == 0 or 0xd0 <= marker <= 0xd7):
            continue  # Stuffed byte or restart marker in scan data
        if marker == 1:  # Standalone temporary marker
            continue
        if marker in (0, 0xd8) or 0xd0 <= marker <= 0xd7:
            break
        if offset + 2 > len(data):
            break
        length = int.from_bytes(data[offset:offset + 2], "big")
        if length < 2 or offset + length > len(data):
            break
        offset += length
        if marker == 0xda:  # Start of scan
            saw_scan = True
            in_scan = True
        elif marker != 0xdc:  # Define number of lines can occur during a scan
            in_scan = False
    raise ValueError("Supply a complete, single-image JPEG.")


def convert(data, source, target, arguments):
    try:
        fd = os.memfd_create("image-input", flags=os.MFD_CLOEXEC | os.MFD_ALLOW_SEALING)
        with os.fdopen(fd, "w+b") as image, os.fdopen(
            os.memfd_create("image-output", flags=os.MFD_CLOEXEC), "w+b"
        ) as output:
            image.write(data)
            image.flush()
            image.seek(0)
            fcntl.fcntl(fd, fcntl.F_ADD_SEALS, fcntl.F_SEAL_WRITE | fcntl.F_SEAL_GROW
                        | fcntl.F_SEAL_SHRINK | fcntl.F_SEAL_SEAL)
            subprocess.run(
                [
                    "/usr/bin/convert", "-limit", "width", str(MAX_SIDE),
                    "-limit", "height", str(MAX_SIDE), "-limit", "list-length", "2",
                    "-limit", "thread", "1", "-limit", "memory", "48MiB",
                    "-limit", "map", "0", "-limit", "disk", "0",
                    f"{source}:/proc/self/fd/{fd}", *arguments,
                    f"{target}:/proc/self/fd/{output.fileno()}",
                ],
                stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                pass_fds=(fd, output.fileno()), check=True, timeout=4, env={
                    "PATH": "/usr/bin", "LANG": "C", "HOME": "/nonexistent",
                    "MAGICK_CONFIGURE_PATH": str(ROOT),
                    "MAGICK_TEMPORARY_PATH": "/nonexistent",
                },
            )
            output.seek(0)
            return output.read(MAX_OUTPUT + 1)
    except (OSError, subprocess.SubprocessError):
        raise ValueError("The image could not be processed within the supported limits.") from None


def edit(arguments):
    if not valid_keys(arguments, ("base64", "inputFormat", "outputFormat"), ("crop", "resize")):
        raise ValueError("Supply only the documented image arguments.")
    source = arguments["inputFormat"]
    target = arguments["outputFormat"]
    if source not in ("png", "jpeg") or target not in ("png", "jpeg"):
        raise ValueError("The supported formats are PNG and JPEG.")
    data = image_bytes(arguments["base64"], source)
    crop = box(arguments["crop"], CROP_KEYS) if "crop" in arguments else None
    resize = box(arguments["resize"], RESIZE_KEYS) if "resize" in arguments else None
    operations = []
    if crop:
        size = convert(data, source, "info", ["-format", "%w %h"])
        width, height = (int(n) for n in size.split())
        x, y, crop_width, crop_height = crop
        if x + crop_width > width or y + crop_height > height:
            raise ValueError("The crop must fit within the image.")
        operations += ["+repage", "-crop", f"{crop_width}x{crop_height}+{x}+{y}", "+repage"]
    if resize:
        operations += ["-resize", f"{resize[0]}x{resize[1]}!"]
    if target == "jpeg":
        operations += ["-background", "#ffffff", "-alpha", "remove", "-quality", "88"]
    output = convert(data, source, target, [*operations, "-strip"])
    if not 0 < len(output) <= MAX_OUTPUT:
        raise ValueError("The output exceeds the supported byte limit.")
    return {"content": [{
        "type": "image", "mimeType": MIME[target],
        "data": base64.b64encode(output).decode("ascii"),
    }]}


def error_text(message):
    return {"isError": True, "content": [{"type": "text", "text": message}]}


def result(method, params):
    if method == "initialize":
        offered = params.get("protocolVersion")
        supported = ("2024-11-05", "2025-03-26", "2025-06-18", "2025-11-25")
        return {
            "protocolVersion": offered if offered in supported else supported[-1],
            "capabilities": {"tools": {}},
            "serverInfo": {"name": "image-byte-tools", "version": "0.1.0"},
        }
    if method == "ping":
        return {}
    if method == "tools/list":
        return {"tools": TOOLS}
    if method == "tools/call":
        name, args = params.get("name"), params.get("arguments", {})
        try:
            if name == "image_capabilities" and args == {}:
                return {"content": [{"type": "text", "text":
                    "Crop, resize or convert one explicit PNG or JPEG. "
                    "Input limit 1 MiB, output limit 2 MiB, dimensions up to 2048 px. "
                    "Only explicit image bytes are accepted. Tool bytes are visible in Claude."}]}
            if name == "edit_image":
                return edit(args)
            return error_text("Unknown tool or invalid arguments.")
        except ValueError as error:
            return error_text(str(error))
    return None


def respond(message):
    if not isinstance(message, dict) or message.get("jsonrpc") != "2.0":
        return {"jsonrpc": "2.0", "id": None, "error": {"code": -32600, "message": "Invalid request"}}
    if "id" not in message:
        return None
    request_id = message["id"]
    if type(request_id) not in (int, str):
        return {"jsonrpc": "2.0", "id": None, "error": {"code": -32600, "message": "Invalid request ID"}}
    response = {"jsonrpc": "2.0", "id": request_id}
    params = message.get("params", {})
    if not isinstance(params, dict):
        return {**response, "error": {"code": -32602, "message": "Invalid parameters"}}
    value = result(message.get("method"), params)
    if value is None:
        return {**response, "error": {"code": -32601, "message": "Method not found"}}
    return {**response, "result": value}


def main():
    while line := sys.stdin.buffer.readline(MAX_LINE + 1):
        if len(line) > MAX_LINE:
            return
        try:
            response = respond(json.loads(line))
        except (ValueError, UnicodeError, RecursionError):
            response = {"jsonrpc": "2.0", "id": None, "error": {"code": -32700, "message": "Invalid JSON"}}
        if response is not None:
            print(json.dumps(response, separators=(",", ":")), flush=True)


if __name__ == "__main__":
    main()
