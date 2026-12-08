"""Minimum-total-error matching of source video lengths to unlocked intervals."""
import numpy as np
from scipy.optimize import linear_sum_assignment
from .beat_model import Assignment

def alternatives(project,slot):
    videos=[c for c in project.clips if not c.item.is_photo and c.item.length()>0 and not c.item.error]
    videos.sort(key=lambda c:(abs(c.item.length()-slot.duration),project.clips.index(c)))
    return videos+[c for c in project.clips if c.item.is_photo and not c.item.error]

def match(project,force=False):
    if not project.auto_fill and not force: return
    slots=project.assignment_schedule(complete=True)
    project.assignments=project.assignments[:len(slots)]
    while len(project.assignments)<len(slots): project.assignments.append(Assignment())
    mapping={c.item.id:c for c in project.clips}
    reserved={a.source_id for a in project.assignments if a.locked and a.source_id in mapping}
    free=[n for n,a in enumerate(project.assignments) if not a.locked]
    for n in free: project.assignments[n].source_id=None
    videos=[c for c in project.clips if c.item.id not in reserved and not c.item.is_photo and c.item.length()>0 and not c.item.error]
    photos=[c for c in project.clips if c.item.id not in reserved and c.item.is_photo and not c.item.error]
    if videos and free:
        costs=np.abs(np.array([c.item.length() for c in videos])[:,None]-np.array([slots[n].duration for n in free])[None,:])
        rows,columns=linear_sum_assignment(costs)
        for r,c in zip(rows,columns): project.assignments[free[c]].source_id=videos[r].item.id
    remaining=[n for n in free if project.assignments[n].source_id is None]
    for n,clip in zip(remaining,photos): project.assignments[n].source_id=clip.item.id
    if project.repeat:
        remaining=[n for n in free if project.assignments[n].source_id is None]
        for offset,n in enumerate(remaining):
            ranked=alternatives(project,slots[n])
            if ranked:
                only_photos=all(c.item.is_photo for c in ranked)
                project.assignments[n].source_id=ranked[offset%len(ranked) if only_photos else 0].item.id
