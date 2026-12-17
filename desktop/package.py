"""Build the Electron host and the private Python companion for each platform."""
import os,shutil,subprocess,sys,zipfile,hashlib
from pathlib import Path
root=Path(__file__).resolve().parents[1]
os.chdir(root)
stage=Path(os.getenv('AERO_STAGE','/tmp'))
out=root/'releases'
out.mkdir(exist_ok=True)
ui=stage/'aero-ui'
shutil.copytree('frontend',ui,dirs_exist_ok=True,ignore=shutil.ignore_patterns('node_modules','dist'))
subprocess.run(['npm','run','build'],cwd=ui,check=True,env=dict(os.environ,VITE_DESKTOP='1'))
hashes={'linux':'12d485d751fd7b301898d7186704f8826e639d9d246be12edc7f3bb0090e768d',
        'win32':'911cf1d9f6f0af55971f53a3e316b5c22706eaba6c54095f976446932c3cfd82'}
for platform,digest in hashes.items():
 archive=stage/f'electron-v45.7.0-{platform}-x64.zip'
 with archive.open('rb') as stream:
  if hashlib.file_digest(stream,'sha256').hexdigest()!=digest:raise ValueError(f'Wrong Electron archive: {archive}')
 bundle=stage/('aero-'+platform)
 if bundle.exists():shutil.rmtree(bundle)
 bundle.mkdir()
 subprocess.run(['unzip','-q',archive,'-d',bundle],check=True)
 (bundle/'resources/default_app.asar').unlink(missing_ok=True)
 shutil.copytree('desktop/electron',bundle/'resources/app')
 dest=bundle/'resources/station'
 for name in ['backend','shared','edge','desktop']:
  shutil.copytree(name,dest/name,ignore=shutil.ignore_patterns('__pycache__','*.pyc','*.log','.runtime','*.db','*.key','*.pem','.env','*.json','verify*.py','package.py','setup.nsi','electron'))
 shutil.copytree(ui/'dist',dest/'frontend/dist')
 for f in Path('qa').glob('sitl-*.json'):
  if f.name in ['sitl-results.json','sitl-track-1.json','sitl-track-2.json','sitl-track-3.json']:
   (dest/'qa').mkdir(exist_ok=True)
   shutil.copy(f,dest/'qa')
 for f in Path('qa/navigation').glob('*-results.json'):
  if f.name in ['scenario-results.json','sitl-results.json']:
   (dest/'qa/navigation').mkdir(parents=True,exist_ok=True)
   shutil.copy(f,dest/'qa/navigation')
 skip=shutil.ignore_patterns('__pycache__','*.pyc','tests','test','*.a','PyInstaller','_pyinstaller*','pip','setuptools','idlelib','tkinter','turtledemo','ensurepip','_virtualenv*','PySide6*','shiboken*','webviewpy*')
 if platform=='linux':
  base=Path(sys.base_prefix)
  shutil.copytree(base/'lib',dest/'lib',ignore=skip,symlinks=True)
  (dest/'bin').mkdir()
  shutil.copy(base/'bin/python3.12',dest/'bin/python3.12')
  shutil.copytree(Path(sys.prefix)/'lib/python3.12/site-packages',dest/'lib/python3.12/site-packages',dirs_exist_ok=True,ignore=skip)
  (bundle/'AppRun').write_text('''#!/bin/sh
here=$(dirname "$(readlink -f "$0")")
exec "$here/electron" "$@"
''')
  (bundle/'AppRun').chmod(0o755)
  shutil.copy('desktop/logo.png',bundle/'aerovhyn.png')
  (bundle/'aerovhyn.desktop').write_text('[Desktop Entry]\nType=Application\nName=Aerovhyn\nExec=AppRun\nIcon=aerovhyn\nCategories=Utility;\n')
  subprocess.run([stage/'aero-tool','--appimage-extract-and-run','--no-appstream','--runtime-file',stage/'aero-runtime',bundle,out/'Aerovhyn-x86_64.AppImage'],check=True,env=dict(os.environ,ARCH='x86_64'))
 else:
  with zipfile.ZipFile(stage/'aero-win.zip') as z:z.extractall(dest)
  shutil.copytree(stage/'aero-wlibs',dest/'packages',ignore=skip)
  (dest/'python312._pth').write_text('python312.zip\n.\npackages\n')
  (bundle/'electron.exe').rename(bundle/'Aerovhyn.exe')
  subprocess.run([stage/'aero-nsis/usr/bin/makensis','-DSOURCE='+str(bundle),'-DOUTPUT='+str(out/'Aerovhyn-Setup-x64.exe'),'desktop/setup.nsi'],env=dict(os.environ,NSISDIR=str(stage/'aero-nsis/usr/share/nsis')),check=True)
