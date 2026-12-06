# OpenCV 4.14 CUDA + GStreamer + NVIDIA Optical Flow + NVCodec

Build OpenCV **4.14.0** and the matching `opencv_contrib` for an RTX 3090 on
Ubuntu 24.04 (x86_64), with CUDA, NVIDIA Optical Flow, NVDEC/NVENC, FFmpeg,
GStreamer, and Python bindings.

Choose **one** Python installation target:

| | A — System Python | B — Python `venv` + pip |
| --- | --- | --- |
| Python | `/usr/bin/python3` (3.12) | Virtual environment created from `/usr/bin/python3` |
| NumPy | APT/system | Installed in the virtual environment with pip |
| OpenCV C++ install | `/usr/local` | `$OPENCV_VENV` |
| OpenCV Python install | `/usr/local/lib/python3.12/dist-packages` | `$OPENCV_VENV/lib/python3.12/site-packages` |
| VPI 4.1 | APT Python binding | Keep on system Python unless a compatible venv binding is installed |
| ROS 2 | May see new OpenCV via `/usr/local` | Python packages are isolated; native dependencies remain system libraries |

Try **A — System Python** first. Use **B** when Python-package isolation is
needed. A `venv` isolates Python packages, not system native libraries such
as GStreamer, GTK, and FFmpeg. Use separate build directories and do not mix
the two OpenCV builds.

## Existing host configuration to verify

The source guide reported Ubuntu 24.04.5, RTX 3090 (SM 8.6), system Python
3.12.3, VPI 4.1.4, APT OpenCV 4.6.0, GCC 13, CMake 3.28.3, and CUDA at
`/usr/local/cuda-13.2`. These values are **observations from a previous
session, not fresh verification**. OpenCV 4.14 / CUDA 13.2 has not been
build-tested here.

```bash
nvidia-smi
/usr/bin/python3 --version
/usr/local/cuda-13.2/bin/nvcc --version
/usr/bin/gcc-13 --version
ldconfig -p | grep -E 'libcuda.so|libnvidia-opticalflow.so.1|libnvcuvid.so.1|libnvidia-encode.so.1'
```

The NVIDIA driver must provide the real runtime libraries. SDK **stub**
libraries are for linking, not runtime. `nvidia-smi` must work for GPU tests.
Never add SDK stubs to `LD_LIBRARY_PATH`.

## 1. Common host dependencies

These commands change Ubuntu packages **only if you choose to execute them**:

```bash
sudo apt update
sudo apt install --no-install-recommends \
  build-essential gcc-13 g++-13 cmake ninja-build pkg-config git ca-certificates \
  python3-dev python3-numpy python3-venv \
  libjpeg-dev libpng-dev libtiff-dev \
  libavcodec-dev libavformat-dev libavutil-dev libswscale-dev \
  qtbase5-dev libqt5opengl5-dev libgl-dev libglu1-mesa-dev libtbb-dev \
  libgstreamer1.0-dev libgstreamer-plugins-base1.0-dev \
  gstreamer1.0-tools gstreamer1.0-plugins-base \
  gstreamer1.0-plugins-good gstreamer1.0-plugins-bad
```

Check that development libraries are discoverable:

```bash
pkg-config --modversion gstreamer-1.0 gstreamer-app-1.0 gstreamer-video-1.0
gst-inspect-1.0 nvh264dec
gst-inspect-1.0 nvh265dec
```

If the NVIDIA decoder elements are missing, investigate the installed
GStreamer `nvcodec` plugin and driver. Enabling GStreamer in OpenCV alone will
not install these elements. `WITH_FFMPEG=ON` and `WITH_GSTREAMER=ON` may coexist.

## 2. Get matching OpenCV sources

Keep the shell variables below in the terminal used for configuration:

```bash
export OPENCV_VERSION=4.14.0
export OPENCV_WORK="$HOME/GitHub/opencv-cuda-${OPENCV_VERSION}"
export OPENCV_CUDA_ROOT=/usr/local/cuda-13.2
mkdir -p "$OPENCV_WORK"
```

Clone only if the destinations do **not** already exist; do not overwrite a
working checkout:

```bash
git clone --branch "$OPENCV_VERSION" --depth 1 \
  https://github.com/opencv/opencv.git "$OPENCV_WORK/opencv"
git clone --branch "$OPENCV_VERSION" --depth 1 \
  https://github.com/opencv/opencv_contrib.git "$OPENCV_WORK/opencv_contrib"
git -C "$OPENCV_WORK/opencv" rev-parse HEAD
git -C "$OPENCV_WORK/opencv_contrib" rev-parse HEAD
```

The two repositories must use the **same OpenCV version**. The `cudaoptflow`
configuration may download NVIDIA Optical Flow headers; allow this network
access only after reviewing the source/build process.

## 3. NVIDIA Video Codec SDK

Download and extract the [official NVIDIA Video Codec SDK](https://developer.nvidia.com/video-codec-sdk).
Choose a version supported by the host driver. Example path from the source
guide (change to the actual download):

```bash
export OPENCV_VIDEO_SDK="$HOME/GitHub/Video_Codec_SDK_12.2.72"
ls "$OPENCV_VIDEO_SDK/Interface/"{nvcuvid.h,cuviddec.h,nvEncodeAPI.h}
ldconfig -p | grep -E 'libnvcuvid.so.1|libnvidia-encode.so.1'
```

Check whether the selected CUDA Toolkit already has codec headers:

```bash
ls -l "$OPENCV_CUDA_ROOT/include/"{nvcuvid.h,cuviddec.h,nvEncodeAPI.h}
```

If missing, review existing headers and SDK version **before** copying files
into the toolkit. The following explicit operation modifies the system CUDA
installation; it is shared by both build options:

```bash
sudo install -m 0644 \
  "$OPENCV_VIDEO_SDK/Interface/nvcuvid.h" \
  "$OPENCV_VIDEO_SDK/Interface/cuviddec.h" \
  "$OPENCV_VIDEO_SDK/Interface/nvEncodeAPI.h" \
  "$OPENCV_CUDA_ROOT/include/"
```

Do not copy SDK stub libraries into runtime library directories. `cudacodec`
and `cudaoptflow` are separate features. Their Python wrapper existence does
not prove the hardware feature initializes successfully.

## 4. Choose the Python target

Try **A — System Python** first. Choose **B — Python `venv` + pip** if a
separate Python package environment is needed.

### A. System Python 3.12

Use a fresh shell or ensure no other Python virtual environment is active:

```bash
export OPENCV_BUILD="$OPENCV_WORK/build-system"
export OPENCV_INSTALL_PREFIX=/usr/local
export OPENCV_PYTHON=/usr/bin/python3
export OPENCV_PYTHON_INCLUDE=/usr/include/python3.12
export OPENCV_PYTHON_INSTALL=/usr/local/lib/python3.12/dist-packages
export OPENCV_NUMPY_INCLUDE="$(/usr/bin/python3 -c 'import numpy; print(numpy.get_include())')"
```

This retains APT OpenCV in `/usr/lib/python3/dist-packages`, but **may shadow
it for ROS 2 Python processes** because `/usr/local` often has higher import
priority. Inspect ROS dependencies and the install manifest before choosing A.

### B. Python `venv` + pip

Create a dedicated virtual environment using system Python. Choose a new path
if this environment already exists; do not overwrite an environment containing
work you need to keep:

```bash
export OPENCV_VENV="$HOME/.venvs/opencv-cuda"
mkdir -p "$HOME/.venvs"
/usr/bin/python3 -m venv "$OPENCV_VENV"
source "$OPENCV_VENV/bin/activate"
python -m pip install numpy
python -c 'import sys, numpy; print(sys.executable, numpy.__version__)'
```

Do not install an OpenCV wheel into this environment; the OpenCV Python module
will be installed from the source build below. Check for an existing OpenCV
package first:

```bash
python -m pip list | grep -i opencv || true
```

Set the target paths while the virtual environment is active:

```bash
export OPENCV_BUILD="$OPENCV_WORK/build-venv"
export OPENCV_INSTALL_PREFIX="$OPENCV_VENV"
export OPENCV_PYTHON="$OPENCV_VENV/bin/python"
export OPENCV_PYTHON_INCLUDE="$(python -c 'import sysconfig; print(sysconfig.get_path("include"))')"
export OPENCV_PYTHON_INSTALL="$(python -c 'import sysconfig; print(sysconfig.get_path("platlib"))')"
export OPENCV_NUMPY_INCLUDE="$(python -c 'import numpy; print(numpy.get_include())')"
```

The venv isolates Python packages, but uses the system Python headers and
Ubuntu APT development libraries. Native libraries remain shared with the
system. VPI is optional; keep its APT binding on system Python unless a
compatible binding is installed and tested inside the venv. Do not symlink
the system VPI extension into the venv.

## 5. Configure the selected build

Run this section **after** choosing A or B, in the same terminal. Use the
system CMake and compilers; the selected Python target is provided separately:

```bash
set -o pipefail
/usr/bin/cmake -S "$OPENCV_WORK/opencv" -B "$OPENCV_BUILD" -G Ninja \
  -D CMAKE_BUILD_TYPE=Release \
  -D CMAKE_INSTALL_PREFIX="$OPENCV_INSTALL_PREFIX" \
  -D CMAKE_C_COMPILER=/usr/bin/gcc-13 \
  -D CMAKE_CXX_COMPILER=/usr/bin/g++-13 \
  -D CUDA_HOST_COMPILER=/usr/bin/gcc-13 \
  -D CUDA_TOOLKIT_ROOT_DIR="$OPENCV_CUDA_ROOT" \
  -D CUDA_NVCC_EXECUTABLE="$OPENCV_CUDA_ROOT/bin/nvcc" \
  -D WITH_CUDA=ON \
  -D CUDA_ARCH_BIN=8.6 \
  -D CUDA_ARCH_PTX= \
  -D WITH_CUBLAS=ON \
  -D WITH_CUDNN=OFF \
  -D OPENCV_DNN_CUDA=OFF \
  -D ENABLE_FAST_MATH=OFF \
  -D CUDA_FAST_MATH=OFF \
  -D OPENCV_EXTRA_MODULES_PATH="$OPENCV_WORK/opencv_contrib/modules" \
  -D BUILD_LIST=core,imgproc,imgcodecs,highgui,video,videoio,features2d,calib3d,optflow,cudev,cudaarithm,cudaimgproc,cudawarping,cudaoptflow,cudacodec,python3 \
  -D BUILD_opencv_cudacodec=ON \
  -D WITH_NVCUVID=ON \
  -D WITH_NVCUVENC=ON \
  -D BUILD_opencv_python2=OFF \
  -D BUILD_opencv_python3=ON \
  -D PYTHON3_EXECUTABLE="$OPENCV_PYTHON" \
  -D PYTHON3_INCLUDE_DIR="$OPENCV_PYTHON_INCLUDE" \
  -D PYTHON3_NUMPY_INCLUDE_DIRS="$OPENCV_NUMPY_INCLUDE" \
  -D OPENCV_PYTHON3_INSTALL_PATH="$OPENCV_PYTHON_INSTALL" \
  -D WITH_GTK=OFF \
  -D WITH_QT=5 \
  -D WITH_OPENGL=ON \
  -D WITH_FFMPEG=ON \
  -D WITH_GSTREAMER=ON \
  -D WITH_TBB=ON \
  -D OPENCV_GENERATE_PKGCONFIG=ON \
  -D BUILD_TESTS=OFF \
  -D BUILD_PERF_TESTS=OFF \
  -D BUILD_EXAMPLES=OFF \
  -D BUILD_opencv_apps=OFF \
  2>&1 | tee "$OPENCV_BUILD.configure.log"
```

Do **not** proceed merely because CMake exited successfully. Check the summary:

- `NVIDIA CUDA: YES`, correct CUDA toolkit and SM 86.
- CUDA optical flow and `cudacodec` enabled, with codec headers/libraries found.
- `Video I/O: FFMPEG: YES` and **`GStreamer: YES`**.
- HighGUI uses Qt 5, with `QT OpenGL support: YES` and `OpenGL support: YES`.
  Qt is selected because the GTK UI backend in this OpenCV source calls
  `getMat()` in its `imshow` implementation, which cannot consume a CUDA
  `GpuMat` directly.
- Python interpreter, include directory, NumPy include, and installation path
  match the selected target. If any Python path is incorrect, correct it and
  configure again using that target's separate build directory.

```bash
grep -E 'CMAKE_INSTALL_PREFIX:|OPENCV_PYTHON3_INSTALL_PATH:|WITH_GSTREAMER:|WITH_CUDA:|WITH_OPENGL:|WITH_QT:' \
  "$OPENCV_BUILD/CMakeCache.txt"
```

When a codec library is not detected, inspect `ldconfig -p` and check actual
driver files. Do not point runtime paths at SDK stubs.

## 6. Build, inspect, and install

```bash
/usr/bin/cmake --build "$OPENCV_BUILD" --parallel 4 \
  2>&1 | tee "$OPENCV_BUILD.build.log"
```

Try the Python loader **before** installing; if it imports another OpenCV,
stop and correct the Python path:

```bash
PYTHONPATH="$OPENCV_BUILD/python_loader" "$OPENCV_PYTHON" - <<'PY'
import cv2
print('OpenCV:', cv2.__version__, cv2.__file__)
print('Video and GUI build info:')
print('\n'.join(x for x in cv2.getBuildInformation().splitlines()
                if any(k in x for k in ('GStreamer:', 'NVIDIA CUDA:', 'GUI:', 'OpenGL support:'))))
PY
```

Inspect likely install destinations and any existing package **before**
installing. Files installed directly by CMake are not tracked by pip or APT:

```bash
ls -ld "$OPENCV_PYTHON_INSTALL"/cv2* 2>/dev/null || true
```

Choose the install command matching the selected target:

**A — System:**

```bash
sudo /usr/bin/cmake --install "$OPENCV_BUILD"
sudo ldconfig
```

**B — Python `venv` + pip:**

```bash
/usr/bin/cmake --install "$OPENCV_BUILD"
```

For B, keep the virtual environment activated and **never use `sudo`**.
Preserve `$OPENCV_BUILD/install_manifest.txt` to identify all files installed
by this source build. Do not run `apt remove python3-opencv`: ROS 2 may depend
on it.

## 7. Verify selected Python, GPU, and video I/O

For A, use `/usr/bin/python3`. The `$OPENCV_PYTHON` variable defined above
points at that interpreter:

```bash
"$OPENCV_PYTHON" - <<'PY'
import sys
import cv2
import numpy as np
print('Python:', sys.executable)
print('NumPy:', np.__version__)
print('OpenCV:', cv2.__version__, cv2.__file__)
print('GStreamer backend:', cv2.videoio_registry.hasBackend(cv2.CAP_GSTREAMER))
print('CUDA devices:', cv2.cuda.getCudaEnabledDeviceCount())
assert cv2.__version__.startswith('4.14.')
assert cv2.videoio_registry.hasBackend(cv2.CAP_GSTREAMER)
assert cv2.cuda.getCudaEnabledDeviceCount() > 0
array = np.arange(256 * 256, dtype=np.uint8).reshape(256, 256)
gpu = cv2.cuda_GpuMat()
gpu.upload(array)
assert np.array_equal(gpu.download(), array)
print('CUDA upload/download OK')
PY
```

### HighGUI OpenGL and CUDA interop smoke test

For an existing build, install the Qt/OpenGL development packages listed in
step 1, then rerun the full configure command in step 5 for the same Python
target. Check the Qt and OpenGL summary before rebuilding and reinstalling
with step 6.

Run this test from the graphical desktop on the RTX 3090 host. It uploads
one synthetic image to CUDA and passes the resulting `GpuMat` directly to a
HighGUI OpenGL window.

```bash
"$OPENCV_PYTHON" - <<'PYCODE'
import cv2
import numpy as np

print(cv2.__version__, cv2.__file__, cv2.currentUIFramework())
assert cv2.cuda.getCudaEnabledDeviceCount() > 0
image = np.full((360, 640, 4), (40, 170, 230, 255), dtype=np.uint8)
frame = cv2.cuda_GpuMat()
frame.upload(image)
window = 'CUDA OpenGL smoke test'
cv2.namedWindow(window, cv2.WINDOW_NORMAL | cv2.WINDOW_OPENGL)
try:
    assert cv2.getWindowProperty(window, cv2.WND_PROP_OPENGL) == 1
    cv2.imshow(window, frame)
    cv2.waitKey(1500)
finally:
    cv2.destroyWindow(window)
PYCODE
```

A visible colored window confirms this preview path on the desktop being
tested. The regular GStreamer OpenCV preview still downloads its frame before
`capture.read()`. This interop test applies to frames already available as a
`GpuMat`, such as those returned by `cudacodec.nextFrame()`.

### NVIDIA Optical Flow smoke test

```bash
"$OPENCV_PYTHON" - <<'PY'
import cv2
import numpy as np
flow_engine = cv2.cuda_NvidiaOpticalFlow_2_0.create((640, 480))
try:
    img = np.random.default_rng(0).integers(0, 256, (480, 640), dtype=np.uint8)
    a, b = cv2.cuda_GpuMat(), cv2.cuda_GpuMat()
    a.upload(img)
    b.upload(np.roll(img, 2, axis=1))
    vectors, _ = flow_engine.calc(a, b, None)
    # calc(..., None) returns a CPU array of signed S10.5 vectors.
    assert isinstance(vectors, np.ndarray), type(vectors)
    assert vectors.dtype == np.int16 and vectors.ndim == 3 and vectors.shape[2] == 2
    flow = vectors.astype(np.float32) / 32.0
    assert flow.size and np.isfinite(flow).all()
    print('NVIDIA Optical Flow OK')
finally:
    flow_engine.collectGarbage()
PY
```

### Decode one H.264 frame using OpenCV `cudacodec`

Replace the input path with a local H.264 file:

```bash
export TEST_VIDEO=/absolute/path/to/video.mp4
"$OPENCV_PYTHON" - <<'PY'
import os
import cv2
assert hasattr(cv2, 'cudacodec')
reader = cv2.cudacodec.createVideoReader(os.environ['TEST_VIDEO'])
ok, frame = reader.nextFrame()
assert ok
print('Decoded GPU frame:', frame.size(), frame.type())
PY
```

Validate encoding separately; this test proves neither NVENC operation nor
real-time streaming. CUDA hardware decode does not imply that `VideoCapture`
automatically returns a `GpuMat`.

### GStreamer plugin + OpenCV backend test

For H.264 on the RTX desktop, test the GPU decoder independently:

```bash
gst-launch-1.0 -e filesrc location="$TEST_VIDEO" ! \
  qtdemux ! h264parse ! nvh264dec ! \
  'video/x-raw(memory:CUDAMemory)' ! fakesink sync=false
```

OpenCV `VideoCapture(..., CAP_GSTREAMER)` accepts a pipeline ending in an
`appsink` that provides CPU-accessible raw frames; for example a version with
`cudadownload ! videoconvert ! video/x-raw,format=BGR ! appsink`. This
**downloads frames to CPU**. For genuine CUDA buffer access, use GStreamer
`appsink` APIs directly and manage buffer ownership, formats, and CUDA contexts.

### Verify VPI separately

```bash
/usr/bin/python3 -c 'import vpi; print(vpi.__version__, vpi.__file__)'
```

This import checks discovery only, not native-library or NumPy interoperability.
The venv does not automatically include the system VPI binding. Run a small
VPI image operation with system Python before relying on that stack.

## 8. PyCharm configuration

- **System installation:** set interpreter to `/usr/bin/python3`.
- **Virtual environment:** set interpreter to
  `$HOME/.venvs/opencv-cuda/bin/python` (or the path used for
  `$OPENCV_VENV`).
- Inspect `cv2.__file__` inside PyCharm, not only in a separate shell.
- `AGENTS.md` should instruct coding agents **not** to install packages, change
  the Python interpreter, or reconfigure the system without approval.

## 9. Troubleshooting and reproducibility

- **Wrong Python selected:** inspect `sys.executable`, `cv2.__file__`, and the
  CMake summary. Use separate `build-system` / `build-venv` directories.
- **`GStreamer: NO`:** inspect APT `-dev` packages and `pkg-config` results.
  GStreamer installed in the OS does not automatically enable the OpenCV backend.
- **Missing `nvh264dec`:** debug GStreamer `nvcodec` and NVIDIA driver; rebuilding
  OpenCV will not create the NVIDIA decoder plugin.
- **CUDA 12 selected rather than 13.2:** inspect CMake cache and explicit nvcc
  path. Changing compiler/toolkit warrants a new build directory.
- **CUDA 13.2 compilation failure:** compatibility with this OpenCV version is
  not guaranteed; investigate a supported toolkit/compiler combination rather
  than silently changing the system CUDA symlink.
- **NumPy ABI errors:** confirm the exact NumPy version and headers used in
  the selected Python target. Test VPI independently after changing NumPy.
- **Native library conflicts:** a venv does not isolate system GStreamer,
  GTK, or FFmpeg libraries. Inspect `ldd` on the `cv2` extension and library
  resolution. Do not globally inject arbitrary library directories through
  `LD_LIBRARY_PATH`.
- **ROS regression:** system `/usr/local` OpenCV may shadow APT OpenCV in Python
  and collide with ROS-linked native libraries. Option B isolates Python
  packages and installs OpenCV into its own prefix, but still uses system
  native libraries. Never delete ROS/OpenCV files without checking APT ownership.
- **No `libnvcuvid.so.1`:** check the driver; SDK headers/stubs do not substitute
  for runtime libraries.
- **Cleanup:** preserve the `install_manifest.txt` for the chosen build;
  inspect every path before removing anything. pip and APT will not track
  files installed directly using CMake.

## References

- [OpenCV 4.14.0 release](https://github.com/opencv/opencv/releases/tag/4.14.0)
- [Matching opencv_contrib](https://github.com/opencv/opencv_contrib/releases/tag/4.14.0)
- [OpenCV Linux installation](https://docs.opencv.org/4.x/d7/d9f/tutorial_linux_install.html)
- [OpenCV configuration reference](https://docs.opencv.org/4.x/db/d05/tutorial_config_reference.html)
- [NVIDIA Video Codec SDK](https://developer.nvidia.com/video-codec-sdk)
- [GStreamer nvcodec plugins](https://gstreamer.freedesktop.org/documentation/nvcodec/)
- [GStreamer Linux installation](https://gstreamer.freedesktop.org/documentation/installing/on-linux.html)
