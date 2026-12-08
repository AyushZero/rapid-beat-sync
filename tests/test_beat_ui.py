import time
from pathlib import Path
from PIL import Image
from PySide6.QtCore import Qt,QPoint
from PySide6.QtWidgets import QApplication,QFileDialog
from PySide6.QtTest import QTest
import pytest
from rapid_beat_sync.model import Project,Item
from rapid_beat_sync.beat_model import BeatProject,BeatClip
from rapid_beat_sync.beat_app import BeatWindow,STYLE

def test_new_project_archives_unnamed_work_without_save_dialog(app,tmp_path):
    w=BeatWindow(recover=False); w.recovery=tmp_path/'recovery.beat.json'; w.project=BeatProject(duration=3,end=3,markers=[1,2],clips=[BeatClip(Item('old.jpg','photo'))]); w.refresh(); w.show()
    try:
        w.new(); wait(app,lambda:not w.project.clips)
        assert not w.project.audio and w.project.markers==[] and w.project.assignments==[]
        assert w.path is None and w.history==[] and w.canvas.image is None
        assert BeatProject.load(w.last_project_backup).markers==[1,2]
        w.save_pool.waitForDone(); assert not BeatProject.load(w.recovery).clips
    finally: w.close()

@pytest.fixture(scope='module')
def app():
    a=QApplication.instance() or QApplication([])
    a.setStyleSheet(STYLE)
    return a

def wait(app,condition):
    until=time.monotonic()+8
    while time.monotonic()<until:
        app.processEvents()
        if condition(): return
        time.sleep(.02)
    assert condition()

def test_beat_window_markers_undo_and_import(app,tmp_path,monkeypatch):
    photo=tmp_path/'photo.jpg'
    Image.new('RGB',(200,100),'orange').save(photo)
    rapid=Project(items=[Item(str(photo),'photo',rotation=90,x=.15),Item('excluded.jpg','photo',excluded=True)])
    rapid.save(tmp_path/'rapid.json')
    w=BeatWindow(recover=False)
    w.recovery=tmp_path/'recovery.beat.json'
    w.path=str(tmp_path/'saved.beat.json')
    w.project=BeatProject(duration=3,end=3)
    w.refresh(); w.resize(1450,680); w.show()
    try:
        monkeypatch.setattr(QFileDialog,'getOpenFileName',lambda *args,**kwargs:(str(tmp_path/'rapid.json'),''))
        w.import_rapid()
        assert len(w.project.clips)==1
        assert w.project.clips[0].item.rotation==90 and w.project.clips[0].item.x==.15
        w.add_marker(.5); w.add_marker(1); w.add_marker(1.5)
        assert w.project.markers==[.5,1,1.5]
        w.move_marker(1,1.1)
        w.undo(); assert w.project.markers==[.5,1,1.5]
        w.undo(redo=True); assert w.project.markers==[.5,1.1,1.5]
        w.remove_marker(1); assert w.project.markers==[.5,1.5]
        w.repeat.setChecked(True)
        w.tick(.1)
        wait(app,lambda:w.canvas.image is not None)
        app.processEvents()
        assert w.clock.mapTo(w,QPoint(0,w.clock.height())).y()<=w.height()
        assert w.project.schedule()[-1].end==3
    finally: w.close()
    saved=BeatProject.load(tmp_path/'saved.beat.json')
    assert saved.markers==[.5,1.5] and len(saved.clips)==1
    assert Project.load(tmp_path/'rapid.json')==rapid

def test_music_playback_tapping_and_preview_selection(app,tmp_path):
    import wave
    audio=tmp_path/'music.wav'
    with wave.open(str(audio),'wb') as f:
        f.setnchannels(1); f.setsampwidth(2); f.setframerate(22050); f.writeframes(b'\0\0'*22050*3)
    photo=tmp_path/'image.png'
    Image.new('RGB',(160,100),'red').save(photo)
    w=BeatWindow(recover=False)
    w.recovery=tmp_path/'recovery.beat.json'
    w.show(); w.activateWindow()
    try:
        w.analyze(str(audio),replace=True)
        wait(app,lambda:w.analysis is not None and not w.job_cancel and w.audio.duration()>0)
        w.project.clips=[BeatClip(Item(str(photo),'photo')),BeatClip(Item(str(photo),'photo'))]
        w.add_marker(.5); w.add_marker(1)
        w.seek(.7)
        assert w.selected==1
        assert w.current_clip().item is w.canvas.item
        w.wave.setFocus()
        wait(app,lambda:w.isActiveWindow())
        QTest.keyClick(w.wave,Qt.Key.Key_B)
        assert any(abs(t-.7)<.02 for t in w.project.markers)
        w.play_pause()
        # Music continues beyond scheduled media, allowing further manual taps.
        wait(app,lambda:w.position()>1.2)
        QTest.keyClick(w.wave,Qt.Key.Key_B)
        assert w.project.markers[-1]>1.1
        w.pause()
    finally: w.close()

def test_recommendations_and_manual_lock(app,tmp_path):
    w=BeatWindow(recover=False); w.recovery=tmp_path/'recovery.json'
    video=BeatClip(Item('four.mp4','video',duration=4))
    photo=BeatClip(Item('photo.jpg','photo'))
    w.project=BeatProject(duration=5,end=5,markers=[4],clips=[photo,video])
    w.refresh()
    try:
        assert w.project.assignments[0].source_id==video.item.id
        assert w.recommendations.itemData(0)==video.item.id
        w.recommendations.setCurrentIndex(1)
        w.assign_recommendation()
        assert w.project.assignments[0].locked
        assert w.project.assignments[0].source_id==photo.item.id
        w.add_marker(2)
        assert w.project.assignments[0].source_id==photo.item.id
    finally: w.close()
