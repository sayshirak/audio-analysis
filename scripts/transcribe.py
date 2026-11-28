# -*- coding: utf-8 -*-
"""Transcribe an audio file with speaker diarization and write {basename}_原文.md.

Usage:
    python transcribe.py <audio_path> [output_dir] [speaker_count]
    python transcribe.py <audio_path> <speaker_count>   # speaker_count only, e.g. 2

    speaker_count: optional, preset number of speakers for cam++ (e.g. 2 for two-person dialog)

Language routing (auto by default):
    Chinese      -> FunASR paraformer-zh + fsmn-vad + ct-punc + cam++
    Non-Chinese  -> faster-whisper (ASR) + FunASR cam++ (speaker diarization)

Environment:
    AUDIO_ASR_ENGINE    auto | funasr | whisper         (default: auto)
    AUDIO_WHISPER_SIZE  tiny|base|small|medium|large-v3 (default: small)
    AUDIO_LANG          zh | en | ...                   (default: auto-detect)

Requires:
    pip install -U -r requirements.txt
    ffmpeg on PATH is only a fallback for formats soundfile cannot decode (e.g. m4a).
"""
import os
import re
import subprocess
import sys
import tempfile
from datetime import datetime
from pathlib import Path

# Merge consecutive same-speaker sentences unless the gap exceeds this (ms)
MERGE_GAP_MS = 8000

# faster-whisper model cache (HuggingFace hub layout)
WHISPER_CACHE = Path(os.environ.get("AUDIO_WHISPER_CACHE", str(Path.home() / ".cache" / "whisper")))

# Languages routed to the FunASR Chinese pipeline
CJK_LANGS = {"zh", "yue"}

# Language probe: seconds sampled, and the minimum CJK character share to call it Chinese
PROBE_SECONDS = 30
PROBE_CJK_THRESHOLD = 0.30

TARGET_SR = 16000

_CJK_RE = re.compile(r"[\u3400-\u4dbf\u4e00-\u9fff\uf900-\ufaff]")
_LATIN_RE = re.compile(r"[A-Za-z]")
_TRAIL_PUNCT = re.compile(r"[，。、；：！？,.;:!?\s]+$")
_LEAD_PUNCT = re.compile(r"^[，。、；：！？,.;:!?\s]+")


def log(msg: str) -> None:
    print(msg, file=sys.stderr, flush=True)


def _resample(x, sr: int, target: int = TARGET_SR):
    if sr == target:
        return x
    import numpy as np

    n = int(round(len(x) * target / sr))
    if n <= 0:
        return x
    idx = np.linspace(0, len(x) - 1, n)
    return np.interp(idx, np.arange(len(x)), x).astype("float32")


def _decode(path: Path):
    """Decode any audio to (mono float32 ndarray, sample rate). soundfile first."""
    try:
        import soundfile as sf

        data, sr = sf.read(str(path), dtype="float32", always_2d=True)
        mono = data.mean(axis=1) if data.shape[1] > 1 else data[:, 0]
        return mono.astype("float32"), int(sr)
    except Exception as exc:  # noqa: BLE001
        log(f"[audio] soundfile could not read {path.name} ({exc})")

    if path.suffix.lower() == ".wav":
        import wave

        import numpy as np

        w = wave.open(str(path), "rb")
        sr, ch, sw = w.getframerate(), w.getnchannels(), w.getsampwidth()
        raw = w.readframes(w.getnframes())
        w.close()
        if sw == 2:
            arr = np.frombuffer(raw, dtype=np.int16).astype(np.float32) / 32768.0
        elif sw == 1:
            arr = (np.frombuffer(raw, dtype=np.uint8).astype(np.float32) - 128.0) / 128.0
        elif sw == 4:
            arr = np.frombuffer(raw, dtype=np.int32).astype(np.float32) / 2147483648.0
        else:
            raise RuntimeError(f"unsupported wav sample width: {sw} bytes")
        if ch > 1:
            arr = arr.reshape(-1, ch).mean(axis=1)
        return arr.astype("float32"), int(sr)

    tmp = Path(tempfile.mkdtemp()) / "decoded.wav"
    subprocess.run(
        ["ffmpeg", "-y", "-i", str(path), "-ac", "1", "-ar", str(TARGET_SR), str(tmp)],
        check=True,
        capture_output=True,
    )
    return _decode(tmp)


def ensure_wav16k(audio_path: Path) -> Path:
    """Return a 16 kHz mono wav path, converting into a temp file when needed."""
    if audio_path.suffix.lower() == ".wav":
        try:
            import soundfile as sf

            info = sf.info(str(audio_path))
            if info.samplerate == TARGET_SR and info.channels == 1:
                return audio_path
        except Exception:  # noqa: BLE001
            pass

    mono, sr = _decode(audio_path)
    mono = _resample(mono, sr, TARGET_SR)
    import soundfile as sf

    tmp = Path(tempfile.mkdtemp()) / (audio_path.stem + "_16k.wav")
    sf.write(str(tmp), mono, TARGET_SR, subtype="PCM_16")
    log(f"[audio] {sr}Hz -> {TARGET_SR}Hz mono ({tmp.name}, {len(mono)/TARGET_SR:.1f}s)")
    return tmp


def load_probe_clip(wav_path: Path, seconds: int = PROBE_SECONDS):
    """Mono 16 kHz probe clip taken after the intro so silence does not decide the language."""
    import numpy as np

    mono, sr = _decode(wav_path)
    mono = _resample(mono, sr, TARGET_SR)
    need = TARGET_SR * seconds
    if len(mono) <= need:
        clip = mono
    else:
        start = min(TARGET_SR * 15, max(0, len(mono) - need))
        clip = mono[start : start + need]
    return np.ascontiguousarray(clip, dtype="float32")


class _FunASR:
    """Lazily built FunASR model, shared by probing / Chinese ASR / diarization."""

    _instance = None

    @classmethod
    def get(cls):
        if cls._instance is None:
            from funasr import AutoModel

            log("[model] loading FunASR paraformer-zh + fsmn-vad + ct-punc + cam++ ...")
            cls._instance = AutoModel(
                model="paraformer-zh",
                vad_model="fsmn-vad",
                punc_model="ct-punc",
                spk_model="cam++",
                vad_kwargs={"max_single_segment_time": 30000},
                disable_update=True,
            )
        return cls._instance


def _generate_sentences(wav_path: Path, preset_spk):
    gen_kwargs = {"input": str(wav_path), "batch_size_s": 300}
    if preset_spk is not None:
        gen_kwargs["preset_spk_num"] = preset_spk
    result = _FunASR.get().generate(**gen_kwargs)
    return result[0]["sentence_info"]


def detect_language(wav_path: Path) -> str:
    """Probe with the Chinese model: Chinese audio returns CJK text, anything else returns
    mostly-Latin garbage. That contrast is a reliable zh / non-zh discriminator with zero
    extra model downloads."""
    forced = os.environ.get("AUDIO_LANG", "").strip().lower()
    if forced:
        log(f"[lang] forced by AUDIO_LANG={forced}")
        return forced
    try:
        clip = load_probe_clip(wav_path)
        res = _FunASR.get().generate(input=clip, batch_size_s=30)
        text = (res[0].get("text") or "").strip()
        cjk = len(_CJK_RE.findall(text))
        latin = len(_LATIN_RE.findall(text))
        total = cjk + latin
        ratio = cjk / total if total else 0.0
        lang = "zh" if ratio >= PROBE_CJK_THRESHOLD else "en"
        log(f"[lang] probe={text[:70]!r} cjk={cjk} latin={latin} ratio={ratio:.2f} -> {lang}")
        return lang
    except Exception as exc:  # noqa: BLE001
        log(f"[lang] probe failed ({exc}); defaulting to zh")
        return "zh"


def fmt_ts(ms) -> str:
    s = int(round(float(ms))) // 1000
    h, rem = divmod(s, 3600)
    m, sec = divmod(rem, 60)
    return f"{h}:{m:02d}:{sec:02d}" if h else f"{m:02d}:{sec:02d}"


def merge_paragraphs(items, joiner, strip_punct=False):
    paragraphs = []
    for spk, start, end, text in items:
        if not text:
            continue
        if paragraphs and paragraphs[-1][0] == spk and start - paragraphs[-1][2] <= MERGE_GAP_MS:
            prev = paragraphs[-1]
            a, b = prev[3], text
            if strip_punct:
                a = _TRAIL_PUNCT.sub("", a)
                b = _LEAD_PUNCT.sub("", b)
            paragraphs[-1] = (prev[0], prev[1], end, a + joiner(a, b) + b)
        else:
            paragraphs.append((spk, start, end, _LEAD_PUNCT.sub("", text) if strip_punct else text))
    return paragraphs


class _Punc:
    """Paragraph-level re-punctuation: per-VAD punctuation is the main text-quality defect."""

    _instance = None

    @classmethod
    def get(cls):
        if cls._instance is None:
            from funasr import AutoModel

            log("[model] loading ct-punc for paragraph re-punctuation ...")
            cls._instance = AutoModel(model="ct-punc", disable_update=True)
        return cls._instance


def punctuate(text: str) -> str:
    text = _TRAIL_PUNCT.sub("", text).strip()
    if not text:
        return ""
    try:
        res = _Punc.get().generate(input=text)
        out = (res[0].get("text") or "").strip()
        return out or text
    except Exception as exc:  # noqa: BLE001
        log(f"[punc] re-punctuation failed ({exc}); keeping raw text")
        return text


def run_funasr(wav_path: Path, preset_spk):
    sentences = _generate_sentences(wav_path, preset_spk)
    items = [(s["spk"], s["start"], s["end"], s["text"].strip()) for s in sentences]
    paragraphs = merge_paragraphs(items, lambda a, b: "", strip_punct=True)
    log("[punc] re-punctuating merged paragraphs ...")
    fixed = []
    for spk, st, en, txt in paragraphs:
        clean = punctuate(txt)
        if clean:
            fixed.append((spk, st, en, clean))
    return fixed, "funasr:paraformer-zh+cam++"


def run_whisper(wav_path: Path, preset_spk):
    from faster_whisper import WhisperModel

    log("[spk] cam++ diarization (text discarded) ...")
    sentences = _generate_sentences(wav_path, preset_spk)
    diar = [(s["spk"], s["start"], s["end"]) for s in sentences]
    log(f"[spk] {len(diar)} segments, {len({d[0] for d in diar})} speakers")

    size = os.environ.get("AUDIO_WHISPER_SIZE", "small")
    log(f"[asr] faster-whisper '{size}' transcribing ...")
    model = WhisperModel(size, device="cpu", compute_type="int8", download_root=str(WHISPER_CACHE))
    segments, info = model.transcribe(
        str(wav_path), beam_size=5, vad_filter=True, condition_on_previous_text=False
    )
    segs = [(s.start * 1000, s.end * 1000, s.text.strip()) for s in segments]
    segs = [s for s in segs if s[2]]
    log(f"[asr] lang={info.language} p={info.language_probability:.3f}, {len(segs)} segments")

    items = []
    for st, en, text in segs:
        best_spk, best_ov = None, 0
        for spk, ds, de in diar:
            ov = min(en, de) - max(st, ds)
            if ov > best_ov:
                best_ov, best_spk = ov, spk
        if best_spk is None and diar:
            mid = (st + en) / 2
            best_spk = min(diar, key=lambda d: abs((d[1] + d[2]) / 2 - mid))[0]
        items.append((best_spk if best_spk is not None else 1, st, en, text))

    def joiner(a, b):
        return " " if a and b and b[0].isascii() and a[-1].isascii() else ""

    return merge_paragraphs(items, joiner), f"faster-whisper:{size}+cam++"


def main() -> None:
    if len(sys.argv) < 2:
        sys.exit("usage: python transcribe.py <audio_path> [output_dir] [speaker_count]")
    audio_path = Path(sys.argv[1])
    if not audio_path.exists():
        sys.exit(f"audio not found: {audio_path}")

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

    wav = ensure_wav16k(audio_path)

    engine = os.environ.get("AUDIO_ASR_ENGINE", "auto").strip().lower()
    if engine == "auto":
        lang = detect_language(wav)
        engine = "funasr" if lang in CJK_LANGS else "whisper"
    else:
        lang = os.environ.get("AUDIO_LANG", "?")

    log(f"[route] lang={lang} engine={engine}")

    if engine == "funasr":
        paragraphs, label = run_funasr(wav, preset_spk)
    elif engine == "whisper":
        paragraphs, label = run_whisper(wav, preset_spk)
    else:
        sys.exit(f"unknown AUDIO_ASR_ENGINE: {engine}")

    spk_ids = {}
    for p in paragraphs:
        if p[0] not in spk_ids:
            spk_ids[p[0]] = len(spk_ids) + 1

    lines = [f"{basename}_原文", datetime.now().strftime("%Y年%m月%d日 %H:%M")]
    for spk, start, _end, text in paragraphs:
        lines.append(f"发言人{spk_ids[spk]}   {fmt_ts(start)}")
        lines.append(text)
        lines.append("")

    out_dir.mkdir(parents=True, exist_ok=True)
    out_file = out_dir / f"{basename}_原文.md"
    out_file.write_text("\n".join(lines), encoding="utf-8")
    log(f"wrote {out_file}")
    log(f"engine: {label}")
    log(f"paragraphs: {len(paragraphs)}, speakers: {len(spk_ids)}")
    if preset_spk is not None:
        log(f"preset_spk_num: {preset_spk}")


if __name__ == "__main__":
    main()
