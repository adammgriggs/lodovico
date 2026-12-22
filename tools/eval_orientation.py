"""Orientation scorecard: the fixture pages (and, if given, every page of an owner PDF) at 100, 85,
70 and 50 % size, upright and turned. Counts right / unsure / wrong; 'wrong' must stay 0.

Usage: python tools/eval_orientation.py [OWNER_PDF]
"""
import sys, subprocess, tempfile, glob
from pathlib import Path
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from lodovico import layout
from PIL import Image
Image.MAX_IMAGE_PIXELS=None
pages=[str(ROOT / 'tests/fixtures' / n) for n in ('onb/gabrieli_ss1597_c32.jpg','bsb/frottole1-2r.jpg','bsb/frottole1-13v.jpg','bsb/frottole1-28v.jpg','bsb/frottole1-1v.jpg')]
ims=[(p.split('/')[-1][:16], Image.open(p).convert('L')) for p in pages]
if len(sys.argv)>1:
    d=tempfile.mkdtemp(); subprocess.run(['pdftoppm','-r','150','-gray','-png',sys.argv[1],d+'/c'],check=True)
    ims+= [('pdf p'+f.split('-')[-1][:-4], Image.open(f).convert('L')) for f in sorted(glob.glob(d+'/c*.png'))]
tally={'right':0,'unsure':0,'wrong':0}; wrong=[]; rows=[]
for name,g in ims:
    for f in (1.0,0.85,0.7,0.5):
        im0=g.resize((int(g.width*f),int(g.height*f)),Image.LANCZOS) if f<1 else g
        for rot in (0,180):
            im=im0.transpose(Image.Transpose.ROTATE_180) if rot else im0
            o=layout.analyse(im).orientation; s=o.get('suggest')
            k='unsure' if s is None else ('right' if s==rot else 'wrong')
            tally[k]+=1
            if k!='right': wrong.append((k,name,f,rot,o))
            rows.append((name,f,rot,o))
print(tally)
for w in wrong: print(*w)
sys.exit(1 if tally['wrong'] else 0)
