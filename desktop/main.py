from flask import request, jsonify, abort
from werkzeug.serving import make_server, WSGIRequestHandler
from werkzeug.wrappers import Request,Response
import ipaddress,json,os,secrets,shutil,subprocess,sys,threading,time,traceback
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
sys.path[:0]=[str(ROOT/'desktop'),str(ROOT/'backend'),str(ROOT)]
from types import SimpleNamespace
if sys.stdout is None:sys.stdout=open(os.devnull,'w')
if sys.stderr is None:sys.stderr=open(os.devnull,'w')
from server import create_app
from transports import MQTTBridge
import fleet

def address():
    cli=shutil.which('tailscale') or r'C:\Program Files\Tailscale\tailscale.exe'
    ip=subprocess.check_output([cli,'ip','-4'],text=True,timeout=5,creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0)).strip()
    if ipaddress.ip_address(ip) not in ipaddress.ip_network('100.64.0.0/10'):raise ValueError('Tailscale IPv4 unavailable')
    return ip

def export(folder,station):
    token=station.pairing()
    dest=folder/'Aerovhyn'
    stage=folder/('.aerovhyn-'+secrets.token_hex(6))
    if dest.exists() or dest.is_symlink():raise ValueError('Move the existing Aerovhyn folder off the drive first to preserve its files.')
    try:
        shutil.copytree(ROOT/'desktop/payload',stage)
        for name in ['edge','shared']:
            shutil.copytree(ROOT/name,stage/name,ignore=shutil.ignore_patterns('__pycache__','*.pyc','.runtime','*.env','*.json','*.key'))
        shutil.copyfile(station.cert,stage/'station.crt')
        data=dict(url=f'https://{station.host}:15052/register',host=station.host,token=token['value'],expires=token['expires'],pin=station.pin)
        (stage/'aerovhyn-kit.json').write_text(json.dumps(data))
        stage.rename(dest)
    finally:
        if stage.exists():shutil.rmtree(stage)
    return str(dest)

def main(folder,host=None,headless=False):
    os.umask(0o077)
    folder.mkdir(parents=True,exist_ok=True)
    os.chdir(folder)
    keys=folder/'keys.json'
    if not keys.exists():keys.write_text('{}')
    os.environ['APEX_PORT']='15050'
    os.environ.update(APEX_FLIGHT_CONTROL='1',APEX_FLEET_ENROLLMENT='0',APEX_FLIGHT_KEYS=str(keys),MQTT_ENABLED='0',MQTT_USERNAME='station',MQTT_PASSWORD=fleet.password,MQTT_PORT='11883')
    app,sio,c=create_app(str(folder/'monitor.db'),mode='monitor')
    runtime=SimpleNamespace(control=c, app=app, station=None, error='Waiting for Tailscale')
    from devices import attach
    runtime.devices=attach(runtime,folder)
    def connect():
        while runtime.station is None:
            try:
                ip=host or address()
                os.environ['MQTT_BROKER']=ip
                station=fleet.Station(folder,ip,c.hardware.registry)
                c.hardware.start()
                runtime.bridge=MQTTBridge(c,app.extensions['desktop_ingest'])
                runtime.bridge.start()
                runtime.station=station
            except Exception as e:
                runtime.error=str(e)
                time.sleep(5)
    def updates():
        while True:
            c.hardware.reconcile()
            if not headless and sio.server.manager.rooms.get("/"):sio.emit("state",c.snapshot())
            time.sleep(1)
    for fn in [connect,updates]:threading.Thread(target=fn,daemon=True).start()
    if headless:return runtime
    credentials=json.loads(sys.stdin.readline())
    server=serve(runtime,credentials['ticket'],credentials['writer'])
    def parent():
        sys.stdin.read()
        server.shutdown()
    threading.Thread(target=parent,daemon=True).start()
    print("AEROVHYN_READY",flush=True)
    server.serve_forever()

def serve(runtime,ticket,writer):
    app=runtime.app
    origin='http://127.0.0.1:15050'
    @app.get('/api/desktop')
    def status():
        st=runtime.station
        if st is None:return jsonify(error=runtime.error)
        return jsonify(host=st.host,fingerprint=st.pin[:16],expires=st.token.get('expires'))
    @app.post('/api/desktop/revoke')
    def revoke():
        if not runtime.station:return jsonify(error=runtime.error),503
        runtime.station.pairing(True)
        return jsonify(message='Pairing revoked. Already paired nodes keep their credentials.')
    @app.post('/api/desktop/usb')
    def usb():
        if not secrets.compare_digest(request.headers.get('X-USB-Writer','').encode(),writer.encode()):abort(403)
        if not runtime.station:return jsonify(error=runtime.error),503
        try:
            folder=Path(request.json['folder'])
            if not folder.is_absolute() or not folder.is_dir():raise ValueError('Select a mounted drive')
            return jsonify(message='Installer written to '+export(folder,runtime.station))
        except (OSError,ValueError,KeyError,TypeError) as e:return jsonify(error=str(e)),400
    @app.before_request
    def local():
        if request.path=='/api/docker/logs':abort(404)
    def gated(env,start):
        r=Request(env)
        if (r.host!='127.0.0.1:15050' or
            not secrets.compare_digest(r.cookies.get('aerovhyn','').encode(),ticket.encode()) or
            r.headers.get('Origin',origin if r.method=='GET' else '')!=origin):
            return Response(status=403)(env,start)
        return app(env,start)
    class Quiet(WSGIRequestHandler):
        def log_request(self,*args,**kwargs):pass
    return make_server('127.0.0.1',15050,gated,threaded=True,request_handler=Quiet)

if __name__=='__main__':
    folder=Path(os.getenv('LOCALAPPDATA') or os.getenv('XDG_DATA_HOME') or Path.home()/'.local/share')/'Aerovhyn'
    try:main(folder)
    except Exception as error:
        folder.mkdir(parents=True,exist_ok=True)
        (folder/'startup-error.log').write_text(traceback.format_exc())
        raise
