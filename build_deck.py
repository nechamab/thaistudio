#!/usr/bin/env python3
"""
Offline Thai Audio Generator for curriculum-full.json (Duolingo-Style Units)
- Reads units -> lessons -> cards from curriculum-full.json WITHOUT overwriting it
- Generates missing MP3 files directly into audio/u1/, audio/u2/, etc. using edge-tts
- Supports --voice (premwadee | niwat), --rate, --force, and --dry-run
"""

import argparse
import asyncio
import json
from pathlib import Path
from typing import Any

import edge_tts

VOICES = {
    "premwadee": "th-TH-PremwadeeNeural",
    "niwat": "th-TH-NiwatNeural",
}


def extract_audio_jobs(data: dict[str, Any]) -> dict[str, str]:
    """Return a deduplicated mapping of {relative_mp3_path: thai_text_to_speak}."""
    jobs: dict[str, str] = {}

    for unit in data.get("units", []):
        for lesson in unit.get("lessons", []):
            for card in lesson.get("cards", []):
                audio_path = card.get("audio")
                if not audio_path or not isinstance(audio_path, str):
                    continue

                card_type = card.get("type", "")
                if card_type == "trace_recall":
                    text = card.get("targetChar") or card.get("thai")
                elif card_type == "minimal_pair":
                    text = card.get("answer") or card.get("thai")
                elif card_type == "boundary_slice":
                    text = card.get("unspacedText") or card.get("thai")
                else:
                    text = card.get("thai") or card.get("answer")

                if text:
                    jobs.setdefault(audio_path, str(text).strip())

    return jobs


async def synthesize_mp3(
    text: str,
    voice: str,
    out_path: Path,
    rate: str = "+0%",
    sem: asyncio.Semaphore | None = None,
    force: bool = False,
) -> bool:
    """Generate a single MP3 via edge-tts. Returns True if newly synthesized."""
    if out_path.exists() and out_path.stat().st_size > 0 and not force:
        return False

    out_path.parent.mkdir(parents=True, exist_ok=True)
    async with sem if sem else asyncio.Semaphore(1):
        communicate = edge_tts.Communicate(text=text, voice=voice, rate=rate)
        await communicate.save(str(out_path))
    return True


async def run(
    json_path: Path,
    out_root: Path,
    voice_key: str,
    rate: str,
    force: bool,
    dry_run: bool,
) -> None:
    if not json_path.exists():
        raise FileNotFoundError(f"Could not find curriculum file: {json_path}")

    with json_path.open("r", encoding="utf-8") as f:
        data = json.load(f)

    if "units" not in data:
        raise ValueError(
            f"{json_path} does not contain a 'units' array. "
            "Make sure you are pointing to the v2 Duolingo-style curriculum-full.json."
        )

    jobs = extract_audio_jobs(data)
    voice_name = VOICES.get(voice_key, data.get("meta", {}).get("defaultVoice", VOICES["premwadee"]))

    print(f"Found {len(jobs)} unique audio file(s) in {json_path.name} (voice: {voice_name}).")

    if dry_run:
        for rel_path, thai_text in sorted(jobs.items()):
            target = out_root / rel_path
            status = "EXISTS" if target.exists() and target.stat().st_size > 0 else "MISSING"
            print(f"  [{status}] {rel_path}  <-  {thai_text}")
        return

    sem = asyncio.Semaphore(4)
    tasks = []
    for rel_path, thai_text in sorted(jobs.items()):
        target = out_root / rel_path
        tasks.append(synthesize_mp3(thai_text, voice_name, target, rate=rate, sem=sem, force=force))

    results = await asyncio.gather(*tasks)
    created = sum(1 for r in results if r)
    skipped = len(results) - created
    print(f"Done! Generated {created} MP3 file(s), skipped {skipped} already-present file(s).")


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Generate offline MP3 audio files for curriculum-full.json without modifying the JSON."
    )
    parser.add_argument(
        "--json",
        type=Path,
        default=Path("curriculum-full.json"),
        help="Path to curriculum-full.json (default: ./curriculum-full.json)",
    )
    parser.add_argument(
        "--out",
        type=Path,
        default=Path("."),
        help="Repo root directory where audio/ subfolders will be written (default: .)",
    )
    parser.add_argument(
        "--voice",
        choices=list(VOICES.keys()),
        default="premwadee",
        help="Neural Thai voice to use (default: premwadee)",
    )
    parser.add_argument(
        "--rate",
        default="+0%",
        help="Speech rate adjustment, e.g. '+0%' or '-20%' (default: +0%)",
    )
    parser.add_argument(
        "--force",
        action="store_true",
        help="Regenerate MP3 files even if they already exist",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="List all audio files and texts without making network TTS calls",
    )
    args = parser.parse_args()

    asyncio.run(
        run(
            json_path=args.json,
            out_root=args.out,
            voice_key=args.voice,
            rate=args.rate,
            force=args.force,
            dry_run=args.dry_run,
        )
    )


if __name__ == "__main__":
    main()
