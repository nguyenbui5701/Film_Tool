# Phim có sub Trung: chạy từ video đến CapCut

Hướng dẫn tổng hợp mới, gồm lọc kiểu phụ đề, gộp câu thủ công và chạy lại khi lỗi:
[PIPELINE_FILM_HUONG_DAN.md](PIPELINE_FILM_HUONG_DAN.md).

Các công cụ nằm riêng trong `D:\Vibecode\FilmDubLab`. Không đổi pipeline meme.
File chạy chung: `run_film_workflow.cmd`. Cấu hình: `film_workflow.json`.
Không có lệnh chạy tất cả bỏ qua duyệt: ChatGPT, kiểm tra sub và nghe thử cần
dừng giữa các chặng. Mỗi chặng tự dừng nếu có lỗi, không chạy tiếp bước sau.

## 0. Cấu hình một video

Mở `film_workflow.json`. Bản ban đầu đã trỏ tới job hiện tại `film_new_ocr`.
Với video mới, sửa:

- `video`: đường dẫn video gốc, dùng dấu `/` trong JSON hoặc `\\` nếu dùng `\`.
- `source_job`: tên job mới để lấy audio, ví dụ `film02_source`.
- `ocr_job`: tên job OCR mới, ví dụ `film02_ocr`; không trùng source_job.
- `chinese_roi`: `[x,y,width,height]` vùng chỉ có sub Trung, tọa độ chẵn.
  ROI `[160,868,1600,90]` chỉ đã kiểm tra cho video cũ 1920x1080, không áp
  dụng máy móc cho video mới. Không đưa hàng Nhật hoặc bảng tên vào crop.
- `asr_reference`: mặc định `false`, bỏ ASR để tiết kiệm thời gian. Đặt `true`
  nếu muốn có ASR đối chiếu và báo phần lời nói chưa có sub Trung.
  `asr_language` chọn `auto`, `zh` hoặc `ko` theo audio, không theo phụ đề.
  Nếu bỏ ASR thì báo cáo không thể xác định mọi lời nói bị thiếu subtitle.
- `render_name`: ví dụ `review_v1`; đổi thành `review_v2` khi phối lại.
- `max_tempo`: mặc định cấu hình này `1.6`, là trần, không phải tốc độ cố định.
- `package_file`: ví dụ `capcut-input.review_v1.json`; dùng tên mới khi đổi render.
- `template_project`: template phim `ai_film_template` trên máy của bạn.
- `project_name`: tên CapCut mới, không ghi đè project đã có.
- `subtitle_placement`: `template` giữ vị trí sub mẫu; `ocr` đặt tâm theo bbox
  Trung. Cả hai giữ font/size/màu/native background của template, không thêm ô đen.
- `crop_storage` (tùy chọn): `compact` mặc định, vẫn FFV1 lossless, nén chặt
  hơn mà không giảm FPS, độ phân giải hoặc chất lượng ảnh. `legacy` dùng
  cấu hình nén cũ.
- `keep_crop_video` (tùy chọn): mặc định `false`. Sau khi OCR full và tạo job
  thành công, tự xóa video crop trung gian; các JSON và video gốc giữ nguyên.
  Đặt `true` nếu muốn giữ crop để debug. Probe/lần chạy lỗi luôn giữ crop.
  Vẫn cần dung lượng tạm trong lúc OCR; không tự dọn thư mục cũ hoặc đang chạy.

Tên request/translation mặc định giữ nguyên vì mỗi job có thư mục riêng.
Có thể dùng cấu hình riêng: thêm `--config "D:\Vibecode\FilmDubLab\film02.json"`
vào MỌI lệnh dưới đây. `--dry-run` chỉ in lệnh, không xử lý hay ghi dữ liệu.

## 1. Khởi tạo và probe

### Tự đề xuất vùng sub (không cần đo pixel)

Mẫu cấu hình: `film_workflow.auto.example.json`. Sửa video/job/project cho
video mới, giữ `"chinese_roi": "auto"`, rồi chạy:

```powershell
.\run_film_workflow.cmd prepare --config .\film_workflow.auto.example.json
```

Chế độ auto lấy 48 frame rải đều TOÀN video (không chỉ 45 giây đầu), OCR và
gom các hàng có vị trí Y/kích thước tương đối ổn định, nội dung thay đổi.
Mở `jobs/<source_job>/subtitle-lanes.html`, xem khung xanh trên các ảnh.
`subtitle-lanes.json` có candidate, ví dụ câu và ROI. Chỉ khi đủ evidence mới
có `recommended_id`; dù vậy vẫn cần người dùng xem. Nếu nhiều hàng cạnh tranh,
chọn `"subtitle_lane": "lane_002"` trong cấu hình; không chọn bừa hàng đầu.
Sub hai dòng hoặc thay vị trí cần ROI manual bao đủ chữ hoặc kiểm tra riêng.
Không coi Unicode là bằng chứng xác định tiếng Trung vì Kanji Nhật trùng Han.

Sau khi xác nhận đúng vùng, chạy `ocr --roi-reviewed` với CÙNG `--config`.
Report được gắn source hash; không tái sử dụng ROI của video khác. Cấu hình
pixel cũ vẫn hoạt động và không bị auto thay đổi.

### Chữ ngoài vùng thoại (nhánh thử nghiệm, chưa ghép CapCut)

```powershell
.\run_film_workflow.cmd screen-text --roi-reviewed --config .\film_workflow.auto.example.json
```

Lệnh này chạy OCR full-frame có tracking/keyframe, tốn thêm một lượt quét.
Kết quả trong `jobs/<source_job>/screen-text-*/full.timeline.json` và
`screen-text.candidates.json`. Chữ ngoài vùng thoại được giữ bbox/keyframe
riêng, không thêm vào dialogue hay TTS. Chữ đi xuyên vùng thoại được liệt kê
để duyệt, không bị xóa khỏi raw. Watermark/biển tên cần chọn phạm vi dịch.
Đây mới là thu thập ứng viên: CHƯA tự dịch hoặc đưa các text này vào builder
phim; cần nghiệm thu phân loại trước khi nối nhánh dịch/text CapCut.
Không dùng probe thưa làm timeline đầy đủ hoặc lấy mẫu làm timing lồng tiếng.

### ROI pixel như cũ

```powershell
cd D:\Vibecode\FilmDubLab
.\run_film_workflow.cmd prepare
```

Tự chạy: init -> ASR nếu bật -> OCR probe 45 giây. Nếu source_job đã có,
kiểm tra đúng video rồi dùng lại, không ghi đè. Kiểm tra crop và JSON trong
`jobs/<source_job>/ocr-probe-*`: chỉ có hàng Trung, đủ chữ, không có tên áo.

Sau khi đã xem và xác nhận ROI:

```powershell
.\run_film_workflow.cmd ocr --roi-reviewed
```

Chạy toàn video và tạo `jobs/<ocr_job>/dialogue.json`, `ocr-review.json`.
Kiểm tra text, timing, bbox, overlap và ASR chưa khớp. Mục nhãn/logo đặt
`dub=false` trong dialogue.json; không xóa hoặc đánh lại ID tùy tiện.
Nếu OCR đã hoàn tất nhưng chuyển đổi bị lỗi, có thể dùng lệnh `import` của
`run_film_ocr.cmd` theo WORKFLOW_CHINESE_SUBTITLE_OCR.md để tránh OCR lại.

## 2. Dịch qua ChatGPT

```powershell
.\run_film_workflow.cmd export --captions-reviewed
```

Gửi `jobs/<ocr_job>/translation-request.json` và `Prompt_film_translation_v1.txt`
cho ChatGPT. Lưu kết quả vào `jobs/<ocr_job>/translations.vi.json`, rồi chạy:

```powershell
.\run_film_workflow.cmd import
```

Import kiểm tra đủ ID/source/video, có backup và viết hoa đầu dòng. Đọc duyệt
`spoken_vi`, `subtitle_vi`, tên riêng và review IDs trong `dialogue.json`.
Không dùng bản dịch của job ASR/OCR khác. Không sửa sourceText trong file dịch
để lách lỗi. Khi thay timing/source sau export, cần request và bản dịch mới.

## 3. Sinh giọng và chuẩn bị nền

Chỉ dùng flag dưới đây sau khi bạn đã duyệt lời Việt:

```powershell
.\run_film_workflow.cmd audio --wording-reviewed
```

Tự chạy: approve-audition -> generate -> separate.
- Trúc Ly, một take mỗi câu; take 1 tự được chọn cho phối thử.
- Chạy lại tận dụng cache các câu không đổi; không cần chọn từng câu.
- Job có nền sẵn thì dùng lại, không chạy Demucs lần nữa.
- Đây là duyệt lời để nghe thử, không phải duyệt chất lượng WAV/quyền xuất bản.

Nghe `jobs/<ocr_job>/listen.cast.html` và WAV nền. Xem đường dẫn nền trong
`dialogue.json` (có thể là `background.from-asr.wav` hoặc stem Demucs).
Nếu còn tiếng gốc hoặc mất hiệu ứng quan trọng, chưa xác nhận nền đạt.

## 4. Phối và xuất gói CapCut

Sau khi bạn đã nghe nền, xác nhận không còn tiếng gốc và hiệu ứng chấp nhận được:

```powershell
.\run_film_workflow.cmd render --background-reviewed
```

Tự chạy: ghi nhận duyệt nền -> render following-gap với max_tempo cấu hình ->
prepare_capcut_film. Nếu nền đã được duyệt đúng hash trước đó, bỏ flag được:

```powershell
.\run_film_workflow.cmd render
```

Các file trong `renders/<render_name>`: `dialogue.vi.wav`, `mix.vi.wav`,
`preview.vi.mp4`, `render.json`. Gói sub là tên `package_file` trong job.
Nghe preview trước khi dùng chính thức. Nếu lỗi timing, xem
`render-timing-issues.json`; không tự tăng trần hoặc cắt chữ. Không chỉnh
`timing-review.json` vì đây chỉ là báo cáo, không phải cấu hình timing.

Nếu bạn đã render thủ công thành công, không cần render lại, chỉ chạy:

```powershell
.\run_film_workflow.cmd package
```

## 5. Dựng project CapCut

Đóng CapCut, kiểm tra `template_project` và tên project chưa tồn tại, rồi:

```powershell
.\run_film_workflow.cmd capcut
```

Tự tạo gói sub nếu chưa có (hoặc kiểm tra gói đã có không bị cũ), rồi dựng
project. Video, WAV nền, WAV lời lấy đúng từ cấu hình/gói, không phải tự điền
ba đường dẫn vào batch. Template giữ canvas 9:16 và style, không thêm cover đen.

**Mở CapCut và tắt tiếng video gốc bằng tay.** Nền và lời Việt là hai track riêng.
Không thêm mix.vi.wav cùng chúng vì sẽ nhân đôi âm thanh. Project cũ/template
không bị ghi đè. Chạy lại cần `project_name` mới.

## Trạng thái job hiện tại

`film_new_ocr` đã có bản render `review_v1` với trần 1.6. Không cần chạy lại
các bước 1-4. Cấu hình mặc định sẵn cho:

```powershell
.\run_film_workflow.cmd capcut --dry-run
# Dong CapCut, sau do:
.\run_film_workflow.cmd capcut
```

Vòng fit_audio hiện có `range(6)` và `attempt == 5`, cùng nghĩa tối đa 6 lần thử.
Batch không thay đổi thuật toán này; không đổi source/timing để ép render qua.
Toàn bộ output vẫn là bản cần nghe/xem duyệt, không tự xác nhận quyền phát hành.
