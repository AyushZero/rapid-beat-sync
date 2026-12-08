from dataclasses import asdict
import json
from rapid_beat_sync.beat_model import BeatProject,BeatClip,Assignment
from rapid_beat_sync.model import Item

def test_v1_migration_preserves_sequence_and_repeat(tmp_path):
    p=BeatProject(duration=6,end=6,markers=[1,2,3,4,5],repeat=True,
        clips=[BeatClip(Item('a.jpg','photo'),2),BeatClip(Item('b.mp4','video',duration=1))])
    expected=[(s.index,s.start_frame,s.end_frame) for s in p.schedule()]
    data=asdict(p); data.pop('assignments'); data.pop('auto_fill')
    path=tmp_path/'old.json'
    path.write_text(json.dumps({'version':1,'type':'rapid-beat-sync',**data}))
    migrated=BeatProject.load(path)
    assert not migrated.auto_fill and all(a.locked for a in migrated.assignments)
    assert [(s.index,s.start_frame,s.end_frame) for s in migrated.schedule()]==expected
    migrated.save(tmp_path/'new.json')
    assert BeatProject.load(tmp_path/'new.json')==migrated

def test_unassigned_intervals_are_represented():
    p=BeatProject(duration=2,end=2,markers=[1],assignments=[Assignment()])
    slots=p.schedule()
    assert len(slots)==2 and all(s.clip is None for s in slots)

def test_global_matching_reserves_exact_long_match_and_uses_images():
    from rapid_beat_sync.matching import match
    short=BeatClip(Item('s.mp4','video',duration=2))
    long=BeatClip(Item('l.mp4','video',duration=4))
    photo=BeatClip(Item('a.jpg','photo'))
    p=BeatProject(duration=7,end=7,markers=[3,7-1],clips=[long,short,photo])
    # Intervals 3,3,1: globally both videos go to the 3-second slots; image fills 1s.
    match(p)
    assert {a.source_id for a in p.assignments[:2]}=={short.item.id,long.item.id}
    assert p.assignments[2].source_id==photo.item.id

def test_nearest_video_even_short_slots_lock_and_reuse():
    from rapid_beat_sync.matching import match
    video=BeatClip(Item('v.mp4','video',duration=.2))
    photo=BeatClip(Item('a.jpg','photo'))
    p=BeatProject(duration=1,end=1,markers=[.2,.5,.8],clips=[video,photo])
    match(p)
    assert p.assignments[0].source_id==video.item.id
    assert sum(a.source_id is None for a in p.assignments)==2
    p.assignments[1].source_id=video.item.id; p.assignments[1].locked=True
    match(p)
    assert p.assignments[1].source_id==video.item.id and p.assignments[0].source_id==photo.item.id
    p.repeat=True; match(p)
    assert all(a.source_id for a in p.assignments)

def test_export_refuses_unassigned_before_encoding(tmp_path):
    import threading
    import pytest
    from rapid_beat_sync.beat_export import BeatExporter
    p=BeatProject(duration=1,end=1,assignments=[Assignment()])
    with pytest.raises(ValueError,match='no media'): BeatExporter(p,threading.Event()).render(tmp_path/'out.mp4')


def test_global_assignment_beats_greedy_and_image_reuse():
    from rapid_beat_sync.matching import match
    four=BeatClip(Item('four.mp4','video',duration=4))
    five=BeatClip(Item('five.mp4','video',duration=5))
    p=BeatProject(duration=9.6,end=9.6,markers=[4.6],clips=[five,four])
    match(p)
    # Greedy would use 5s for 4.6s, leaving 4s for 5s (1.4s total error).
    assert [a.source_id for a in p.assignments]==[four.item.id,five.item.id]
    photo=BeatClip(Item('photo.jpg','photo'))
    p=BeatProject(duration=3,end=3,markers=[1,2],clips=[photo],repeat=True)
    match(p); assert [a.source_id for a in p.assignments]==[photo.item.id]*3
