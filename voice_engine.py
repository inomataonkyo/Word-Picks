import re, threading, time, platform
from typing import Optional, Tuple
try:
    import numpy as np
except ImportError:
    np = None
from qt_compat import QThread, Signal

_GPU_LOCK = threading.Lock()
_FASTER_WHISPER_MODEL = None

def detect_voice_backend() -> Tuple[Optional[str], str]:
    if np is None:
        return None, "numpy 未導入"
    try:
        import sounddevice  # noqa: F401
    except Exception as e:
        return None, f"マイク入力ライブラリ未対応: {e}"
    if platform.system() == "Darwin" and platform.machine() == "arm64":
        try:
            import mlx_whisper  # noqa: F401
            return "mlx", "Apple Silicon MLX Whisper"
        except Exception:
            pass
    try:
        import faster_whisper  # noqa: F401
        return "faster-whisper", "Faster-Whisper (CPU)"
    except Exception:
        pass
    return None, "このOS・CPU環境ではローカル音声認識は非対応です（テキスト検索・DAW送信は利用可能）"

def is_voice_available() -> bool:
    return detect_voice_backend()[0] is not None

def clean_sfx_transcript(raw_text: str) -> str:
    if not raw_text:
        return ""
    t = re.sub(r'[、。，．,\\.・！!？\\?]+', ' ', raw_text.strip())
    t = re.sub(r'^(えーと|えっと|あのー|あの|えー|うーん)\\s+', '', t)
    if re.search(r'(.{2,8}?)\\1{2,}', t):
        return ""
    words = t.split()
    if len(words) >= 3 and len(set(words)) == 1:
        return ""
    return re.sub(r'\\s+', ' ', t).strip()[:40]

def _extract_active_speech(audio, sample_rate: int = 16000):
    if np is None or len(audio) <= int(sample_rate * 0.35):
        return np.array([], dtype=np.float32) if np is not None else []
    trimmed = audio[int(sample_rate * 0.28):]
    if float(np.max(np.abs(trimmed))) < 0.035 or float(np.sqrt(np.mean(trimmed ** 2))) < 0.008:
        return np.array([], dtype=np.float32)
    frame_len = int(sample_rate * 0.05)
    n_frames = len(trimmed) // frame_len
    if n_frames == 0:
        return np.array([], dtype=np.float32)
    frames = trimmed[:n_frames * frame_len].reshape(n_frames, frame_len)
    active_idx = np.where(np.sqrt(np.mean(frames ** 2, axis=1)) > 0.025)[0]
    if len(active_idx) < 2:
        return np.array([], dtype=np.float32)
    pad = int(sample_rate * 0.22)
    return trimmed[max(0, int(active_idx[0]) * frame_len - pad):min(len(trimmed), (int(active_idx[-1]) + 1) * frame_len + pad)]

def _transcribe_with_backend(backend: str, audio_chunk, model_dir=None) -> str:
    global _FASTER_WHISPER_MODEL
    if backend == "mlx":
        import mlx_whisper
        return mlx_whisper.transcribe(audio_chunk, path_or_hf_repo="mlx-community/whisper-small-mlx", language="ja", condition_on_previous_text=False, no_speech_threshold=0.65, compression_ratio_threshold=2.0).get("text", "")
    if backend == "faster-whisper":
        from faster_whisper import WhisperModel
        if _FASTER_WHISPER_MODEL is None:
            kw = {"device": "cpu", "compute_type": "int8"}
            if model_dir:
                kw["download_root"] = str(model_dir)
            _FASTER_WHISPER_MODEL = WhisperModel("small", **kw)
        segs, _ = _FASTER_WHISPER_MODEL.transcribe(audio_chunk, language="ja", condition_on_previous_text=False, no_speech_threshold=0.65, compression_ratio_threshold=2.0, vad_filter=True)
        return "".join(s.text for s in segs)
    return ""

class VoiceWorker(QThread):
    partial_ready = Signal(str)
    finished_ready = Signal(str)
    error_occurred = Signal(str)

    def __init__(self, model_dir=None, silence_timeout: float = 1.1, parent=None):
        super().__init__(parent)
        self.model_dir = model_dir
        self.silence_timeout = max(0.5, float(silence_timeout))
        self._stop_event = threading.Event()
        self.sample_rate = 16000

    def stop_recording(self):
        self._stop_event.set()

    def run(self):
        backend, reason = detect_voice_backend()
        if backend is None:
            self.error_occurred.emit(reason)
            return
        try:
            import sounddevice as sd
        except Exception as e:
            self.error_occurred.emit(f"マイク入力ライブラリ未導入: {e}")
            return
        chunks, lock, last_speech_time, has_spoken, noise_samples, dyn_thresh = [], threading.Lock(), time.time(), False, [], 0.035
        def audio_callback(indata, frames, time_info, status):
            nonlocal last_speech_time, has_spoken, dyn_thresh
            mono = indata[:, 0].copy()
            with lock:
                chunks.append(mono)
                idx = len(chunks)
            if idx <= 4:
                return
            rms = float(np.sqrt(np.mean(mono ** 2)))
            if idx <= 10:
                noise_samples.append(rms)
                dyn_thresh = max(0.032, float(np.mean(noise_samples)) * 2.3)
                return
            if rms > dyn_thresh:
                has_spoken = True
                last_speech_time = time.time()
        try:
            with sd.InputStream(samplerate=self.sample_rate, channels=1, dtype="float32", blocksize=800, callback=audio_callback):
                start_time, last_infer_time = time.time(), 0.0
                while not self._stop_event.is_set():
                    time.sleep(0.05)
                    now = time.time()
                    if has_spoken and (now - last_speech_time) > self.silence_timeout:
                        break
                    if not has_spoken and (now - start_time) > 4.5:
                        self.error_occurred.emit("音声が検出されませんでした")
                        return
                    if (now - start_time) > 7.0:
                        break
                    if has_spoken and (now - last_infer_time) > 0.85:
                        with lock:
                            if not chunks:
                                continue
                            raw_audio = np.concatenate(chunks)
                        active_audio = _extract_active_speech(raw_audio, self.sample_rate)
                        if len(active_audio) < int(self.sample_rate * 0.35):
                            continue
                        last_infer_time = now
                        try:
                            with _GPU_LOCK:
                                raw_txt = _transcribe_with_backend(backend, active_audio, self.model_dir)
                            txt = clean_sfx_transcript(raw_txt)
                            if txt and not self._stop_event.is_set():
                                self.partial_ready.emit(txt)
                        except Exception:
                            pass
        except Exception as e:
            self.error_occurred.emit(f"マイク入力エラー: {e}")
            return
        with lock:
            if not chunks:
                self.error_occurred.emit("音声データが空でした")
                return
            final_raw = np.concatenate(chunks)
        final_audio = _extract_active_speech(final_raw, self.sample_rate)
        if len(final_audio) < int(self.sample_rate * 0.30):
            self.error_occurred.emit("音声が検出されませんでした")
            return
        try:
            with _GPU_LOCK:
                raw_final = _transcribe_with_backend(backend, final_audio, self.model_dir)
            final_txt = clean_sfx_transcript(raw_final)
            if not final_txt:
                self.error_occurred.emit("音声が検出されませんでした")
                return
            self.finished_ready.emit(final_txt)
        except Exception as e:
            self.error_occurred.emit(f"音声認識エラー: {e}")
