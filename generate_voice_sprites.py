#!/usr/bin/env python3
"""Build the spoken-count voice sprites and the measured token manifest.

Requirements
------------
    pip install edge-tts                     (build time only)
    ffmpeg / ffprobe on PATH                 (silence trimming + duration probing)
    network access at build time             (edge-tts synthesises the recordings)

The generated files -- ``voice/<voice>.mp3`` and ``voice/voice_manifest.json`` --
are COMMITTED. The app runs offline: at runtime it only fetches the sprites and
slices them by the offsets in the manifest, it never synthesises speech.

Usage
-----
    python -m venv .voice-build
    .voice-build/Scripts/pip install edge-tts
    .voice-build/Scripts/python generate_voice_sprites.py

Layout: every token is synthesised on its own, silence-trimmed (-35 dB, 20 ms of
pad) and measured with ffprobe; the sprite is those measured clips joined by
0.35 s of digital silence, encoded once to mono 48 kbps mp3. Manifest offsets are
derived from the same measurements, so runtime slicing matches the audio.
"""

from __future__ import annotations

import asyncio
import json
import subprocess
import tempfile
from pathlib import Path

import edge_tts

REPO = Path(__file__).resolve().parent
VOICE_DIR = REPO / "voice"
MANIFEST = VOICE_DIR / "voice_manifest.json"

# Fixed token order -- the manifest is written in exactly this order.
TOKENS = (
    "one two three four five six seven eight nine ten eleven twelve thirteen "
    "fourteen fifteen sixteen seventeen and e a trip let ta ka di mi"
).split()

# manifest key -> (edge-tts voice, sprite file name)
VOICES = {
    "en-IN-Neerja": ("en-IN-NeerjaNeural", "neerja.mp3"),
    "en-IN-Prabhat": ("en-IN-PrabhatNeural", "prabhat.mp3"),
    "en-US-Aria": ("en-US-AriaNeural", "aria.mp3"),
    "en-US-Guy": ("en-US-GuyNeural", "guy.mp3"),
}

RATE = "+40%"          # a slow default makes a token longer than a beat
GAP = 0.35             # digital silence between tokens, seconds
SAMPLE_RATE = 24000    # edge-tts native rate
MP3_BITRATE = "48k"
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


async def synth(text: str, voice: str, dest: Path, sem: asyncio.Semaphore) -> None:
    async with sem:
        for attempt in range(4):
            try:
                await edge_tts.Communicate(text, voice, rate=RATE).save(str(dest))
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


def write_silence(dest: Path, seconds: float) -> None:
    run([
        "ffmpeg", "-y", "-v", "error", "-f", "lavfi",
        "-i", f"anullsrc=r={SAMPLE_RATE}:cl=mono",
        "-t", f"{seconds:.6f}", "-c:a", "pcm_s16le", str(dest),
    ])


async def build_voice(key: str, voice: str, filename: str, tmp: Path,
                      sem: asyncio.Semaphore) -> dict:
    """Synthesise, trim and measure every token, lay out the sprite, return tokens."""
    awaits = [
        synth(tok, voice, tmp / f"{key}-{i:02d}-raw.mp3", sem)
        for i, tok in enumerate(TOKENS)
    ]
    await asyncio.gather(*awaits)

    clips, durations = [], []
    for i, tok in enumerate(TOKENS):
        clip = tmp / f"{key}-{i:02d}.wav"
        trim(tmp / f"{key}-{i:02d}-raw.mp3", clip)
        clips.append(clip)
        durations.append(probe_duration(clip))

    gap = tmp / "gap.wav"
    write_silence(gap, GAP)

    parts = []
    for i, clip in enumerate(clips):
        parts.append(clip)
        if i < len(clips) - 1:
            parts.append(gap)
    concat_list = tmp / f"{key}-concat.txt"
    concat_list.write_text(
        "".join(f"file '{p.as_posix()}'\n" for p in parts), encoding="utf-8"
    )

    sprite_wav = tmp / f"{key}.wav"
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
        offset += dur + GAP
    return tokens


def write_manifest(manifest: dict) -> None:
    """Write the manifest with one token per line so diffs stay readable."""
    lines = ['{', '  "voices": {']
    voices = list(manifest["voices"].items())
    for vi, (name, entry) in enumerate(voices):
        lines.append(f'    {json.dumps(name)}: {{')
        lines.append(f'      "file": {json.dumps(entry["file"])},')
        lines.append('      "tokens": {')
        tokens = list(entry["tokens"].items())
        for ti, (tok, pair) in enumerate(tokens):
            comma = "," if ti < len(tokens) - 1 else ""
            lines.append(f'        {json.dumps(tok)}: [{pair[0]}, {pair[1]}]{comma}')
        lines.append('      }')
        lines.append('    }' + ("," if vi < len(voices) - 1 else ""))
    lines.append('  }')
    lines.append('}')
    MANIFEST.write_text("\n".join(lines) + "\n", encoding="utf-8")


def verify(manifest: dict) -> None:
    """Assert every acceptance property and print the token table + proof lines."""
    names = list(VOICES)
    rows = []
    for name in names:
        entry = manifest["voices"][name]
        sprite = REPO / entry["file"]
        assert sprite.is_file(), f"missing sprite {sprite}"

        tokens = entry["tokens"]
        assert list(tokens) == TOKENS, f"{name}: token keys diverge from the fixed order"
        assert len(tokens) == 26, f"{name}: {len(tokens)} tokens, expected 26"

        sprite_dur = probe_duration(sprite)
        expected = sum(d for _, d in tokens.values()) + GAP * (len(tokens) - 1)
        drift = abs(sprite_dur - expected)
        assert drift <= 0.5, f"{name}: sprite {sprite_dur:.3f}s vs layout {expected:.3f}s"

        prev_end = 0.0
        for tok, (off, dur) in tokens.items():
            assert 0.08 < dur < 1.2, f"{name}/{tok}: duration {dur}s out of range"
            assert off >= prev_end - 1e-6, f"{name}/{tok}: overlaps previous token"
            assert off + dur <= sprite_dur + 1e-6, f"{name}/{tok}: runs past the sprite"
            prev_end = off + dur

        print(
            f"{name:<14} sprite {sprite_dur:6.3f}s  layout {expected:6.3f}s  "
            f"drift {drift:5.3f}s  {sprite.stat().st_size:>6} B  OK"
        )
        rows.append([tokens[t] for t in TOKENS])

    print(f"\n{'token':<10}" + "".join(f"{n.split('-')[-1]:>10}" for n in names))
    for i, tok in enumerate(TOKENS):
        print(f"{tok:<10}" + "".join(f"{rows[j][i][1] * 1000:>10.0f}" for j in range(len(names))))
    print(f"\n{'GAP':<10}" + "".join(f"{GAP * 1000:>10.0f}" for _ in names))
    print("\nAll asserts passed: keys exact, no overlap, durations in range, "
          "sprite length matches the laid-out tokens.")


async def main() -> None:
    VOICE_DIR.mkdir(exist_ok=True)
    tmp = Path(tempfile.mkdtemp(dir=REPO / ".voice-build", prefix="tmp-"))
    sem = asyncio.Semaphore(4)

    manifest = {"voices": {}}
    for name, (voice, filename) in VOICES.items():
        print(f"synthesising {name} ...", flush=True)
        tokens = await build_voice(name, voice, filename, tmp, sem)
        manifest["voices"][name] = {
            "file": f"voice/{filename}",
            "tokens": tokens,
        }

    write_manifest(manifest)
    verify(manifest)
    print(f"\nwrote {MANIFEST.relative_to(REPO).as_posix()}")
    print(f"temp work dir: {tmp}")


if __name__ == "__main__":
    asyncio.run(main())
