'use strict'
const {app, BrowserWindow, dialog, ipcMain, session, Menu} = require('electron')
const {spawn} = require('node:child_process')
const path = require('node:path')
const {createInterface} = require('node:readline')
const {randomBytes} = require('node:crypto')
const origin = 'http://127.0.0.1:15050'
const base = path.join(process.resourcesPath,'station')
const ticket = randomBytes(32).toString('hex')
const writer = randomBytes(32).toString('hex')
let win, backend, quitting=false

function fail(reason) {
  if (quitting) return
  quitting=true
  dialog.showErrorBox('Aerovhyn',String(reason))
  app.quit()
}

function start() {
  const python = path.join(base,process.platform==='win32'?'python.exe':'bin/python3.12')
  const env={...process.env,OPENBLAS_NUM_THREADS:'1',OMP_NUM_THREADS:'1'}
  delete env.PYTHONPATH
  delete env.PYTHONHOME
  backend=spawn(python,['-IBu',path.join(base,'desktop/main.py')],{
    cwd:base,env,windowsHide:true,stdio:['pipe','pipe','pipe']
  })
  const timeout=setTimeout(()=>fail('Station startup timed out. Check startup-error.log.'),30000)
  backend.once('error',fail)
  backend.stdin.on('error',fail)
  backend.once('exit',()=>fail('The local station stopped. Check startup-error.log and ensure port 15050 is available.'))
  backend.stderr.on('data',data=>process.stderr?.write(data))
  createInterface({input:backend.stdout}).on('line',line=>{
    if(line==='AEROVHYN_READY' && !win){
      clearTimeout(timeout)
      openWindow().catch(fail)
    }
  })
  backend.stdin.write(JSON.stringify({ticket,writer})+'\n')
}

async function openWindow() {
  const ses=session.fromPartition('aerovhyn')
  ses.setPermissionRequestHandler((_wc,_p,cb)=>cb(false))
  ses.setPermissionCheckHandler(()=>false)
  await ses.cookies.set({url:origin,name:'aerovhyn',value:ticket,httpOnly:true,sameSite:'strict',path:'/'})
  win=new BrowserWindow({width:1360,height:860,minWidth:900,minHeight:600,
    backgroundColor:'#151515',show:false,title:'Aerovhyn',icon:path.join(base,'desktop/logo.png'),
    webPreferences:{session:ses,preload:path.join(__dirname,'preload.cjs'),sandbox:true,
      contextIsolation:true,nodeIntegration:false,webviewTag:false,devTools:false,backgroundThrottling:true}})
  win.webContents.setWindowOpenHandler(()=>({action:'deny'}))
  win.webContents.on('will-navigate',(e,url)=>{if(new URL(url).origin!==origin)e.preventDefault()})
  win.webContents.on('will-attach-webview',e=>e.preventDefault())
  win.webContents.on('render-process-gone',()=>fail('The interface stopped. Check the aircraft and restart the station.'))
  win.once('ready-to-show',()=>win.show())
  win.on('closed',()=>app.quit())
  await win.loadURL(origin+'/#home')
}

ipcMain.handle('aerovhyn:usb',async event=>{
  if(event.senderFrame!==win.webContents.mainFrame || new URL(event.senderFrame.url).origin!==origin)
    throw Error('Unknown window')
  const pick=await dialog.showOpenDialog(win,{title:'Choose mounted USB drive',properties:['openDirectory']})
  if(pick.canceled)return {message:'No folder selected'}
  const res=await fetch(origin+'/api/desktop/usb',{method:'POST',redirect:'error',
    headers:{Origin:origin,'Content-Type':'application/json',Cookie:'aerovhyn='+ticket,'X-USB-Writer':writer},
    body:JSON.stringify({folder:pick.filePaths[0]})})
  const data=await res.json()
  if(!res.ok)throw Error(data.error||'USB export failed')
  return data
})

if(!app.requestSingleInstanceLock())app.quit()
else {
  app.on('second-instance',()=>{if(win){win.restore();win.focus()}})
  app.on('before-quit',()=>{quitting=true;backend?.stdin.end()})
  app.on('will-quit',()=>{if(backend && backend.exitCode===null)backend.kill()})
  app.whenReady().then(()=>{Menu.setApplicationMenu(null);start()}).catch(fail)
}
