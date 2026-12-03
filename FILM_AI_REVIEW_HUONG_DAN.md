# Review OCR bằng ChatGPT

Đây là nhánh tùy chọn trong Film UI. OCR, TTS, model và pipeline meme không đổi.
Không gọi API hoặc tự gửi video ra ngoài. Bạn tự tải các file lên ChatGPT.
AI đề xuất không được tính là bạn đã duyệt. Vẫn cần nghe/xem trước render.

## Quy trình trên giao diện

1. Khởi động `run_film_ui.cmd`, mở config. Chuẩn bị, chọn hàng Trung và OCR như cũ.
2. Ở **OCR > Review OCR bằng ChatGPT**, bấm **Xuất bộ review AI**. Dùng được cả
   audit còn đang chờ phân loại, không cần chọn từng subtitle/screen-text trước.
   Nếu audit chưa có báo cáo kiểu chữ của cấu hình hiện tại, phân tích lại audit trước.
3. Mặc định **Phạm vi: Cần duyệt và cảnh báo**, **Số gói gửi: 2**. Tải
   `chatgpt-upload-01.zip` và `chatgpt-upload-02.zip` (bộ nhỏ chỉ có một gói).
   Gửi mỗi ZIP một lần, yêu cầu: **“Giải nén, đọc SEND_TO_CHATGPT.txt, review toàn bộ
   batch trong upload-request.json bằng ảnh nguồn, trả một file JSON kết quả.”**
   Không cần copy từng batch. Nếu muốn gửi chung một file, chọn **1 gói ZIP** trước export.
   Chỉ dùng cách này khi phiên ChatGPT có thể giải nén và mở ảnh để xem. Nếu không,
   mở **Batch chi tiết**, gửi prompt + request + PNG như trước. Chỉ đọc JSON không
   đủ để duyệt hình. Một hoặc hai gói tải lên không bảo đảm AI hoàn tất tất cả trong một trả lời;
   nếu chưa xong, yêu cầu tiếp tục các batch còn thiếu, không yêu cầu đoán hoặc bỏ qua.
4. Lưu các JSON trả về, chọn nhiều file ở **JSON review trả về**, bấm **Nhập review AI**.
   Nhập một phần rồi tiếp tục sau được. Phải đủ mọi batch mới tạo job.
5. Nhập **Job mới**, bấm **Tạo job từ review AI**, rồi **Mở cấu hình job mới**.
   Audit/JSON gốc, config cũ và job cũ được giữ nguyên. Config mới nằm trong `configs`.
6. Ở **Dịch / Câu thoại**, bấm **Export request**; gửi request dịch và prompt dịch
   cho ChatGPT như cũ, rồi **Import bản dịch**. Đây là lượt riêng, không dịch trong
   JSON review OCR. Screen-text chỉ dịch `subtitle_vi`, không đọc; hàng phụ đề khác
   bị loại khỏi request dịch nhưng vẫn xuất hiện trong lịch sử để kiểm tra/khôi phục.
7. **Tạo âm thanh** tạo các WAV nghe thử, một take, giọng đang khóa. Chưa cần đánh
   dấu duyệt nguồn/lời từng câu. Các WAV có đúng nội dung/giọng vẫn dùng cache.
   Nền hợp lệ được dùng lại; nghe nền và bấm xác nhận nền sạch khi đã kiểm tra.
8. Trước **Render**, mở **Duyệt cuối bản AI**: kiểm tra các câu còn nghi ngờ và mục
   **Các quyết định AI: giữ, loại, sửa và gộp**, kể cả các mục AI đã tự loại/gộp.
   Bấm ID để xem video và nghe WAV. Sửa/gộp ở bảng câu thoại như trước; hoặc
   **Khôi phục OCR gốc** để trả một nhóm về dữ liệu trước AI. Không đánh số lại toàn bộ job.
9. Câu đã kiểm tra thì bấm **Đã kiểm tra câu**. Sau sửa chữ/timing/giọng, bấm
   **Dựng lại sau sửa** để chỉ sinh take cần đổi và cập nhật timing. Với job AI,
   nút này **không tự render**, không tự ghi nhận duyệt. Sau khi nghe lại, xác nhận
   **bản thoại, WAV và quyết định AI**, rồi **Render > Tạo project CapCut**.

Bạn không cần duyệt tay ở giữa hai lượt ChatGPT; các quyết định chưa chắc chắn
được giữ lại để xử lý ở bước cuối. Nếu một mục chưa chắc chắn bị phân loại sai,
việc sửa cuối có thể cần dịch/sinh lại câu đó. Không bảo đảm chỉ một lần sửa là đủ.

## Các chốt kiểm tra

- Mọi OCR ID được gửi phải xuất hiện đúng một lần trong response của batch;
  nguồn chữ phải khớp tuyệt đối. ID chỉ nằm trong ngữ cảnh không được sửa.
- Phạm vi mặc định gồm phân loại cần duyệt, confidence thấp/vừa, cảnh báo trùng,
  chồng thời gian, caption rất ngắn, nguồn chữ và đối chiếu ASR. Cụm liên quan được
  gửi kèm để không cắt đôi câu. Không coi lý do “đã nhận đúng hàng Trung” là cảnh báo.
- Các ID không gửi AI vẫn được giữ theo phân loại/ghép caption của pipeline hiện tại,
  không được đánh dấu là AI đã xem. Job mới vẫn phải bảo toàn mọi raw OCR ID.
  Chọn **Toàn bộ OCR** nếu cần AI kiểm tra cả những câu chưa có cảnh báo.
- Export tận dụng ảnh từ bộ cũ khi cùng revision, kiểm tra hash và sao chép PNG
  nguyên chất lượng. Không chạy Paddle lại. Dữ liệu thay đổi thì không dùng nhầm ảnh cũ.
- Mỗi batch tối đa khoảng 20 ID; nhóm liên quan lớn hơn sẽ được giữ nguyên không cắt đôi.
  Hai nhóm trước/sau chỉ là ngữ cảnh, không được sửa trong response của batch khác.
- Chỉ tự áp dụng đề xuất high-confidence có dẫn chứng ảnh cho mọi ID. Ghép phải cùng
  hàng, không có khoảng mất chữ quá hai frame và không tự kéo dài ngoài evidence.
  Trường hợp còn lại giữ nguồn cũ, đưa vào danh sách cần duyệt.
- Sửa tay đã có ưu tiên hơn đề xuất AI. Không dùng ASR Hàn để thay chữ Trung;
  thiếu ASR không có nghĩa là chắc chắn không có lời nói.
- Các nhóm `other-subtitle` vẫn có lịch sử và nút khôi phục, không bị xóa khỏi bằng chứng.
- Sửa nguồn/config/audit sau export khiến response cũ bị từ chối. Không sửa trực tiếp
  manifest/request để né lỗi revision. Xuất bộ mới từ dữ liệu mới.
- Một batch đã nhập không bị ghi đè bởi JSON khác. Có thể sửa ở job nháp sau khi import
  đủ, hoặc xuất một bộ review mới. Đầu ra đang dùng không bị tự thay thế.
- Recheck OCR vùng lân cận hoạt động với câu được chọn của job AI trước render.
  Chưa hỗ trợ AI tự tạo câu hoàn toàn không có trong OCR: kiểm tra bằng chứng rồi
  bổ sung quy trình riêng khi thực sự thiếu caption.
- Sửa lời/timing/take/nền sẽ làm mất hiệu lực duyệt cuối tương ứng. Lỗi timing vẫn
  được chặn theo quy tắc hiện tại, không tự cắt WAV hoặc tăng trần tempo.
- Project CapCut giữ lựa chọn tiếng gốc bật, template và style hiện tại.

## CLI tùy chọn

```powershell
cd D:\Vibecode\FilmDubLab
.\run_film_ai_review.cmd export --config "D:\Vibecode\FilmDubLab\film_workflow.auto.example.json" --audit-dir "D:\Vibecode\FilmDubLab\jobs\SOURCE_JOB\ocr-run-XXX" --scope warnings --uploads 2
.\run_film_ai_review.cmd import --request-dir "DUONG_DAN_BO_REVIEW" --response "upload-01.response.json" --response "upload-02.response.json"
# Sau khi da nhap du (UI hien so batch da nhap):
.\run_film_ai_review.cmd import --request-dir "DUONG_DAN_BO_REVIEW" --new-job "film_ocr_ai"
```

Các lệnh cuối sau khi thực sự xem/nghe:

```powershell
.\run_film_ai_review.cmd resolve --job film_ocr_ai --line line_001 --reviewed
.\run_film_ai_review.cmd restore --job film_ocr_ai --group group_ID --reviewed
.\run_film_ai_review.cmd approve --job film_ocr_ai --reviewed
```

Không cần chạy `restore` nếu không muốn hủy đề xuất AI. `approve` yêu cầu đã có
WAV hợp lệ, nền đã duyệt và không còn overlap/quyết định chưa kiểm tra.

## Acceptance video thật

Chạy thử một audit có câu bị tách và có hai hàng phụ đề. Kiểm tra ChatGPT giữ đúng
hàng Trung, không gộp hai lần nói khác nhau, không xóa chữ quan trọng, và chữ Việt
screen-text không lọt vào WAV. Sau đó nghe/render như bình thường. Kiểm thử tự động
chỉ xác minh workflow/validation, không xác nhận thay bạn chất lượng quyết định AI.
