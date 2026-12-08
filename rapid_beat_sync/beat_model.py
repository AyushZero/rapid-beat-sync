"""Non-destructive beat projects and globally quantized cut timing."""
from dataclasses import dataclass, field, asdict
import copy
import json
import math
import os
from pathlib import Path
from .model import Item

@dataclass
class BeatClip:
    item: Item
    beats: int = 1
    timing: str = 'hold'

@dataclass
class Assignment:
    source_id: str | None = None
    beats: int = 1
    locked: bool = False

@dataclass
class Slot:
    clip: BeatClip | None
    index: int
    start_frame: int
    end_frame: int
    fps: int
    @property
    def start(self): return self.start_frame/self.fps
    @property
    def end(self): return self.end_frame/self.fps
    @property
    def duration(self): return (self.end_frame-self.start_frame)/self.fps

@dataclass
class BeatProject:
    audio: str = ''
    duration: float = 0
    markers: list[float] = field(default_factory=list)
    clips: list[BeatClip] = field(default_factory=list)
    start: float = 0
    end: float = 0
    width: int = 1080
    height: int = 1920
    fps: int = 30
    music_volume: float = 1
    repeat: bool = False
    assignments: list[Assignment] = field(default_factory=list)
    auto_fill: bool = True

    def boundaries(self):
        first,last=round(self.start*self.fps),round(min(self.end,self.duration)*self.fps)
        return sorted({first,last,*[round(t*self.fps) for t in self.markers if self.start<t<self.end]})

    def assignment_schedule(self,complete=False):
        if self.end<=self.start: return []
        bounds=self.boundaries()
        mapping={c.item.id:(n,c) for n,c in enumerate(self.clips)}
        slots=[]; boundary=0; n=0
        while boundary<len(bounds)-1:
            if n<len(self.assignments): assignment=self.assignments[n]
            elif complete: assignment=Assignment()
            elif self.repeat and self.assignments: assignment=self.assignments[n%len(self.assignments)]
            else: break
            index,clip=mapping.get(assignment.source_id,(-1,None))
            stop=min(boundary+assignment.beats,len(bounds)-1)
            slots.append(Slot(clip,index,bounds[boundary],bounds[stop],self.fps))
            boundary=stop; n+=1
        return slots

    def normalize_markers(self):
        values = sorted({round(float(t),6) for t in self.markers if math.isfinite(t) and 0<=t<=self.duration})
        self.markers=[]
        for value in values:
            if not self.markers or value-self.markers[-1]>=.01:
                self.markers.append(value)

    def schedule(self):
        """Round absolute boundaries, never each clip duration (no accumulated drift)."""
        if self.assignments:
            return self.assignment_schedule(complete=self.auto_fill)
        if not self.clips or self.end<=self.start: return []
        first,last=round(self.start*self.fps),round(min(self.end,self.duration)*self.fps)
        boundaries=sorted({first,last,*[round(t*self.fps) for t in self.markers if self.start<t<self.end]})
        boundaries=[f for f in boundaries if first<=f<=last]
        slots=[]
        boundary=0
        index=0
        while boundary<len(boundaries)-1 and (self.repeat or index<len(self.clips)):
            clip=self.clips[index%len(self.clips)]
            stop=min(boundary+max(1,clip.beats),len(boundaries)-1)
            slots.append(Slot(clip,index%len(self.clips),boundaries[boundary],boundaries[stop],self.fps))
            boundary=stop
            index+=1
        return slots

    def save(self,path):
        target=Path(path)
        target.parent.mkdir(parents=True,exist_ok=True)
        temp=target.with_suffix(target.suffix+'.tmp')
        with temp.open('w',encoding='utf-8') as stream:
            json.dump({'type':'rapid-beat-sync','version':2,**asdict(self)},stream,ensure_ascii=False,indent=2)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temp,target)

    @classmethod
    def load(cls,path):
        data=json.loads(Path(path).read_text(encoding='utf-8'))
        version=data.pop('version',None)
        if data.pop('type',None)!='rapid-beat-sync' or version not in (1,2):
            raise ValueError('This is not a supported Beat Sync project')
        data['clips']=[BeatClip(Item(**entry['item']),entry.get('beats',1),entry.get('timing','hold')) for entry in data['clips']]
        if version==1:
            data['auto_fill']=False
            data['assignments']=[Assignment(c.item.id,c.beats,True) for c in data['clips']]
        else:
            data['assignments']=[Assignment(**a) for a in data.get('assignments',[])]
        project=cls(**data)
        if any(not isinstance(a.beats,int) or not 1<=a.beats<=64 for a in project.assignments):
            raise ValueError('Invalid interval span')
        if project.fps not in (24,25,30,60) or any(not isinstance(v,int) or v<2 or v>8192 or v%2 for v in (project.width,project.height)):
            raise ValueError('Invalid output format')
        if not all(math.isfinite(t) for t in (project.duration,project.start,project.end,project.music_volume)) or not 0<=project.start<=project.end<=project.duration or not 0<=project.music_volume<=2:
            raise ValueError('Invalid audio range')
        for clip in project.clips:
            if not isinstance(clip.beats,int) or not 1<=clip.beats<=64 or clip.timing not in ('hold','fit'):
                raise ValueError('Invalid clip timing')
            i=clip.item
            if i.kind not in ('photo','video') or i.mode not in ('fit','fill') or i.rotation%90 or not all(math.isfinite(v) for v in (i.x,i.y,i.zoom,i.trim_start,i.duration)) or not .1<=i.zoom<=8:
                raise ValueError('Invalid source transform')
            if i.trim_start<0 or (i.trim_end is not None and (not math.isfinite(i.trim_end) or i.trim_end<i.trim_start)):
                raise ValueError('Invalid source trim')
        project.normalize_markers()
        return project

def source_time(slot,timestamp):
    item=slot.clip.item
    if item.frame_time is not None: return item.frame_time
    local=max(0,min(slot.duration,timestamp-slot.start))
    length=item.length()
    if slot.clip.timing=='fit' and slot.duration>0:
        local*=length/slot.duration
    return item.trim_start+min(local,max(0,length-1/slot.fps))

def beat_grid(start,end,bpm,offset=0):
    if not all(math.isfinite(v) for v in (start,end,bpm,offset)) or bpm<=0:
        raise ValueError('BPM must be positive')
    step=60/bpm
    first=offset+math.ceil((start-offset)/step)*step
    count=max(0,math.floor((end-first)/step)+1)
    if count>100000: raise ValueError('Too many grid markers')
    return [round(first+n*step,6) for n in range(count)]
