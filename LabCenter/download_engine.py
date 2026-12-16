import os
import sys
import time
import ssl
import shutil
import threading
import queue
import urllib.request
from typing import Dict, Any, Optional, List

# Enable ultra-fast multi-part Rust transfer for huggingface_hub if available
os.environ["HF_HUB_ENABLE_HF_TRANSFER"] = "1"
os.environ["HF_HUB_DISABLE_SYMLINKS_WARNING"] = "1"

class DownloadJob:
    def __init__(self, key: str, url: str, folder: str, filename: str, expected_size: int = 0):
        self.key = key
        self.url = url
        self.folder = folder
        self.filename = filename
        self.expected_size = expected_size

        self.status = "queued"  # queued, downloading, paused, completed, failed, cancelled
        self.bytes_downloaded = 0
        self.total_bytes = expected_size
        self.speed_bps = 0.0
        self.eta_seconds = 0
        self.percent = 0.0
        self.error_message = ""
        self.cancel_requested = False
        self.pause_requested = False
        self.start_time = 0.0
        self.last_update_time = 0.0

    def to_dict(self) -> Dict[str, Any]:
        return {
            "key": self.key,
            "url": self.url,
            "folder": self.folder,
            "filename": self.filename,
            "status": self.status,
            "bytes_downloaded": self.bytes_downloaded,
            "total_bytes": self.total_bytes,
            "speed_mb": round(self.speed_bps / (1024 * 1024), 2),
            "eta_seconds": int(self.eta_seconds),
            "percent": round(self.percent, 1),
            "error_message": self.error_message
        }


class DownloadEngine:
    def __init__(self, target_base_dir: str, max_workers: int = 3, hf_token: str = "", use_mirror: bool = False, use_hf_engine: bool = True):
        self.target_base_dir = os.path.abspath(target_base_dir)
        self.max_workers = max(1, min(max_workers, 8))
        self.hf_token = hf_token.strip()
        self.use_mirror = use_mirror
        self.use_hf_engine = use_hf_engine

        self.jobs: Dict[str, DownloadJob] = {}
        self.work_queue: queue.Queue = queue.Queue()
        self.workers: List[threading.Thread] = []
        self.is_running = True
        self.is_paused = False
        self.lock = threading.Lock()

        # Listeners for SSE event broadcasting
        self.event_subscribers: List[queue.Queue] = []
        self.subscribers_lock = threading.Lock()

        # SSL unverified context for Windows/cert issues
        try:
            self.ssl_context = ssl._create_unverified_context()
        except Exception:
            self.ssl_context = None

        # Start worker threads
        self._start_workers()

    def _start_workers(self):
        for i in range(self.max_workers):
            t = threading.Thread(target=self._worker_loop, daemon=True, name=f"DownloaderWorker-{i+1}")
            t.start()
            self.workers.append(t)

    def subscribe_events(self) -> queue.Queue:
        q = queue.Queue(maxsize=100)
        with self.subscribers_lock:
            self.event_subscribers.append(q)
        return q

    def unsubscribe_events(self, q: queue.Queue):
        with self.subscribers_lock:
            if q in self.event_subscribers:
                self.event_subscribers.remove(q)

    def broadcast_event(self, event_type: str, data: Any):
        payload = {"event": event_type, "data": data}
        with self.subscribers_lock:
            for q in list(self.event_subscribers):
                try:
                    q.put_nowait(payload)
                except queue.Full:
                    pass

    def update_config(self, target_base_dir: Optional[str] = None, max_workers: Optional[int] = None,
                      hf_token: Optional[str] = None, use_mirror: Optional[bool] = None,
                      use_hf_engine: Optional[bool] = None):
        with self.lock:
            if target_base_dir:
                self.target_base_dir = os.path.abspath(target_base_dir)
            if hf_token is not None:
                self.hf_token = hf_token.strip()
            if use_mirror is not None:
                self.use_mirror = use_mirror
                if self.use_mirror:
                    os.environ["HF_ENDPOINT"] = "https://hf-mirror.com"
                else:
                    os.environ.pop("HF_ENDPOINT", None)
            if use_hf_engine is not None:
                self.use_hf_engine = use_hf_engine

            if max_workers is not None and max_workers != self.max_workers:
                diff = max_workers - self.max_workers
                self.max_workers = max(1, min(max_workers, 8))
                if diff > 0:
                    for i in range(diff):
                        t = threading.Thread(target=self._worker_loop, daemon=True, name=f"DownloaderWorker-Add-{i}")
                        t.start()
                        self.workers.append(t)

    def add_job(self, key: str, url: str, folder: str, filename: str, expected_size: int = 0) -> DownloadJob:
        with self.lock:
            if key in self.jobs:
                job = self.jobs[key]
                if job.status in ["downloading", "queued"]:
                    return job
                elif job.status in ["failed", "cancelled", "paused"]:
                    job.url = url
                    job.folder = folder
                    job.status = "queued"
                    job.cancel_requested = False
                    job.pause_requested = False
                    job.error_message = ""
                    self.work_queue.put(job)
                    self.broadcast_event("job_updated", job.to_dict())
                    return job

            job = DownloadJob(key, url, folder, filename, expected_size)
            self.jobs[key] = job
            self.work_queue.put(job)

        self.broadcast_event("job_added", job.to_dict())
        return job

    def pause_job(self, key: str):
        with self.lock:
            if key in self.jobs:
                self.jobs[key].pause_requested = True
                if self.jobs[key].status == "queued":
                    self.jobs[key].status = "paused"
                    self.broadcast_event("job_updated", self.jobs[key].to_dict())

    def resume_job(self, key: str):
        with self.lock:
            if key in self.jobs and self.jobs[key].status in ["paused", "failed", "cancelled"]:
                job = self.jobs[key]
                job.status = "queued"
                job.pause_requested = False
                job.cancel_requested = False
                job.error_message = ""
                self.work_queue.put(job)
                self.broadcast_event("job_updated", job.to_dict())

    def cancel_job(self, key: str):
        with self.lock:
            if key in self.jobs:
                job = self.jobs[key]
                job.cancel_requested = True
                if job.status in ["queued", "paused"]:
                    job.status = "cancelled"
                    self.broadcast_event("job_updated", job.to_dict())

    def pause_all(self):
        self.is_paused = True
        with self.lock:
            for job in self.jobs.values():
                if job.status in ["downloading", "queued"]:
                    job.pause_requested = True
                    if job.status == "queued":
                        job.status = "paused"
        self.broadcast_event("engine_status", self.get_summary())

    def resume_all(self):
        self.is_paused = False
        with self.lock:
            for job in self.jobs.values():
                if job.status in ["paused", "failed", "cancelled"]:
                    job.status = "queued"
                    job.pause_requested = False
                    job.cancel_requested = False
                    self.work_queue.put(job)
        self.broadcast_event("engine_status", self.get_summary())

    def cancel_all(self):
        with self.lock:
            while not self.work_queue.empty():
                try:
                    self.work_queue.get_nowait()
                except Exception:
                    break
            for job in self.jobs.values():
                if job.status in ["downloading", "queued", "paused"]:
                    job.cancel_requested = True
                    job.status = "cancelled"
        self.broadcast_event("engine_status", self.get_summary())

    def get_summary(self) -> Dict[str, Any]:
        with self.lock:
            active_count = sum(1 for j in self.jobs.values() if j.status == "downloading")
            queued_count = sum(1 for j in self.jobs.values() if j.status == "queued")
            completed_count = sum(1 for j in self.jobs.values() if j.status == "completed")
            failed_count = sum(1 for j in self.jobs.values() if j.status == "failed")
            paused_count = sum(1 for j in self.jobs.values() if j.status == "paused")

            total_speed = sum(j.speed_bps for j in self.jobs.values() if j.status == "downloading")
            total_bytes = sum(j.total_bytes for j in self.jobs.values())
            downloaded_bytes = sum(j.bytes_downloaded for j in self.jobs.values())
            overall_percent = (downloaded_bytes / total_bytes * 100) if total_bytes > 0 else 0.0

            return {
                "is_paused": self.is_paused,
                "active_count": active_count,
                "queued_count": queued_count,
                "completed_count": completed_count,
                "failed_count": failed_count,
                "paused_count": paused_count,
                "total_jobs": len(self.jobs),
                "speed_mb": round(total_speed / (1024 * 1024), 2),
                "downloaded_gb": round(downloaded_bytes / (1024**3), 2),
                "total_gb": round(total_bytes / (1024**3), 2),
                "overall_percent": round(overall_percent, 1),
                "target_dir": self.target_base_dir,
                "max_workers": self.max_workers,
                "use_mirror": self.use_mirror,
                "use_hf_engine": self.use_hf_engine
            }

    def _worker_loop(self):
        while self.is_running:
            try:
                job: DownloadJob = self.work_queue.get(timeout=1.0)
            except queue.Empty:
                continue

            if self.is_paused or job.pause_requested:
                job.status = "paused"
                self.broadcast_event("job_updated", job.to_dict())
                self.work_queue.task_done()
                continue

            if job.cancel_requested:
                job.status = "cancelled"
                self.broadcast_event("job_updated", job.to_dict())
                self.work_queue.task_done()
                continue

            self._execute_download(job)
            self.work_queue.task_done()

    def _execute_download(self, job: DownloadJob):
        job.status = "downloading"
        job.error_message = ""
        job.start_time = time.time()
        job.last_update_time = job.start_time
        self.broadcast_event("job_updated", job.to_dict())

        # Determine download URL
        active_url = job.url
        if self.use_mirror and "huggingface.co" in active_url:
            active_url = active_url.replace("https://huggingface.co", "https://hf-mirror.com")
            active_url = active_url.replace("http://huggingface.co", "https://hf-mirror.com")

        # Destination paths
        target_dir = os.path.join(self.target_base_dir, job.folder)
        os.makedirs(target_dir, exist_ok=True)
        dest_path = os.path.join(target_dir, job.filename)
        temp_path = dest_path + ".tmp"

        # Check if already present on disk with valid size
        if os.path.exists(dest_path):
            existing_sz = os.path.getsize(dest_path)
            if job.expected_size == 0 or existing_sz >= (job.expected_size * 0.95):
                job.status = "completed"
                job.bytes_downloaded = existing_sz
                job.total_bytes = existing_sz
                job.percent = 100.0
                job.speed_bps = 0.0
                job.eta_seconds = 0
                self.broadcast_event("job_completed", job.to_dict())
                return

        # Check if URL is Hugging Face
        is_hf = ("huggingface.co" in active_url or "hf-mirror.com" in active_url) and "/resolve/" in active_url

        # ================= STRATEGY 1: FAST HUGGINGFACE HUB / HF COMMAND =================
        if is_hf and self.use_hf_engine:
            try:
                url_parts = active_url.split("/")
                idx = url_parts.index("resolve")
                repo_id = "/".join(url_parts[3:idx])
                revision = url_parts[idx + 1]
                filename_in_repo = "/".join(url_parts[idx + 2:])

                from huggingface_hub import hf_hub_download

                if self.use_mirror:
                    os.environ["HF_ENDPOINT"] = "https://hf-mirror.com"

                cached_file = hf_hub_download(
                    repo_id=repo_id,
                    filename=filename_in_repo,
                    revision=revision,
                    token=self.hf_token if self.hf_token else None
                )

                if os.path.exists(dest_path):
                    try:
                        os.remove(dest_path)
                    except Exception:
                        pass

                shutil.copy2(cached_file, dest_path)
                final_size = os.path.getsize(dest_path)
                job.status = "completed"
                job.bytes_downloaded = final_size
                job.total_bytes = final_size
                job.percent = 100.0
                job.speed_bps = 0.0
                job.eta_seconds = 0
                self.broadcast_event("job_completed", job.to_dict())
                return

            except Exception as hf_err:
                # If Hugging Face Hub encounters error (or user canceled), fall through to direct streaming
                if job.cancel_requested:
                    job.status = "cancelled"
                    self.broadcast_event("job_updated", job.to_dict())
                    return
                if job.pause_requested or self.is_paused:
                    job.status = "paused"
                    self.broadcast_event("job_updated", job.to_dict())
                    return

        # ================= STRATEGY 2: RESUMABLE CHUNKED STREAMING =================
        headers = {
            'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) ComfyUILabDownloader/1.0'
        }
        if self.hf_token and ("huggingface.co" in active_url or "hf-mirror.com" in active_url):
            headers['Authorization'] = f'Bearer {self.hf_token}'

        max_retries = 3
        for attempt in range(1, max_retries + 1):
            if job.cancel_requested:
                job.status = "cancelled"
                self.broadcast_event("job_updated", job.to_dict())
                return
            if job.pause_requested or self.is_paused:
                job.status = "paused"
                self.broadcast_event("job_updated", job.to_dict())
                return

            try:
                local_temp_size = os.path.getsize(temp_path) if os.path.exists(temp_path) else 0
                req_headers = headers.copy()
                open_mode = 'wb'

                if local_temp_size > 0:
                    req_headers['Range'] = f'bytes={local_temp_size}-'
                    open_mode = 'ab'

                req = urllib.request.Request(active_url, headers=req_headers)
                with urllib.request.urlopen(req, context=self.ssl_context, timeout=30) as response:
                    status_code = response.getcode()
                    content_type = (response.headers.get("Content-Type") or "").lower()
                    if "text/html" in content_type:
                        raise Exception(
                            "Received HTML page instead of model binary (gated repo or broken link — check HF Token or click Find on HF)"
                        )
                    actual_mode = open_mode
                    bytes_downloaded = local_temp_size

                    if status_code == 200 and 'Range' in req_headers:
                        actual_mode = 'wb'
                        bytes_downloaded = 0

                    content_length = response.headers.get("Content-Length")
                    if content_length:
                        total_size = int(content_length) + bytes_downloaded
                    elif job.expected_size > 0:
                        total_size = job.expected_size
                    else:
                        total_size = 0

                    job.total_bytes = total_size
                    job.bytes_downloaded = bytes_downloaded

                    chunk_size = 1024 * 1024  # High speed 1 MB chunks
                    rolling_bytes = 0
                    rolling_start = time.time()
                    last_emit_time = rolling_start

                    with open(temp_path, actual_mode) as f_out:
                        while True:
                            if job.cancel_requested:
                                job.status = "cancelled"
                                self.broadcast_event("job_updated", job.to_dict())
                                return
                            if job.pause_requested or self.is_paused:
                                job.status = "paused"
                                self.broadcast_event("job_updated", job.to_dict())
                                return

                            chunk = response.read(chunk_size)
                            if not chunk:
                                break

                            f_out.write(chunk)
                            bytes_downloaded += len(chunk)
                            rolling_bytes += len(chunk)
                            job.bytes_downloaded = bytes_downloaded

                            now = time.time()
                            if now - last_emit_time >= 0.25:
                                dt = now - rolling_start
                                if dt > 0:
                                    job.speed_bps = rolling_bytes / dt
                                    if job.total_bytes > 0:
                                        remaining = max(0, job.total_bytes - bytes_downloaded)
                                        job.eta_seconds = remaining / job.speed_bps if job.speed_bps > 0 else 0
                                        job.percent = (bytes_downloaded / job.total_bytes) * 100
                                    else:
                                        job.percent = 0.0

                                if dt > 2.0:
                                    rolling_bytes = 0
                                    rolling_start = now

                                last_emit_time = now
                                self.broadcast_event("job_progress", job.to_dict())

                if os.path.exists(temp_path):
                    final_size = os.path.getsize(temp_path)
                    if job.total_bytes > 0 and final_size < job.total_bytes:
                        raise Exception(f"Incomplete download: {final_size} / {job.total_bytes} bytes")
                    weight_exts = (".safetensors", ".gguf", ".ckpt", ".pth", ".pt", ".bin", ".onnx")
                    if job.filename.lower().endswith(weight_exts) and final_size < 32 * 1024:
                        try:
                            os.remove(temp_path)
                        except Exception:
                            pass
                        raise Exception(
                            f"Corrupted/tiny model file ({final_size} bytes) — link is likely gated or dead (try Find on HF)"
                        )

                    if os.path.exists(dest_path):
                        try:
                            os.remove(dest_path)
                        except Exception:
                            pass
                    shutil.move(temp_path, dest_path)

                    job.status = "completed"
                    job.bytes_downloaded = final_size
                    job.percent = 100.0
                    job.speed_bps = 0.0
                    job.eta_seconds = 0
                    self.broadcast_event("job_completed", job.to_dict())
                    return

            except Exception as e:
                time.sleep(1.5)
                if attempt == max_retries:
                    job.status = "failed"
                    job.error_message = str(e)
                    job.speed_bps = 0.0
                    self.broadcast_event("job_failed", job.to_dict())
                    return
