const { contextBridge, ipcRenderer } = require('electron')
contextBridge.exposeInMainWorld('aerovhyn', {
  createUSB: () => ipcRenderer.invoke('aerovhyn:usb')
})
