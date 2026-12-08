"""Independent native Beat Sync workspace; never writes a Rapid Batch project."""
import copy
import sys
import threading
import time
import uuid
from pathlib import Path
from PySide6.QtCore import Qt,QTimer,QUrl,QEvent,QThreadPool
from PySide6.QtGui import QPixmap,QIcon
from PySide6.QtMultimedia import QMediaPlayer,QAudioOutput,QVideoSink
from PySide6.QtWidgets import (QApplication,QMainWindow,QWidget,QVBoxLayout,QHBoxLayout,QLabel,
    QPushButton,QFileDialog,QMessageBox,QComboBox,QSpinBox,QDoubleSpinBox,QCheckBox,QListWidget,
    QListWidgetItem,QAbstractItemView,QFormLayout,QScrollArea,QSlider,QScrollBar,QLineEdit,
    QAbstractSpinBox,QDialog,QDialogButtonBox,QProgressBar,QSizePolicy)
from .ui_common import STYLE,button,number
from .project_switch import preserve_and_reset,shortcut
from .model import Project,PHOTOS,VIDEOS
from .file_actions import selected_media
from .beat_model import BeatProject,BeatClip,beat_grid,source_time
from .beat_audio import analyze_audio,detect_beats,suggested_bpm,scene_cuts
from .beat_export import BeatExporter
from .beat_waveform import Waveform
from .workers import Task,PreviewLoader
from .widgets import Canvas
from .export import Cancelled
from .matching import match,alternatives

class ClipList(QListWidget):
    from PySide6.QtCore import Signal
    reordered=Signal()
    def __init__(self):
        super().__init__()
        self.setDragDropMode(QAbstractItemView.DragDropMode.InternalMove)
        self.setDefaultDropAction(Qt.DropAction.MoveAction)
    def dropEvent(self,event):
        super().dropEvent(event)
        self.reordered.emit()

class BeatWindow(QMainWindow):
    def __init__(self,path=None,recover=True):
        super().__init__()
        self.setWindowTitle('Rapid Batch • Beat Sync')
        self.resize(1400,850)
        self.project=BeatProject()
        self.path=None
        self.recovery=Path(__file__).resolve().parent.parent/'.state'/'beat-sync.recovery.json'
        self.analysis=None
        self.history=[]
        self.future=[]
        self.gesture=None
        self.syncing=False
        self.selected=0
        self.interval_index=0
        self.slots=[]
        self.preview_slot=None
        self.preview_key=None
        self.epoch=0
        self.jobs=set()
        self.job_cancel=None
        self.pool=QThreadPool(self)
        self.pool.setMaxThreadCount(2)
        self.save_pool=QThreadPool(self)
        self.save_pool.setMaxThreadCount(1)
        self.loader=PreviewLoader(self)
        self.loader.ready.connect(self.preview_ready)
        self.audio=QMediaPlayer(self)
        self.audio_output=QAudioOutput(self)
        self.audio.setAudioOutput(self.audio_output)
        self.audio.positionChanged.connect(self.audio_position_changed)
        self.audio.errorOccurred.connect(lambda _,message:self.statusBar().showMessage('Audio playback: '+message,15000))
        self.video=QMediaPlayer(self)
        self.sink=QVideoSink(self)
        self.video.setVideoSink(self.sink)
        self.sink.videoFrameChanged.connect(self.video_frame)
        self.video.errorOccurred.connect(lambda _,message:self.statusBar().showMessage('Video preview: '+message,15000))
        self.anchor_position=0
        self.anchor_time=time.monotonic()
        self.save_timer=QTimer(self)
        self.save_timer.setSingleShot(True)
        self.save_timer.setInterval(400)
        self.save_timer.timeout.connect(self.save)
        self.build_ui()
        self.timer=QTimer(self)
        self.timer.setInterval(33)
        self.timer.timeout.connect(self.tick)
        self.timer.start()
        QApplication.instance().installEventFilter(self)
        self.refresh()
        if path: self.open_path(path)
        elif recover and self.recovery.exists(): self.open_path(str(self.recovery),recovery=True)

    def build_ui(self):
        center=QWidget()
        self.setCentralWidget(center)
        root=QVBoxLayout(center)
        top=QHBoxLayout()
        title=QLabel('BEAT SYNC'); title.setObjectName('title'); top.addWidget(title)
        shortcut(self,self.new)
        for text,fn in [('New project',self.new),('Load music',self.load_music),('Add media',self.add_media),
                        ('Import Rapid project',self.import_rapid),('Open',self.open_dialog),('Save',self.save_as)]:
            top.addWidget(button(text,fn))
        top.addStretch()
        top.addWidget(button('Export MP4',self.export,True))
        root.addLayout(top)
        self.audio_name=QLabel('Load music → mark beats → add media → preview → export')
        root.addWidget(self.audio_name)
        middle=QHBoxLayout()
        left=QVBoxLayout()
        left.addWidget(QLabel('MEDIA POOL  •  drag to reorder fallback priority'))
        self.clip_list=ClipList()
        self.clip_list.setMinimumWidth(270)
        self.clip_list.setMaximumWidth(360)
        self.clip_list.currentRowChanged.connect(self.select_clip)
        self.clip_list.reordered.connect(self.reorder)
        left.addWidget(self.clip_list,1)
        controls=QHBoxLayout()
        controls.addWidget(button('↑',lambda:self.move_clip(-1)))
        controls.addWidget(button('↓',lambda:self.move_clip(1)))
        controls.addWidget(button('Remove',self.remove_clip))
        left.addLayout(controls)
        left.addWidget(button('Split selected video at scene cuts',self.split_video))
        middle.addLayout(left)
        self.canvas=Canvas()
        self.canvas.message='Add photos or video clips'
        self.canvas.begin.connect(self.begin_gesture)
        self.canvas.change.connect(self.crop_change)
        self.canvas.end.connect(self.end_gesture)
        middle.addWidget(self.canvas,1)
        sidebar=QWidget()
        form=QFormLayout(sidebar)
        self.automatic=QCheckBox('Auto-fill unlocked intervals')
        self.automatic.toggled.connect(lambda value:self.setting('auto_fill',value))
        form.addRow(self.automatic)
        self.interval=QComboBox()
        self.interval.currentIndexChanged.connect(self.choose_interval)
        form.addRow('Beat interval',self.interval)
        self.locked=QCheckBox('Lock this assignment')
        self.locked.toggled.connect(self.lock_interval)
        form.addRow(self.locked)
        self.recommendations=QComboBox()
        self.recommendations.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.recommendations.setMinimumContentsLength(10)
        form.addRow('Recommended',self.recommendations)
        form.addRow(button('Use selected match + lock',self.assign_recommendation))
        self.span=QSpinBox(); self.span.setRange(1,64)
        self.span.valueChanged.connect(lambda value:self.edit_clip('beats',value))
        form.addRow('Beats per clip',self.span)
        form.addRow(button('Apply beat span to all',self.span_all))
        self.timing=QComboBox(); self.timing.addItems(['Original speed · trim / hold','Fit whole clip · change speed'])
        self.timing.currentIndexChanged.connect(lambda index:self.edit_clip('timing','hold' if index==0 else 'fit'))
        form.addRow(self.timing)
        self.source_in=number(0,864000,.01,3)
        self.source_out=number(0,864000,.01,3)
        self.source_in.valueChanged.connect(self.trim_changed)
        self.source_out.valueChanged.connect(self.trim_changed)
        form.addRow('Source in (s)',self.source_in)
        form.addRow('Source out (s)',self.source_out)
        form.addRow(button('Rotate 90°',self.rotate))
        form.addRow(button('Toggle fit / fill',self.fit_fill))
        self.repeat=QCheckBox('Allow automatic media reuse')
        self.repeat.toggled.connect(lambda value:self.setting('repeat',value))
        form.addRow(self.repeat)
        self.range_start=number(0,3600,.1,3)
        self.range_end=number(0,3600,.1,3)
        self.range_start.valueChanged.connect(self.range_changed)
        self.range_end.valueChanged.connect(self.range_changed)
        form.addRow('Music start (s)',self.range_start)
        form.addRow('Music end (s)',self.range_end)
        self.resolution=QComboBox()
        for label,w,h in [('9:16 · 1080×1920',1080,1920),('16:9 · 1920×1080',1920,1080),('1:1 · 1080×1080',1080,1080),('4:5 · 1080×1350',1080,1350),('9:16 · 540×960',540,960),('16:9 · 960×540',960,540)]:
            self.resolution.addItem(label,(w,h))
        self.resolution.currentIndexChanged.connect(self.resolution_changed)
        form.addRow('Output',self.resolution)
        self.fps=QComboBox(); self.fps.addItems(['24','25','30','60']); self.fps.setCurrentText('30')
        self.fps.currentTextChanged.connect(lambda value:self.setting('fps',int(value)))
        form.addRow('FPS',self.fps)
        self.volume=number(0,1,.05); self.volume.setValue(1)
        self.volume.valueChanged.connect(lambda value:self.setting('music_volume',value))
        form.addRow('Music volume',self.volume)
        help_label=QLabel('Space  Play / pause\nB  Tap beat at playhead\n← / →  Step one frame\nDelete  Remove selected beat\nCtrl+Z / Ctrl+Shift+Z  Undo / redo\n\nMusic is the output soundtrack.\nSource video audio is muted.')
        help_label.setWordWrap(True); form.addRow(help_label)
        for combo in sidebar.findChildren(QComboBox):
            combo.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
            combo.setMinimumContentsLength(10); combo.setMinimumWidth(0)
            combo.setSizePolicy(QSizePolicy.Policy.Expanding,QSizePolicy.Policy.Fixed)
        scroll=QScrollArea(); scroll.setWidgetResizable(True); scroll.setFixedWidth(310); scroll.setWidget(sidebar)
        middle.addWidget(scroll)
        root.addLayout(middle,1)
        self.wave=Waveform()
        self.wave.seek.connect(self.seek)
        self.wave.add.connect(self.add_marker)
        self.wave.move.connect(self.move_marker)
        self.wave.remove.connect(self.remove_marker)
        self.wave.select.connect(self.marker_selected)
        self.wave.zoom.connect(lambda direction:self.zoom.setValue(self.zoom.value()+direction*8))
        root.addWidget(self.wave)
        self.scrollbar=QScrollBar(Qt.Orientation.Horizontal)
        self.scrollbar.valueChanged.connect(self.scroll_wave)
        root.addWidget(self.scrollbar)
        beat_controls=QHBoxLayout()
        beat_controls.addWidget(button('Play / pause',self.play_pause))
        beat_controls.addWidget(button('Tap beat  ·  B',lambda:self.add_marker(self.position())))
        beat_controls.addWidget(button('Detect beats',self.detect))
        beat_controls.addWidget(QLabel('Sensitivity'))
        self.sensitivity=number(.3,3,.1); self.sensitivity.setValue(1)
        beat_controls.addWidget(self.sensitivity)
        beat_controls.addWidget(button('BPM grid',self.grid_dialog))
        beat_controls.addWidget(button('Clear beats',self.clear_markers))
        self.marker_time=number(0,3600,.01,3)
        self.marker_time.valueChanged.connect(lambda value:self.move_marker(self.wave.selected,value) if not self.syncing else None)
        beat_controls.addWidget(QLabel('Selected (s)')); beat_controls.addWidget(self.marker_time)
        beat_controls.addWidget(QLabel('Zoom'))
        self.zoom=QSlider(Qt.Orientation.Horizontal); self.zoom.setRange(0,100); self.zoom.setMaximumWidth(110)
        self.zoom.valueChanged.connect(self.zoom_wave)
        beat_controls.addWidget(self.zoom)
        root.addLayout(beat_controls)
        bottom=QHBoxLayout()
        self.summary=QLabel(); self.summary.setSizePolicy(QSizePolicy.Policy.Ignored,QSizePolicy.Policy.Preferred)
        bottom.addWidget(self.summary,1)
        self.clock=QLabel('0.000 s'); bottom.addWidget(self.clock)
        self.progress=QProgressBar(); self.progress.setMaximumWidth(220); self.progress.hide(); bottom.addWidget(self.progress)
        self.cancel_button=button('Cancel task',self.cancel_task); self.cancel_button.hide(); bottom.addWidget(self.cancel_button)
        root.addLayout(bottom)

    def error(self,message):
        QMessageBox.warning(self,'Beat Sync',message)

    def background(self,fn,callback,pool=None,error=None):
        task=Task(fn); self.jobs.add(task)
        task.signals.result.connect(callback)
        task.signals.error.connect(error or self.error)
        task.signals.done.connect(lambda:self.jobs.discard(task))
        (pool or self.pool).start(task)
        return task

    def long_task(self,fn,done,label):
        if self.job_cancel: return
        self.job_cancel=threading.Event()
        cancel=self.job_cancel
        self.pause()
        self.progress.setRange(0,0); self.progress.show(); self.cancel_button.show()
        self.statusBar().showMessage(label)
        task=Task(lambda:None)
        def run_task():
            try: return (True,fn(cancel,task.signals.progress.emit))
            except Cancelled: return (False,None)
        task.fn=run_task
        def finish(result):
            self.job_cancel=None; self.progress.hide(); self.cancel_button.hide()
            success,value=result
            if success: done(value)
            else: self.statusBar().showMessage('Task cancelled',10000)
        def failed(message):
            finish((False,None)); self.error(message)
        task.signals.result.connect(finish); task.signals.error.connect(failed)
        task.signals.progress.connect(self.task_progress)
        task.signals.done.connect(lambda:self.jobs.discard(task))
        self.jobs.add(task); self.pool.start(task)

    def task_progress(self,index,total,name,eta):
        self.progress.setRange(0,total); self.progress.setValue(index)
        self.statusBar().showMessage(f'{index}/{total}  {name}  •  about {eta:.0f}s remaining')

    def cancel_task(self):
        if self.job_cancel: self.job_cancel.set()

    def change(self,fn):
        if self.syncing: return
        before=copy.deepcopy(self.project)
        fn()
        self.project.normalize_markers()
        if self.project!=before:
            self.history.append(before); self.history=self.history[-60:]; self.future=[]
            self.refresh(); self.save_timer.start()

    def undo(self,redo=False):
        source,target=(self.future,self.history) if redo else (self.history,self.future)
        if not source: return
        target.append(copy.deepcopy(self.project)); self.project=source.pop()
        self.preview_key=None; self.loader.cache.clear(); self.loader.bytes=0
        self.refresh(); self.save_timer.start(); self.tick()

    def setting(self,key,value):
        self.change(lambda:setattr(self.project,key,value))

    def current_clip(self):
        return self.project.clips[self.selected] if 0<=self.selected<len(self.project.clips) else None

    def refresh(self):
        self.syncing=True
        p=self.project
        match(p)
        self.slots=p.schedule()
        self.canvas.cw,self.canvas.ch=p.width,p.height
        self.clip_list.blockSignals(True); self.clip_list.clear()
        starts={}
        for slot in self.slots: starts.setdefault(slot.index,slot)
        for index,clip in enumerate(p.clips):
            slot=starts.get(index)
            timing=f'{slot.start:.2f}–{slot.end:.2f}s' if slot else 'outside music range'
            entry=QListWidgetItem(f'{index+1:03d}  {Path(clip.item.path).name}\n{clip.beats} beat(s)  •  {timing}')
            entry.setData(Qt.ItemDataRole.UserRole,clip.item.id)
            entry.setToolTip(clip.item.path)
            self.clip_list.addItem(entry)
        self.selected=max(0,min(self.selected,len(p.clips)-1))
        self.clip_list.setCurrentRow(self.selected); self.clip_list.blockSignals(False)
        clip=self.current_clip()
        if clip:
            self.span.setValue(clip.beats); self.timing.setCurrentIndex(0 if clip.timing=='hold' else 1)
            self.source_in.setValue(clip.item.trim_start)
            self.source_out.setValue(clip.item.trim_end if clip.item.trim_end is not None else clip.item.duration)
        for control in (self.span,self.timing): control.setEnabled(clip is not None)
        for control in (self.source_in,self.source_out): control.setEnabled(clip is not None and not clip.item.is_photo)
        self.repeat.setChecked(p.repeat); self.range_start.setValue(p.start); self.range_end.setValue(p.end)
        self.automatic.setChecked(p.auto_fill)
        self.interval.clear()
        for n,slot in enumerate(self.slots):
            self.interval.addItem(f'{n+1}: {slot.start:.2f}–{slot.end:.2f}s'+(' • UNASSIGNED' if slot.clip is None else ''))
        self.interval_index=max(0,min(self.interval_index,len(self.slots)-1))
        self.interval.setCurrentIndex(self.interval_index)
        self.refresh_recommendations()
        self.fps.setCurrentText(str(p.fps)); self.volume.setValue(p.music_volume)
        self.audio_output.setVolume(min(1,p.music_volume))
        index=next((n for n in range(self.resolution.count()) if tuple(self.resolution.itemData(n))==(p.width,p.height)),-1)
        if index<0:
            self.resolution.addItem(f'Imported · {p.width}×{p.height}',(p.width,p.height)); index=self.resolution.count()-1
        self.resolution.setCurrentIndex(index)
        self.audio_name.setText(Path(p.audio).name if p.audio else 'Load music → mark beats → add media → preview → export')
        self.wave.duration=p.duration; self.wave.markers=list(p.markers); self.wave.slots=self.slots
        self.wave.range_start=p.start; self.wave.range_end=p.end
        self.wave.selected=min(self.wave.selected,len(p.markers)-1)
        self.marker_time.setEnabled(self.wave.selected>=0)
        if self.wave.selected>=0: self.marker_time.setValue(p.markers[self.wave.selected])
        duration=self.slots[-1].end-self.slots[0].start if self.slots else 0
        blanks=sum(s.clip is None for s in self.slots)
        self.summary.setText(f'{len(p.markers)} beats • {len(p.clips)} sources • {len(self.slots)} slots • {blanks} unassigned • {duration:.3f}s output')
        self.syncing=False
        self.zoom_wave()
        self.canvas.update()

    def save(self):
        self.save_timer.stop()
        snapshot=copy.deepcopy(self.project)
        paths=[self.recovery]
        if self.path and Path(self.path)!=self.recovery: paths.append(Path(self.path))
        self.background(lambda:[snapshot.save(path) for path in paths],lambda _:None,pool=self.save_pool,
                        error=lambda message:self.statusBar().showMessage('SAVE FAILED: '+message))

    def save_as(self):
        path,_=QFileDialog.getSaveFileName(self,'Save Beat Sync project',self.path or 'montage.beat.json','Beat Sync (*.beat.json)')
        if path:
            if not path.lower().endswith('.json'): path+='.beat.json'
            if Path(path).resolve() in {Path(i.item.path).resolve() for i in self.project.clips} or (self.project.audio and Path(path).resolve()==Path(self.project.audio).resolve()):
                self.error('Project files must be separate from source media.'); return
            self.path=path; self.save()

    def new(self):
        if self.job_cancel:
            self.statusBar().showMessage('Finish or cancel the current operation before starting a new project.',10000); return
        def reset():
            self.pause(); self.epoch+=1; self.project=BeatProject(); self.path=None; self.analysis=None
            self.history=[]; self.future=[]; self.wave.wave=[]; self.preview_key=None; self.selected=0; self.interval_index=0
            self.audio.setSource(QUrl()); self.video.setSource(QUrl()); self.canvas.image=None; self.canvas.item=None
            self.loader.cache.clear(); self.loader.bytes=0; self.refresh(); self.seek(0); self.save()
        preserve_and_reset(self,self.project,self.path,self.recovery,bool(self.project.clips or self.project.audio),'.beat.json',reset,self.error)

    def open_dialog(self):
        if self.job_cancel: return
        path,_=QFileDialog.getOpenFileName(self,'Open Beat Sync project','','Beat Sync (*.beat.json *.json)')
        if path: self.open_path(path)

    def open_path(self,path,recovery=False):
        try: project=BeatProject.load(path)
        except Exception as exc: self.error(str(exc)); return
        self.pause(); self.epoch+=1
        self.project=project; self.path=None if recovery else path
        self.history=[]; self.future=[]; self.analysis=None; self.wave.wave=[]; self.preview_key=None
        self.audio.setSource(QUrl.fromLocalFile(project.audio) if project.audio else QUrl())
        self.refresh(); self.seek(project.start)
        if project.audio: self.analyze(project.audio,replace=False)

    def load_music(self):
        if self.job_cancel: return
        path,_=QFileDialog.getOpenFileName(self,'Load music','','Audio / video (*.mp3 *.wav *.flac *.m4a *.aac *.ogg *.mp4 *.mov);;All files (*)')
        if path: self.analyze(path,replace=True)

    def analyze(self,path,replace):
        epoch=self.epoch
        def done(analysis):
            if epoch!=self.epoch: return
            if replace:
                # A different soundtrack establishes a new marker timeline.
                self.project.audio=str(Path(path).resolve()); self.project.duration=analysis['duration']
                self.project.start=0; self.project.end=analysis['duration']; self.project.markers=[]
                self.history=[]; self.future=[]
                self.audio.setSource(QUrl.fromLocalFile(self.project.audio))
            self.analysis=analysis
            self.wave.wave=analysis['wave']; self.wave.wave_hop=analysis['wave_hop']
            self.refresh(); self.seek(self.project.start); self.save()
            self.statusBar().showMessage('Waveform ready. Detect beats or press B while listening.'+(' Analysis limited to the first hour.' if analysis['limited'] else ''),15000)
        self.long_task(lambda cancel,progress:analyze_audio(path,cancel),done,'Decoding audio and building waveform…')

    def detect(self):
        if self.analysis is None:
            self.statusBar().showMessage('Load music and wait for its waveform first.',10000); return
        analysis=self.analysis; sensitivity=self.sensitivity.value(); epoch=self.epoch
        def done(markers):
            if epoch!=self.epoch: return
            self.change(lambda:setattr(self.project,'markers',markers))
            bpm=suggested_bpm(markers)
            self.statusBar().showMessage(f'{len(markers)} suggested onsets'+(f' • estimated {bpm} BPM' if bpm else '')+' • listen and edit; detection is approximate.',20000)
        self.long_task(lambda cancel,progress:detect_beats(analysis,sensitivity),done,'Finding suggested beats…')

    def add_marker(self,timestamp):
        if self.project.duration<=0: return
        self.change(lambda:self.project.markers.append(max(0,min(self.project.duration,timestamp))))
        self.wave.selected=min(range(len(self.project.markers)),key=lambda i:abs(self.project.markers[i]-timestamp))
        self.marker_selected(self.wave.selected)

    def move_marker(self,index,timestamp):
        if self.syncing or not 0<=index<len(self.project.markers): return
        def move(): self.project.markers[index]=max(0,min(self.project.duration,timestamp))
        self.change(move)
        if self.project.markers:
            self.wave.selected=min(range(len(self.project.markers)),key=lambda i:abs(self.project.markers[i]-timestamp))
            self.marker_selected(self.wave.selected)

    def remove_marker(self,index=None):
        if index is None: index=self.wave.selected
        if 0<=index<len(self.project.markers): self.change(lambda:self.project.markers.pop(index))

    def clear_markers(self): self.change(lambda:self.project.markers.clear())
    def marker_selected(self,index):
        self.syncing=True; self.wave.selected=index; self.marker_time.setEnabled(index>=0)
        if 0<=index<len(self.project.markers): self.marker_time.setValue(self.project.markers[index])
        self.syncing=False; self.wave.update()

    def grid_dialog(self):
        if not self.project.duration: return
        dialog=QDialog(self); dialog.setWindowTitle('Replace markers with a BPM grid')
        form=QFormLayout(dialog)
        bpm=number(20,400,.1); bpm.setValue(suggested_bpm(self.project.markers) or 120)
        offset=number(0,self.project.duration,.01,3); offset.setValue(self.position())
        form.addRow('BPM',bpm); form.addRow('Beat offset (s)',offset)
        form.addRow(QLabel('Replaces markers in the project. Ctrl+Z restores them.'))
        buttons=QDialogButtonBox(QDialogButtonBox.StandardButton.Ok|QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(dialog.accept); buttons.rejected.connect(dialog.reject); form.addRow(buttons)
        if dialog.exec(): self.change(lambda:setattr(self.project,'markers',beat_grid(0,self.project.duration,bpm.value(),offset.value())))

    def add_media(self):
        if self.job_cancel: return
        patterns=' '.join('*'+ext for ext in sorted(PHOTOS|VIDEOS))
        paths,_=QFileDialog.getOpenFileNames(self,'Add exported photos or videos','',f'Media ({patterns});;All files (*)')
        if not paths: return
        epoch=self.epoch
        def done(items):
            if epoch!=self.epoch: return
            self.change(lambda:self.project.clips.extend(BeatClip(item) for item in items))
            self.tick()
        self.long_task(lambda cancel,progress:selected_media(paths),done,'Reading media metadata…')

    def import_rapid(self):
        if self.job_cancel: return
        path,_=QFileDialog.getOpenFileName(self,'Import saved Rapid Batch project','','Rapid Batch (*.json)')
        if not path: return
        try: original=Project.load(path)
        except Exception as exc: self.error(str(exc)); return
        def add():
            if not self.project.clips: self.project.width,self.project.height=original.width,original.height
            for item in original.items:
                if item.excluded: continue
                item=copy.deepcopy(item); item.id=uuid.uuid4().hex
                self.project.clips.append(BeatClip(item))
        self.change(add); self.tick()

    def select_clip(self,index):
        if self.syncing or index<0: return
        self.selected=index; self.refresh()
        slot=next((slot for slot in self.slots if slot.index==index),None)
        if slot: self.pause(); self.seek(slot.start)

    def reorder(self):
        mapping={clip.item.id:clip for clip in self.project.clips}
        ids=[self.clip_list.item(n).data(Qt.ItemDataRole.UserRole) for n in range(self.clip_list.count())]
        if len(ids)==len(mapping) and set(ids)==set(mapping):
            self.change(lambda:setattr(self.project,'clips',[mapping[key] for key in ids])); self.preview_key=None

    def move_clip(self,direction):
        target=self.selected+direction
        if not 0<=target<len(self.project.clips): return
        def move():
            clip=self.project.clips.pop(self.selected); self.project.clips.insert(target,clip); self.selected=target
        self.change(move); self.preview_key=None

    def remove_clip(self):
        if self.current_clip(): self.change(lambda:self.project.clips.pop(self.selected)); self.preview_key=None; self.tick()

    def edit_clip(self,key,value):
        if key=='beats' and self.project.assignments and not self.syncing:
            index=min(self.interval_index,len(self.project.assignments)-1)
            self.change(lambda:setattr(self.project.assignments[index],'beats',value)); self.preview_key=None
            return
        clip=self.current_clip()
        if clip and not self.syncing:
            self.change(lambda:setattr(clip,key,value)); self.preview_key=None
    def span_all(self):
        value=self.span.value()
        self.change(lambda:[setattr(a,'beats',value) for a in (self.project.assignments or self.project.clips)])

    def refresh_recommendations(self):
        self.recommendations.clear()
        if not self.slots: self.locked.setChecked(False); return
        slot=self.slots[self.interval_index]
        assignment=self.project.assignments[self.interval_index] if self.interval_index<len(self.project.assignments) else None
        self.locked.setChecked(bool(assignment and assignment.locked))
        if assignment: self.span.setValue(assignment.beats)
        for clip in alternatives(self.project,slot):
            item=clip.item
            if item.is_photo: detail='image fallback'
            else:
                delta=item.length()-slot.duration
                detail=f'{item.length():.2f}s • '+(f'trim {delta:.2f}s' if delta>=0 else f'hold {-delta:.2f}s')
            self.recommendations.addItem(f'{Path(item.path).name} — {detail}',item.id)

    def choose_interval(self,index):
        if self.syncing or not 0<=index<len(self.slots): return
        self.interval_index=index
        self.syncing=True; self.refresh_recommendations(); self.syncing=False
        self.pause(); self.seek(self.slots[index].start)

    def lock_interval(self,value):
        if self.syncing or self.interval_index>=len(self.project.assignments): return
        self.change(lambda:setattr(self.project.assignments[self.interval_index],'locked',value))

    def assign_recommendation(self):
        identity=self.recommendations.currentData()
        if not identity or self.interval_index>=len(self.project.assignments): return
        def assign():
            a=self.project.assignments[self.interval_index]; a.source_id=identity; a.locked=True
        self.change(assign); self.preview_key=None; self.tick()
    def trim_changed(self):
        clip=self.current_clip()
        if not clip or clip.item.is_photo or self.syncing: return
        self.change(lambda:clip.item.set_trim(self.source_in.value(),self.source_out.value()))
        self.preview_key=None; self.loader.cache.clear(); self.loader.bytes=0
    def range_changed(self):
        if self.syncing: return
        def change():
            self.project.end=min(self.project.duration,self.range_end.value())
            self.project.start=min(self.project.end,self.range_start.value())
        self.change(change)
    def resolution_changed(self,index):
        if self.syncing: return
        def change(): self.project.width,self.project.height=self.resolution.itemData(index)
        self.change(change)
    def rotate(self):
        clip=self.current_clip()
        if clip: self.change(lambda:setattr(clip.item,'rotation',(clip.item.rotation+90)%360))
    def fit_fill(self):
        clip=self.current_clip()
        if clip: self.change(lambda:setattr(clip.item,'mode','fit' if clip.item.mode=='fill' else 'fill'))

    def begin_gesture(self):
        self.pause()
        self.gesture=copy.deepcopy(self.project)
    def crop_change(self,changes):
        if self.canvas.item:
            for key,value in changes.items(): setattr(self.canvas.item,key,value)
            self.canvas.update()
    def end_gesture(self):
        if self.gesture is not None and self.gesture!=self.project:
            self.history.append(self.gesture); self.history=self.history[-60:]; self.future=[]; self.save_timer.start()
        self.gesture=None

    def split_video(self):
        clip=self.current_clip()
        if not clip or clip.item.is_photo or self.job_cancel: return
        index=self.selected; item=copy.deepcopy(clip.item); epoch=self.epoch
        def done(cuts):
            if epoch!=self.epoch: return
            # Find by ID, so reordering while analyzing cannot replace another clip.
            current=next((n for n,c in enumerate(self.project.clips) if c.item.id==item.id),None)
            if current is None: return
            if not cuts: self.statusBar().showMessage('No hard scene cuts detected. You can still trim the clip manually.',15000); return
            boundaries=[item.trim_start,*cuts,item.trim_end if item.trim_end is not None else item.duration]
            clips=[]
            for a,b in zip(boundaries,boundaries[1:]):
                part=copy.deepcopy(item); part.id=uuid.uuid4().hex; part.trim_start=a; part.trim_end=b
                clips.append(BeatClip(part,clip.beats,clip.timing))
            def replace(): self.project.clips[current:current+1]=clips
            self.change(replace); self.preview_key=None
            self.statusBar().showMessage(f'Split into {len(clips)} scenes. Suggested cuts can be adjusted with source in/out.',15000)
        self.long_task(lambda cancel,progress:scene_cuts(item,cancel),done,'Detecting scene cuts in selected video…')

    def audio_position_changed(self,milliseconds):
        self.anchor_position=milliseconds/1000; self.anchor_time=time.monotonic()
    def position(self):
        if self.audio.playbackState()==QMediaPlayer.PlaybackState.PlayingState:
            return min(self.project.duration,self.anchor_position+time.monotonic()-self.anchor_time)
        return self.audio.position()/1000
    def pause(self):
        self.audio.pause(); self.video.pause()
    def play_pause(self):
        if not self.project.audio: return
        if self.audio.playbackState()==QMediaPlayer.PlaybackState.PlayingState: self.pause()
        else:
            end=self.project.end
            if self.position()<self.project.start or self.position()>=end-.01: self.seek(self.project.start)
            self.anchor_position=self.audio.position()/1000; self.anchor_time=time.monotonic(); self.audio.play()
    def seek(self,timestamp):
        value=max(0,min(self.project.duration,timestamp))
        self.audio.setPosition(round(value*1000)); self.anchor_position=value; self.anchor_time=time.monotonic()
        self.wave.position=value; self.tick(value)

    def tick(self,forced=None):
        if self.syncing: return
        position=self.position() if forced is None else forced
        end=self.project.end
        if self.audio.playbackState()==QMediaPlayer.PlaybackState.PlayingState and end>0 and position>=end:
            self.pause(); self.audio.setPosition(round(end*1000)); position=end
        self.wave.position=position; self.wave.update(); self.clock.setText(f'{position:.3f} s')
        if self.audio.playbackState()==QMediaPlayer.PlaybackState.PlayingState and not self.wave.view_start<=position<=self.wave.view_start+self.wave.view_length:
            self.scrollbar.setValue(round(position*1000))
        slot=next((s for s in self.slots if s.start<=position<s.end),None)
        if slot is None or slot.clip is None:
            self.video.pause()
            if self.preview_key is not None:
                self.preview_key=None; self.canvas.image=None; self.canvas.item=None; self.canvas.message='Unassigned interval — choose a recommended match' if slot else 'No media at this music position'; self.canvas.update()
            return
        self.preview_slot=slot
        interval_index=self.slots.index(slot)
        if interval_index!=self.interval_index:
            self.interval_index=interval_index
            self.syncing=True; self.interval.setCurrentIndex(interval_index); self.refresh_recommendations(); self.syncing=False
        if self.selected!=slot.index:
            self.selected=slot.index
            self.syncing=True
            self.clip_list.blockSignals(True); self.clip_list.setCurrentRow(slot.index); self.clip_list.blockSignals(False)
            self.span.setValue(self.project.assignments[interval_index].beats if interval_index<len(self.project.assignments) else slot.clip.beats)
            self.timing.setCurrentIndex(0 if slot.clip.timing=='hold' else 1)
            self.source_in.setValue(slot.clip.item.trim_start)
            self.source_out.setValue(slot.clip.item.trim_end if slot.clip.item.trim_end is not None else slot.clip.item.duration)
            for control in (self.source_in,self.source_out): control.setEnabled(not slot.clip.item.is_photo)
            self.syncing=False
        item=slot.clip.item
        key=(item.id,item.trim_start,item.trim_end,item.frame_time,slot.start_frame)
        if key!=self.preview_key:
            self.preview_key=key; self.video.stop(); self.video.setSource(QUrl())
            self.canvas.item=item; self.canvas.image=None; self.canvas.message='Loading media…'; self.canvas.update()
            neighbors=[item]
            n=self.slots.index(slot)
            if n+1<len(self.slots) and self.slots[n+1].clip is not None and self.slots[n+1].clip.item.id!=item.id: neighbors.append(self.slots[n+1].clip.item)
            self.loader.navigate(neighbors)
            if not item.is_photo: self.video.setSource(QUrl.fromLocalFile(item.path))
        else:
            self.canvas.item=item
        if not item.is_photo:
            target=source_time(slot,position)
            rate=item.length()/slot.duration if slot.clip.timing=='fit' else 1
            self.video.setPlaybackRate(rate)
            threshold=.10 if self.video.playbackState()==QMediaPlayer.PlaybackState.PlayingState else .001
            if abs(self.video.position()/1000-target)>threshold:
                self.video.setPosition(round(target*1000))
            holding=slot.clip.timing=='hold' and position-slot.start>=item.length()-1/slot.fps
            if self.audio.playbackState()==QMediaPlayer.PlaybackState.PlayingState and not holding: self.video.play()
            else: self.video.pause()

    def preview_ready(self,key,image,info,error):
        for clip in self.project.clips:
            if clip.item.id==key and info:
                clip.item.width,clip.item.height,clip.item.duration=info
        if self.canvas.item and self.canvas.item.id==key:
            # A background first-frame decode must not rewind an active video.
            if self.canvas.image is None or self.canvas.item.is_photo:
                self.canvas.image=image; self.canvas.message=error or ''; self.canvas.update()
        for n in range(self.clip_list.count()):
            entry=self.clip_list.item(n)
            if entry.data(Qt.ItemDataRole.UserRole)==key and image is not None:
                entry.setIcon(QIcon(QPixmap.fromImage(image.scaled(96,64,Qt.AspectRatioMode.KeepAspectRatio,Qt.TransformationMode.SmoothTransformation))))
    def video_frame(self,frame):
        if self.canvas.item and not self.canvas.item.is_photo and frame.isValid():
            image=frame.toImage()
            if not image.isNull(): self.canvas.image=image; self.canvas.update()

    def zoom_wave(self):
        full=max(1,self.project.duration)
        self.wave.view_length=max(.5,full/(2**(self.zoom.value()/12)))
        self.scrollbar.setRange(0,max(0,round((full-self.wave.view_length)*1000)))
        self.scrollbar.setPageStep(round(self.wave.view_length*1000))
        self.wave.view_start=self.scrollbar.value()/1000; self.wave.update()
    def scroll_wave(self,value):
        self.wave.view_start=value/1000; self.wave.update()

    def export(self):
        if self.job_cancel: return
        if not self.slots or not self.project.audio:
            self.error('Load music and add media before exporting.'); return
        path,_=QFileDialog.getSaveFileName(self,'Export beat-synced montage','beat-montage.mp4','MP4 (*.mp4)',options=QFileDialog.Option.DontConfirmOverwrite)
        if not path: return
        if not path.lower().endswith('.mp4'): path+='.mp4'
        snapshot=copy.deepcopy(self.project); self.save()
        self.long_task(lambda cancel,progress:BeatExporter(snapshot,cancel,progress).render(path),
                       lambda result:self.statusBar().showMessage('Export complete: '+result,30000),'Rendering beat-synced montage…')

    def eventFilter(self,watched,event):
        if event.type()!=QEvent.Type.KeyPress or QApplication.activeModalWidget() or not self.isActiveWindow(): return super().eventFilter(watched,event)
        if isinstance(QApplication.focusWidget(),(QLineEdit,QAbstractSpinBox,QComboBox,QSlider)): return super().eventFilter(watched,event)
        key,mods=event.key(),event.modifiers()
        if mods&Qt.KeyboardModifier.ControlModifier:
            if key==Qt.Key.Key_Z: self.undo(bool(mods&Qt.KeyboardModifier.ShiftModifier))
            elif key==Qt.Key.Key_S: self.save() if self.path else self.save_as()
            else: return False
            return True
        if mods&(Qt.KeyboardModifier.AltModifier|Qt.KeyboardModifier.MetaModifier): return False
        actions={Qt.Key.Key_Space:self.play_pause,Qt.Key.Key_B:lambda:self.add_marker(self.position()),
                 Qt.Key.Key_Delete:self.remove_marker,Qt.Key.Key_Left:lambda:self.seek(self.position()-1/self.project.fps),
                 Qt.Key.Key_Right:lambda:self.seek(self.position()+1/self.project.fps)}
        if key in actions:
            if not event.isAutoRepeat() or key in (Qt.Key.Key_Left,Qt.Key.Key_Right): actions[key]()
            return True
        return super().eventFilter(watched,event)

    def closeEvent(self,event):
        self.pause(); self.timer.stop(); self.cancel_task(); self.save()
        self.audio.stop(); self.audio.setSource(QUrl()); self.video.stop(); self.video.setSource(QUrl())
        self.loader.stop(); self.pool.clear(); self.pool.waitForDone(); self.save_pool.waitForDone()
        QApplication.instance().removeEventFilter(self)
        event.accept()

def main():
    app=QApplication(sys.argv); app.setApplicationName('RapidBeatSync'); app.setOrganizationName('RapidBatch')
    app.setStyle('Fusion'); app.setStyleSheet(STYLE)
    window=BeatWindow(sys.argv[1] if len(sys.argv)>1 else None); window.show()
    sys.exit(app.exec())

if __name__=='__main__': main()
