# Image Editor Claude plugin

Crop, resize, or convert an explicitly supplied PNG or JPEG image. The tools read base64 image bytes from the tool call and return an image content block. No local path or remote URL is accepted. Image processing occurs locally, and the bytes supplied to or returned by the tool are part of the Claude conversation. Use synthetic images when testing.

This local development candidate requires Linux with Python 3.10+ and ImageMagick at /usr/bin/convert. The Linux runtime uses anonymous memory for codec input and output. It supports a single PNG or JPEG up to 1 MiB and 2048 pixels per side. Output is limited to 2 MiB. Crop coordinates use a zero-based top-left origin in the encoded pixels. Resize uses exact requested width and height, which may change aspect ratio. JPEG output flattens transparency onto white. Output metadata is stripped.

The two tools are image_capabilities and edit_image. Start a local plugin rehearsal with claude --plugin-dir pointing to this directory in an isolated test session. To run the synthetic tests in the public-only development environment, use python3 -B -m unittest -v test_server.

The full browser editor is available at [Image Editor](https://imageeditornow.com/).
