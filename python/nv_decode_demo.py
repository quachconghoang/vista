"""Preview YouTube with OpenCV NVDEC and a CUDA–OpenGL window."""

# Run from the repository root. Prefer the OpenCV libraries in this venv.
# v="$HOME/.venvs/opencv-cuda"
# LD_LIBRARY_PATH="$v/lib${LD_LIBRARY_PATH:+:$LD_LIBRARY_PATH}" "$v/bin/python" python/nv_decode_demo.py
# Press S to save a PNG in snapshots/ (override with --save-dir).
# Use --cpu-preview for the host-memory path. Press Q or Esc to stop.

import argparse
from contextlib import ExitStack
from datetime import datetime
import math
from pathlib import Path
import subprocess
import sys
from time import monotonic

import cv2

from youtube_input import DEFAULT_URL, resolve_youtube, sabr_input


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("url", nargs="?", default=DEFAULT_URL)
    parser.add_argument("--direct", action="store_true", help="Use a direct media URL without yt-dlp")
    parser.add_argument("--hls", action="store_true", help="Use the HLS source instead of 2160p SABR")
    parser.add_argument("--yt-dlp", default=str(Path.home() / "yt-dlp_linux"), help="Path to the SABR executable")
    parser.add_argument("--max-frames", type=int, help="Decode this many frames without opening a window")
    parser.add_argument("--fps", type=float, help="Override the source playback frame rate")
    parser.add_argument("--cpu-preview", action="store_true", help="Download frames for a regular OpenCV window")
    parser.add_argument("--save-dir", type=Path, default=Path("snapshots"), help="Directory for PNG snapshots taken with S")
    args = parser.parse_args()
    if args.max_frames is not None and args.max_frames < 1:
        parser.error("--max-frames must be positive")
    if args.fps is not None and (not math.isfinite(args.fps) or args.fps <= 0):
        parser.error("--fps must be finite and positive")

    if not hasattr(getattr(cv2, "cudacodec", None), "createVideoReader"):
        parser.exit(1, f"OpenCV at {cv2.__file__} lacks cudacodec. Use the OpenCV CUDA venv.\n")
    if cv2.cuda.getCudaEnabledDeviceCount() < 1:
        parser.exit(1, "OpenCV cannot access a CUDA device. Check the NVIDIA driver and GPU access.\n")

    window = "YouTube | NVDEC"
    try:
        with ExitStack() as resources:
            if args.direct:
                source = args.url
            elif args.hls:
                source = resolve_youtube(args.url)
            else:
                fd = resources.enter_context(sabr_input(args.url, args.yt_dlp))
                source = f"pipe:{fd}"
            reader = cv2.cudacodec.createVideoReader(
                source,
                [cv2.CAP_PROP_OPEN_TIMEOUT_MSEC, 15000, cv2.CAP_PROP_READ_TIMEOUT_MSEC, 15000],
            )
            preview = args.max_frames is None
            fps = args.fps if args.fps is not None else reader.format().fps
            if not math.isfinite(fps) or fps <= 0:
                fps = 30.0
            frame_period = 1.0 / fps
            deadline = None
            count = 0
            displayed = None
            displayed_number = 0
            try:
                if preview:
                    flags = cv2.WINDOW_NORMAL
                    if not args.cpu_preview:
                        flags |= cv2.WINDOW_OPENGL
                    cv2.namedWindow(window, flags)
                    if not args.cpu_preview and cv2.getWindowProperty(window, cv2.WND_PROP_OPENGL) != 1:
                        raise RuntimeError("OpenGL window unavailable. Check the OpenCV library path or use --cpu-preview.")
                while args.max_frames is None or count < args.max_frames:
                    ok, frame = reader.nextFrame()
                    if not ok:
                        if not preview:
                            raise RuntimeError(f"Stream ended after {count} frames")
                        print("Stream ended or disconnected.", file=sys.stderr)
                        break
                    if count == 0:
                        width, height = frame.size()
                        print(f"Decoded resolution: {width}x{height} at {fps:.2f} FPS", flush=True)
                    count += 1
                    if not preview:
                        continue
                    image = frame.download() if args.cpu_preview else frame
                    now = monotonic()
                    if deadline is None or now - deadline >= frame_period:
                        deadline = now
                    delay_ms = max(1, math.ceil((deadline - now) * 1000))
                    key = cv2.waitKey(delay_ms) & 0xFF
                    if key in (27, ord("q"), ord("Q")):
                        break
                    if key in (ord("s"), ord("S")) and displayed is not None:
                        # waitKey handles events for the previously displayed frame.
                        stamp = datetime.now().astimezone().strftime("%Y%m%dT%H%M%S.%f%z")
                        snapshot = displayed if args.cpu_preview else displayed.download()
                        height, width = snapshot.shape[:2]
                        name = f"nvdec-saved-{stamp}-frame-{displayed_number}-{width}x{height}.png"
                        try:
                            args.save_dir.mkdir(parents=True, exist_ok=True)
                            path = args.save_dir / name
                            ok, encoded = cv2.imencode(".png", snapshot)
                            if not ok:
                                raise OSError("Could not encode the snapshot as PNG")
                            with path.open("xb") as output:
                                output.write(encoded.tobytes())
                            print(f"Saved {path}", flush=True)
                        except (OSError, cv2.error) as exc:
                            print(f"Snapshot failed: {exc}", file=sys.stderr)
                    cv2.imshow(window, image)
                    displayed = image
                    displayed_number = count
                    deadline += frame_period
                print(f"Decoded {count} frames")
            finally:
                del reader
                if preview:
                    cv2.destroyAllWindows()
    except KeyboardInterrupt:
        return
    except (OSError, RuntimeError, subprocess.TimeoutExpired) as exc:
        parser.exit(1, f"Preview failed: {exc}\n")
    except cv2.error as exc:
        # OpenCV errors can contain the signed media URL.
        parser.exit(1, f"OpenCV preview failed in {exc.func} (error {exc.code}).\n")


if __name__ == "__main__":
    main()
