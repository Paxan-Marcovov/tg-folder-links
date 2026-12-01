"""Рисует icon.ico (папка + звено цепи) — запуск: python make_icon.py"""
from PIL import Image, ImageDraw
S = 512
im = Image.new("RGBA", (S, S), (0, 0, 0, 0))
d = ImageDraw.Draw(im)
d.rounded_rectangle((16, 16, S - 16, S - 16), 110, fill=(42, 125, 246))
# папка
d.rounded_rectangle((96, 150, 250, 210), 22, fill=(255, 214, 102))
d.rounded_rectangle((96, 180, 416, 380), 30, fill=(255, 196, 61))
# звено цепи
for (x, y) in ((205, 280), (305, 280)):
    d.rounded_rectangle((x - 62, y - 34, x + 62, y + 34), 34, outline=(255, 255, 255), width=22)
im.save("icon.ico", sizes=[(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)])
im.resize((256, 256), Image.LANCZOS).save("docs/icon.png")
