# PRODUCT CRAWLER V5.8

Dán link vào Google Sheet, bấm menu, worker trên máy Windows tự cào sản phẩm rồi ghi kết quả về Sheet.

## 1. Dùng hằng ngày
1. Sheet **CRAWLER CONTROL**: cột C dán link, tích cột A (RUN). Chỉ dòng có tích mới được quét.
2. Menu **▶ QUÉT LINK ĐÃ TÍCH**. Worker nhận link trong khoảng 10 giây. Bấm trùng không sao, link đang chờ hoặc đang chạy được bỏ qua.
3. Xem kết quả ở **PRODUCT VIEW**. Cột STATUS ghi trang mấy, sản phẩm thứ mấy, đã lưu bao nhiêu. SIHI lưu sau mỗi 10 sản phẩm, web khác lưu sau mỗi trang.
4. Muốn dừng: **⏹ DỪNG LINK ĐANG QUÉT** hoặc **⏹ DỪNG TẤT CẢ**. Phần đã đọc vẫn được lưu.
5. Muốn lấy thêm phần còn thiếu: **⏩ QUÉT TIẾP**.

| Cột | Ý nghĩa |
|---|---|
| O, P | Trang đầu, trang cuối. Trống = quét hết. Chỉ dùng cho SIHI, Taobao, 1688 |
| Q (DANH MỤC) | Từ khoá để worker tự tìm. 1 dòng = 1 từ khoá. Trống = quét đúng link ở cột C |
| K, L, M | Lịch tự động: DAILY / WEEKLY, giờ VN, tích để bật. Bật bằng menu BẬT LỊCH QUÉT TỰ ĐỘNG |

⚠ Không sắp xếp, chèn hoặc xoá dòng trong các sheet PRODUCT **khi worker đang chạy**.

## 2. Web hỗ trợ

| Web | Cột C dán gì | Ghi chú |
|---|---|---|
| SIHI | Trang chủ + DANH MỤC, link tìm kiếm, hoặc link 1 sản phẩm | Không cần đăng nhập. 48 SP / trang. Có giá, ảnh, size, màu, tồn kho |
| Taobao / Tmall | `https://www.taobao.com/` + DANH MỤC, hoặc link tìm kiếm | Đọc bằng Chrome của bạn |
| 1688 | Link tìm kiếm hoặc link shop | Đọc bằng Chrome của bạn. Từ khoá chữ Trung ở DANH MỤC chưa kiểm chứng, nên dán thẳng link |
| Yupoo | `https://<shop>.x.yupoo.com/albums?tab=gallery` | Xem mục 4 |
| tangma | Link danh mục hoặc link 1 nhóm | Xem mục 4 |
| dopekicks, rapcrushers, kickscrew, Shopify khác | Link có `/collections/` | 250 SP / lần đọc, đủ size và giá |
| nike.com/launch, justdrops.com/snkrs | Link trang đó | Nike không có size |
| Web khác | Link trang danh sách. Muốn dùng DANH MỤC thì dán link trang kết quả tìm kiếm | Cần có link sản phẩm và link sang trang. Web chuyển trang mà link không đổi chỉ lấy được trang 1 |

## 3. Khi web cần bạn đăng nhập / xác minh
Worker không lưu mật khẩu và không tự giải captcha. Máy kêu bíp khi cần bạn.

- **Taobao, 1688, web lạ cần đăng nhập**: dùng Chrome thường, chờ tối đa 30 phút.
  - Biểu tượng Product Crawler hiện `BẤM`: bấm vào, chọn Allow (mỗi web 1 lần).
  - Đăng nhập trong tab vừa mở, worker tự quay lại link đang quét.
  - Web chỉ ẩn sản phẩm / giá mà không hiện trang đăng nhập: đăng nhập trước, hoặc thêm `"login": true` cho web đó trong `sites.json`.
- **Yupoo, tangma, Nike, hoặc web chặn bot**: worker mở cửa sổ Chrome riêng, chờ 5 phút.

| Trạng thái | Ý nghĩa và cách xử lý |
|---|---|
| COMPLETE | Đã quét hết |
| STOPPED | Bạn đã dừng, dữ liệu đã lưu |
| PARTIAL / BLOCKED | Lỗi hoặc bị chặn giữa chừng, phần đọc được đã lưu. Xem ERROR MESSAGE rồi QUÉT TIẾP |
| LOGIN REQUIRED | Hết giờ chờ. Đăng nhập rồi QUÉT TIẾP |
| FAILED | Không đọc được gì. Xem ERROR MESSAGE |

## 4. Dữ liệu ghi thế nào

| Sheet | Nội dung |
|---|---|
| PRODUCT VIEW | Kết quả để xem. Web thường: mỗi đợt quét mới thì làm mới. SIHI, Taobao, 1688: giữ dòng cũ, cập nhật hoặc thêm |
| PRODUCT DATABASE | Mọi sản phẩm từng quét |
| PRODUCT VARIANTS | Từng size / màu / giá / tồn kho |
| COLLECTION MEMBERS, PRODUCT CHANGES, CRAWLER LOG | Sản phẩm thuộc link nào, thay đổi giá / sản phẩm mới / bị gỡ, nhật ký |

Xoá được: CRAWLER PROGRESS, CRAWLER COMMANDS, CRAWLER STAGING, DATA QUALITY.

**Album ảnh (SIHI, Taobao, 1688)**
- 1 sản phẩm có thể có nhiều dòng: dòng đầu và các dòng `[MẪU n]`. Cột ALBUM ẢNH chứa link ảnh của từng mẫu.
- AI miễn phí chắc chắn cùng thiết kế thì gộp các màu. AI không chắc, hết lượt, hoặc trên 20 lựa chọn thì tách riêng từng lựa chọn.
- "Ảnh chung chưa gán mẫu": ảnh dùng chung, không phải mẫu mới. `[LỊCH SỬ]`: mẫu của lần quét cũ, không còn trong lần mới.
- Không xoá hoặc sửa cột MÃ NHÓM ẢNH, worker dùng nó để cập nhật lần sau.
- Lấy lại ảnh cho dòng cũ: chọn dòng trong PRODUCT VIEW, menu **ALBUM ẢNH > Bổ sung ảnh cho dòng đang chọn**.

**Yupoo**
- Album trùng tên và có size trong tên được gộp thành 1 dòng, lấy album nhiều ảnh nhất làm đại diện. Tên không có size thì mỗi album 1 dòng.
- SOURCE = `YUPOO_<tên shop>`. Link các màu khác nằm ở PRODUCT TAGS của PRODUCT DATABASE.
- Đôi đã có ở album khác của cùng shop không tạo dòng mới, link trùng ghi ở PRODUCT TAGS.

**tangma**
- 1 nhóm = 1 dòng, ô IMAGE URL chứa mọi link ảnh. Nhóm trùng tên chỉ giữ nhóm nhiều ảnh nhất, ảnh trùng chỉ lấy 1 lần.
- Web chậm nên worker tự thử lại. Nhóm nào vẫn lỗi thì link ghi PARTIAL, QUÉT TIẾP để lấy nốt.

## 5. Cài đặt

**Cập nhật lên V5.8 trên máy đang dùng**
1. Apps Script (Sheet > Extensions > Apps Script): dán đè `apps_script/Crawler.gs` và `apps_script/Album53.gs`, lưu, tải lại Sheet.
2. Menu **NÂNG CẤP CỘT (trang, DANH MỤC)**.
3. `chrome://extensions`: tải lại Product Crawler, phải hiện 5.8.0.
4. Chạy `start_worker.bat`.

**Cài máy mới**
1. Chép `config.example.bat` thành `config.bat`, điền ID Google Sheet (`SID`) và đường dẫn file key Google (`CRED`).
2. Chạy `tools/install_once.bat`, sau đó `GHEP_CHROME52.bat`.
3. Chrome > `chrome://extensions` > bật Developer mode > Load unpacked > chọn thư mục `Chrome52`.
4. Apps Script: tạo `Crawler.gs` và `Album53.gs` từ thư mục `apps_script`, chạy hàm `caiAlbum53` 1 lần. Tải lại Sheet, chạy menu **SETUP / REPAIR SHEETS**.
5. Muốn dùng AI nhóm ảnh: tạo file `openrouter.key` chứa key OpenRouter.

**Các file hay dùng**

| File | Việc |
|---|---|
| `start_worker.bat` / `stop_worker.bat` | Bật / tắt worker chạy ngầm |
| `tools/install_autostart.bat` / `tools/remove_autostart.bat` | Bật / bỏ tự chạy khi mở máy |
| `tools/login_browser.bat <link>` | Đăng nhập trong Chrome riêng của worker (mặc định: tangma) |
| `tools/probe_url.bat` | Xem cấu trúc 1 web lạ |
| `Taobao_Chrome_Thuong/` | Công cụ cũ nhập Taobao thủ công, hướng dẫn nằm trong thư mục đó |
| `logs/` | Nhật ký. Worker không chạy thì xem `logs/worker_service.log` trước |

Không chia sẻ: `config.bat`, `openrouter.key`, `Chrome52/pair.js`, file key Google.

**Chỉnh web trong `sites.json`**: `login` (cần đăng nhập), `search_url` (mẫu tìm kiếm, vd `https://web.com/search?q={q}`), `browser` (cần JavaScript), `details` (mở từng sản phẩm, chậm hơn), `product_link_regex`, `next_selector`, `page_param`.

## LOGIC
Dành cho người sửa code. Đổi logic thì sửa ở đây và thêm 1 dòng vào nhật ký.

**Luồng**: `Crawler.gs` ghi link vào PYTHON QUEUE > `worker.py` nhận link > `site_cfg` chọn bộ đọc > mỗi trang trả 1 `PageResult` > `save_page` ghi Sheet ngay.

| Link | Bộ đọc | Cách đọc |
|---|---|---|
| SIHI | `sihi.py` | API của website |
| Taobao / Tmall, 1688 | `chrome52.py` + tiện ích `Chrome52/` | Chrome thường |
| Yupoo, tangma, Nike, justdrops, Shopify | lớp riêng trong `adapters.py` | HTTP, không được thì Chromium của worker |
| Web lạ | `HtmlAdapter` | HTTP > Chromium của worker > Chrome thường |

- **DANH MỤC**: `Crawler.gs` gắn `#danhmuc=<từ khoá>` vào link. `category_url` đổi thành link tìm kiếm theo thứ tự: `search_url` > thay tham số tìm kiếm có sẵn trong link > mẫu có sẵn (SIHI, Taobao) > báo lỗi, không đoán.
- **Web cần đăng nhập**: `HtmlAdapter.to_chrome` gọi `Bridge.request(kind='page')`. Tiện ích chờ cấp quyền, chờ đăng nhập, cuộn hết trang rồi gửi HTML đã bỏ script và ô nhập liệu về 127.0.0.1. Chờ người dùng `VERIFY_S` = 30 phút, xong thì tính lại giờ đọc trang.
- **Dừng / lỗi giữa trang** (Taobao, 1688): lưu phần đã đọc với `partial=True`. QUÉT TIẾP làm lại đúng trang đó, bỏ qua sản phẩm đã lưu.
- **QUÉT TIẾP web khác**: tangma bỏ qua nhóm đã có. Shopify và web lạ đi tiếp từ trang sau. Yupoo, Nike, justdrops quét lại từ đầu, chỉ thêm / cập nhật. QUÉT TIẾP không đánh dấu REMOVED.
- **SIHI lưu từng đợt**: cứ 10 sản phẩm (`SAVE_EVERY`) trả 1 `PageResult(partial=True)` để ghi Sheet ngay, hết trang thì ghi phần còn lại rồi sang trang sau, đúng khoảng O / P.
- **SIHI QUÉT TIẾP**: đọc lại danh sách từ trang O, bỏ qua mọi sản phẩm đã lưu của link đó. Không dùng mốc trang, nên sản phẩm lỗi ở trang trước vẫn được lấy.
- **SIHI**: sản phẩm lặp giữa các trang chỉ đọc 1 lần. 1 sản phẩm lỗi thì bỏ qua và báo PARTIAL kèm ID, 5 lỗi liên tiếp thì lưu rồi dừng.
- **AI nhóm ảnh** (`album53.py`): mỗi sản phẩm chỉ hỏi AI 1 lần, chờ tối đa 40 giây. Lỗi 2 lần liên tiếp thì nghỉ AI 10 phút, trong lúc đó tách riêng từng lựa chọn.
- **1 link lỗi bất ngờ**: ghi FAILED, worker chạy tiếp link sau.
- **Tiến độ** (`progress.py`): ghi `trang 2/3 | SP 8/48 | đã lưu 40 sản phẩm` vào STATUS của CRAWLER CONTROL và ô N1 của PYTHON QUEUE, 15 giây / lần và sau mỗi lần lưu.
- **Dừng**: chỉ qua cột STATUS của PYTHON QUEUE (`STOP_REQUESTED`, `CANCELLED`).
- **Hàng đợi**: worker ghi theo số dòng, nên không dọn hàng đợi khi có link đang chạy.

**Test**: chạy từng file `tests/test_*.py` bằng `.venv\Scripts\python.exe`, `tests/test_*.js` bằng `node`. Đặt `PLAYWRIGHT_BROWSERS_PATH` như trong config.bat trước.

## Nhật ký đổi logic
- 2026-12-18: SIHI lưu sau mỗi 10 sản phẩm; QUÉT TIẾP bỏ qua mọi sản phẩm đã lưu và quay lại lấy sản phẩm lỗi; STATUS ghi rõ trang / sản phẩm / đã lưu.
- 2026-12-18: AI miễn phí quá tải không còn làm mỗi sản phẩm chờ 2,5 phút.
- 2026-12-18: gộp HUONG_DAN_54.txt và HUONG_DAN_57.txt vào file này.
- 2026-12-18 (V5.8): sửa worker sập lặp do thiếu `progress55.py`, thay bằng `progress.py`; bỏ sheet CRAWLER PROGRESS / COMMANDS; thêm cột DANH MỤC; web cần đăng nhập đọc bằng Chrome thường; lưu phần đã đọc khi dừng hoặc lỗi giữa trang; SIHI bỏ qua sản phẩm lỗi và sản phẩm lặp.
- 2026-12-18 (V5.7): thêm SIHI.
