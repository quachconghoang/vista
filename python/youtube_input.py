"""YouTube HLS URL resolution and SABR live input for the preview demos."""

from contextlib import contextmanager, ExitStack
from pathlib import Path
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory
from time import monotonic, sleep


DEFAULT_URL = "https://www.youtube.com/watch?v=5uZa3-RMFos"


def resolve_youtube(
    url: str,
    format_selector: str = (
        "bv*[protocol^=m3u8][vcodec^=avc1]/"
        "bv*[protocol^=m3u8]/bv*[protocol=https][vcodec^=avc1]"
    ),
) -> str:
    try:
        result = subprocess.run(
            [
                sys.executable, "-m", "yt_dlp", "--no-playlist", "--get-url",
                "-f", format_selector,
                "--", url,
            ],
            capture_output=True, text=True, check=True, timeout=60,
        )
    except subprocess.CalledProcessError as exc:
        raise RuntimeError(
            "yt-dlp could not resolve the stream. Check that yt-dlp is installed "
            f"in the selected Python and that the stream is available.\n{exc.stderr.strip()}"
        ) from exc
    urls = result.stdout.splitlines()
    if len(urls) != 1 or not urls[0].startswith(("https://", "http://")):
        raise RuntimeError("yt-dlp did not return a single playable video URL")
    return urls[0]


def stop_process(process):
    if process.poll() is None:
        process.terminate()
        try:
            process.wait(timeout=3)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait()


@contextmanager
def sabr_input(url, binary):
    with TemporaryDirectory(prefix="vista-sabr-") as directory, ExitStack() as stack:
        output = Path(directory) / "live.webm"
        command = [
            binary, "--no-playlist", "--no-progress", "--no-live-from-start",
            "--extractor-args", "youtube:formats=duplicate,sabr_live",
            "-f", "313[protocol=sabr]", "-o", str(output), "--", url,
        ]
        node = shutil.which("node") or "/usr/lib/chatgpt/resources/node"
        if Path(node).is_file():
            command[1:1] = ["--js-runtimes", f"node:{node}"]
        downloader = subprocess.Popen(command)
        stack.callback(stop_process, downloader)
        deadline = monotonic() + 30
        while True:
            candidates = sorted(output.parent.glob("live.webm.sq*.part"))
            candidates.append(output)
            source = next((path for path in candidates if path.is_file()), None)
            if source is not None:
                break
            status = downloader.poll()
            if status is not None:
                raise RuntimeError(f"SABR downloader exited with status {status} before writing video")
            if monotonic() >= deadline:
                raise RuntimeError("Timed out waiting for SABR 2160p video")
            sleep(0.1)

        # Keep reading at temporary EOF while yt-dlp appends WebM clusters.
        follower = subprocess.Popen(
            ["tail", "-c", "+1", "-f", "-s", "0.1", f"--pid={downloader.pid}", str(source)],
            stdout=subprocess.PIPE,
        )
        stack.callback(follower.stdout.close)
        stack.callback(stop_process, follower)
        yield follower.stdout.fileno()
