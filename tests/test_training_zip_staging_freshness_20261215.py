import os
from pathlib import Path
from zipfile import ZipFile
import pytest
from picture_capture.training.zip_publish import make_training_zip

@pytest.mark.parametrize('existing',[False,True])
@pytest.mark.parametrize('fault',['rewrite','replace','unlink'])
def test_modified_staging_cannot_publish(tmp_path, monkeypatch, existing, fault):
    stage=tmp_path/'stage'; stage.mkdir()
    source=stage/'scan.bin'; source.write_bytes(b'initial content')
    target=tmp_path/'dataset.zip'
    if existing: target.write_bytes(b'previous archive')
    real_write=ZipFile.write
    def write(self, filename, *args, **kwargs):
        result=real_write(self,filename,*args,**kwargs)
        if Path(filename)==source:
            if fault=='rewrite':
                info=source.stat(); source.write_bytes(b'changed content, longer'); os.utime(source,ns=(info.st_atime_ns,info.st_mtime_ns))
            elif fault=='replace':
                other=tmp_path/'replacement'; other.write_bytes(b'replacement content'); other.replace(source)
            else: source.unlink()
        return result
    monkeypatch.setattr(ZipFile,'write',write)
    with pytest.raises(OSError):
        make_training_zip(stage,target)
    if existing: assert target.read_bytes()==b'previous archive'
    else: assert not target.exists()
    assert not list(tmp_path.glob('.*.tmp'))

def test_stable_staging_preserves_bytes(tmp_path):
    stage=tmp_path/'stage'; stage.mkdir()
    files={'a.bin':b'a'*4000,'中 文.txt':'詞條'.encode(),'nested/page.json':b'{}'}
    for name,data in files.items():
        path=stage/name; path.parent.mkdir(parents=True,exist_ok=True); path.write_bytes(data)
    result=make_training_zip(stage,tmp_path/'dataset.zip')
    with ZipFile(result) as z:
        assert {name:z.read(name) for name in z.namelist()}==files
    assert not list(tmp_path.glob('.*.tmp'))
