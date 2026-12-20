import re
import threading
import time
import numpy as np
from PySide6.QtCore import QThread, Signal

_MLX_GPU_LOCK = threading.Lock()


def clean_sfx_transcript(raw_text: str) -> str:
    if not raw_text:
        return ""
    t = raw_text.strip()
    t = re.sub(r'[、。，．,\\.・！!？\?]+', ' ', t)
    t = re.sub(r'^(えーと|えっと|あのー|あの|えー|うーん)\s+', '', t)
    # 同一フレーズが3回以上連続するハルシネーションを完全除去
    if re.search(r'(.{2,8}?)\1{2,}', t):
        return ""
    words = t.split()
    if len(words) >= 3 and len(set(words)) == 1:
        return ""
    return re.sub(r'\s+', ' ', t).strip()[:40]


def _extract_active_speech(audio: np.ndarray, sample_rate: int = 16000) -> np.ndarray:
    """開始音の回り込み(先頭0.28秒)を除去し、実際に声が出ている区間だけを切り出す"""
    if len(audio) <= int(sample_rate * 0.35):
        return np.array([], dtype=np.float32)
    trimmed = audio[int(sample_rate * 0.28):]
    peak = float(np.max(np.abs(trimmed)))
    overall_rms = float(np.sqrt(np.mean(trimmed ** 2)))
    if peak < 0.035 or overall_rms < 0.008:
        return np.array([], dtype=np.float32)

    frame_len = int(sample_rate * 0.05)  # 50ms単位
    n_frames = len(trimmed) // frame_len
    if n_frames == 0:
        return np.array([], dtype=np.float32)

    frames = trimmed[:n_frames * frame_len].reshape(n_frames, frame_len)
    frame_rms = np.sqrt(np.mean(frames ** 2, axis=1))
    active_idx = np.where(frame_rms > 0.025)[0]
    if len(active_idx) < 2:  # 100ms未満の単発クリック音は無視
        return np.array([], dtype=np.float32)

    pad = int(sample_rate * 0.22)
    start_s = max(0, int(active_idx[0]) * frame_len - pad)
    end_s = min(len(trimmed), (int(active_idx[-1]) + 1) * frame_len + pad)
    return trimmed[start_s:end_s]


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
        try:
            import sounddevice as sd
            import mlx_whisper
        except ImportError as e:
            self.error_occurred.emit(f"音声ライブラリ未導入: {e}")
            return

        chunks = []
        lock = threading.Lock()
        last_speech_time = time.time()
        has_spoken = False
        noise_samples = []
        dyn_thresh = 0.035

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
            with sd.InputStream(
                samplerate=self.sample_rate,
                channels=1,
                dtype="float32",
                blocksize=800,
                callback=audio_callback
            ):
                start_time = time.time()
                last_infer_time = 0.0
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
                            with _MLX_GPU_LOCK:
                                res = mlx_whisper.transcribe(
                                    active_audio,
                                    path_or_hf_repo="mlx-community/whisper-small-mlx",
                                    language="ja",
                                    condition_on_previous_text=False,
                                    no_speech_threshold=0.65,
                                    compression_ratio_threshold=2.0
                                )
                            txt = clean_sfx_transcript(res.get("text", ""))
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
            with _MLX_GPU_LOCK:
                res = mlx_whisper.transcribe(
                    final_audio,
                    path_or_hf_repo="mlx-community/whisper-small-mlx",
                    language="ja",
                    condition_on_previous_text=False,
                    no_speech_threshold=0.65,
                    compression_ratio_threshold=2.0
                )
            final_txt = clean_sfx_transcript(res.get("text", ""))
            if not final_txt:
                self.error_occurred.emit("音声が検出されませんでした")
                return
            self.finished_ready.emit(final_txt)
        except Exception as e:
            self.error_occurred.emit(f"音声認識エラー: {e}")
