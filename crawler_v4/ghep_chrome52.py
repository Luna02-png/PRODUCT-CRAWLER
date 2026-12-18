from pathlib import Path
import secrets
import re
folder=Path(__file__).resolve().parent/'Chrome52'
assert (folder/'worker.js').is_file() and (folder/'manifest.json').is_file()
key=folder/'pair.js'
if not key.exists():
    with key.open('x',encoding='ascii') as output:
        output.write('const PAIR="'+secrets.token_hex(32)+'";')
if not re.fullmatch(r'const PAIR="[a-f0-9]{64}";',key.read_text(encoding='ascii').strip()):
    raise ValueError('Khóa ghép nối sai định dạng. Kiểm tra Chrome52/pair.js.')
print('Đã tạo hoặc giữ khóa ghép nối. Không chia sẻ pair.js.')
print('Mở chrome://extensions trong Chrome thường, bật Developer mode và chọn Load unpacked.')
print('Chọn thư mục:',folder)
