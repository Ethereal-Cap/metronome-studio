#!/usr/bin/env python3
"""Build the spoken-count voice sprites and the measured token manifest.

Requirements
------------
    pip install edge-tts                     (build time only)
    ffmpeg / ffprobe on PATH                 (silence trimming + duration probing)
    network access at build time             (edge-tts synthesises the recordings)

The generated files -- ``voice/<voice>.mp3``, ``voice/<voice>_fast.mp3`` and
``voice/voice_manifest.json`` -- are COMMITTED. The app runs offline: at runtime
it only fetches the sprites and slices them by the offsets in the manifest, it
never synthesises speech.

Usage
-----
    python -m venv .voice-build
    .voice-build/Scripts/pip install edge-tts
    .voice-build/Scripts/python generate_voice_sprites.py

Two tiers per voice:

* natural -- every token at ``+40%``, silence-trimmed (-35 dB, 20 ms pad), joined
  by 0.35 s of digital silence.
* fast -- every token at ``+100%``, trimmed the same way, then time-compressed
  with ffmpeg ``atempo`` (pitch preserved) to a fixed per-token duration, joined by
  0.15 s. edge-tts clamps ``rate`` above ``+100%``, so the compression has to
  happen locally, and compressing the *trimmed* clip is what makes the tiers
  uniform: the same word is 152 ms in Prabhat and 236 ms in Aria otherwise. Each
  clip is finally padded to exactly its target length, so all four voices put the
  same number of milliseconds in the slot instead of "close enough" each.

Manifest offsets are derived from the same measurements, so runtime slicing
matches the audio.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import shutil
import subprocess
import tempfile
from pathlib import Path

import edge_tts

REPO = Path(__file__).resolve().parent
VOICE_DIR = REPO / "voice"
MANIFEST = VOICE_DIR / "voice_manifest.json"
BUILD_DIR = REPO / ".voice-build"
BASELINE = BUILD_DIR / "baseline_manifest.json"   # the shipped v1 manifest, for the regression check
MANIFEST_VERSION = 2

# Fixed token order -- the manifest is written in exactly this order.
TOKENS = (
    "one two three four five six seven eight nine ten eleven twelve thirteen "
    "fourteen fifteen sixteen seventeen and e a ta ka di mi"
).split()

SYLLABLES = "and e a ta ka di mi".split()

# Fast tier target per token, milliseconds. A syllable must fit a 16th of a
# 100 BPM bar (150 ms slot, 120 ms after the engine's 30 ms guard); a number is
# spoken on its own beat, and 8ths at 200 BPM give that same 150 ms slot.
FAST_TARGET_MS = {
    t: (90 if t in SYLLABLES else 110 if t in ("one", "two", "three", "four") else 130)
    for t in TOKENS
}
FAST_CEILING_MS = {
    t: (100 if t in SYLLABLES else 120 if t in ("one", "two", "three", "four") else 145)
    for t in TOKENS
}

# manifest key -> (edge-tts voice, sprite file name)
VOICES = {
    "en-IN-Neerja": ("en-IN-NeerjaNeural", "neerja.mp3"),
    "en-IN-Prabhat": ("en-IN-PrabhatNeural", "prabhat.mp3"),
    "en-US-Aria": ("en-US-AriaNeural", "aria.mp3"),
    "en-US-Guy": ("en-US-GuyNeural", "guy.mp3"),
}

RATE = "+40%"          # a slow default makes a token longer than a beat
FAST_RATE = "+100%"    # edge-tts clamps anything above this
GAP = 0.35             # digital silence between tokens, seconds
FAST_GAP = 0.15        # shorter gap: the fast tier is played on subdivisions
SAMPLE_RATE = 24000    # edge-tts native rate
MP3_BITRATE = "48k"
ATEMPO_CAP = 2.6       # faster than this the clip stops sounding like the word
TRIM = (
    "silenceremove=start_periods=1:start_duration=0:start_threshold=-35dB:start_silence=0.02,"
    "areverse,"
    "silenceremove=start_periods=1:start_duration=0:start_threshold=-35dB:start_silence=0.02,"
    "areverse"
)


def run(args: list[str]) -> str:
    """Run an ffmpeg/ffprobe command, raising with its stderr on failure."""
    proc = subprocess.run(args, capture_output=True, text=True)
    if proc.returncode != 0:
        raise RuntimeError(f"{' '.join(args[:3])} failed:\n{proc.stderr[-1500:]}")
    return proc.stdout


def probe_duration(path: Path) -> float:
    out = run([
        "ffprobe", "-v", "error", "-show_entries", "format=duration",
        "-of", "csv=p=0", str(path),
    ]).strip()
    return float(out)


async def synth(text: str, voice: str, dest: Path, rate: str,
                sem: asyncio.Semaphore) -> None:
    async with sem:
        for attempt in range(4):
            try:
                await edge_tts.Communicate(text, voice, rate=rate).save(str(dest))
                return
            except Exception:
                if attempt == 3:
                    raise
                await asyncio.sleep(1.5 * (attempt + 1))


def trim(src: Path, dest: Path) -> None:
    run([
        "ffmpeg", "-y", "-v", "error", "-i", str(src), "-af", TRIM,
        "-ar", str(SAMPLE_RATE), "-ac", "1", "-c:a", "pcm_s16le", str(dest),
    ])


def compress(src: Path, dest: Path, target_ms: float,
             ceiling_ms: float) -> tuple[float, float, float, float]:
    """Squeeze a trimmed clip to a fixed duration; return (trimmed, factor, atempo, final) ms."""
    trimmed_ms = probe_duration(src) * 1000
    goal = max(target_ms, trimmed_ms / ATEMPO_CAP)   # the cap floors how short it can get
    if goal > ceiling_ms:
        goal = ceiling_ms * 0.97   # would not fit its slot at all: squeeze past the cap, it has to fit

    factor = trimmed_ms / goal
    raw = dest.with_suffix(".raw.wav")
    atempo_ms = trimmed_ms
    for _ in range(4):
        if factor <= 1.02:
            shutil.copyfile(src, raw)
        else:
            # Above 1.6, two steps sound better than one big jump.
            chain = (f"atempo=1.6,atempo={factor / 1.6:.6f}" if factor > 1.6
                     else f"atempo={factor:.6f}")
            run([
                "ffmpeg", "-y", "-v", "error", "-i", str(src), "-af", chain,
                "-ar", str(SAMPLE_RATE), "-ac", "1", "-c:a", "pcm_s16le", str(raw),
            ])
        atempo_ms = probe_duration(raw) * 1000
        if atempo_ms <= goal * 0.97:
            break
        # atempo's output length drifts from input/factor on a clip this short, so
        # measure and squeeze again rather than trusting the factor.
        factor *= atempo_ms / goal

    # Every clip ends up exactly `goal` long: that is what makes the voices uniform.
    run([
        "ffmpeg", "-y", "-v", "error", "-i", str(raw),
        "-af", f"apad,atrim=duration={goal / 1000:.6f}",
        "-ar", str(SAMPLE_RATE), "-ac", "1", "-c:a", "pcm_s16le", str(dest),
    ])
    return trimmed_ms, factor, atempo_ms, probe_duration(dest) * 1000


def write_silence(dest: Path, seconds: float) -> None:
    run([
        "ffmpeg", "-y", "-v", "error", "-f", "lavfi",
        "-i", f"anullsrc=r={SAMPLE_RATE}:cl=mono",
        "-t", f"{seconds:.6f}", "-c:a", "pcm_s16le", str(dest),
    ])


def lay_out(clips: list[Path], durations: list[float], gap: float, tmp: Path,
            tag: str, filename: str) -> dict:
    """Join measured clips with digital silence, encode the sprite, return offsets."""
    gap_wav = tmp / f"gap-{gap:g}.wav"
    write_silence(gap_wav, gap)

    parts = []
    for i, clip in enumerate(clips):
        parts.append(clip)
        if i < len(clips) - 1:
            parts.append(gap_wav)
    concat_list = tmp / f"{tag}-concat.txt"
    concat_list.write_text(
        "".join(f"file '{p.as_posix()}'\n" for p in parts), encoding="utf-8"
    )

    sprite_wav = tmp / f"{tag}.wav"
    run([
        "ffmpeg", "-y", "-v", "error", "-f", "concat", "-safe", "0",
        "-i", str(concat_list), "-c:a", "pcm_s16le", str(sprite_wav),
    ])
    run([
        "ffmpeg", "-y", "-v", "error", "-i", str(sprite_wav),
        "-c:a", "libmp3lame", "-b:a", MP3_BITRATE,
        "-ar", str(SAMPLE_RATE), "-ac", "1", str(VOICE_DIR / filename),
    ])

    tokens, offset = {}, 0.0
    for tok, dur in zip(TOKENS, durations):
        tokens[tok] = [round(offset, 4), round(dur, 4)]
        offset += dur + gap
    return tokens


async def build_voice(key: str, voice: str, filename: str, tmp: Path,
                      sem: asyncio.Semaphore, report: dict) -> dict:
    """Synthesise both tiers, lay out both sprites, return the manifest entry."""
    awaits = []
    for i, tok in enumerate(TOKENS):
        awaits.append(synth(tok, voice, tmp / f"{key}-n{i:02d}-raw.mp3", RATE, sem))
        awaits.append(synth(tok, voice, tmp / f"{key}-f{i:02d}-raw.mp3", FAST_RATE, sem))
    await asyncio.gather(*awaits)

    clips, durations = [], []
    for i in range(len(TOKENS)):
        clip = tmp / f"{key}-n{i:02d}.wav"
        trim(tmp / f"{key}-n{i:02d}-raw.mp3", clip)
        clips.append(clip)
        durations.append(probe_duration(clip))
    tokens = lay_out(clips, durations, GAP, tmp, f"{key}-natural", filename)

    fast_clips, fast_durations, rows = [], [], []
    for i, tok in enumerate(TOKENS):
        trimmed = tmp / f"{key}-f{i:02d}.wav"
        trim(tmp / f"{key}-f{i:02d}-raw.mp3", trimmed)
        clip = tmp / f"{key}-f{i:02d}-fast.wav"
        trimmed_ms, factor, atempo_ms, final_ms = compress(
            trimmed, clip, FAST_TARGET_MS[tok], FAST_CEILING_MS[tok])
        rows.append((tok, trimmed_ms, factor, atempo_ms, final_ms))
        fast_clips.append(clip)
        fast_durations.append(final_ms / 1000)
    report[key] = rows

    fast_filename = filename.replace(".mp3", "_fast.mp3")
    fast_tokens = lay_out(fast_clips, fast_durations, FAST_GAP, tmp,
                          f"{key}-fast", fast_filename)
    return {
        "file": f"voice/{filename}",
        "tokens": tokens,
        "fastFile": f"voice/{fast_filename}",
        "fastTokens": fast_tokens,
    }


def write_manifest(manifest: dict) -> None:
    """Write the manifest with one token per line so diffs stay readable."""
    def block(tokens: dict, indent: str) -> list[str]:
        items = list(tokens.items())
        return [
            f'{indent}{json.dumps(tok)}: [{pair[0]}, {pair[1]}]'
            + ("," if i < len(items) - 1 else "")
            for i, (tok, pair) in enumerate(items)
        ]

    lines = ["{", f'  "version": {manifest["version"]},', '  "voices": {']
    voices = list(manifest["voices"].items())
    for vi, (name, entry) in enumerate(voices):
        lines += [
            f'    {json.dumps(name)}: {{',
            f'      "file": {json.dumps(entry["file"])},',
            '      "tokens": {',
            *block(entry["tokens"], "        "),
            "      },",
            f'      "fastFile": {json.dumps(entry["fastFile"])},',
            '      "fastTokens": {',
            *block(entry["fastTokens"], "        "),
            "      }",
            "    }" + ("," if vi < len(voices) - 1 else ""),
        ]
    lines += ["  }", "}"]
    MANIFEST.write_text("\n".join(lines) + "\n", encoding="utf-8")


def check_natural(baseline: dict | None, manifest: dict) -> None:
    """Natural tier must not regress: same durations, offsets shifted only by the removed tokens."""
    if not baseline:
        print("\n(no v1 baseline in .voice-build -- natural-tier regression check skipped)")
        return

    names = list(VOICES)
    # Expected offset = the shipped v1 durations of the retained tokens, in the new order.
    expected = {}
    for name in names:
        old = baseline["voices"][name]["tokens"]
        offsets, off = [], 0.0
        for tok in TOKENS:
            offsets.append(off)
            off += old[tok][1] + GAP
        expected[name] = offsets

    print("\n== natural tier vs shipped v1 manifest: duration Δ / offset Δ, ms ==")
    print(f"{'token':<10}" + "".join(f"{n.split('-')[-1]:>18}" for n in names))
    outside_dur = outside_off = 0
    for i, tok in enumerate(TOKENS):
        cells = []
        for name in names:
            old = baseline["voices"][name]["tokens"]
            new_off, new_dur = manifest["voices"][name]["tokens"][tok]
            d_dur = (new_dur - old[tok][1]) * 1000
            d_off = (new_off - expected[name][i]) * 1000
            outside_dur += abs(d_dur) > 2.0
            outside_off += abs(d_off) > 2.0 * (i + 1)
            cells.append(f"{d_dur:+8.1f} / {d_off:+7.1f}")
        print(f"{tok:<10}" + "".join(f"{c:>18}" for c in cells))
    print(f"tokens outside the ±2 ms duration tolerance: {outside_dur}")
    assert outside_dur == 0, f"{outside_dur} natural-token durations moved by more than 2 ms"
    print(f"offsets outside the removed-tokens shift: {outside_off}")
    assert outside_off == 0, f"{outside_off} natural-token offsets moved for another reason"


def report_fast(report: dict, manifest: dict) -> None:
    """Fast tier: print trimmed -> factor -> final ms per voice, then the cross-voice spread."""
    names = list(VOICES)
    print("\n== fast tier: trimmed ms -> atempo -> atempo out -> final ms ==")
    over = 0
    for name in names:
        print(f"\n{name}")
        print(f"{'token':<10}{'trimmed':>9}{'atempo':>8}{'stretched':>11}{'final':>8}"
              f"{'ceiling':>9}{'target':>8}")
        for tok, trimmed_ms, factor, atempo_ms, final_ms in report[name]:
            over += final_ms > FAST_CEILING_MS[tok]
            print(f"{tok:<10}{trimmed_ms:9.1f}{factor:8.2f}{atempo_ms:11.1f}{final_ms:8.1f}"
                  f"{FAST_CEILING_MS[tok]:9}{FAST_TARGET_MS[tok]:8}")
    print(f"\ntokens over their ceiling: {over}")
    assert over == 0, f"{over} fast-tier clips miss their ceiling"

    print("\n== fast tier spread across voices, ms ==")
    print(f"{'token':<10}{'min':>8}{'max':>8}{'spread':>8}")
    worst = 0.0
    for tok in TOKENS:
        durs = [manifest["voices"][n]["fastTokens"][tok][1] * 1000 for n in names]
        spread = max(durs) - min(durs)
        worst = max(worst, spread)
        print(f"{tok:<10}{min(durs):8.1f}{max(durs):8.1f}{spread:8.1f}")
        assert spread <= 25.0, f"{tok}: {spread:.1f} ms spread across voices"
    print(f"widest spread: {worst:.1f} ms (limit 25)")


def verify(manifest: dict) -> None:
    """Assert every acceptance property and print the sprite table."""
    assert manifest["version"] == MANIFEST_VERSION, "manifest version is not 2"
    assert list(manifest["voices"]) == list(VOICES), "voice keys changed"
    assert len(TOKENS) == 24, f"{len(TOKENS)} tokens, expected 24"
    assert not {"trip", "let"} & set(TOKENS), "a removed token came back"
    raw = MANIFEST.read_text(encoding="utf-8")
    assert "trip" not in raw and '"let"' not in raw, "a removed token is still named in the manifest"

    print("\n== sprites ==")
    total = 0
    for name in VOICES:
        entry = manifest["voices"][name]
        for file_key, token_key, gap in (("file", "tokens", GAP),
                                         ("fastFile", "fastTokens", FAST_GAP)):
            sprite = REPO / entry[file_key]
            assert sprite.is_file(), f"missing sprite {sprite}"
            tokens = entry[token_key]
            assert list(tokens) == TOKENS, f"{name}/{file_key}: token keys diverge from the order"
            assert len(tokens) == 24, f"{name}/{file_key}: {len(tokens)} tokens, expected 24"

            sprite_dur = probe_duration(sprite)
            expected = sum(d for _, d in tokens.values()) + gap * (len(tokens) - 1)
            drift = abs(sprite_dur - expected)
            assert drift <= 0.5, f"{name}/{file_key}: sprite {sprite_dur:.3f}s vs layout {expected:.3f}s"

            prev_end = 0.0
            for tok, (off, dur) in tokens.items():
                assert 0.04 < dur < 1.2, f"{name}/{tok}: duration {dur}s out of range"
                # Offsets are stored to 0.1 ms and the mp3 is probed to the sample,
                # so 1 ms of slack is rounding, not an overlap.
                assert off >= prev_end - 1e-3, f"{name}/{tok}: overlaps previous token"
                assert off + dur <= sprite_dur + 1e-3, f"{name}/{tok}: runs past the sprite"
                prev_end = off + dur

            size = sprite.stat().st_size
            total += size
            digest = hashlib.sha256(sprite.read_bytes()).hexdigest()[:12]
            print(f"{name:<14}{file_key:<10}{sprite_dur:6.3f}s  drift {drift:5.3f}s  "
                  f"{size:>6} B  {digest}  OK")

    print(f"\nmanifest {MANIFEST.stat().st_size} B, sprites {total} B")
    print("All asserts passed: 4 voices x 24 tokens x 2 tiers, keys exact, version 2, "
          "no removed tokens, no overlap, every clip inside its sprite.")


async def main() -> None:
    VOICE_DIR.mkdir(exist_ok=True)
    BUILD_DIR.mkdir(exist_ok=True)
    # Keep the shipped v1 manifest once, so the natural-tier regression stays checkable.
    if MANIFEST.is_file() and '"version"' not in MANIFEST.read_text(encoding="utf-8"):
        shutil.copyfile(MANIFEST, BASELINE)
    baseline = (json.loads(BASELINE.read_text(encoding="utf-8"))
                if BASELINE.is_file() else None)

    tmp = Path(tempfile.mkdtemp(dir=BUILD_DIR, prefix="tmp-"))
    sem = asyncio.Semaphore(4)
    report: dict = {}

    manifest = {"version": MANIFEST_VERSION, "voices": {}}
    for name, (voice, filename) in VOICES.items():
        print(f"synthesising {name} ...", flush=True)
        manifest["voices"][name] = await build_voice(name, voice, filename, tmp, sem, report)

    check_natural(baseline, manifest)
    report_fast(report, manifest)
    write_manifest(manifest)
    verify(manifest)
    print(f"\nwrote {MANIFEST.relative_to(REPO).as_posix()}")
    print(f"temp work dir: {tmp}")


if __name__ == "__main__":
    asyncio.run(main())
