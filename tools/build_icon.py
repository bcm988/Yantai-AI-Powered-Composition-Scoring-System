from pathlib import Path

from PIL import Image, ImageDraw


root = Path(__file__).resolve().parents[1]
image = Image.new("RGBA", (256, 256))
drawing = ImageDraw.Draw(image)
drawing.rounded_rectangle((8, 8, 248, 248), radius=62, fill="#216b55")
drawing.polygon([(66, 178), (83, 126), (166, 43), (210, 87), (127, 170)], outline="#ffffff", fill="#ffffff")
drawing.polygon([(83, 151), (88, 132), (166, 54), (198, 87), (120, 165), (101, 171)], fill="#216b55")
drawing.line([(143, 76), (175, 108)], fill="#ffffff", width=9)
drawing.line([(68, 204), (191, 204)], fill="#ffffff", width=10)
destination = root / "assets" / "yantai.ico"
destination.parent.mkdir(parents=True, exist_ok=True)
image.save(destination, format="ICO", sizes=[(16, 16), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)])
