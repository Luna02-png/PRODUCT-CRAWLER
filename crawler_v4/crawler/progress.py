"""Tiến độ của công việc đang chạy. Không tạo sheet riêng: ghi vào cột STATUS của CRAWLER CONTROL
và ô nhịp tim PYTHON QUEUE!N1 (menu "Xem tiến độ" đọc ô này). Lệnh dừng đi qua cột STATUS của PYTHON QUEUE."""
import time

LABELS = (('TRANG', 'trang '), ('SẢN_PHẨM', 'SP '), ('TIẾN_ĐỘ', ''), ('ĐÃ_LƯU', 'đã lưu '), ('THÔNG_BÁO', ''))


class Progress:
    EVERY = 15.0            # giây giữa 2 lần ghi, để không vượt hạn mức Google Sheets

    def __init__(self, worker, job):
        self.worker, self.job = worker, job
        self.fields, self.last = {}, 0.0

    def text(self):
        parts = [label + str(self.fields[k]) for k, label in LABELS if self.fields.get(k) not in (None, '')]
        return ' | '.join(parts)

    def state(self):
        """Phải bắt đầu bằng 'ĐANG QUÉT': menu KIỂM TRA WORKER dựa vào chữ này."""
        return 'ĐANG QUÉT ' + ' | '.join(x for x in (self.text(), str(self.job.get('url', ''))[:120]) if x)

    def emit(self, force=False, **fields):
        self.fields.update(fields)
        if not force and time.monotonic() - self.last < self.EVERY:
            return
        self.last = time.monotonic()
        try:
            self.worker.book.heartbeat(self.state(), force=True)
            self.worker.book.control_update(self.job.get('control_row'), status='RUNNING | ' + self.text()[:200])
        except Exception as exc:          # tiến độ chỉ để xem, không được làm hỏng việc quét
            self.worker.say(f'(không ghi được tiến độ: {type(exc).__name__})')
