"""Download Russian offline Piper TTS voice models (ru_RU-dmitri-medium / ru_RU-ruslan-medium)."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path
from urllib.request import urlretrieve

PROJECT_ROOT = Path(__file__).resolve().parent.parent

VOICE_URLS = {
    "ru_RU-dmitri-medium": (
        "https://huggingface.co/rhasspy/piper-voices/resolve/main/ru/ru_RU/dmitri/medium/ru_RU-dmitri-medium.onnx",
        "https://huggingface.co/rhasspy/piper-voices/resolve/main/ru/ru_RU/dmitri/medium/ru_RU-dmitri-medium.onnx.json",
    ),
    "ru_RU-ruslan-medium": (
        "https://huggingface.co/rhasspy/piper-voices/resolve/main/ru/ru_RU/ruslan/medium/ru_RU-ruslan-medium.onnx",
        "https://huggingface.co/rhasspy/piper-voices/resolve/main/ru/ru_RU/ruslan/medium/ru_RU-ruslan-medium.onnx.json",
    ),
}


def download_voice(voice_name: str, dest_dir: Path | None = None) -> tuple[Path, Path]:
    if voice_name not in VOICE_URLS:
        raise ValueError(f"Unsupported voice '{voice_name}'. Available: {list(VOICE_URLS)}")
    out_dir = dest_dir or (PROJECT_ROOT / "models" / "piper")
    out_dir.mkdir(parents=True, exist_ok=True)

    onnx_url, json_url = VOICE_URLS[voice_name]
    onnx_path = out_dir / f"{voice_name}.onnx"
    json_path = out_dir / f"{voice_name}.onnx.json"

    for url, target in ((onnx_url, onnx_path), (json_url, json_path)):
        if target.exists() and target.stat().st_size > 1000:
            print(f"[OK] Already exists: {target}")
            continue
        print(f"[DL] Downloading {url} -> {target}")
        urlretrieve(url, target)
        print(f"[OK] Saved {target.name} ({target.stat().st_size / (1024*1024):.1f} MB)")

    return onnx_path, json_path


def main() -> int:
    parser = argparse.ArgumentParser(description="Download Russian Piper TTS voice model")
    parser.add_argument(
        "--voice",
        default="ru_RU-dmitri-medium",
        choices=list(VOICE_URLS.keys()),
        help="Voice model to download",
    )
    args = parser.parse_args()
    download_voice(args.voice)
    return 0


if __name__ == "__main__":
    sys.exit(main())
