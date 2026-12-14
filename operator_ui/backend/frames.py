"""Single camera owner; bounded RGB mmap slots shared with control workers."""
import fcntl
import mmap
from pathlib import Path
import struct
import time

WIDTH,HEIGHT=640,480
SIZE=8+WIDTH*HEIGHT*3


class WebPreview:
    """One show_img switch shared by the HTTP, camera and collection processes."""
    def __init__(self, directory):
        self.path = Path(directory) / 'preview.enabled'

    @property
    def show_img(self):
        return self.path.is_file()

    @show_img.setter
    def show_img(self, enabled):
        if not enabled:
            self.path.unlink(missing_ok=True)
        elif not self.show_img:
            # The timestamp marks the start of this preview session.
            self.path.touch()


class FrameSlot:
 def __init__(self,path,write=False):
  path=Path(path);path.parent.mkdir(parents=True,exist_ok=True)
  self.file=path.open('w+b' if write else 'r+b')
  if write:self.file.truncate(SIZE)
  self.map=mmap.mmap(self.file.fileno(),SIZE)
 def put(self,rgb):
  payload=rgb.tobytes()
  if len(payload)!=SIZE-8:raise ValueError('Frame must be 640x480 RGB')
  fcntl.flock(self.file,fcntl.LOCK_EX)
  try:self.map[8:]=payload;self.map[:8]=struct.pack('d',time.monotonic())
  finally:fcntl.flock(self.file,fcntl.LOCK_UN)
 def invalidate(self):
  fcntl.flock(self.file,fcntl.LOCK_EX)
  try:self.map[:8]=struct.pack('d',0.0)
  finally:fcntl.flock(self.file,fcntl.LOCK_UN)
 def get(self,last=None):
  import numpy as np
  fcntl.flock(self.file,fcntl.LOCK_SH)
  try:
   stamp=struct.unpack('d',self.map[:8])[0]
   if stamp<=0 or time.monotonic()-stamp>2:raise RuntimeError('相机画面已过期')
   frame=np.frombuffer(self.map[8:],dtype=np.uint8).reshape(HEIGHT,WIDTH,3).copy() if stamp!=last else None
  finally:fcntl.flock(self.file,fcntl.LOCK_UN)
  return stamp,frame
 def close(self):self.map.close();self.file.close()

class SharedCamera:
 directory=None
 def __init__(self,device_id=None,flip=False):
  self.slot=FrameSlot(Path(self.directory)/(str(device_id)+'.rgb'));self.flip=flip;self.last=0;self.closed=False;self._pipeline=self
 def read(self,img_size=None):
  import numpy as np
  import cv2
  deadline=time.monotonic()+2
  while not self.closed:
   stamp,rgb=self.slot.get(self.last)
   if stamp!=self.last:break
   if time.monotonic()>deadline:raise RuntimeError('相机无新画面')
   time.sleep(.005)
  if self.closed:raise RuntimeError('相机已关闭')
  self.last=stamp
  if self.flip:rgb=cv2.rotate(rgb,cv2.ROTATE_180)
  if img_size:rgb=cv2.resize(rgb,img_size)
  return rgb,np.zeros((*rgb.shape[:2],1),dtype=np.uint16)
 def stop(self):
  # Consumer threads may still be exiting. mmap is released at process exit.
  self.closed=True
