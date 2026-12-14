from pathlib import Path
import json
import pickle
import sys
import uuid
import numpy as np
import cv2
root=Path(sys.argv[1]);root.mkdir(parents=True,exist_ok=True)
for episode in range(2):
 p=root/'raw/collect_data'/('ui_test_'+uuid.uuid4().hex)
 (p/'observation').mkdir(parents=True)
 for view in ['topImg','leftImg','rightImg']:(p/view).mkdir()
 for index in range(3):
  state=np.linspace(-1,1,14,dtype=np.float32)+index*.01;state[[6,13]]=[.3,.8]
  with (p/'observation'/f'{index}.pkl').open('wb') as f:pickle.dump({'joint_positions':state,'control':state},f)
  for view in ['topImg','leftImg','rightImg']:cv2.imwrite(str(p/view/f'{index}.jpg'),np.full((480,640,3),50+index*20,dtype=np.uint8))
 (p/'episode.json').write_text(json.dumps({'task':'集成验证轨迹','fps':25},ensure_ascii=False))
settings={'collection_root':str(root/'raw/collect_data'),'dataset_root':str(root/'converted'),'hardware_python':'/home/dobot/miniconda3/envs/dobot_xtrainer/bin/python','training_python':'/home/dobot/miniconda3/envs/lerobot/bin/python'}
(root/'settings.json').write_text(json.dumps(settings))
print(root)
