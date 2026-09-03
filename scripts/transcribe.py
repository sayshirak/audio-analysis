# -*- coding: utf-8 -*-
"""Transcribe an audio file with speaker diarization and write {basename}_原文.md.

Usage:
    python transcribe.py <audio_path> [output_dir] [speaker_count]
    python transcribe.py <audio_path> <speaker_count>   # speaker_count only, e.g. 2

    speaker_count: optional, preset number of speakers for cam++ (e.g. 2 for two-person dialog)

Requires: pip install -U funasr modelscope torch torchaudio, and ffmpeg on PATH.
"""
import subprocess
import sys
import tempfile
from datetime import datetime
from pathlib import Path

# Merge consecutive same-speaker sentences unless the gap exceeds this (ms)
MERGE_GAP_MS = 8000


def to_wav(audio_path: Path) -> Path:
    if audio_path.suffix.lower() == ".wav":
        return audio_path
    tmp = Path(tempfile.mkdtemp()) / (audio_path.stem + ".wav")
    subprocess.run(
        ["ffmpeg", "-y", "-i", str(audio_path), "-ac", "1", "-ar", "16000", str(tmp)],
        check=True,
        capture_output=True,
    )
    return tmp


def fmt_ts(ms: int) -> str:
    s = ms // 1000
    h, rem = divmod(s, 3600)
    m, sec = divmod(rem, 60)
    return f"{h}:{m:02d}:{sec:02d}" if h else f"{m:02d}:{sec:02d}"


def main() -> None:
    if len(sys.argv) < 2:
        sys.exit("usage: python transcribe.py <audio_path> [output_dir] [speaker_count]")
    audio_path = Path(sys.argv[1])
    preset_spk = None
    if len(sys.argv) > 3:
        out_dir = Path(sys.argv[2]) if sys.argv[2] else audio_path.parent
        try:
            preset_spk = int(sys.argv[3])
        except ValueError:
            sys.exit("speaker_count must be an integer")
    elif len(sys.argv) > 2:
        if sys.argv[2].isdigit():
            out_dir = audio_path.parent
            preset_spk = int(sys.argv[2])
        else:
            out_dir = Path(sys.argv[2])
    else:
        out_dir = audio_path.parent
    basename = audio_path.stem

    wav = to_wav(audio_path)

    from funasr import AutoModel

    model = AutoModel(
        model="paraformer-zh",
        vad_model="fsmn-vad",
        punc_model="ct-punc",
        spk_model="cam++",
        vad_kwargs={"max_single_segment_time": 30000},
    )
    gen_kwargs = {"input": str(wav), "batch_size_s": 300}
    if preset_spk is not None:
        gen_kwargs["preset_spk_num"] = preset_spk
    result = model.generate(**gen_kwargs)
    sentences = result[0]["sentence_info"]

    # Merge consecutive sentences from the same speaker into paragraphs
    paragraphs = []  # (spk, start_ms, end_ms, text)
    for s in sentences:
        spk, start, text = s["spk"], s["start"], s["text"].strip()
        if not text:
            continue
        if paragraphs and paragraphs[-1][0] == spk and start - paragraphs[-1][2] <= MERGE_GAP_MS:
            prev = paragraphs[-1]
            paragraphs[-1] = (prev[0], prev[1], s["end"], prev[3] + text)
        else:
            paragraphs.append((spk, start, s["end"], text))

    # Number speakers by order of first appearance
    spk_ids = {}
    for p in paragraphs:
        if p[0] not in spk_ids:
            spk_ids[p[0]] = len(spk_ids) + 1

    lines = [f"{basename}_原文", datetime.now().strftime("%Y年%m月%d日 %H:%M")]
    for spk, start, _end, text in paragraphs:
        lines.append(f"发言人{spk_ids[spk]}   {fmt_ts(start)}")
        lines.append(text)
        lines.append("")

    out_file = out_dir / f"{basename}_原文.md"
    out_file.write_text("\n".join(lines), encoding="utf-8")
    print(f"wrote {out_file}")
    print(f"paragraphs: {len(paragraphs)}, speakers: {len(spk_ids)}")
    if preset_spk is not None:
        print(f"preset_spk_num: {preset_spk}")


if __name__ == "__main__":
    main()
