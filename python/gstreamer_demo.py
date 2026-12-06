"""Preview YouTube Live or a local VP9 WebM file with GStreamer and NVDEC."""

# Run from the repository root using the OpenCV venv.
# Default YouTube 4K OpenGL preview:
#   ~/.venvs/opencv-cuda/bin/python python/gstreamer_demo.py
# Full 4K and 640x360 thumbnail, with a 3-second startup buffer:
#   ~/.venvs/opencv-cuda/bin/python python/gstreamer_demo.py --thumbnail --buffer-time 3
# Enable full-resolution snapshots from either window:
#   ~/.venvs/opencv-cuda/bin/python python/gstreamer_demo.py --thumbnail --save-dir snapshots
# Focus a preview window and press S to save a PNG with the frame PTS (ns).
# Press Ctrl+C in the terminal to stop the OpenGL preview.
# OpenCV CPU preview (NVDEC still decodes on the GPU):
#   ~/.venvs/opencv-cuda/bin/python python/gstreamer_demo.py --cpu-preview
# Press Q or Esc in the OpenCV window to stop the CPU preview.

import argparse
from contextlib import ExitStack
import json
import math
from pathlib import Path
import subprocess
from time import sleep

from youtube_input import DEFAULT_URL, resolve_youtube, sabr_input


def read_gpu_buffers(pipeline: str, limit: int) -> None:
    """Pull CUDA samples without mapping pixel data into host memory."""
    try:
        import gi
        gi.require_version("Gst", "1.0")
        from gi.repository import Gst
    except ImportError as exc:
        raise RuntimeError("GPU buffer mode requires PyGObject. Try /usr/bin/python3.") from exc

    Gst.init(None)
    graph = Gst.parse_launch(
        pipeline + " ! appsink name=frames max-buffers=1 drop=false sync=false"
    )
    sink = graph.get_by_name("frames")
    bus = graph.get_bus()
    try:
        graph.set_state(Gst.State.PLAYING)
        for index in range(limit):
            sample = sink.emit("try-pull-sample", 20 * Gst.SECOND)
            if sample is None:
                error = bus.pop_filtered(Gst.MessageType.ERROR)
                if error is not None:
                    raise RuntimeError(error.parse_error()[0].message)
                raise RuntimeError(f"GStreamer delivered only {index} CUDA samples")
            caps = sample.get_caps()
            if not caps.get_features(0).contains("memory:CUDAMemory"):
                raise RuntimeError(f"Expected CUDA memory, got {caps.to_string()}")
            buffer = sample.get_buffer()
            if not buffer.n_memory() or not all(
                buffer.peek_memory(i).is_type("gst.cuda.memory")
                for i in range(buffer.n_memory())
            ):
                raise RuntimeError("Expected every frame memory block to be CUDA memory")
            if index == 0:
                print(f"GPU buffer: {caps.to_string()}", flush=True)
        print(f"Received {limit} CUDA frames")
    finally:
        graph.set_state(Gst.State.NULL)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("url", nargs="?", help="YouTube page or direct HLS URL")
    parser.add_argument("--file", type=Path, help="Play a local VP9 WebM file")
    parser.add_argument("--hls", action="store_true", help="Use YouTube H.264 HLS instead of 2160p SABR")
    parser.add_argument("--yt-dlp", default=str(Path.home() / "yt-dlp_linux"), help="Path to the experimental SABR executable")
    parser.add_argument("--direct", action="store_true", help="Use a direct H.264 HLS URL")
    parser.add_argument("--max-frames", type=int, help="Decode this many frames without opening a window")
    parser.add_argument("--gpu-buffer", action="store_true", help="Inspect CUDA samples without preview or CPU download")
    parser.add_argument("--cpu-preview", action="store_true", help="Use the OpenCV preview with CPU frames")
    parser.add_argument("--thumbnail", action="store_true", help="Also show a 640x360 GPU preview")
    parser.add_argument(
        "--buffer-time", type=float, metavar="SECONDS",
        help="SABR OpenGL startup buffering in seconds (default: 1, use 0 to disable)",
    )
    parser.add_argument("--save-dir", type=Path, help="Save the full frame on S in OpenGL preview")
    args = parser.parse_args()
    if args.buffer_time is not None and (
        not math.isfinite(args.buffer_time) or not 0 <= args.buffer_time <= 60
    ):
        parser.error("--buffer-time must be between 0 and 60 seconds")
    if args.gpu_buffer and args.cpu_preview:
        parser.error("--gpu-buffer and --cpu-preview cannot be combined")
    if args.file is not None and (args.url is not None or args.direct or args.hls):
        parser.error("--file cannot be combined with a URL, --direct or --hls")
    if args.file is not None and not args.file.is_file():
        parser.error(f"File not found: {args.file}")
    if args.max_frames is not None and args.max_frames < 1:
        parser.error("--max-frames must be positive")
    gl_preview = not (args.cpu_preview or args.gpu_buffer or args.max_frames is not None)
    sabr = not (args.file is not None or args.hls or args.direct)
    if args.buffer_time is not None and not (gl_preview and sabr):
        parser.error("--buffer-time requires SABR OpenGL preview")
    buffer_seconds = 1.0 if args.buffer_time is None else args.buffer_time
    if args.save_dir is not None and not gl_preview:
        parser.error("--save-dir requires OpenGL preview")
    if args.thumbnail and not gl_preview:
        parser.error("--thumbnail requires OpenGL preview")
    if not (args.gpu_buffer or gl_preview):
        import cv2
        if not cv2.videoio_registry.hasBackend(cv2.CAP_GSTREAMER):
            parser.exit(1, f"OpenCV at {cv2.__file__} lacks the GStreamer backend.\n")

    preview = args.max_frames is None
    local = args.file is not None
    window = "WebM | GStreamer NVDEC" if local else "YouTube Live | GStreamer NVDEC"
    try:
        with ExitStack() as resources:
            if sabr:
                fd = resources.enter_context(sabr_input(args.url or DEFAULT_URL, args.yt_dlp))
                if gl_preview and buffer_seconds:
                    # Let the downloader append to the WebM file before playback.
                    # Do not make the decoder wait for a minimum queue level midstream.
                    print(f"Buffering SABR for {buffer_seconds:g} s before playback", flush=True)
                    sleep(buffer_seconds)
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
            if gl_preview:
                # Split the fixed template before inserting the quoted path or URL.
                elements = [part.format(location=location) for part in input_pipeline.split()]
                print("GStreamer OpenGL preview. Press Ctrl+C to stop.", flush=True)
                fd_list = (fd,) if sabr else ()
                sink = ["glimagesink"]
                if sabr:
                    # SABR fragments can arrive late in bursts. Keep clock sync
                    # without treating late frames as disposable.
                    sink += ["qos=false", "max-lateness=-1"]
                gl_memory = "video/x-raw(memory:GLMemory)"
                output = sink
                if args.thumbnail:
                    output = [
                        "glcolorconvert", "!", f"{gl_memory},format=RGBA", "!",
                        "tee", "name=preview",
                        "preview.", "!", "queue", "!", *sink, "name=full",
                        "preview.", "!", "queue", "leaky=downstream", "max-size-buffers=1", "!",
                        "glcolorscale", "!", f"{gl_memory},width=640,height=360", "!",
                        *sink, "name=thumbnail",
                    ]
                if args.save_dir is None:
                    command = ["gst-launch-1.0", *elements, "!", gl_memory, "!", *output]
                else:
                    args.save_dir.mkdir(parents=True, exist_ok=True)
                    if not args.thumbnail:
                        output = [*output, "name=full"]
                    pipeline = " ".join([*elements, "!", gl_memory, "!", *output])
                    worker = Path(__file__).with_name("gstreamer_snapshot.py")
                    command = ["/usr/bin/python3", str(worker), json.dumps(pipeline), str(args.save_dir)]
                    print("Press S in a preview window to save the full frame.", flush=True)
                subprocess.run(command, pass_fds=fd_list, check=True)
                return
            cuda_pipeline = input_pipeline.format(location=location) + " ! video/x-raw(memory:CUDAMemory)"
            if args.gpu_buffer:
                read_gpu_buffers(cuda_pipeline, args.max_frames or 5)
                return
            pipeline = (
                cuda_pipeline
                + " ! cudadownload ! "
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
    except KeyboardInterrupt:
        return
    except (OSError, RuntimeError, subprocess.SubprocessError) as exc:
        parser.exit(1, f"Preview failed: {exc}\n")


if __name__ == "__main__":
    main()
