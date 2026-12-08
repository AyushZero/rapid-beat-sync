"""Frame-exact silent video segments; music is encoded once at final assembly."""
from pathlib import Path
import tempfile
import os
from .export import Exporter
from .media import probe,render_photo
from .geometry import ffmpeg_filter

class BeatExporter(Exporter):
    def render(self,target):
        p=self.project
        slots=p.schedule()
        if not slots: raise ValueError('Add media and choose a non-empty music range first')
        unassigned=sum(s.clip is None for s in slots)
        if unassigned: raise ValueError(f'{unassigned} intervals have no media. Add media, assign recommendations, or enable reuse.')
        if not p.audio or not Path(p.audio).is_file(): raise ValueError('Choose an existing music file')
        target=Path(target).resolve()
        if target.exists(): raise ValueError('Choose a new output filename; existing files are not overwritten')
        target.parent.mkdir(parents=True,exist_ok=True)
        total_frames=slots[-1].end_frame-slots[0].start_frame
        with tempfile.TemporaryDirectory(prefix='beat-sync-',dir=target.parent) as work:
            root=Path(work)
            for index,slot in enumerate(slots):
                self.check()
                item=slot.clip.item
                frames=slot.end_frame-slot.start_frame
                dest=root/f'{index:06d}.mp4'
                if item.is_photo:
                    still=root/'still.png'
                    render_photo(item,p.width,p.height).save(still)
                    args=['-loop','1','-framerate',str(p.fps),'-i',str(still)]
                else:
                    item.width,item.height,item.duration,_=probe(item.path)
                    length=item.length()
                    if length<=0: raise ValueError(f'Empty source trim: {item.path}')
                    take=length if slot.clip.timing=='fit' else min(length,slot.duration)
                    args=['-ss',str(item.trim_start),'-t',str(max(take,1/p.fps)),'-i',item.path]
                    transform=ffmpeg_filter(item,p.width,p.height)
                    speed=slot.duration/length if slot.clip.timing=='fit' else 1
                    args+=['-vf',f'{transform},setpts={speed}*(PTS-STARTPTS),fps={p.fps},tpad=stop_mode=clone:stop_duration={slot.duration}']
                args+=['-frames:v',str(frames),'-an','-c:v','libx264','-preset','fast','-crf','18',
                       '-pix_fmt','yuv420p','-video_track_timescale','90000',str(dest)]
                self.command(args)
                self.notify(index+1,len(slots)+1,Path(item.path).name)
            listing=root/'segments.txt'
            listing.write_text(''.join(f"file '{index:06d}.mp4'\n" for index in range(len(slots))),encoding='utf-8')
            result=root/'result.mp4'
            duration=total_frames/p.fps
            self.command(['-f','concat','-safe','0','-i',listing.name,'-ss',str(slots[0].start),'-i',p.audio,
                '-map','0:v:0','-map','1:a:0','-c:v','copy','-af',
                f'atrim=duration={duration},asetpts=PTS-STARTPTS,volume={p.music_volume},apad',
                '-t',str(duration),'-c:a','aac','-ar','48000','-ac','2','-movflags','+faststart',str(result)],cwd=root)
            self.check()
            os.replace(result,target)
            self.notify(len(slots)+1,len(slots)+1,target.name)
        return str(target)
