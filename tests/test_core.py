import json
import math
from pathlib import Path
import pytest
from PIL import Image
from rapid_beat_sync.geometry import placement
from rapid_beat_sync.model import Item, Project, discover
from rapid_beat_sync.media import render_photo, read_photo

def test_fill_center_and_fit():
    p = placement(400,200,100,100)
    assert (p.width,p.height,p.left,p.top)==(200,100,-50,0)
    p = placement(400,200,100,100,mode='fit')
    assert (p.width,p.height,p.left,p.top)==(100,50,0,25)

@pytest.mark.parametrize('rotation',[0,90,180,270,-90,450])
def test_rotations(rotation):
    p = placement(400,200,100,100,rotation)
    assert (p.width,p.height)==((100,200) if rotation%180 else (200,100))

def test_zoom_and_position():
    p = placement(400,200,100,100,90,2,.25,-.1)
    assert (p.width,p.height,p.left,p.top)==(200,400,-25,-160)

@pytest.mark.parametrize('args',[(0,1,1,1),(1,1,1,1,45),(1,1,1,1,0,0),(1,1,1,1,0,float('nan'))])
def test_invalid_geometry(args):
    with pytest.raises(ValueError): placement(*args)

def test_trim_bounds():
    item = Item('v.mp4','video',duration=10)
    item.set_trim(-2,50)
    assert (item.trim_start,item.trim_end,item.length())==(0,10,10)
    item.set_trim(8,3)
    assert 0<item.length()<.002
    item.set_trim(2,7)
    assert item.length()==5

def test_duration_override():
    item = Item('a.jpg','photo')
    assert item.length()==.2
    item.photo_duration=.125
    assert item.length(1)==.125

def test_project_roundtrip_atomic(tmp_path):
    item = Item(str(tmp_path/'日本 memories.jpg'),'photo',width=400,height=200,x=.3,rotation=90,reviewed=True)
    second = Item('video.mov','video',trim_start=1,trim_end=3,duration=5,mute=True)
    project = Project(items=[second,item],current=item.id,music='song.wav',photo_duration=.3)
    path = tmp_path/'project.json'
    project.save(path)
    loaded = Project.load(path)
    assert loaded==project
    loaded.items[1].excluded=True
    loaded.save(path)
    assert Project.load(path).items[1].excluded
    assert not path.with_suffix('.json.tmp').exists()

def test_unknown_version(tmp_path):
    path = tmp_path/'bad.json'
    path.write_text('{"version": 99}')
    with pytest.raises(ValueError): Project.load(path)

def test_discovery_and_duplicates(tmp_path):
    (tmp_path/'nested').mkdir()
    for name in ['a.JPG','nested/a.JPG','日本.MOV','ignore.txt']:
        (tmp_path/name).touch()
    items = discover(tmp_path)
    assert len(items)==3
    assert len({i.id for i in items})==3
    assert sum(i.kind=='video' for i in items)==1

def test_exif_orientation(tmp_path):
    image = Image.new('RGB',(80,40),'red')
    exif = image.getexif()
    exif[274]=6
    path = tmp_path/'exif.jpg'
    image.save(path,exif=exif)
    preview,size = read_photo(path)
    assert size==(40,80)
    assert preview.size==size

def test_clockwise_rotation_pixels(tmp_path):
    image = Image.new('RGB',(40,20),'blue')
    image.paste('red',(0,0,20,20))
    path = tmp_path/'two.png'
    image.save(path)
    item = Item(str(path),'photo',rotation=90)
    result = render_photo(item,20,40)
    assert result.getpixel((10,5))==(255,0,0)
    assert result.getpixel((10,35))==(0,0,255)

def test_fit_black_and_pan(tmp_path):
    path = tmp_path/'wide.png'
    Image.new('RGB',(40,20),'red').save(path)
    item = Item(str(path),'photo',mode='fit')
    result = render_photo(item,40,40)
    assert result.getpixel((20,0))==(0,0,0)
    assert result.getpixel((20,20))==(255,0,0)
    item.x=2
    assert render_photo(item,40,40).getbbox() is None

def test_preview_downsampling_preserves_original_dimensions(tmp_path):
    path=tmp_path/'large.jpg'
    image=Image.new('RGB',(4000,2000),'blue')
    exif=Image.Exif()
    exif[274]=6
    image.save(path,exif=exif)
    preview,size=read_photo(path,400)
    assert size==(2000,4000)
    assert preview.width<=400 and preview.height<=400

def test_heic_and_webp(tmp_path):
    pytest.importorskip('pillow_heif')
    for ext,format in (('heic','HEIF'),('webp','WEBP')):
        path=tmp_path/f'sample.{ext}'
        Image.new('RGB',(80,60),'red').save(path,format=format)
        image,size=read_photo(path)
        assert size==(80,60)
        assert image.getpixel((20,20))[0]>240
