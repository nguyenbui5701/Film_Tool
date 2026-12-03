# Requirements — Film_Tool v1.0
Status: PROPOSED. Phạm vi hiện tại là bảo trì và nâng cấp, không phải triển khai mới.

## Bối cảnh
Owner xác nhận tool dịch, gắn text, lồng tiếng đang hoạt động tốt trên video Douyin có sub Trung; các nhóm gồm phim, AI film, nấu ăn, vlog, game, affiliate, hoạt hình và anime. Đây là phạm vi sử dụng do Owner mô tả, không phải kết quả test độc lập từng nhóm. Target là dịch Việt và đầu ra có thể chỉnh sửa trong CapCut. Chỉ xử lý media có quyền sử dụng phù hợp.

## Functional requirements
| ID | Yêu cầu bảo toàn | Acceptance |
|---|---|---|
| FR-01 | Video/job/config riêng; hỗ trợ kích thước và timing nguồn | Nguồn không đổi, chọn đúng video và job; ROI trong canvas |
| FR-02 | Tìm lane, xác nhận hàng Trung, OCR và audit | Không tự chọn lane mơ hồ; reuse audit đúng nguồn/revision |
| FR-03 | Phân loại dialogue/screen-text, sửa/gộp và recheck; ASR tùy chọn tham chiếu | Không đọc screen-text như thoại, không tự biến ASR thành thoại OCR đã duyệt; giữ ID/provenance |
| FR-04 | Export request + prompt, import translation JSON thủ công | Kiểm tra nguồn, ID, chữ, revision; từ chối stale/malformed; giữ riêng text đọc và sub |
| FR-05 | Vietsub-only, voice-only, dubbing/karaoke theo mode hiện có | Vietsub giữ audio gốc; mode không gọi bước AI không cần thiết; không tự đổi cast/tempo |
| FR-06 | TTS, chọn take, timing/pacing, background review | Duyệt đúng lời, WAV, nền; không fallback audio gốc âm thầm; báo lỗi rõ |
| FR-07 | Text, mask/blur và placement theo template/preset hoặc per-caption | Map đúng aspect ratio và vùng đã duyệt; không tự fallback khi OCR placement fail |
| FR-08 | Render, package, CapCut và batch | Output mới, không ghi đè job/project thành công; karaoke bám WAV thực dùng |
| FR-09 | UI local và CLI | Giữ lệnh, flags, schema, thao tác và gate hiện hành trừ khi task duyệt khác |
| FR-10 | Review AI OCR tùy chọn | Export/import đúng bundle; quyết định AI không tự được approve; final gate kiểm tra revision |

## Nonfunctional requirements
- NFR-01 Correctness: regression tests hiện hữu không giảm; mọi bug có repro và test trước/sau; test skip giải thích rõ.
- NFR-02 Safety/data: video gốc, job đã duyệt, WAV, render, template và project CapCut không bị sửa/xóa ngoài scope; atomic writes, revision, backup và đường dẫn an toàn.
- NFR-03 Reproducibility: pin source/design/helper revision, config đã redacted, model/voice, môi trường, lệnh và kết quả; no secrets/media/private templates trong Git (repo public).
- NFR-04 Isolation: Windows-first Python 3.10, FFmpeg, model env riêng; Meme_Tool helpers read-only; không thay global pip/CUDA/driver.
- NFR-05 Usability: lỗi hiển thị bước, nguyên nhân, ID liên quan và cách phục hồi; thao tác dài không làm mất state sau refresh.
- NFR-06 Performance/cost: đo baseline cùng clip/máy/mode, giữ reuse/cache hợp lệ; không đặt SLA hoặc tăng GPU/TTS/AI cost nếu chưa có số liệu và Owner approval.
- NFR-07 Rights/privacy: localhost, upload ChatGPT thủ công; không gửi media tự động, actor cloning, lip-sync hoặc lộ dữ liệu cá nhân.

## Non-goals
Không rewrite hệ thống, đổi backend/UI framework, đổi model/voice/default, tự động upload, thêm downloader hoặc thay schema hàng loạt. Mọi thay đổi ngoài scope cần design riêng.

## TBD
Owner sẽ cung cấp symptom, expected/actual, clip/job/timecode, mode và log đã lọc cho các lỗi nhỏ; chưa có priority cụ thể. Đích chất lượng và thời gian xử lý cần đo trên fixture private trước khi khóa ngưỡng.
