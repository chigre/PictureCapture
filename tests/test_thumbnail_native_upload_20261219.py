"""Native private thumbnail upload avoids a copy without changing Tk pixels."""
from contextlib import closing
import tkinter as tk

import pytest
from PIL import Image, ImageTk

from picture_capture.thumbnail.tasks import ThumbnailResult, release_collected_thumbnail
from picture_capture.ui import page_thumbnails as ui


@pytest.mark.parametrize("size",[(86,120),(120,86),(12,16)])
@pytest.mark.parametrize("width",[40,80,120])
@pytest.mark.parametrize("owned",[False,True])
def test_native_thumbnail_upload_pixel_parity(size,width,owned):
    try:
        root=tk.Tk()
    except tk.TclError:
        pytest.skip("requires Tk display")
    try:
        root.withdraw()
        with closing(Image.effect_noise(size,40)) as mono, closing(mono.convert("RGB")) as source:
            source.putpixel((0,0),(10,80,200))
            before=source.tobytes()
            with closing(source.copy()) as old:
                old.thumbnail(ui.preview_bounds(width),Image.Resampling.LANCZOS)
                expected=ImageTk.PhotoImage(old,master=root)
            result=ThumbnailResult(1,0,(),source,owns_image=owned)
            actual=ui._thumbnail_photo(result,width,root)
            with closing(ImageTk.getimage(expected)) as a, closing(ImageTk.getimage(actual)) as b:
                assert (a.mode,a.size,a.tobytes())==(b.mode,b.size,b.tobytes())
            if not owned:
                assert source.size==size and source.tobytes()==before
            release_collected_thumbnail(result)
            if owned:
                with pytest.raises(ValueError,match="closed"):
                    source.getpixel((0,0))
            del expected,actual
    finally:
        root.destroy()


@pytest.mark.parametrize("owned",[False,True])
@pytest.mark.parametrize("failure",[False,True])
def test_alternate_photo_factory_receives_only_private_copy(monkeypatch,owned,failure):
    with closing(Image.new("RGB",(86,120),"red")) as source:
        seen=[]
        def photo(image,**kwargs):
            seen.append(image)
            if failure:
                raise ValueError("upload failed")
            return "photo"
        monkeypatch.setattr(ui.ImageTk,"PhotoImage",photo)
        result=ThumbnailResult(1,0,(),source,owns_image=owned)
        if failure:
            with pytest.raises(ValueError,match="upload failed"):
                ui._thumbnail_photo(result,40,None)
        else:
            assert ui._thumbnail_photo(result,40,None)=="photo"
        assert seen and seen[0] is not source
        with pytest.raises(ValueError,match="closed"):
            seen[0].getpixel((0,0))
        assert source.size==(86,120)
        assert source.getpixel((0,0))==(255,0,0)
