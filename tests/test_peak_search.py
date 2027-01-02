import numpy as np
import pytest

from picture_capture.detection.peak_search import suppressed_peaks


def legacy(scores, *, dx, dy, threshold, limit):
    for _ in range(limit):
        y,x=np.unravel_index(int(np.argmax(scores)),scores.shape)
        score=float(scores[y,x])
        if score<threshold:
            break
        yield score,x,y
        scores[max(0,y-dy):y+dy+1,max(0,x-dx):x+dx+1]=-1.


@pytest.mark.parametrize('shape', [(1,1),(64,10),(128,10),(129,10),(257,17),(1001,203)])
@pytest.mark.parametrize('dx,dy', [(0,0),(3,4),(16,70)])
def test_exact_parity(shape,dx,dy):
    rng=np.random.default_rng(1234)
    a=rng.integers(-10,11,size=shape).astype(np.float32)/10
    b=a.copy()
    kwargs=dict(dx=dx,dy=dy,threshold=.6,limit=201)
    assert list(suppressed_peaks(a,**kwargs))==list(legacy(b,**kwargs))
    np.testing.assert_array_equal(a,b)


def test_block_ties_and_threshold_boundary():
    a=np.zeros((257,12),dtype=np.float32)
    a[63,5]=a[64,5]=a[129,1]=a[256,11]=.75
    b=a.copy()
    kwargs=dict(dx=1,dy=1,threshold=.75,limit=201)
    assert list(suppressed_peaks(a,**kwargs))==list(legacy(b,**kwargs))==[(.75,5,63),(.75,1,129),(.75,11,256)]
    np.testing.assert_array_equal(a,b)


def test_ambiguity_extra_peak_is_visible():
    a=np.ones((300,1),dtype=np.float32)
    result=list(suppressed_peaks(a,dx=0,dy=0,threshold=.6,limit=201))
    assert len(result)==201 and result[-1]==(1.,0,200)


def test_empty_map():
    assert list(suppressed_peaks(np.empty((0,0)),dx=1,dy=1,threshold=.6,limit=201))==[]


def test_noncontiguous_view():
    a=np.ones((260,18),dtype=np.float32)[:,::2]
    b=a.copy()
    kwargs=dict(dx=3,dy=4,threshold=.6,limit=201)
    assert list(suppressed_peaks(a,**kwargs))==list(legacy(b,**kwargs))
    np.testing.assert_array_equal(a,b)
