import math
from PySide6.QtCore import Qt,Signal,QRectF
from PySide6.QtGui import QPainter,QColor,QPen
from PySide6.QtWidgets import QWidget

class Waveform(QWidget):
    seek=Signal(float)
    add=Signal(float)
    move=Signal(int,float)
    remove=Signal(int)
    select=Signal(int)
    zoom=Signal(int)
    def __init__(self):
        super().__init__()
        self.setMinimumHeight(145)
        self.setMaximumHeight(210)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.duration=0
        self.view_start=0
        self.view_length=30
        self.position=0
        self.markers=[]
        self.selected=-1
        self.wave=[]
        self.wave_hop=.01
        self.slots=[]
        self.range_start=self.range_end=0
        self.drag=None
        self.drag_time=None
        self.setToolTip('Click: seek • Double-click: add beat • Drag marker: move • Right-click marker: delete • Wheel: zoom')

    def x(self,t): return (t-self.view_start)/max(.1,self.view_length)*self.width()
    def time_at(self,x): return max(0,min(self.duration,self.view_start+x/max(1,self.width())*self.view_length))
    def nearest(self,x):
        if not self.markers: return -1
        index=min(range(len(self.markers)),key=lambda i:abs(self.x(self.markers[i])-x))
        return index if abs(self.x(self.markers[index])-x)<9 else -1

    def paintEvent(self,event):
        p=QPainter(self)
        p.fillRect(self.rect(),QColor('#111720'))
        h=self.height()
        center=h*.50
        # Aggregate samples per screen pixel so zoomed-out views retain transients.
        p.setPen(QPen(QColor('#4b8f99'),1))
        for x in range(self.width()):
            a=max(0,int((self.view_start+x/self.width()*self.view_length)/self.wave_hop))
            b=min(len(self.wave),max(a+1,int((self.view_start+(x+1)/self.width()*self.view_length)/self.wave_hop)))
            if a<b:
                segment=self.wave[a:b]
                value=min(1,float(segment.max() if hasattr(segment,'max') else max(segment)))
                p.drawLine(x,int(center-value*h*.27),x,int(center+value*h*.27))
        p.setPen(QColor('#788ca7'))
        step=max(.1,10**math.floor(math.log10(max(.1,self.view_length/7))))
        if self.view_length/step>14: step*=2
        t=math.ceil(self.view_start/step)*step
        while t<=self.view_start+self.view_length:
            x=int(self.x(t))
            p.drawText(x+3,16,f'{t:.1f}s')
            t+=step
        for n,t in enumerate(self.markers):
            if n==self.drag and self.drag_time is not None: t=self.drag_time
            if self.view_start<=t<=self.view_start+self.view_length:
                p.setPen(QPen(QColor('#ffce74' if n==self.selected else '#b2925d'),2 if n==self.selected else 1))
                p.drawLine(int(self.x(t)),23,int(self.x(t)),h-30)
        for n,slot in enumerate(self.slots):
            if slot.end<self.view_start or slot.start>self.view_start+self.view_length: continue
            rect=QRectF(self.x(slot.start),h-28,max(1,self.x(slot.end)-self.x(slot.start)-1),25)
            p.fillRect(rect,QColor('#315f91' if n%2 else '#274c75'))
            p.setPen(QColor('#e2e8f2'))
            p.save(); p.setClipRect(rect); p.drawText(rect.adjusted(4,0,0,0),Qt.AlignmentFlag.AlignVCenter,str(slot.index+1) if slot.clip else '—'); p.restore()
        p.setPen(QPen(QColor('#8fd5a3'),2))
        for t in (self.range_start,self.range_end):
            p.drawLine(int(self.x(t)),20,int(self.x(t)),h)
        p.setPen(QPen(QColor('#ffffff'),2))
        p.drawLine(int(self.x(self.position)),0,int(self.x(self.position)),h)
        if not self.duration:
            p.drawText(self.rect(),Qt.AlignmentFlag.AlignCenter,'Load music to see the waveform and add beats')

    def mousePressEvent(self,event):
        self.setFocus()
        index=self.nearest(event.position().x())
        if event.button()==Qt.MouseButton.RightButton:
            if index>=0: self.remove.emit(index)
            return
        if index>=0:
            self.selected=index
            self.select.emit(index)
            self.drag=index
            self.drag_time=self.markers[index]
            self.seek.emit(self.markers[index])
        else:
            self.seek.emit(self.time_at(event.position().x()))
        self.update()

    def mouseMoveEvent(self,event):
        if self.drag is not None:
            self.drag_time=self.time_at(event.position().x())
            self.update()

    def mouseReleaseEvent(self,event):
        if self.drag is not None:
            index,t=self.drag,self.drag_time
            self.drag=self.drag_time=None
            self.move.emit(index,t)

    def mouseDoubleClickEvent(self,event):
        self.drag=self.drag_time=None
        if event.button()==Qt.MouseButton.LeftButton:
            self.add.emit(self.time_at(event.position().x()))

    def wheelEvent(self,event):
        self.zoom.emit(1 if event.angleDelta().y()>0 else -1)
        event.accept()
