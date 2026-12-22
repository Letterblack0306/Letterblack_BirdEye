# saveFrameToPng Flush Timing — ae-render-and-verify-async

## Timing Trap

saveFrameToPng is asynchronous. It returns roughly 450 ms before the PNG finishes writing to disk. Calling sha256 immediately upon ExtendScript return risks hashing:
- A missing file
- A truncated PNG
- Stale bytes from a previous render

This breaks both frame_sha256 integrity and duplicate-frame suppression.

## Source Caveat

The ~450 ms figure comes from a single open-source bridge (solomondivyananth/aftereffects-mcp), mirrored on Glama. Glama listing is NOT independent confirmation.

## Flush Latency Variables

Flush latency varies with:
- Composition resolution
- Bit depth
- Effects load
- Storage speed

## Benchmarking Requirement (LET-147)

Bench actual saveFrameToPng disk-flush latency on the installed Main PC After Effects version under representative composition loads before production tuning. Label polling thresholds EXPERIMENTAL until validated.

## Recommended Poll Parameters (EXPERIMENTAL)

- Start polling immediately after saveFrameToPng returns
- Use short intervals covering at least ~450 ms plus margin
- Cap with a hard timeout
- Require non-zero, stable byte length across two consecutive polls
- Validate PNG signature and IEND trailer
