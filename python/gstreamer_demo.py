"""Preview YouTube Live or a local VP9 WebM file with GStreamer and NVDEC."""

import argparse
from contextlib import ExitStack
import json
from pathlib import Path
import subprocess

import cv2

from youtube_input import DEFAULT_URL, resolve_youtube, sabr_input


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("url", nargs="?", help="YouTube page or direct HLS URL")
    parser.add_argument("--file", type=Path, help="Play a local VP9 WebM file")
    parser.add_argument("--hls", action="store_true", help="Use YouTube H.264 HLS instead of 2160p SABR")
    parser.add_argument("--yt-dlp", default=str(Path.home() / "yt-dlp_linux"), help="Path to the experimental SABR executable")
    parser.add_argument("--direct", action="store_true", help="Use a direct H.264 HLS URL")
    parser.add_argument("--max-frames", type=int, help="Decode this many frames without opening a window")
    args = parser.parse_args()
    if args.file is not None and (args.url is not None or args.direct or args.hls):
        parser.error("--file cannot be combined with a URL, --direct or --hls")
    if args.file is not None and not args.file.is_file():
        parser.error(f"File not found: {args.file}")
    if args.max_frames is not None and args.max_frames < 1:
        parser.error("--max-frames must be positive")
    if not cv2.videoio_registry.hasBackend(cv2.CAP_GSTREAMER):
        parser.exit(1, f"OpenCV at {cv2.__file__} lacks the GStreamer backend.\n")

    preview = args.max_frames is None
    local = args.file is not None
    window = "WebM | GStreamer NVDEC" if local else "YouTube Live | GStreamer NVDEC"
    sabr = not (local or args.hls or args.direct)
    try:
        with ExitStack() as resources:
            if sabr:
                fd = resources.enter_context(sabr_input(args.url or DEFAULT_URL, args.yt_dlp))
                input_pipeline = f"fdsrc fd={fd} ! matroskademux ! vp9parse ! nvvp9dec"
                sink = f"appsink max-buffers=1 drop=false sync={str(preview).lower()}"
            elif local:
                source = str(args.file.resolve())
                input_pipeline = 'filesrc location={location} ! matroskademux ! vp9parse ! nvvp9dec'
                sink = f"appsink max-buffers=1 drop=false sync={'true' if preview else 'false'}"
            else:
                url = args.url or DEFAULT_URL
                source = url if args.direct else resolve_youtube(url, "bv*[protocol^=m3u8][vcodec^=avc1]")
                input_pipeline = 'souphttpsrc location={location} ! hlsdemux ! parsebin ! h264parse ! nvh264dec'
                sink = "appsink max-buffers=1 drop=true sync=false"
            location = "" if sabr else json.dumps(source, ensure_ascii=False)
            pipeline = (
                input_pipeline.format(location=location)
                + " ! video/x-raw(memory:CUDAMemory) ! cudadownload ! "
                + "videoconvert ! video/x-raw,format=BGR ! "
                + sink
            )
            capture = cv2.VideoCapture(
                pipeline, cv2.CAP_GSTREAMER,
                [cv2.CAP_PROP_OPEN_TIMEOUT_MSEC, 20000, cv2.CAP_PROP_READ_TIMEOUT_MSEC, 15000],
            )
            try:
                if not capture.isOpened():
                    kind = "VP9 WebM" if local or sabr else "H.264 HLS"
                    raise RuntimeError(f"Could not open the {kind} pipeline. Check the input and GStreamer nvcodec plugin.")
                if preview:
                    cv2.namedWindow(window, cv2.WINDOW_NORMAL)
                count = 0
                while args.max_frames is None or count < args.max_frames:
                    ok, frame = capture.read()
                    if not ok:
                        if local and count > 0:
                            break
                        raise RuntimeError("GStreamer stopped delivering frames.")
                    if count == 0:
                        height, width = frame.shape[:2]
                        print(f"Decoded resolution: {width}x{height}", flush=True)
                    count += 1
                    if preview:
                        cv2.imshow(window, frame)
                        if cv2.waitKey(1) & 0xFF in (27, ord("q")):
                            break
                print(f"Decoded {count} frames")
            finally:
                capture.release()
                if preview:
                    cv2.destroyAllWindows()
    except (OSError, RuntimeError, subprocess.TimeoutExpired) as exc:
        parser.exit(1, f"Preview failed: {exc}\n")


if __name__ == "__main__":
    main()
