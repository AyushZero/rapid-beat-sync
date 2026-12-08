import copy
import json
import threading
import wave
from pathlib import Path
import numpy as np
import pytest
from PIL import Image,ImageChops,ImageStat
from rapid_beat_sync.model import Item
from rapid_beat_sync.beat_model import BeatProject,BeatClip,beat_grid,source_time
from rapid_beat_sync.beat_audio import analyze_audio,detect_beats,scene_cuts
from rapid_beat_sync.beat_export import BeatExporter
from rapid_beat_sync.media import binary,run,probe,video_frame
from rapid_beat_sync.export import Cancelled

def make_audio(path,duration=4,clicks=True):
    rate=22050
    samples=np.zeros(round(duration*rate),dtype=np.float32)
    if clicks:
        pulse=np.sin(np.arange(round(.025*rate))*2*np.pi*1000/rate)*np.exp(-np.arange(round(.025*rate))/(rate*.005))*.8
        for t in np.arange(.25,duration,.5):
            start=round(t*rate)
            samples[start:start+len(pulse)]+=pulse[:len(samples)-start]
    with wave.open(str(path),'wb') as output:
        output.setnchannels(1); output.setsampwidth(2); output.setframerate(rate)
        output.writeframes((samples*32767).astype('<i2').tobytes())
    return path

def test_grid_and_absolute_frame_boundaries():
    markers=beat_grid(0,10,137,.12)
    p=BeatProject(duration=10,end=10,markers=markers,fps=30,
        clips=[BeatClip(Item('photo.jpg','photo'))],repeat=True)
    slots=p.schedule()
    assert slots[0].start_frame==0 and slots[-1].end_frame==300
    assert sum(s.end_frame-s.start_frame for s in slots)==300
    for left,right in zip(slots,slots[1:]): assert left.end_frame==right.start_frame
    for slot in slots[:-1]: assert min(abs(slot.end-t) for t in markers)<=1/60+.000001

def test_clip_spans_and_unused_media():
    p=BeatProject(duration=4,start=.5,end=3.5,markers=[1,1.5,2,2.5,3],
        clips=[BeatClip(Item('a.jpg','photo'),2),BeatClip(Item('b.jpg','photo'),3)])
    slots=p.schedule()
    assert [(s.start,s.end) for s in slots]==[(.5,1.5),(1.5,3)]
    p.repeat=True
    assert p.schedule()[-1].end==3.5

def test_colliding_markers_do_not_create_zero_frames():
    p=BeatProject(duration=1,end=1,markers=[0,.001,.012,.015,.016,.5,1],repeat=True,
        clips=[BeatClip(Item('a.jpg','photo'))])
    assert all(s.end_frame>s.start_frame for s in p.schedule())
    p.normalize_markers()
    assert p.markers==[0,.012,.5,1]

def test_beat_persistence_and_video_timing(tmp_path):
    item=Item('source.mp4','video',duration=3,trim_start=1,trim_end=2,x=.2,rotation=90)
    p=BeatProject(audio='song.wav',duration=5,start=0,end=4,markers=[2],clips=[BeatClip(item)])
    slot=p.schedule()[0]
    assert source_time(slot,1.5)==pytest.approx(2-1/30)
    p.clips[0].timing='fit'
    assert source_time(p.schedule()[0],1)==1.5
    path=tmp_path/'test.beat.json'
    p.save(path)
    assert BeatProject.load(path)==p
    assert not path.with_suffix('.json.tmp').exists()

def test_audio_analysis_detects_clicks_and_silence(tmp_path):
    analysis=analyze_audio(make_audio(tmp_path/'clicks.wav'))
    beats=detect_beats(analysis)
    assert analysis['duration']==pytest.approx(4,abs=.01)
    assert len(beats)==8
    assert all(abs(found-target)<.06 for found,target in zip(beats,np.arange(.25,4,.5)))
    assert len(analysis['wave'])<500
    silence=analyze_audio(make_audio(tmp_path/'silence.wav',clicks=False))
    assert detect_beats(silence)==[]

@pytest.fixture
def beat_media(tmp_path):
    audio=make_audio(tmp_path/'music.wav')
    photo=tmp_path/'red.png'
    Image.new('RGB',(160,100),'red').save(photo)
    video=tmp_path/'two-scenes.mp4'
    run([binary('ffmpeg'),'-v','error','-f','lavfi','-i','color=red:size=160x100:rate=30:duration=1',
        '-f','lavfi','-i','color=blue:size=160x100:rate=30:duration=1',
        '-filter_complex','[0:v][1:v]concat=n=2:v=1:a=0[v]','-map','[v]',
        '-c:v','libx264','-pix_fmt','yuv420p',str(video)])
    return audio,photo,Item(str(video),'video',width=160,height=100,duration=2)

def test_scene_detection(beat_media):
    _,_,video=beat_media
    cuts=scene_cuts(video)
    assert len(cuts)==1 and cuts[0]==pytest.approx(1,abs=.04)

@pytest.mark.parametrize('timing',['hold','fit'])
def test_actual_beat_export_frame_count_and_video_speed(beat_media,tmp_path,timing):
    audio,photo,video=beat_media
    p=BeatProject(audio=str(audio),duration=4,start=.25,end=1.25,markers=[.75],width=160,height=100,fps=30,
                  clips=[BeatClip(Item(str(photo),'photo')),BeatClip(video,timing=timing)])
    output=tmp_path/'beat.mp4'
    BeatExporter(p,threading.Event()).render(output)
    metadata=json.loads(run([binary('ffprobe'),'-v','error','-show_streams','-of','json',str(output)]))
    v=next(s for s in metadata['streams'] if s['codec_type']=='video')
    assert int(v['nb_frames'])==30
    assert probe(str(output))[3]
    last=video_frame(str(output),.9,160).getpixel((80,50))
    if timing=='hold': assert last[0]>220 and last[2]<30
    else: assert last[2]>220 and last[0]<30

def test_short_video_freezes_and_existing_output_protected(beat_media,tmp_path):
    audio,_,video=beat_media
    video.trim_start=1.7; video.trim_end=1.9
    p=BeatProject(audio=str(audio),duration=4,end=1,width=160,height=100,clips=[BeatClip(video)])
    path=tmp_path/'held.mp4'
    BeatExporter(p,threading.Event()).render(path)
    image=video_frame(str(path),.9,160)
    assert image.getpixel((80,50))[2]>220
    with pytest.raises(ValueError): BeatExporter(p,threading.Event()).render(path)

def test_cancel_before_export(beat_media,tmp_path):
    audio,photo,_=beat_media
    p=BeatProject(audio=str(audio),duration=4,end=1,clips=[BeatClip(Item(str(photo),'photo'))])
    cancel=threading.Event(); cancel.set()
    with pytest.raises(Cancelled): BeatExporter(p,cancel).render(tmp_path/'cancelled.mp4')
    assert not (tmp_path/'cancelled.mp4').exists()
