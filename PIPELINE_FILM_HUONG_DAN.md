# Pipeline phim: OCR -> dịch -> lồng tiếng -> CapCut

## Chạy bằng giao diện local

Mở `run_film_ui.cmd` trong FilmDubLab để duyệt OCR, export/import, sửa/merge
câu, chạy âm thanh/render và tạo CapCut bằng nút bấm.
Xem [hướng dẫn giao diện](FILM_UI_HUONG_DAN.md).
Các lệnh bên dưới vẫn được hỗ trợ, không chạy sửa cùng job đồng thời với UI.

Hướng dẫn cho công cụ hiện tại trong `D:\Vibecode\FilmDubLab`.
Không thay đổi pipeline meme. Video gốc chỉ được đọc.

Luồng chính:

`prepare -> duyệt ROI -> ocr -> duyệt câu Trung -> export -> ChatGPT -> import -> duyệt câu Việt -> audio -> duyệt giọng/nền -> render -> capcut`

Tùy chọn OCR + ASR: bật `asr_reference: true`, `asr_assist: "review"`.
ASR bổ sung đối chiếu chữ/timing và đề xuất sửa có duyệt, không thay OCR tự động.
Xem [HYBRID_OCR_ASR.md](HYBRID_OCR_ASR.md) để dùng lại audit OCR và chạy ASR riêng.

Không chạy liền tất cả khi chưa duyệt: các flag `--...-reviewed` là xác nhận của
bạn, không phải yêu cầu chương trình tự kiểm tra thay bạn.

## 0. Tạo cấu hình cho video mới

Ví dụ video mới tên f03. Mỗi video dùng config và tên job riêng, không ghi đè f02.

```powershell
cd D:\Vibecode\FilmDubLab
Copy-Item .\film_workflow.auto.example.json .\film_workflow.f03.json
$Config = "D:\Vibecode\FilmDubLab\film_workflow.f03.json"
```

Chỉ chạy Copy-Item lần đầu, khi file đích chưa có. Mở config mới và sửa:

```json
{
  "video": "D:\\Vibecode\\FilmDubLab\\video\\f03.mp4",
  "source_job": "f03_source",
  "ocr_job": "f03_ocr",
  "chinese_roi": "auto",
  "lane_samples": 80,
  "subtitle_lane": null,
  "subtitle_filter": "white-outline",
  "probe_seconds": 45,
  "asr_reference": false,
  "asr_language": "auto",
  "request_file": "translation-request.json",
  "translations_file": "translations.vi.json",
  "render_name": "f03_review_v1",
  "max_tempo": 2,
  "background_gain_db": -6,
  "package_file": "capcut-input.f03_review_v1.json",
  "template_project": "%LOCALAPPDATA%/CapCut/User Data/Projects/com.lveditor.draft/ai_film_template",
  "project_root": "%LOCALAPPDATA%/CapCut/User Data/Projects/com.lveditor.draft",
  "project_name": "f03_ai_film_v1",
  "subtitle_placement": "template"
}
```

Thay template bằng project thực sự có trên máy. Canvas, font, size, màu chữ,
native background và vị trí sub lấy từ template. Muốn 9:16 thì template phải có
canvas 9:16. Không có ô cover đen riêng được thêm mặc định.

`max_tempo: 2` là mức trần bạn đang dùng, KHÔNG phải mọi câu đều đọc 2x.
Nên sửa OCR/lời/timing và nghe lại trước khi tăng mức trần. Bộ lọc
`white-outline` dành cho chữ trắng viền tối; phim có kiểu khác cần cân nhắc `off`.

Sau khi lưu config, nạp biến để dùng các lệnh bên dưới:

```powershell
$C = Get-Content $Config -Raw -Encoding UTF8 | ConvertFrom-Json
$Job = $C.ocr_job
$SourceJob = $C.source_job
$JobDir = Join-Path "D:\Vibecode\FilmDubLab\jobs" $Job
$SourceDir = Join-Path "D:\Vibecode\FilmDubLab\jobs" $SourceJob
$Tempo = $C.max_tempo
```

Mở cửa sổ PowerShell mới hoặc đổi job/tempo trong config thì chạy lại đoạn nạp biến.

## 1. Chuẩn bị và chọn vùng phụ đề

```powershell
.\run_film_workflow.cmd prepare --config $Config
```

Mở `$SourceDir\subtitle-lanes.html`, xem vùng xanh qua nhiều frame:

- Chỉ bao hàng phụ đề Trung cần đọc; không lấy tên dọc, logo, bảng giới thiệu.
- Nếu báo `No unambiguous subtitle lane`, xem ảnh rồi đặt `subtitle_lane` thành
  ID đúng, ví dụ `"lane_001"`, trong config. Không mặc định lane_001 cho mọi video.
- Với phụ đề nhiều hàng/đổi vị trí, có thể đặt `chinese_roi` thành `[x,y,width,height]`.
  Đây là pixel video gốc, tất cả số chẵn; vùng không được vượt canvas.
- Với cấu hình auto, chưa OCR được không có nghĩa thiếu GPU: có thể chưa chọn vùng.

## 2. OCR toàn video

Sau khi duyệt ROI:

```powershell
.\run_film_workflow.cmd ocr --roi-reviewed --config $Config
```

Thành công sẽ tạo `$JobDir\dialogue.json`. Nếu thất bại, giữ thư mục
`$SourceDir\ocr-run-...` mà log chỉ ra. Không cần chạy OCR lại nếu raw timeline đã có.

### 2A. Bộ lọc yêu cầu duyệt

Thông báo `Subtitle style needs decisions` là điểm dừng để duyệt, không phải
model OCR lỗi. Mở `subtitle-style.html` trong audit, xem ảnh và classification.
Copy `decisions.example.json` từ thư mục `subtitle-style-...` được log chỉ ra
sang tên mới `decisions.reviewed.json`, giữ nguyên signature:

```json
{
  "signature": "GIU_NGUYEN_GIA_TRI_TRONG_FILE",
  "decisions": {
    "ocr_004": "screen-text",
    "ocr_005": "subtitle"
  }
}
```

Ví dụ trên chỉ minh họa, không phải quyết định chung cho các video.
`subtitle` = giữ làm thoại; `screen-text` = không đọc, giữ trong audit.
Thay tất cả giá trị `review` sau khi xem ảnh. Có thể bổ sung ID khác để sửa
classification tự động. Đây là ID `ocr_...`, không phải `line_...`.
Danh sách không giới hạn ở những ID chương trình yêu cầu duyệt: nếu phát hiện
thêm một mục đang được giữ nhưng thực ra là chữ nền, thêm ID đó với giá trị
`screen-text` trong cùng `decisions`. Giữ nguyên signature, không thêm ID không
tồn tại hoặc khóa trùng. Nếu job đã được tạo, thay decisions không tự cập nhật
job đó: cần sửa dialogue hiện tại hoặc import thành job mới và cấu hình lại tên.

### 2B. Import lại OCR đã có, không chạy Paddle lại

Đặt đúng audit, ROI theo manifest/vùng đã duyệt và file decisions của lần này:

```powershell
$Audit = "D:\Vibecode\FilmDubLab\jobs\f03_source\ocr-run-TEN_THUC_TE"
$Roi = @((Get-Content "$Audit\manifest.json" -Raw -Encoding UTF8 | ConvertFrom-Json).roi)
$Decisions = "$Audit\subtitle-style-TEN_THUC_TE\decisions.reviewed.json"

.\run_film_ocr.cmd import --job $SourceJob --new-job $Job `
  --audit-dir "$Audit" --roi $($Roi[0]) $($Roi[1]) $($Roi[2]) $($Roi[3]) `
  --subtitle-filter white-outline --subtitle-decisions "$Decisions"
```

Nếu không có mục cần duyệt thì bỏ `--subtitle-decisions`. Nếu chủ động tắt
bộ lọc thì dùng `--subtitle-filter off`. Lệnh riêng không tự đọc config workflow.
Nếu đã sử dụng `caption_layout: centered`, thêm `--caption-layout centered`
để giữ cùng chế độ khi import lại.

Job đích phải chưa tồn tại. Import không ghi đè job đã dịch/lồng tiếng. Khi job
đã tồn tại, sửa ở dialogue hoặc dùng tên job mới; không xóa job cũ tùy tiện.

### 2C. OCR captions overlap

Xem `ocr-review.json` và `dialogue.candidates.json` trong audit để tìm tất cả cặp
overlap, nội dung, timing và `ocr_segment_ids`. Log chỉ in vài cặp đầu.

- Nếu là chữ nền/hiệu ứng, ưu tiên dùng quyết định `screen-text` của bộ lọc.
- Nếu tự xóa raw segment, sao lưu `paddle.timeline.json` trước, rồi chỉ xóa object
  tương ứng trong `segments`; không xóa chỉ vì nó xuất hiện trong báo cáo overlap.
- Không chỉnh `ocr-review.json` để giả vờ hết lỗi; import sẽ tạo lại báo cáo.
- Không chỉ chỉnh `dialogue.candidates.json`: import cũng tạo lại file này.
- Sau khi sửa raw, chạy import theo 2B. Bộ lọc sẽ tạo revision mới, decisions cũ
  không còn hợp lệ. Duyệt file mới, không tự sửa signature để lách kiểm tra.
- Câu thật chồng nhau cần kiểm tra video; không tăng tốc TTS để sửa lỗi OCR.

## 3. Duyệt câu Trung và xuất yêu cầu dịch

Mở `$JobDir\dialogue.json`: kiểm tra `original`, timing, câu thiếu/trùng, nhãn bị
đọc thành thoại. Bộ lọc đúng loại chữ không đảm bảo OCR đọc đúng từng ký tự.
Trước khi chỉnh tay, sao lưu theo phần 6.

Quét các cặp cùng chữ nghi bị tách:

```powershell
.\run_caption_fragments.cmd scan --job $Job
```

Nếu cần gộp trước dịch, xem phần 6B; chưa có WAV thì pending TTS là bình thường.
Sau khi duyệt:

```powershell
.\run_film_workflow.cmd export --captions-reviewed --config $Config
```

Gửi ChatGPT đúng hai file:

1. `$JobDir\translation-request.json` (hoặc request_file trong config).
2. `D:\Vibecode\FilmDubLab\Prompt_film_translation_v1.txt`.

Lưu kết quả đúng `$JobDir\translations.vi.json` (hoặc translations_file trong config).
Không dùng prompt meme hay gửi draft CapCut để dịch ở workflow này.

## 4. Import và duyệt bản dịch

```powershell
.\run_film_workflow.cmd import --config $Config
```

Kiểm tra `spoken_vi` (lời đọc), `subtitle_vi` (phụ đề), tên riêng và lời quá dài.
Sửa trong `$JobDir\dialogue.json`, không sửa HTML nghe thử hay báo cáo lỗi.
Sau khi chỉnh tay, đừng import lại bản dịch cũ vì có thể ghi đè phần đã sửa.
Đổi nguyên văn/ID/timing trước import có thể làm request cũ không hợp lệ;
hãy export/dịch từ revision mới thay vì bỏ qua kiểm tra source/ID.

## 5. Sinh giọng và tách nhạc nền

```powershell
.\run_film_workflow.cmd audio --wording-reviewed --config $Config
```

Chặng này lần lượt duyệt kịch bản cho nghe thử, sinh take 1 bằng giọng đã khóa
(mặc định Trúc Ly), chọn take 1 và tách nền. Không cần chọn từng câu thủ công.

Mở `$JobDir\listen.cast.html`, nghe lời Việt và phần nền. Nền phải không còn
thoại gốc rõ, hiệu ứng quan trọng không bị mất đáng kể. Chưa đạt thì chưa xác nhận.
Đọc `timing-review.json` và `caption-fragments.json`. Chỉ chú ý take đang được
chọn (`selected: true`); take cũ stale lưu trong cache không đồng nghĩa đang dùng.

## 6. Sửa lỗi thủ công và chạy tiếp

### 6A. Sửa lời, timing hoặc bỏ một câu

```powershell
Copy-Item "$JobDir\dialogue.json" `
  "$JobDir\dialogue.backup.$(Get-Date -Format yyyyMMdd-HHmmss).json"
```

Tìm đúng `id` trong dialogue.json rồi chỉnh:

| Trường | Khi nào sửa |
|---|---|
| `original` | OCR đọc sai, đã đối chiếu chữ gốc |
| `spoken_vi` | Lời Việt cần ngắn/tự nhiên/phát âm tốt hơn |
| `subtitle_vi` | Nội dung hiển thị cần sửa tương ứng |
| `start`, `end` | Thời gian tuyệt đối tính bằng giây, đã kiểm tra video |
| `caption_start`, `caption_end` | Cập nhật cùng timing khi sửa thời gian phụ đề gốc |
| `dub: false` | Bạn chủ động không muốn lồng tiếng mục này |

Không sửa chosen_take, hash hoặc tên WAV. Không kéo dài câu qua lượt nói kế
tiếp chỉ để ép WAV vừa. Không tăng max_tempo để che lỗi slot quá ngắn do OCR.
Giữ JSON hợp lệ: dấu phẩy, dấu ngoặc và ID không trùng.

Sau khi lưu:

```powershell
.\run.cmd approve-audition --job $Job
.\run.cmd generate --job $Job --for-review --max-tempo $Tempo
```

Chỉ đổi timing thường dùng lại WAV. Đổi lời/giọng/chỉ dẫn diễn sinh take mới.
Những câu không đổi dùng cache. Không cần OCR, dịch hoặc tách nền lại.
Chỉ xem lại timing mà không sinh giọng:

```powershell
.\run.cmd timing --job $Job --max-tempo $Tempo
```

### 6B. Gộp câu cùng chữ bị tách

```powershell
.\run_caption_fragments.cmd preview --job $Job `
  --line line_036 --line line_037 --max-tempo $Tempo
```

Thay ID theo job. Xem `merge.html` được log chỉ ra và đối chiếu video.
Mặc định lấy start sớm nhất/end muộn nhất của nhóm. Có thể thêm
`--start SO_GIAY --end SO_GIAY` theo video thực tế; khác lời Việt thì dùng
`--spoken-vi "Câu đã duyệt"`. Preview chưa sửa job.

```powershell
.\run_caption_fragments.cmd apply --job $Job `
  --patch "DUONG_DAN_MERGE_JSON_VUA_IN_RA" --reviewed --max-tempo $Tempo
.\run.cmd approve-audition --job $Job
.\run.cmd generate --job $Job --for-review --max-tempo $Tempo
```

Apply có backup, giữ ID đầu nhóm, không đánh số lại các ID khác, tái sử dụng WAV
đúng spec và xóa approval cũ. Cảnh báo chỉ là nghi ngờ; tiếng cảm thán lặp lại
có thể là nhiều lượt thật. Công cụ này không gộp chữ gốc khác nhau.

### 6C. Nghi OCR bỏ sót thời gian hoặc đọc sai

Nếu merge báo `This tool merges repeated source text only`, kiểm tra `original`
của từng line. Khác một ký tự cũng bị từ chối; lời Việt giống nhau không đủ để
xác nhận đây là một câu. Lỗi này không do max-tempo.

Ví dụ f02: `魔物入侵青立` và `魔物入侵青丘` ở khoảng 334.9-335.9 giây.
Nếu tự xem video và xác nhận chữ đúng là `青丘`, cùng một phụ đề bị chia nhỏ:

1. Sao lưu dialogue theo 6A.
2. Sửa `original` của mục OCR sai thành chữ đúng. Giữ `ocr_raw_texts` nguyên
   trạng để lưu bằng chứng ban đầu; ghi cách kiểm tra vào `review_note`.
3. Tạo preview MỚI theo 6B. Patch cũ không còn hợp lệ vì dialogue đã đổi.
4. Duyệt và apply patch mới, rồi approve-audition -> generate -> render.

Đây là chỉnh nguồn đã được người dùng kiểm tra, không phải sửa tùy ý để vượt
điều kiện merge. Nếu hai câu thực sự khác hoặc là hai lần nói riêng, giữ riêng.
Không bắt buộc recheck bằng Paddle nếu hình đã đủ rõ để bạn xác nhận.
Nếu chưa chắc hoặc nghi thiếu frame, dùng recheck dưới đây.

Không đoán timing từ độ dài WAV. Có thể chạy OCR lại riêng khoảng có vấn đề:

```powershell
.\run_film_ocr_recheck.cmd plan --job $Job `
  --line line_036 --line line_037 --padding 1.0
.\run_film_ocr_recheck.cmd run --plan "DUONG_DAN_PLAN_JSON_VUA_IN_RA"
```

Chạy `run` chỉ sau khi `plan` thành công. Nếu báo timing report thuộc revision
cũ, cần làm mới báo cáo qua render rồi plan lại. Xem ảnh/raw observations trong
report; recheck không tự gộp hay sửa lời. Chi tiết: `OCR_TIMING_RECHECK.md`.

## 7. Render và kiểm tra preview

Chỉ khi đã nghe nền sạch và hiệu ứng chấp nhận được:

```powershell
.\run_film_workflow.cmd render --background-reviewed --config $Config
```

Những lần sau, nền không đổi và đã duyệt thì dùng:

```powershell
.\run_film_workflow.cmd render --config $Config
```

Lỗi timing: xem `$JobDir\render-timing-issues.json`, quay lại phần 6. Báo cáo là
chẩn đoán, sửa báo cáo không sửa chương trình. Theo thứ tự: kiểm tra OCR/tách câu,
timing thật, lời Việt rồi nghe WAV; không mặc định tăng trần đọc.

Render dùng khoảng nghỉ sau câu nhưng không tự dời điểm bắt đầu hoặc lấn câu
kế tiếp. Ước lượng timing có thể đạt nhưng WAV sau xử lý vẫn vượt: render sẽ đo
lại và dừng thay vì cắt mất lời. Câu nhanh hơn cần nghe lại.

Thành công tạo `jobs/<job>/renders/<render_name>/` gồm WAV lời, bản mix, MP4
preview và render.json. Workflow render đồng thời tạo file `package_file` để
dựng CapCut; không bắt buộc chạy package riêng.

Nghe/xem preview: phát âm, tiếng gốc còn sót, timing, khoảng nghỉ và volume.
Chưa đạt thì sửa rồi render mới. Khi bản render đã tồn tại hoặc nội dung thay đổi,
đổi đồng bộ tên trong config, ví dụ:

```json
"render_name": "f03_review_v2",
"package_file": "capcut-input.f03_review_v2.json",
"project_name": "f03_ai_film_v2"
```

Không xóa render cũ chỉ để vượt kiểm tra ghi đè. Nếu render thất bại chưa xuất bản,
có thể chạy lại cùng tên. Nếu render đã thành công nhưng package thất bại, sau
khi xử lý nguyên nhân có thể chạy riêng:

```powershell
.\run_film_workflow.cmd package --config $Config
```

## 8. Tạo project CapCut

Đóng CapCut trước, kiểm tra template tồn tại và project_name chưa được dùng:

```powershell
.\run_film_workflow.cmd capcut --config $Config
```

Mở lại CapCut. Project chứa video gốc, track nền, track lời Việt và phụ đề theo
template. Theo lựa chọn hiện tại, **tiếng video gốc vẫn bật: bạn tự tắt trong
CapCut trước khi nghe/export**. Không nhập thêm mix.vi.wav lên hai track nền/lời
đã có vì sẽ nhân đôi âm thanh. Kiểm tra sub/background và canvas theo template.

Chữ ngoài thoại trong audit không tự được tạo thành layer dịch trong project.
Chúng cần workflow screen-text riêng; không đưa nhãn/bảng tên vào TTS.

## Bảng chạy lại nhanh

| Vấn đề | Bước cần chạy lại |
|---|---|
| Chưa chọn được lane | Duyệt lane, sửa config, chạy ocr |
| Filter còn mục review | Duyệt decisions, import audit cũ |
| Overlap/raw OCR nhiễu trước tạo job | Duyệt/xử lý raw hoặc decisions, import audit cũ |
| Đã có job, lời Việt/timing sai | Sửa dialogue -> approve-audition -> generate -> render |
| Câu giống nhau bị tách | preview -> apply --reviewed -> approve-audition -> generate -> render |
| Nghi thiếu chữ/thiếu frame | Targeted recheck -> duyệt/sửa -> generate -> render |
| Nền còn thoại gốc | Xử lý/tách lại nền, nghe và duyệt lại, render |
| Render tốt, chưa có package | package |
| Chỉ tạo lại project từ package hợp lệ | Đặt project_name mới -> capcut |
| Đổi nội dung sau render/package | Tên render/package/project mới -> render -> capcut |

Giữ backup trước mỗi lần sửa. Không import bản dịch cũ lên dialogue đã chỉnh tay.
Không dùng ID từ job/revision khác. Không chạy lại toàn bộ pipeline nếu chỉ cần
sửa một câu.
