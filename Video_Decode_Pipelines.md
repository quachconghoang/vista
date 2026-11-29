# Giải mã YouTube Live 2160p bằng GStreamer và OpenCV NVDEC

Hai demo mặc định lấy format SABR **313** của luồng YouTube đang thử. Đây là
video VP9, WebM, 3840×2160 ở 30 FPS. Cả hai dùng bộ giải mã phần cứng **NVDEC**
của RTX 3090. Điểm khác nhau là nơi khung hình được tải về RAM và kiểu buffer
mà Python nhận.

## Cài yt-dlp hỗ trợ SABR

Hai demo mặc định tìm binary thử nghiệm ở `~/yt-dlp_linux`. Nếu bạn muốn dùng
bản cài bằng pip, cài nhánh SABR vào đúng `venv` OpenCV:

```bash
~/.venvs/opencv-cuda/bin/python -m pip install --force-reinstall \
  "yt-dlp[pin] @ git+https://github.com/coletdjnz/yt-dlp-dev@feat/youtube/sabr"
```

Lệnh cần Git và kết nối GitHub. Nó cài lại `yt-dlp` trong `venv` và có thể
thay đổi các dependency của gói. Nhánh thử nghiệm có thể thay đổi theo thời
gian. [Hướng dẫn cài đặt của nhánh SABR](https://github.com/yt-dlp/yt-dlp/pull/13515).

Sau đó chạy một trong hai demo với executable vừa cài:

```bash
~/.venvs/opencv-cuda/bin/python python/gstreamer_demo.py \
  --yt-dlp "$HOME/.venvs/opencv-cuda/bin/yt-dlp"

~/.venvs/opencv-cuda/bin/python python/nv_decode_demo.py \
  --yt-dlp "$HOME/.venvs/opencv-cuda/bin/yt-dlp"
```

`--yt-dlp` chọn chương trình tải SABR. Link live và format 2160p vẫn do demo
chọn. Thêm `--max-frames 5` nếu muốn kiểm tra mà không mở cửa sổ.

## Đầu vào SABR dùng chung

[youtube_input.py](python/youtube_input.py) gọi bản yt-dlp có hỗ trợ SABR đã chọn. Dữ liệu **WebM/VP9 còn nén** đi qua mạng, được ghi nối tiếp
vào file tạm và được `tail` chuyển qua pipe của hệ điều hành khi file đang tăng.
File tạm nằm trên filesystem, còn dữ liệu đi qua pipe nằm trong bộ đệm của hệ
điều hành ở phía CPU. File được dọn khi demo thoát bình thường và tăng theo
thời lượng phát. Các buffer ở đoạn này chứa **byte nén**, chưa phải ảnh pixel.

## Cách 1 — GStreamer qua OpenCV VideoCapture

[gstreamer_demo.py](python/gstreamer_demo.py) mở pipeline với
`cv2.CAP_GSTREAMER`.

| Bước | Dữ liệu | Vị trí |
| --- | --- | --- |
| `fdsrc → matroskademux → vp9parse` | WebM rồi các gói VP9 đã tách và phân tích | RAM phía CPU |
| `nvvp9dec` | NVDEC giải mã VP9 thành bề mặt ảnh YUV | Bộ nhớ GPU |
| `video/x-raw(memory:CUDAMemory)` | Khung hình đã giải mã trong GStreamer CUDA buffer | Bộ nhớ GPU |
| `cudadownload` | Tải khung hình YUV đã giải mã | **GPU → RAM** |
| `videoconvert → video/x-raw,format=BGR` | Chuyển YUV sang BGR | RAM, xử lý bằng CPU |
| `appsink → capture.read()` | Ảnh BGR dưới dạng NumPy array | RAM |
| `cv2.imshow()` | Nhận ảnh BGR để preview | Đầu vào từ RAM |

`cudadownload` đánh dấu ranh giới GPU → CPU. Khi Python nhận ảnh qua
`capture.read()`, bước tải xuống và chuyển màu đã diễn ra. Vì vậy
`--max-frames` vẫn tải các khung hình về RAM dù không mở cửa sổ.

## Cách 2 — OpenCV cudacodec

[nv_decode_demo.py](python/nv_decode_demo.py) đưa pipe vào
`cv2.cudacodec.createVideoReader("pipe:<fd>")`. FFmpeg đọc và tách các gói
video. OpenCV chuyển chúng cho NVDEC để giải mã.

| Bước | Dữ liệu | Vị trí |
| --- | --- | --- |
| FFmpeg đọc pipe và tách track | Byte WebM và các gói VP9 | RAM phía CPU |
| NVDEC | Bề mặt ảnh YUV đã giải mã | Bộ nhớ GPU |
| Chuyển màu bên trong `cudacodec` | YUV sang ảnh BGRA mặc định của bản OpenCV đang dùng | Bộ nhớ GPU, xử lý CUDA |
| `reader.nextFrame()` | Python nhận một `cv2.cuda_GpuMat` tham chiếu ảnh BGRA | Pixel trong bộ nhớ GPU |
| `frame.download()` | Tải ảnh BGRA thành NumPy array | **GPU → RAM** |
| `cv2.imshow()` | Nhận ảnh BGRA để preview | Đầu vào từ RAM |

Khi chạy `--max-frames`, code chỉ đọc kích thước của `GpuMat` và đếm frame.
Nhánh này bỏ qua `frame.download()`, nên không tải ảnh pixel về RAM chỉ để
kiểm tra. Nếu bước tiếp theo xử lý bằng CUDA, nó có thể nhận `GpuMat` trước
lúc download.

## Ý nghĩa với xử lý ảnh 4K

- **Xử lý trên CPU bằng NumPy/OpenCV:** cả hai đường đều cung cấp ảnh ở RAM.
  GStreamer trả BGR, còn `cudacodec` mặc định trả BGRA sau khi download.
- **Xử lý tiếp trên GPU:** `cudacodec` đã trả `GpuMat` ngay ở API Python.
  Pipeline GStreamer hiện tại cần thay cách nhận buffer nếu muốn giữ
  `CUDAMemory` đến bước xử lý kế tiếp.
- **Preview:** cả hai demo đưa ảnh từ RAM vào `imshow`. Bảng mô tả các lần
  tải pixel về RAM thể hiện trong pipeline. Các bản sao nội bộ của decoder,
  OpenCV hoặc hệ thống cửa sổ chưa được đo.

Ở 3840×2160, một ảnh BGR 8-bit đóng gói chiếm khoảng **23,7 MiB** và BGRA
khoảng **31,6 MiB**, chưa tính stride hoặc padding. Đây là kích thước ảnh,
không phải kết quả đo băng thông. GStreamer tải ảnh YUV trước khi chuyển
sang BGR, nên kích thước mảng BGR không đại diện cho lượng dữ liệu GPU → CPU.

## Kiểm tra giải mã

Chạy từ thư mục gốc của repository:

```bash
~/.venvs/opencv-cuda/bin/python python/gstreamer_demo.py --max-frames 5
~/.venvs/opencv-cuda/bin/python python/nv_decode_demo.py --max-frames 5
```

Cả hai lệnh đã giải mã được 5 frame **3840×2160** từ luồng live trên RTX 3090.
Kết quả xác nhận đường giải mã hoạt động trong lần kiểm tra. Tốc độ, độ trễ
và mức sử dụng bộ nhớ chưa được benchmark.
