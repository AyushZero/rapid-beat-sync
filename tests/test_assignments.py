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
