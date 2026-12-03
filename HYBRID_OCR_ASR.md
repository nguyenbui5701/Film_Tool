# OCR + ASR cho phim

OCR giữ vai trò nguồn chính: chỉ câu có phụ đề Trung đã chọn mới thành lời đọc.
ASR bổ sung bằng chứng nghe được, không tự thay nguyên văn, timeline hoặc tạo
câu mới. Đây là hỗ trợ kiểm tra và sửa đã duyệt, không bảo đảm mọi câu tốt hơn.
ASR vẫn có thể sai tên riêng, nghe nhầm tiếng hiệu ứng, hoặc nghe đúng lời nói
nhưng khác câu phụ đề đã rút gọn.

## Cấu hình mới

```json
"asr_reference": true,
"asr_assist": "review",
"asr_language": "auto"
```

Nếu đã biết chắc audio nói tiếng Trung, có thể dùng `"asr_language": "zh"`.
Không ép zh chỉ vì chữ trên hình là tiếng Trung. Audio nhận là ngôn ngữ khác
hoặc chưa đủ chắc sẽ không sinh đề xuất sửa tự động chuẩn bị sẵn.

`prepare` sẽ chạy ASR medium CPU INT8 một lần trước khi khảo sát ROI. ASR và OCR
chạy tuần tự, không đổi CUDA/venv meme. Model cache và WAV ở FilmDubLab. Chạy ASR
tốn thêm thời gian, nhưng các bước sau không phải nhận dạng lại audio đã hoàn tất.

Khi import trực tiếp audit cũ bằng `run_film_ocr.cmd`, thêm `--asr-assist review`.
Lệnh này không tự đọc config workflow. Hybrid review không cho `--asr-fallback`.

## Tiếp tục f03 hiện tại, KHÔNG OCR lại

Đã có audit và decisions hợp lệ. Chạy ASR riêng trước (không quét lane lại):

```powershell
cd D:\Vibecode\FilmDubLab
$Config = "D:\Vibecode\FilmDubLab\film_workflow.auto.example.json"
.\run_film_workflow.cmd asr --config $Config
```

Sau khi ASR hoàn tất:

```powershell
$Audit = ".\jobs\f03_source\ocr-run-gbgq4c_3"
.\run_film_ocr.cmd import --job f03_source --new-job f03_ocr `
  --audit-dir "$Audit" --roi 0 892 1920 88 `
  --subtitle-filter white-outline `
  --subtitle-decisions "$Audit\subtitle-style-bc46cbcedb4b2eb7\decisions.reviewed.json" `
  --asr-assist review
```

Import không ghi đè job đích đã tồn tại. Nếu bạn đã tạo f03_ocr trước khi chạy
ASR, không import lại: dùng lệnh đối chiếu sau, giữ nguyên job và bản dịch:

```powershell
.\run_film_workflow.cmd hybrid --config $Config
```

Stage `hybrid` chỉ viết report, không đính lại metadata vào dialogue cũ hoặc
thay bản dịch. OCR import mới có hybridReview trong từng dòng và request dịch.

## Báo cáo

Mở `jobs/f03_ocr/hybrid-review.html`. Nếu OCR import bị overlap, bản báo cáo
trong audit cũng được lưu để chẩn đoán trước khi tạo job.

- OCR và ASR được so cả nội dung lẫn khoảng thời gian gần nhau.
- Giữ timestamp từng word và chỉ dùng một word-span khớp duy nhất, đúng ranh giới
  token khi một câu OCR nằm trong câu ASR dài. Nếu không xác định được, không
  giả vờ có timing từng chữ; chỉ so ở mức segment và giữ các cảnh báo.
- Câu rất ngắn/tiếng cảm thán, nhiều match tương đương, ASR thiếu quality metadata,
  khác ngôn ngữ, hoặc timestamp đụng câu kế tiếp không được đề xuất sửa mạnh.
- Các fragment giống/gần giống nhau, cùng vị trí và cùng utterance ASR có thể
  sinh đề xuất gộp; vẫn phải xem/nghe để loại trường hợp nói lặp thật.
- Đề xuất thời gian không cắt bỏ khoảng OCR đã quan sát, không lấn câu khác và
  không tự mở rộng quá một giây mỗi đầu. Đây vẫn không phải xác nhận scene cut.
- Phần `asr_without_strong_ocr_match` liệt kê chỗ thiếu/mâu thuẫn, không thêm
  chúng vào TTS. Không có strong match chưa chứng minh video thiếu phụ đề.

Model quality và similarity chỉ là tiêu chí lọc; không phải xác suất chắc chắn
ASR đúng. Màu/font/bbox vẫn lấy từ hình, không suy ra từ audio.

## Áp dụng một đề xuất đã kiểm tra

Ví dụ report có `p001`; tên thực tế phụ thuộc dữ liệu. Đối chiếu video/audio,
kiểm tra chữ, người nói và timing trước. Tạo patch (chưa sửa job):

```powershell
.\run_film_hybrid.cmd propose --job f03_ocr --proposal p001
.\run_film_ocr_repairs.cmd preview --job f03_ocr `
  --patch ".\jobs\f03_ocr\hybrid-p001.patch.json" --max-tempo 2
```

Nếu các line đã có bản dịch khác nhau, thêm `--spoken-vi "Câu Việt đã duyệt"`
vào lệnh propose. Preview dùng bộ sửa OCR đã có: giữ ID đầu, kiểm tra overlap,
chỉ dùng lại WAV có spec/hash khớp. Mức max-tempo phải theo lựa chọn thực tế
của bạn; ví dụ 2 ở đây không thay config và không sửa timing chỉ để vừa WAV.

Đọc file preview HTML, sau đó mới:

```powershell
.\run_film_ocr_repairs.cmd apply --job f03_ocr `
  --patch ".\jobs\f03_ocr\hybrid-p001.patch.json" --reviewed --max-tempo 2
```

Có backup dialogue/takes, không xóa WAV cũ. Không tự duyệt bản dịch hoặc timing.
Sau apply, report/patch cũ có thể stale: chạy lại `hybrid` để đối chiếu revision
mới. File proposal đã tồn tại không bị ghi đè; lưu/đổi tên cặp evidence và patch
cũ nếu cần giữ nhiều revision (giữ đường dẫn review_path của patch cũ đúng).

Nếu chưa dịch: export request mới rồi tiếp tục ChatGPT như workflow cũ.
Nếu đã dịch: duyệt lại lời Việt sau khi sửa chữ gốc, approve-audition và generate;
không import bản dịch cũ vào revision đã sửa. Mọi render/package sau sửa cần mới.

## Giới hạn phiên bản này

Không tự diarize, không clone giọng, không ép WAV vừa bằng timing ASR, không tự
đọc lời nói không có sub. Không dùng ASR để bỏ qua visual-filter decisions.
ASR cũ không có quality metadata vẫn dùng đối chiếu nhưng không tạo đề xuất mạnh;
muốn nhận dạng lại hãy dùng source job mới, không xóa transcript đã chỉnh tay.
ASR rỗng đã hoàn tất được ghi nhận, không mặc định coi OCR là nhiễu.

Kiểm chứng chất lượng thực tế vẫn cần chạy trên video và nghe/xem các chỗ được
đề xuất. Bộ unit test không thay thế nghiệm thu f03.
