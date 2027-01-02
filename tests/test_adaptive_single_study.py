"""Proxy negative windows contain ink and are separated from labelled starts."""
from pathlib import Path
import sys

from PIL import Image,ImageDraw

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"scripts"))
from learn_adaptive_single import proxy_body_rows


def test_proxy_controls_exclude_labelled_starts_and_blank_rows():
    with Image.new("L",(300,400),255) as image:
        draw=ImageDraw.Draw(image)
        for y in (50,110,180,250):
            for x in (10,50,90,130):
                draw.rectangle((x,y,x+15,y+20),fill=0)
        starts=proxy_body_rows(image,left=0,width=300,anchors=[48,178],reference=32)
        assert starts==[107,247]
