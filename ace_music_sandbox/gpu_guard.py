"""8GB 显卡（RTX 3060 Ti 基线）跨进程显存锁、空闲显存探针与后台守护自动卸载器。

解决痛点：
  - 防止 `acemusic` 后台常驻模型占满 6~8GB VRAM，导致后续 `Headless Chrome Three.js`
    WebGL2/WebCodecs 渲染或 `gvhmr-vmd` 动捕触发 CUDA OOM / WebGL Context Lost。
"""
from __future__ import annotations

import contextlib
import os
import shutil
import subprocess
import tempfile
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Iterator

LOCK_FILE_DEFAULT = Path(tempfile.gettempdir()) / "vmd_studio_gpu_worker.lock"


@dataclass(frozen=True)
class GpuProbeReport:
    nvidia_smi_found: bool
    gpu_name: str
    total_vram_mib: int
    free_vram_mib: int
    recommended_profile: str


def probe_nvidia_gpu() -> GpuProbeReport:
    """通过 nvidia-smi 非侵入探测本机显卡总显存与当前空闲显存（无卡机器安全降级）。"""
    smi = shutil.which("nvidia-smi")
    if not smi:
        return GpuProbeReport(
            nvidia_smi_found=False,
            gpu_name="cpu_or_apple_silicon",
            total_vram_mib=0,
            free_vram_mib=0,
            recommended_profile="8gb_safe",
        )
    try:
        proc = subprocess.run(
            [
                smi,
                "--query-gpu=name,memory.total,memory.free",
                "--format=csv,noheader,nounits",
            ],
            capture_output=True,
            text=True,
            timeout=5,
            check=False,
        )
        first_line = (proc.stdout or "").strip().splitlines()[0]
        parts = [p.strip() for p in first_line.split(",")]
        name = parts[0]
        total_mib = int(float(parts[1]))
        free_mib = int(float(parts[2]))
    except Exception:  # noqa: BLE001
        return GpuProbeReport(False, "unknown_gpu", 0, 0, "8gb_safe")

    if total_mib >= 20000:
        prof = "24gb_max"
    elif total_mib >= 11500:
        prof = "12gb_balanced"
    else:
        prof = "8gb_safe"
    return GpuProbeReport(True, name, total_mib, free_mib, prof)


def stop_acemusic_daemon(acemusic_bin: str | Path | None = None) -> bool:
    """显式关闭 acemusic 后台常驻服务，确保将全部显存归还给下游 Three.js 渲染。"""
    exe = str(acemusic_bin) if acemusic_bin else shutil.which("acemusic")
    if not exe:
        return False
    try:
        proc = subprocess.run(
            [exe, "service", "stop"],
            capture_output=True,
            text=True,
            timeout=20,
            check=False,
        )
        return proc.returncode == 0
    except Exception:  # noqa: BLE001
        return False


@contextlib.contextmanager
def acquire_gpu_file_lock(
    lock_path: Path = LOCK_FILE_DEFAULT,
    timeout_sec: float = 120.0,
) -> Iterator[Path]:
    """跨进程原子文件锁（Windows/POSIX 双平台纯标准库实现，含陈旧死锁自动清理）。"""
    lock_path.parent.mkdir(parents=True, exist_ok=True)
    deadline = time.monotonic() + max(0.5, float(timeout_sec))
    fd: int | None = None

    while True:
        try:
            fd = os.open(str(lock_path), os.O_CREAT | os.O_EXCL | os.O_WRONLY)
            os.write(fd, f"pid={os.getpid()} ts={time.time():.3f}\n".encode("ascii"))
            os.close(fd)
            fd = None
            break
        except FileExistsError:
            # 若锁文件超过 30 分钟未更新，判定为崩溃遗留陈旧锁并安全回收
            try:
                age = time.time() - lock_path.stat().st_mtime
                if age > 1800.0:
                    lock_path.unlink(missing_ok=True)
                    continue
            except OSError:
                pass
            if time.monotonic() >= deadline:
                raise TimeoutError(f"等待全局 GPU 互斥锁超时 ({timeout_sec}s): {lock_path}")
            time.sleep(0.2)

    try:
        yield lock_path
    finally:
        try:
            lock_path.unlink(missing_ok=True)
        except OSError:
            pass
