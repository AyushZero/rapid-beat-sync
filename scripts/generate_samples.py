"""Make a synthetic rhythm track, mixed media, and an editable Beat Sync project."""
import sys
import wave
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import numpy as np
from PIL import Image,ImageDraw
from rapid_beat_sync.model import Item
from rapid_beat_sync.beat_model import BeatProject,BeatClip
from rapid_beat_sync.media import binary,run

root=Path(sys.argv[1] if len(sys.argv)>1 else 'sample-media/beat-demo').resolve()
root.mkdir(parents=True,exist_ok=True)
rate=22050
seconds=8
t=np.arange(rate*seconds)/rate
samples=.08*np.sin(2*np.pi*220*t)
pulse=.7*np.sin(2*np.pi*1200*np.arange(round(rate*.04))/rate)*np.exp(-np.arange(round(rate*.04))/(rate*.008))
beats=np.arange(.25,seconds,.5)
for beat in beats:
    n=round(beat*rate)
    samples[n:n+len(pulse)]+=pulse
audio=root/'rhythm.wav'
with wave.open(str(audio),'wb') as output:
    output.setnchannels(1); output.setsampwidth(2); output.setframerate(rate)
    output.writeframes((samples*32767).astype('<i2').tobytes())
clips=[]
for n,color in enumerate(['#de8459','#499c91','#786ca8','#d196a3','#407eb0','#a5ab6b']):
    image=Image.new('RGB',(640,960),color)
    draw=ImageDraw.Draw(image)
    draw.rectangle((40,40,600,920),outline='#f4ead8',width=10)
    draw.text((70,90),f'BEAT / {n+1:02d}',fill='white',font_size=60)
    draw.ellipse((150,300,490,640),fill='#203348')
    path=root/f'{n+1:02d}.jpg'; image.save(path,quality=93)
    clips.append(BeatClip(Item(str(path),'photo',width=640,height=960)))
video=root/'motion.mp4'
run([binary('ffmpeg'),'-y','-v','error','-f','lavfi','-i','testsrc2=size=640x360:rate=30:duration=1.5',
     '-c:v','libx264','-pix_fmt','yuv420p',str(video)])
clips.insert(3,BeatClip(Item(str(video),'video',width=640,height=360,duration=1.5),beats=2))
project=BeatProject(audio=str(audio),duration=seconds,end=seconds,markers=beats.tolist(),
                    clips=clips,width=540,height=960,repeat=True)
project.save(root/'demo.beat.json')
print(root/'demo.beat.json')
