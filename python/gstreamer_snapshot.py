"""GStreamer OpenGL preview with on-demand PNG capture."""

import json
from pathlib import Path
import sys

import cv2
import gi
import numpy as np

gi.require_version("Gst", "1.0")
gi.require_version("GstVideo", "1.0")
from gi.repository import Gst, GstVideo


def save_sample(sample, directory: Path) -> Path:
    buffer = sample.get_buffer()
    pts = buffer.pts
    if pts == Gst.CLOCK_TIME_NONE:
        raise ValueError("The video frame has no presentation timestamp")
    info = GstVideo.VideoInfo.new_from_caps(sample.get_caps())
    if info.finfo.name != "RGBA":
        raise ValueError(f"Expected RGBA at the display sink, got {info.finfo.name}")
    meta = GstVideo.buffer_get_video_meta(buffer)
    stride = meta.stride[0] if meta else info.stride[0]
    offset = meta.offset[0] if meta else info.offset[0]
    ok, mapping = buffer.map(Gst.MapFlags.READ)
    if not ok:
        raise RuntimeError("Could not download the selected frame")
    try:
        rgba = np.ndarray(
            (info.height, info.width, 4), dtype=np.uint8, buffer=mapping.data,
            offset=offset, strides=(stride, 4, 1),
        )
        image = cv2.cvtColor(rgba, cv2.COLOR_RGBA2BGRA)
    finally:
        buffer.unmap(mapping)

    path = directory / f"frame-pts-{pts}-{info.width}x{info.height}.png"
    ok, encoded = cv2.imencode(".png", image)
    if not ok:
        raise OSError(f"Could not encode {path}")
    with path.open("xb") as output:
        output.write(encoded.tobytes())
    return path


def run(pipeline: str, directory: Path) -> None:
    Gst.init(None)
    graph = Gst.parse_launch(pipeline)
    bus = graph.get_bus()
    request = Gst.Structure.new_empty("save-frame")
    # Always save the full-resolution image, even when S is pressed on the thumbnail.
    full = graph.get_by_name("full")
    full_sink = full.get_property("sink")

    def on_navigation(_pad, probe):
        event = probe.get_event()
        if event.type == Gst.EventType.NAVIGATION:
            if GstVideo.Navigation.event_get_type(event) == GstVideo.NavigationEventType.KEY_PRESS:
                ok, key = GstVideo.Navigation.event_parse_key_event(event)
                if ok and key.lower() == "s":
                    bus.post(Gst.Message.new_application(graph, request.copy()))
                    return Gst.PadProbeReturn.DROP
        return Gst.PadProbeReturn.OK

    for name in ("full", "thumbnail"):
        sink = graph.get_by_name(name)
        if sink is not None:
            sink.get_static_pad("sink").add_probe(Gst.PadProbeType.EVENT_UPSTREAM, on_navigation)

    try:
        graph.set_state(Gst.State.PLAYING)
        while True:
            message = bus.timed_pop_filtered(
                100 * Gst.MSECOND,
                Gst.MessageType.APPLICATION | Gst.MessageType.ERROR | Gst.MessageType.EOS,
            )
            if message is None:
                continue
            if message.type == Gst.MessageType.EOS:
                break
            if message.type == Gst.MessageType.ERROR:
                raise RuntimeError(message.parse_error()[0].message)
            sample = full_sink.get_property("last-sample")
            if sample is not None:
                try:
                    print(f"Saved {save_sample(sample, directory)}", flush=True)
                except (ValueError, RuntimeError, OSError, cv2.error) as exc:
                    print(f"Snapshot failed: {exc}", file=sys.stderr)
    finally:
        graph.set_state(Gst.State.NULL)


if __name__ == "__main__":
    try:
        run(json.loads(sys.argv[1]), Path(sys.argv[2]))
    except KeyboardInterrupt:
        pass
    except Exception as exc:
        sys.exit(f"OpenGL snapshot preview failed: {exc}")
