# OpenCV 4.14 CUDA + GStreamer + NVIDIA Optical Flow + NVCodec

Build OpenCV **4.14.0** and the matching `opencv_contrib` for an RTX 3090 on
Ubuntu 24.04 (x86_64), with CUDA, NVIDIA Optical Flow, NVDEC/NVENC, FFmpeg,
GStreamer, and Python bindings.

Choose **one** Python installation target:

| | A — System Python | B — Conda `vista` (currently broken) |
| --- | --- | --- |
| Python | `/usr/bin/python3` (3.12) | New Conda environment, Python 3.12 |
| NumPy | APT/system | Installed inside `vista` |
| OpenCV C++ install | `/usr/local` | `$CONDA_PREFIX` |
| OpenCV Python install | `/usr/local/lib/python3.12/dist-packages` | `$CONDA_PREFIX/lib/python3.12/site-packages` |
| VPI 4.1 | APT Python binding | Optional link to the system binding, with ABI testing |
| ROS 2 | Potentially sees new OpenCV via `/usr/local` | Unavailable while option B is broken |

**Conda option B is currently marked as broken; use option A.** The Conda
environment may conflict with the system APT libraries used by this build.
Do not run both builds in the same CMake build directory. `/usr/local` can
take precedence over APT OpenCV when ROS 2 uses system Python.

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
  python3-dev python3-numpy \
  libjpeg-dev libpng-dev libtiff-dev \
  libavcodec-dev libavformat-dev libavutil-dev libswscale-dev \
  libgtk-3-dev libtbb-dev \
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

Use **A — System Python** for now. **B — Conda `vista` is currently broken**
and is retained below for reference only; do not follow its setup or install
steps until the environment conflict is resolved.

### A. System Python 3.12

Deactivate Conda for this branch; use a fresh shell if necessary:

```bash
conda deactivate  # only if currently inside a Conda environment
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

### B. Conda `vista` — currently broken; reference only

The following commands are disabled because this path may conflict with system
libraries. Do not uncomment or run them until option B is fixed.

```bash
# Disabled: conda create -n vista -c conda-forge python=3.12 numpy ninja cmake pkg-config -y
# Disabled: conda activate vista
# Disabled: python -c 'import sys, numpy; print(sys.executable, numpy.__version__)'
```

Reference checks for an existing environment and OpenCV packages:

```bash
# Disabled: conda list | grep -i opencv || true
# Disabled: python -m pip list | grep -i opencv || true
```

```bash
# Disabled: export OPENCV_BUILD="$OPENCV_WORK/build-vista"
# Disabled: export OPENCV_INSTALL_PREFIX="$CONDA_PREFIX"
# Disabled: export OPENCV_PYTHON="$CONDA_PREFIX/bin/python"
# Disabled: export OPENCV_PYTHON_INCLUDE="$(python -c 'import sysconfig; print(sysconfig.get_path("include"))')"
# Disabled: export OPENCV_PYTHON_INSTALL="$CONDA_PREFIX/lib/python3.12/site-packages"
# Disabled: export OPENCV_NUMPY_INCLUDE="$(python -c 'import numpy; print(numpy.get_include())')"
```

These reference settings point CMake at **Conda Python and NumPy**, while the
GStreamer/GTK/FFmpeg development libraries are from Ubuntu APT. Mixing Conda
GLib or FFmpeg libraries with APT-provided GStreamer at runtime can cause
symbol/version conflicts.

**VPI is optional for the OpenCV build.** The following Conda integration
steps are disabled while option B is broken:

```bash
# Disabled: python -c 'import sys; assert sys.version_info[:2] == (3, 12)'
# Disabled: ls -l /usr/lib/python3/dist-packages/vpi.cpython-312-x86_64-linux-gnu.so
```

Reference only; do not create the symlink for option B until the environment
conflict is resolved:

```bash
# Disabled: test ! -e "$OPENCV_PYTHON_INSTALL/vpi.cpython-312-x86_64-linux-gnu.so" && \
#   ln -s /usr/lib/python3/dist-packages/vpi.cpython-312-x86_64-linux-gnu.so \
#     "$OPENCV_PYTHON_INSTALL/vpi.cpython-312-x86_64-linux-gnu.so"
# Disabled: python -c 'import vpi; print(vpi.__version__, vpi.__file__)'
```

A symlink is **not** a compatibility guarantee: VPI requires its installed
native runtime, and incompatibilities with Conda's libraries or NumPy remain
possible.

## 5. Configure the selected build

Run this section **after** choosing A, in the same terminal. Explicitly use
the system CMake to limit accidental Conda toolchain mixing:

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
  -D WITH_GTK=ON \
  -D WITH_QT=OFF \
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
- Python interpreter, include directory, NumPy include, and installation path
  match the selected target. If CMake picked system Python for the Conda build,
  use a **new** build directory after correcting detection.

```bash
grep -E 'CMAKE_INSTALL_PREFIX:|OPENCV_PYTHON3_INSTALL_PATH:|WITH_GSTREAMER:|WITH_CUDA:' \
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
print('GStreamer build info:')
print('\n'.join(x for x in cv2.getBuildInformation().splitlines()
                if 'GStreamer:' in x or 'NVIDIA CUDA:' in x))
PY
```

Inspect likely install destinations and any existing package **before**
installing. Source installation is not tracked by pip, Conda or APT:

```bash
ls -ld "$OPENCV_PYTHON_INSTALL"/cv2* 2>/dev/null || true
```

Use option A's install commands:

**A — System:**

```bash
sudo /usr/bin/cmake --install "$OPENCV_BUILD"
sudo ldconfig
```

**B — Conda `vista` (currently broken; do not run):**

```bash
# Disabled: the Conda installation path may conflict with system libraries.
# /usr/bin/cmake --install "$OPENCV_BUILD"
```

**Never use `sudo` for option B.** Preserve
`$OPENCV_BUILD/install_manifest.txt` to identify all files installed by this
source build. Do not run `apt remove python3-opencv`: ROS 2 may depend on it.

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
    result = cv2.cuda_GpuMat()
    flow_engine.convertToFloat(vectors, result)
    assert np.isfinite(result.download()).all()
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
"$OPENCV_PYTHON" -c 'import vpi; print(vpi.__version__, vpi.__file__)'
```

This import checks discovery only, not native-library or NumPy interoperability.
Run a small VPI image operation before relying on the combined stack.

## 8. PyCharm configuration

- **System installation:** set interpreter to `/usr/bin/python3`.
- **Conda installation (currently broken):** do not select `vista` for this
  OpenCV build.
- Inspect `cv2.__file__` inside PyCharm, not only in a separate shell.
- `AGENTS.md` should instruct coding agents **not** to install packages, change
  the Python interpreter, or reconfigure the system without approval.

## 9. Troubleshooting and reproducibility

- **Wrong Python selected:** inspect `sys.executable`, `cv2.__file__`, and the
  CMake summary. Use separate `build-system` / `build-vista` directories.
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
- **Conda + system GStreamer library conflicts:** inspect `ldd` on the `cv2`
  extension and library resolution. Do not globally inject arbitrary library
  directories through `LD_LIBRARY_PATH`.
- **ROS regression:** system `/usr/local` OpenCV may shadow APT OpenCV in Python
  and collide with ROS-linked native libraries. Prefer option B if isolation
  is important. Never delete ROS/OpenCV files without checking APT ownership.
- **No `libnvcuvid.so.1`:** check the driver; SDK headers/stubs do not substitute
  for runtime libraries.
- **Cleanup:** preserve the `install_manifest.txt` for the chosen build;
  inspect every path before removing anything. Conda/pip will not track files
  installed directly using CMake.

## References

- [OpenCV 4.14.0 release](https://github.com/opencv/opencv/releases/tag/4.14.0)
- [Matching opencv_contrib](https://github.com/opencv/opencv_contrib/releases/tag/4.14.0)
- [OpenCV Linux installation](https://docs.opencv.org/4.x/d7/d9f/tutorial_linux_install.html)
- [OpenCV configuration reference](https://docs.opencv.org/4.x/db/d05/tutorial_config_reference.html)
- [NVIDIA Video Codec SDK](https://developer.nvidia.com/video-codec-sdk)
- [GStreamer nvcodec plugins](https://gstreamer.freedesktop.org/documentation/nvcodec/)
- [GStreamer Linux installation](https://gstreamer.freedesktop.org/documentation/installing/on-linux.html)
