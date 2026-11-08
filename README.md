# Image Byte Tools for Claude Code

Crop, resize or convert an image in Claude Code when you can supply its PNG or JPEG bytes as base64. The plugin returns an image in the requested format. It is a small tool for one image at a time. For an editor with visual file selection and a preview, use [Image Editor](https://imageeditornow.com/).

## Try a local copy

Use Claude Code on Linux or Ubuntu in WSL, with Python 3.10 or later and ImageMagick 6 available at `/usr/bin/convert`. The plugin uses Linux anonymous memory descriptors, so use Claude Code from inside WSL when testing on Windows.

From the plugin folder, start a session with:

```sh
claude --plugin-dir "$PWD"
```

Use `/mcp` to check that the plugin server is connected. Ask Claude to call `image_capabilities` for the formats and limits. For a synthetic image whose bytes you have already encoded, try: “Use Image Byte Tools to crop this PNG from x=1, y=0 to a 2×3 rectangle, resize it to 3×2 and return JPEG. Here are the explicit base64 bytes: …”

The crop origin is the top left of the encoded image. Resize uses the exact width and height you supply, which can change the aspect ratio. JPEG output flattens transparency onto white and the plugin strips output metadata. Input is limited to a single PNG or JPEG of up to 1 MiB and 2048 pixels per side. Output is limited to 2 MiB. The plugin returns an error for an unsupported format or a crop outside the image. It rejects incomplete JPEGs and bytes appended after a complete JPEG.

## Data handling

The tool receives only the image bytes and edit options that the Claude tool call includes. It has no path, URL or automatic attachment input. The plugin invokes local ImageMagick with anonymous memory descriptors for the image, applies its bundled codec policy and returns the resulting bytes over standard input and output. The plugin makes no network requests and does not store the image after the operation. Input and output sent through Claude tools are part of the Claude conversation and are subject to your Claude account's data settings. Use a synthetic image for testing.

The verified host is Claude Code on Ubuntu in WSL. The local tool requires a host that can launch it.

## Run the local tests

Run `python3 -B -m unittest -v test_server` in a credential-free Linux test environment with Python and ImageMagick available.
