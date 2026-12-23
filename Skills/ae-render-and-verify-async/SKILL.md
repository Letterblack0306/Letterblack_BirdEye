---
name: ae-render-and-verify-async
description: After Effects saveFrameToPng asynchronous frame verification for AEP_Chat+Gen. Unique per-invocation export paths, bounded file-readiness poll covering the ~450 ms flush window, PNG signature/IEND integrity check, frame_sha256 computation only after readiness, durable receipts with immutable task IDs.
license: MIT
metadata:
  compatibility: 'After Effects CEP/ExtendScript, Node.js'
  source: "LET-147, aftereffects-mcp repo (single source mirrored on Glama)"
  observed_date: "2026-12-20"
  maturity: "EXPERIMENTAL"
  tier: "2"
---

# ae-render-and-verify-async

## Trigger
Use when AEP_Chat+Gen needs to export a frame via ExtendScript saveFrameToPng, compute frame_sha256, suppress duplicate vision payloads when pixels are unchanged, and emit a durable receipt.

## Scope
After Effects CEP ToolRouter / ExtendScript frame export pipeline. Covers the asynchronous saveFrameToPng timing trap, file-readiness polling, PNG integrity verification, and receipt persistence.

## Output
A finalized PNG frame, verified frame_sha256, duplicate-suppression decision, and a durable receipt.

## Critical Timing Trap

saveFrameToPng is asynchronous: it returns roughly 450 ms before the PNG finishes writing to disk. Calling sha256 immediately upon ExtendScript return risks hashing a missing file, a truncated PNG, or stale bytes from a previous render. This breaks both frame_sha256 integrity and duplicate-frame suppression.

Note: the ~450 ms figure comes from a single open-source bridge (solomondivyananth/aftereffects-mcp), mirrored on Glama. Glama is not independent confirmation. Flush latency varies with composition resolution, bit depth, effects load, and storage speed. Benchmark on the installed Main PC After Effects version under LET-147 before production tuning. Label polling thresholds EXPERIMENTAL until validated.

## Procedure

1. Write each frame export to a unique per-invocation target path rather than overwriting a fixed filename while an asynchronous write may still be flushing.
2. After saveFrameToPng returns, execute a bounded file-readiness poll:
   - Short intervals covering at least the ~450 ms reported flush window plus margin.
   - Capped by a hard timeout.
   - Confirm the file exists.
   - Confirm byte length is non-zero and stable across two consecutive polls.
   - Confirm PNG signature and trailer (IEND) markers are intact; reject truncated writes.
3. Only after readiness passes, compute frame_sha256 over the finalized bytes.
4. Compare against the previous persisted receipt hash to decide whether to suppress the downscaled preview payload.
5. Persist receipts outside OS temp directories with:
   - Immutable task/requirement IDs
   - Input/output SHA-256
   - Timestamp
   - Independent consumer inspection (producer side must not self-certify)

## Duplicate Suppression

- If computed frame_sha256 matches the previous persisted receipt hash: suppress the downscaled preview payload.
- If different: emit the new payload and update the receipt.

## Receipt Requirements

- Persist outside OS temp directories.
- Immutable task/requirement IDs.
- Include input/output SHA-256, timestamp.
- Allow independent consumer inspection.
- Producer must not self-certify.

## References
- references/saveframe-flush-timing.md — timing measurements, flush window data, benchmarking guidance.
---
