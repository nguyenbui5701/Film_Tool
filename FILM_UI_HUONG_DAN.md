# Giao diện FilmDubLab local

Nhánh mới: [Review OCR bằng ChatGPT](FILM_AI_REVIEW_HUONG_DAN.md).
Xuất ảnh + JSON review ở bước OCR, nhập kết quả để tạo job mới; duyệt quyết định
AI và WAV ở lần cuối trước render. Nhánh thủ công bên dưới vẫn dùng được.

## Mở giao diện

```powershell
cd D:\Vibecode\FilmDubLab
.\run_film_ui.cmd
```

Hoặc mở sẵn cấu hình:

```powershell
.\run_film_ui.cmd --config .\film_workflow.auto.example.json
```

Trình duyệt mở tại `http://127.0.0.1:8790/`. Nếu cổng bận, dùng URL được in
trong terminal. Giữ tiến trình server chạy trong khi sử dụng. Refresh tab không
hủy tác vụ; đóng tiến trình server sẽ dừng cây tiến trình do giao diện chạy.
Chỉ một server và một tác vụ xử lý được chạy trong workspace cùng lúc.

Không cần Node cho sử dụng thường ngày. Backend dùng `.venvs\control` hiện có.
Các venv OCR, ASR, TTS, Demucs và CapCut vẫn như CLI. Không nâng cấp model/thư viện.
Không truy cập qua LAN, không tự gửi dữ liệu lên ChatGPT.

## 1. Cấu hình và OCR

- Chọn config rồi **Mở**, hoặc **Video mới** và nhập video/template cùng tên job mới.
- Cấu hình hiển thị ROI, lane, ASR, tempo, đường dẫn output; giá trị cũ được giữ.
- Bấm **Chuẩn bị / tìm lane**, mở **Xem vùng phụ đề**. Chọn lane rồi **Chọn lane**,
  hoặc nhập ROI trong Cấu hình. Chỉ xác nhận **Chạy OCR** sau khi kiểm tra vùng.
- Khi dừng vì cần duyệt kiểu chữ, chọn `Subtitle / lời thoại` hoặc
  `Screen-text / không đọc`. Bỏ **Chỉ cần duyệt** để thay phân loại tự động khác.
- Bấm **Lưu và tiếp tục** để lưu decisions và import chính audit này; không chạy
  Paddle lần nữa. Screen-text được giữ ở audit, không đưa vào TTS.
- Audit cũ được nhận diện theo source/manifest. Chọn audit và bấm **Mở audit**,
  sau đó **Import audit đã có**. Giao diện giữ các tùy chọn OCR/ASR của config.
- Nếu job đã được tạo, muốn đổi classification phải đặt **OCR job** mới rồi
  import. Không ghi đè job đã dịch hoặc lồng tiếng.

## 2. Dịch bằng ChatGPT

- Trong **Dịch / Câu thoại**, kiểm tra nguyên văn và timing; sửa nếu cần.
- Bấm **Export request**, xác nhận đã duyệt chữ Trung; tải request và prompt.
- Gửi hai file đó cho ChatGPT như trước. Chọn JSON trả về rồi **Import bản dịch**.
- ID, chữ nguồn, video và revision vẫn được kiểm tra nghiêm ngặt. Không tự căn
  theo ID của bản OCR khác. Request đã thay đổi cần tên file request mới trong config.
- Bản dịch nhập vào chưa được duyệt cho giọng đọc. Xem lại trước bước âm thanh.

## 3. Âm thanh

- Bấm **Tạo âm thanh**, xác nhận lời Việt. Giọng mặc định Trúc Ly, một take;
  những câu không đổi dùng cache. Bộ tách nền vẫn là pipeline hiện tại.
- Chọn ID trong bảng câu để tua video và nghe WAV đã chọn.
- Nghe nhạc nền trong tab Âm thanh. Chỉ bấm **Xác nhận nền sạch, hiệu ứng đạt**
  nếu đã nghe và đạt yêu cầu. Xác nhận này không phải cam kết quyền xuất bản.
- **Kiểm tra timing** cập nhật báo cáo; **Đối chiếu OCR / ASR** chỉ đối chiếu,
  không tự sửa chữ hoặc tạo câu chỉ có ASR.

## 4. Sửa và gộp câu

- Bấm biểu tượng bút để sửa nguyên văn Trung, lời Việt, phụ đề Việt, start/end
  hoặc bật/tắt lồng tiếng. Start/end là giây tuyệt đối trong video.
- Chọn các line liên tiếp rồi **Gộp đã chọn**. Nếu lệch chữ hoặc bản dịch,
  nhập câu đúng đã đối chiếu video; không tự coi mọi biến thể là cùng câu.
- Sửa chữ/timing rồi bấm **Áp dụng** trực tiếp. Không cần ghi chú hoặc bước xem
  trước. Hệ thống vẫn kiểm tra timing, revision và lưu backup/lịch sử sửa.
- Giữ ID đầu nhóm, không đánh số lại line khác. Raw OCR và video gốc không đổi.
  Job có backup trong `ocr-repair-backup-*`; WAV cũ không bị xóa.
- Audit bị overlap trước khi có job cũng có thể sửa ở bảng câu; thay đổi được
  lưu vào `caption-edits.ui.json`. Sau khi xử lý các overlap, bấm **Import audit**.
  Patch được gắn với source/ROI/raw/candidate revision; không chuyển sang audit khác.
- Nếu đã có patch audit, không đổi classification giữa chừng. Cần giải quyết
  patch của revision đó trước; lỗi này được báo thay vì ghép sai ID.
- Nghi OCR thiếu frame/chữ: chọn line và bấm **Recheck** sau khi có báo cáo render
  hiện hành. Mở báo cáo ảnh ở tab Âm thanh, đối chiếu rồi sửa. Bản này chưa hỗ trợ
  thêm câu thiếu hoàn toàn bằng tay hoặc tự chấp nhận kết quả recheck.
- Không sửa JSON cùng lúc với giao diện. Nếu có thay đổi bên ngoài, giao diện
  sẽ yêu cầu tải lại và preview lại, không ghi đè phiên bản mới hơn.

## 5. Render và CapCut

- Bấm **Render** sau khi nền đã được duyệt. Lỗi hiện trong log và bảng cảnh báo;
  bấm ID để xem video/câu tương ứng. Báo cáo cũ có đánh dấu revision cũ.
- Sau sửa, dùng **Dựng lại sau sửa**: xác nhận lời, sinh lại các take cần thay đổi,
  render và tạo package. Không chạy OCR/dịch/tách nền lại.
- Khi tên output đã dùng, bấm **Dùng tên phiên bản mới** và kiểm tra ba tên được
  đề xuất trước khi chấp nhận. Không ghi đè render/package/project thành công.
- Đóng CapCut, bấm **Tạo project CapCut**. Template vẫn quyết định canvas, font,
  màu/nền và vị trí sub. Tiếng video gốc vẫn bật: bạn tắt thủ công trong CapCut.
- Nếu render xong nhưng package lỗi, sửa nguyên nhân rồi bấm **Tạo package**.

## Khi gặp lỗi

Log hiển thị đầy đủ lệnh, output và thời gian chạy; tiến độ phần trăm chỉ có khi
tool bên dưới cung cấp, không giả lập. Tác vụ dừng ở điểm cần duyệt là bình thường.
Không bấm chạy lại toàn video khi raw OCR đã có.

Nút **Dừng** chỉ dừng tiến trình con của tác vụ UI. Job/output hoàn tất được giữ;
tác vụ bị ngắt không tự được chạy lại sau restart. Mở config, kiểm tra audit/log
rồi chọn bước cần tiếp tục. Không chạy CLI sửa cùng job song song với UI.

Các CLI trước đây vẫn dùng được; xem `PIPELINE_FILM_HUONG_DAN.md`.

## Video có hai hàng Trung / Hàn

Không mở rộng ROI rồi coi mọi chữ OCR là tiếng Trung. Model Trung có thể đọc
nét Hàn thành chữ Hán, nên lọc ký tự trong JSON không đủ.

1. Trong tab **OCR**, chọn lane Trung, xem các ảnh toàn khung ở nhiều thời điểm.
2. Tích **Đây là hàng phụ đề Trung**, bấm **Xác nhận hàng Trung**. Thao tác này
   bật `subtitle_language_filter: confirmed-lane` trong config; config cũ vẫn là `off`.
3. Với audit đã chạy, chọn audit rồi bấm **Phân tích lại audit**. Chỉ đọc ảnh nguồn
   và tạo report mới, không chạy Paddle, không sửa `paddle.timeline.json`, không tạo job.
4. Xem preview **Ghép cùng câu**, ảnh và các mục chưa duyệt. Có bốn lựa chọn:
   `Subtitle / lời thoại`, `Screen-text / không đọc`, `Hàng phụ đề khác / bỏ qua`,
   `Chưa quyết định`. Hàng khác không được đưa vào file screen-text cần dịch.
5. Khi đã duyệt hết, bấm **Lưu và tiếp tục** để import. Nếu job đã tồn tại, đổi tên
   OCR job trước; không phân loại lại âm thầm trên job đã dịch.

Với f04: chọn `lane_001`, audit `ocr-run-a51a7t1g`. Nhóm `ocr_039/041/040`
phải hiện theo thứ tự trái sang phải, 42–44,7 giây. Những chữ trong quyển sách
khoảng 187,5–190 giây là screen-text, không phải lời thoại; mục không chắc vẫn cần duyệt.

Đổi lane hoặc tạo lại báo cáo tìm lane sẽ làm xác nhận cũ hết hiệu lực. Không sửa
signature bằng tay. Các quyết định/report cũ vẫn được giữ trong thư mục audit cũ.
Ảnh review chế độ này là toàn khung; bấm ảnh để xem lớn. Thời gian ASR Hàn vẫn chỉ
là tham chiếu, không thay nguyên văn Trung.

CLI nâng cao: dùng `film_ocr.py import` với `--subtitle-language-filter confirmed-lane`,
`--subtitle-lane-confirmation` trỏ tới file xác nhận UI đã ghi bên cạnh `subtitle-lanes.json`,
và `--review-only` để phân tích mà không xuất bản job. Không cần chạy lệnh này nếu dùng UI.

## Kiểm tra sau cài đặt

### Sửa phân loại và câu bị tách ngay ở bước 3

- Bấm bút **Sửa** cạnh line, đổi **Phân loại** thành `Screen-text / không đọc`
  hoặc `Hàng phụ đề khác / bỏ qua`, rồi bấm **Áp dụng**. Hai loại này tự tắt lồng tiếng và không xuất vào
  request dịch thoại/TTS. Line, bbox và bằng chứng OCR vẫn còn, không bị xóa.
- Screen-text vẫn cần quy trình dịch chữ trong cảnh riêng; phân loại không tự tạo
  bản dịch hay layer mới. `Hàng phụ đề khác` chỉ là loại trừ, không phải screen-text.
- Bước 3 có thể đang là **AUDIT CHƯA XUẤT BẢN** chứ chưa tạo được job. Sửa ở đây
  được lưu bằng patch; sau khi hết overlap, quay tab OCR bấm **Import audit đã có**.
  Không chạy Paddle lại và không bấm Lưu phân loại ở bước 2 để ghi đè patch.
- Khối **Xem gộp ...** đề xuất thứ tự trái sang phải, không dùng thứ tự ID làm thứ
  tự đọc. Bản gợi ý bỏ lần đọc lặp nhưng không đoán chữ sai; phải xem nguyên văn,
  start/end và lời Việt rồi duyệt. ID đầu nhóm được giữ, các ID khác không đánh số lại.
- Nếu một screen-text xen giữa các line cần gộp, phân loại nó trước rồi bỏ chọn
  nó khi gộp. Tool chỉ cho bỏ qua line không lồng tiếng, không bỏ qua câu thoại khác.
- Với audit f04 hiện tại: `line_022 / ocr_065` là phần hàng Hàn đọc nhầm thành `人`.
  Chọn **Hàng phụ đề khác / bỏ qua**. Sau đó xem gộp `line_015,016,017,018,019,020,021,023`
  thành `许暖暖 你做崔时晏旁边的空位`, 56,033–59,067 giây. Không gộp chỉ từng cặp vì
  cùng câu còn lặp ở các line phía sau.
- Nếu đã export/dịch trước khi sửa, request cũ không còn đúng revision. Export
  request với tên file mới. Job đã có âm thanh sẽ giữ cache, nhưng câu đổi phải
  kiểm tra/sinh lại; không chạy lại tách nền chỉ vì sửa câu.
- Chữ **Cần kiểm tra** không khóa cửa sổ sửa. Nó có thể là cảnh báo đối chiếu ASR
  Hàn với OCR Trung, không đồng nghĩa mọi line đó là OCR sai.

### Video dài có hai hàng phụ đề

- Với `confirmed-lane`, bộ lọc dùng các mẫu OCR đáng tin trong hàng đã xác nhận
  để xét vị trí theo thời gian. Không ép toàn phim vào một tâm Y trung bình;
  không nội suy vị trí qua khoảng đổi hàng chưa rõ.
- Một hàng nhỏ hơn phía dưới chỉ được tự xếp **Hàng phụ đề khác / bỏ qua** khi
  tách biệt về hình học, xuất hiện đồng thời và lặp lại qua ít nhất ba nội dung
  Trung khác nhau. Chữ Hán do Paddle đọc nhầm từ hàng Hàn không đủ để giữ làm thoại.
  Quyết định tự động vẫn xem và sửa được trong danh sách tất cả OCR.
- Bbox chứa lẫn hai hàng, chữ trên sách, mẫu mờ hoặc thiếu bằng chứng vẫn cần
  review. Không tự thay nguyên văn bằng ASR tiếng Hàn hay đoán chữ bị mất.
- Sau cập nhật bộ lọc, khởi động lại server UI rồi chọn **Phân tích lại audit**.
  Nếu source, raw OCR, ROI và các phép đo hình ảnh còn khớp, công cụ dùng lại
  ảnh/metrics cũ; không chạy Paddle hoặc giải mã lại toàn video.
- Report mới có signature mới. Report và decisions cũ vẫn được giữ trong thư
  mục cũ; không chép nguyên file decisions sang report mới. Kiểm tra các quyết
  định trên report mới trước khi import. Tái phân tích không tạo job hay thay
  đổi `paddle.timeline.json`.
- Số OCR ID không phải số câu sẽ đọc: những fragment liên tiếp cùng chữ và cùng
  vị trí được ghép ở bước import. Không cần đổi ID hoặc xóa fragment bằng tay
  chỉ vì thấy cùng câu xuất hiện nhiều lần ở danh sách OCR.

### Câu đầy đủ và các mảnh OCR lệch timing

- Khi đã có bản OCR nguyên câu đáng tin, bước tạo câu thoại ghép các mảnh đúng chữ,
  đúng thứ tự trái sang phải trong cùng một lần xuất hiện. Không cần mọi mảnh có
  start/end giống hệt nhau. Bản nguyên câu cung cấp chữ và dấu câu; không dùng ASR
  tiếng Hàn để bổ sung chữ Trung.
- Những câu đã ghép vẫn cần đối chiếu video. Bằng chứng từng mảnh, OCR ID, bbox,
  timing và ID của bản nguyên câu được giữ trong `caption_observations` và
  `caption_witness_ids`. `paddle.timeline.json` không bị sửa.
- Bản sửa không kéo dài câu qua khoảng mất hình dài, không tự sửa chữ sai, không
  nối hai lần thoại lặp cách nhau. Một mảnh đơn độc ở đầu/cuối không đủ bằng chứng
  để kéo dài cả câu. Các trường hợp này vẫn cần review hoặc probe hẹp.
- Audit đang có chỉnh sửa thủ công: tool kiểm tra revision và áp dụng patch cũ
  trước, sau đó chỉ ghép các mục chưa được sửa thủ công. Các ID còn lại không đánh
  số lại. Khi lưu chỉnh sửa tiếp, patch cũ được giữ trong `legacy_patch` và backup.
  Job đã xuất bản, bản dịch và WAV không bị thay đổi tự động.
- Khởi động lại server sau cập nhật rồi tải lại bước **Dịch/câu thoại**. Không cần
  chạy lại Paddle hoặc duyệt lại phân loại chữ chỉ vì thay đổi logic ghép caption.
  Sau khi duyệt xong, **Import audit đã có**, rồi export request dịch mới.
- Với đoạn sai chữ do ROI chứa hai hàng, có thể tạo probe trước cả khi xuất bản job:

```powershell
# Chỉ kiểm tra 3,5 giây; không sửa audit, decisions hoặc job.
& D:\Vibecode\FilmDubLab\run_probe_f04_caption_56s.cmd
```

Kết quả nằm ở `jobs/f04_full_source/caption-recheck-.../review.html` và `review.json`.
Không dùng crop hẹp này cho toàn phim: vị trí hàng Trung có thể thay đổi theo cảnh.
Sau khi probe xong, tải lại bước **Dịch/câu thoại**. Nếu đủ bằng chứng, nút **Xem gộp**
sẽ điền câu và timing được đề xuất; liên kết **Ảnh probe** mở bằng chứng. Kiểm tra
câu/timing rồi bấm **Áp dụng** trực tiếp. Probe không tự
sửa những chữ khác nhau. Đề xuất hết hiệu lực nếu nguồn/audit đã đổi; patch cũ và
quyết định thủ công vẫn được giữ.

### Style chữ xanh, viền trắng và Blur theo phụ đề

Trong **Cấu hình**, trường **Project mẫu chữ xanh / Blur / Rectangle** nhận thư mục
project CapCut đã chỉnh style. Nó độc lập với **Project template CapCut**: template
vẫn chỉ cần một video; project mẫu style có thể là phim dài với hai lớp video.
Để trống trường mới sẽ giữ cách dựng cũ.

Config hiện tại đã chọn `f04_full_ai_film_ocr_v2` làm mẫu style. Builder chỉ lấy mẫu
ở phút đầu: font/size, chữ `#008EFF`, viền trắng, Blur 50% và Rectangle đảo ngược.
Không sao chép thoại, video hoặc audio cũ từ project mẫu. Vị trí chữ vẫn theo
`subtitle_placement`; mask giữ vị trí/kích thước tương đối của mẫu, không tự đo lại
theo ROI. Với video có hàng sub ở chỗ khác, chỉnh Rectangle trong project mẫu riêng.

Mỗi câu Việt có một đoạn Blur và một đoạn video mask cùng start/end với câu đó.
Ngoài các khoảng này hình gốc không bị làm mờ. Lớp video phụ luôn mute; âm lượng
video chính vẫn giữ lựa chọn hiện tại. Không tạo ô cover đen hoặc nền chữ đặc.

Không cần OCR/dịch/TTS/render lại nếu package/audio đã có. Đóng CapCut, chọn tên
project đầu ra **mới**, rồi chạy **Tạo project CapCut**. Không ghi đè project mẫu.
Lệnh CLI trực tiếp có thể thêm `--subtitle-look-project "C:\...\project-mau"`.
Hiệu ứng Blur/Rectangle phải đã tải trong CapCut trên máy này; thiếu resource sẽ
báo lỗi thay vì xuất project thiếu hiệu ứng.

Kiểm tra thủ công: chữ xanh/viền trắng, dải blur đúng vị trí, blur biến mất giữa hai
câu, video phụ không phát lặp từ đầu và không nhân đôi âm thanh. Đây là thay đổi
builder CapCut; MP4 preview do FFmpeg render trước đó không dùng style này.

Test dành cho người dùng (chưa chạy trong lần sửa này):

```powershell
cd D:\Vibecode\FilmDubLab
& .\.venvs\capcut\Scripts\python.exe -B -m unittest test_film_capcut_look test_film_capcut
```

### Cảnh báo câu trùng và OCR thiếu tham chiếu thoại

- **Câu trùng gần nhau:** cùng chữ nguồn, cùng vị trí/người đọc và cách nhau không
  quá 0,35 giây (hoặc chồng timing). Cảnh báo không còn yêu cầu một mảnh phải ngắn
  dưới 0,4 giây; bỏ qua khoảng trắng và dấu câu thông thường. Không tự gộp vì có
  thể nhân vật thực sự nói lặp lại. Quy tắc sửa/merge có xác nhận vẫn giữ nguyên.
- **OCR chưa có thoại tham chiếu:** ASR đã chạy đầy đủ trên đúng video nhưng không
  có lượt nói gần thời gian OCR. Kiểm tra cả âm thanh gốc và hình; đây có thể là
  chữ trong cảnh, nhưng cũng có thể do ASR bỏ sót. Không phải kết luận im lặng.
- **Bằng chứng thoại yếu:** có ASR gần câu, nhưng chỉ số nhận dạng yếu hoặc thiếu
  thông tin chất lượng. Không so khớp chữ Trung với chữ Hàn để kết luận có thoại;
  phần kiểm tra này chỉ dùng timing và chất lượng ASR.
- Nếu chưa có ASR đầy đủ/cùng nguồn, giao diện ghi rõ chưa kiểm tra sự hiện diện
  của thoại, không đánh dấu mọi câu OCR là không có lời nói.
- Mở **Dịch/câu thoại**, bật **Chỉ có cảnh báo**, bấm ID để xem lý do và phát video.
  Nếu xác nhận không phải lời thoại, bấm bút sửa và chọn **Screen-text / không đọc**;
  nếu là hàng phụ đề ngoại ngữ khác thì chọn **Hàng phụ đề khác / bỏ qua**.
  Những câu đã được chuyển sang không đọc không bị cảnh báo thiếu thoại trở lại.
- Cảnh báo cập nhật khi tải lại UI, không cần chạy lại OCR/TTS. CLI timing/render
  cũng ghi `caption-fragments.json` và `caption-review.json`. Dữ liệu lời thoại,
  bản dịch, approvals và WAV không bị thay đổi bởi thao tác quét cảnh báo.

### Checklist kiểm thử

1. Mở config/video nhỏ, kiểm tra lane, ảnh review và âm thanh tải được.
2. Duyệt một nhóm OCR, import audit, export/import bản dịch.
3. Sửa/merge một câu sau khi xem video; kiểm tra preview và backup.
4. Chạy âm thanh và render; kiểm tra cache, cảnh báo và bản mix.
5. Dùng template phim tạo project mới trong CapCut khi đã đóng ứng dụng.

Kiểm thử trình duyệt tự động dùng job giả và video tổng hợp 3 giây, không chạy
model, không sửa phim của bạn. Playwright là phụ thuộc kiểm thử riêng trong
`.film-ui/testing`, không phải phụ thuộc runtime:

```powershell
.\.venvs\capcut\Scripts\python.exe -B -m unittest discover -p "test_*.py"
# Khi server UI đang chạy, có Microsoft Edge và Playwright thử nghiệm:
.\.venvs\control\Scripts\python.exe -B check_film_ui_browser.py
```
