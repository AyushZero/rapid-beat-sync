"""Offline onset suggestions: spectral flux and local adaptive peak picking.

These are editable suggestions, not a promise of perceptually correct beats.
"""
import re
import subprocess
import tempfile
from pathlib import Path
import numpy as np
from .media import binary,run,CREATE_FLAGS,probe
from .export import Cancelled

RATE=11025
HOP=256

def analyze_audio(path,cancel=None):
    with tempfile.TemporaryDirectory(prefix='rapid-audio-') as work:
        pcm=Path(work)/'audio.f32'
        with tempfile.TemporaryFile() as log:
            process=subprocess.Popen([binary('ffmpeg'),'-v','error','-nostdin','-i',str(path),'-vn',
                '-t','3600','-ac','1','-ar',str(RATE),'-f','f32le',str(pcm)],stdout=subprocess.DEVNULL,stderr=log,creationflags=CREATE_FLAGS)
            while process.poll() is None:
                if cancel is not None and cancel.wait(.05):
                    process.kill(); process.wait(); raise Cancelled()
                if cancel is None:
                    try: process.wait(timeout=.05)
                    except subprocess.TimeoutExpired: pass
            if process.returncode:
                log.seek(0)
                raise RuntimeError(log.read().decode(errors='replace')[-1500:])
        if not pcm.exists() or pcm.stat().st_size<4: raise ValueError('No audio samples decoded')
        samples=np.memmap(pcm,dtype='<f4',mode='r')
        try:
            duration=len(samples)/RATE
            wave_hop=max(1,round(RATE/100))
            usable=len(samples)//wave_hop*wave_hop
            wave=np.max(np.abs(np.asarray(samples[:usable]).reshape(-1,wave_hop)),axis=1).astype(np.float32)
            size=1024
            n=max(0,(len(samples)-size)//HOP+1)
            flux=np.zeros(n,dtype=np.float32)
            window=np.hanning(size)
            previous=np.zeros(size//2+1)
            for start in range(0,n,256):
                if cancel is not None and cancel.is_set(): raise Cancelled()
                count=min(256,n-start)
                indices=(np.arange(start,start+count)[:,None]*HOP+np.arange(size)[None,:])
                spectrum=np.abs(np.fft.rfft(samples[indices]*window,axis=1))
                spectrum=np.log1p(spectrum)
                difference=np.diff(np.vstack((previous,spectrum)),axis=0)
                flux[start:start+count]=np.maximum(difference,0).sum(axis=1)
                previous=spectrum[-1]
            return {'duration':duration,'wave':wave,'wave_hop':wave_hop/RATE,'flux':flux,
                    'step':HOP/RATE,'offset':size/2/RATE,'limited':duration>=3599.9}
        finally:
            del samples

def detect_beats(analysis,sensitivity=1.0,min_gap=.22):
    flux=np.asarray(analysis['flux'],dtype=float)
    if len(flux)<3 or flux.max()<=1e-8: return []
    size=min(len(flux),max(3,round(.6/analysis['step'])))
    baseline=np.convolve(flux,np.ones(size)/size,mode='same')
    threshold=baseline*(1.1/max(.2,sensitivity))+flux.max()*.025
    candidates=np.flatnonzero((flux[1:-1]>=flux[:-2])&(flux[1:-1]>flux[2:])&(flux[1:-1]>threshold[1:-1]))+1
    chosen=[]
    blocked=np.zeros(len(flux),dtype=bool)
    gap=max(1,round(min_gap/analysis['step']))
    # Select stronger nearby onsets before restoring chronological order.
    for index in sorted(candidates,key=lambda i:flux[i],reverse=True):
        if not blocked[index]:
            chosen.append(int(index))
            blocked[max(0,index-gap+1):min(len(flux),index+gap)]=True
    return [round(index*analysis['step']+analysis['offset'],6) for index in sorted(chosen)
            if index*analysis['step']+analysis['offset']<analysis['duration']]

def suggested_bpm(markers):
    if len(markers)<3: return None
    gaps=np.diff(markers)
    gaps=gaps[(gaps>.25)&(gaps<1.5)]
    return round(60/float(np.median(gaps)),1) if len(gaps) else None

def scene_cuts(item,cancel=None,threshold=.25):
    """Find hard cut candidates inside the chosen source trim, in source seconds."""
    with tempfile.TemporaryFile() as log:
        process=subprocess.Popen([binary('ffmpeg'),'-hide_banner','-nostdin','-i',item.path,'-an',
            '-vf',f"scale=320:-2,select='gt(scene,{threshold})',showinfo",'-fps_mode','vfr','-f','null','-'],
            stdout=subprocess.DEVNULL,stderr=log,creationflags=CREATE_FLAGS)
        while process.poll() is None:
            if cancel is not None and cancel.wait(.05):
                process.kill(); process.wait(); raise Cancelled()
            if cancel is None:
                try: process.wait(timeout=.05)
                except subprocess.TimeoutExpired: pass
        log.seek(0)
        output=log.read().decode(errors='replace')
        if process.returncode: raise RuntimeError(output[-1500:])
    end=item.trim_end if item.trim_end is not None else item.duration
    cuts=sorted({float(t) for t in re.findall(r'pts_time:([0-9.]+)',output)})
    return [t for t in cuts if item.trim_start+.05<t<end-.05]
