# Film_Tool — Design v1.0

Status: PROPOSED — chờ Owner duyệt. Ngày 2026-12-03.
Source baseline: [4a4b2a92a968cd24727d222ebbe3c6ac9d1db2ca](https://github.com/nguyenbui5701/Film_Tool/commit/4a4b2a92a968cd24727d222ebbe3c6ac9d1db2ca).
Scope: tài liệu, không thay đổi runtime. Không phải lệnh triển khai.

## Đọc theo nhu cầu
| File | Nội dung |
|---|---|
| [Requirements.md](Requirements.md) | Mục tiêu, yêu cầu, ràng buộc và tiêu chí |
| [Architecture.md](Architecture.md) | AS-IS, module, dữ liệu, điểm mở rộng |
| [UI.md](UI.md) | Giao diện hiện tại, nguyên tắc sửa và trạng thái |
| [Rules.md](Rules.md) | Owner / SA / Codex / ChatGPT, Git, review, cleanup |
| [Verification.md](Verification.md) | Kiểm thử, bằng chứng, gate nghiệm thu |
| [Roadmap.md](Roadmap.md) | Hướng ưu tiên và open questions; không phải task |

Đọc thêm [AGENTS.md](../AGENTS.md), [HANDOFF.md](../HANDOFF.md), [README.md](../README.md), [INSTALL.md](../INSTALL.md), [Task/README.md](../Task/README.md), [Task/TEMPLATE.md](../Task/TEMPLATE.md). Tài liệu cũ vẫn có hiệu lực; nếu xung đột, dừng và xin Owner quyết định, không tự thay đổi quy tắc.

## Decision log
- D001 (đề xuất): evolutionary maintenance, không rewrite pipeline đang dùng.
- D002 (đề xuất): Design là tài liệu SA; Task chỉ mở sau khi Owner duyệt design và scope.
- D003 (đề xuất): Codex tích hợp/local validation; ChatGPT làm file/module độc lập; GitHub là source of truth.
- D004 (đề xuất): ReviewPR là workspace tạm, local-only, không đưa source checkout vào Git.
- D005: chưa xác minh lỗi cụ thể hay runtime độc lập; không coi các rủi ro trong roadmap là bug đã tái hiện.

SA cập nhật và commit tài liệu sau mỗi thay đổi; ghi version, trạng thái, source SHA, Owner approval link, rationale. Khi chốt một thay đổi, pin design SHA vào task; không sửa âm thầm thiết kế đã duyệt.
