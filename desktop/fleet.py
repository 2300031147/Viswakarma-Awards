"""Desktop-only authenticated MQTT broker and temporary USB enrollment."""
import asyncio, hashlib, hmac, json, os, secrets, threading, time
from datetime import datetime, timedelta, timezone
from ipaddress import ip_address
from pathlib import Path
from amqtt.broker import Broker
from amqtt.plugins.base import BaseAuthPlugin, BaseTopicPlugin, Action
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from flask import request,jsonify
from werkzeug.serving import make_server
from flask import Flask

registry=None
password=secrets.token_hex(32)

class Auth(BaseAuthPlugin):
    async def authenticate(self, *, session):
        user=session.username
        if not user or not session.password:return False
        if user=='station':expected=password
        else:
            key=registry.keys.get(user)
            if not key:return False
            expected=hmac.new(key.encode(),b'aerovhyn-mqtt',hashlib.sha256).hexdigest()
        return hmac.compare_digest(expected.encode(),session.password.encode())

class Topics(BaseTopicPlugin):
    async def topic_filtering(self, *, session=None,topic=None,action=None):
        if not session or not session.username:return False
        user=session.username
        if user=='station':return True
        if user not in registry.keys:return False
        base=f'apex/flight/{user}/'
        feed=f'skylink/drone/{user}/'
        if action==Action.PUBLISH:
            return topic in {base+'status',base+'receipt',base+'logs',feed+'telemetry',feed+'detections',feed+'video'}
        return topic in {base+'command',feed+'receipts'}

def certificate(folder,host):
    cert,key=folder/'station.crt',folder/'station.key'
    if key.exists():private=serialization.load_pem_private_key(key.read_bytes(),None)
    else:
        private=ec.generate_private_key(ec.SECP256R1())
        key.write_bytes(private.private_bytes(serialization.Encoding.PEM,serialization.PrivateFormat.PKCS8,serialization.NoEncryption()))
    name=x509.Name([x509.NameAttribute(x509.NameOID.COMMON_NAME,'Aerovhyn')])
    now=datetime.now(timezone.utc)
    if not cert.exists() or ip_address(host) not in x509.load_pem_x509_certificate(cert.read_bytes()).extensions.get_extension_for_class(x509.SubjectAlternativeName).value.get_values_for_type(x509.IPAddress):
        obj=(x509.CertificateBuilder().subject_name(name).issuer_name(name).public_key(private.public_key())
             .serial_number(x509.random_serial_number()).not_valid_before(now-timedelta(days=1))
             .not_valid_after(now+timedelta(days=3650)).add_extension(x509.SubjectAlternativeName([x509.IPAddress(ip_address(host))]),False)
             .add_extension(x509.BasicConstraints(ca=True,path_length=None),True).sign(private,hashes.SHA256()))
        cert.write_bytes(obj.public_bytes(serialization.Encoding.PEM))
    return cert,key

class Station:
    def __init__(self,folder,host,reg):
        global registry
        registry=reg
        self.folder,self.host=folder,host
        self.cert,key=certificate(folder,host)
        self.token_file=folder/'pair.json'
        self.token=json.loads(self.token_file.read_text()) if self.token_file.exists() else {}
        self.pin=hashlib.sha256(self.cert.read_bytes()).hexdigest()
        app=Flask('aerovhyn-pair')
        app.config['MAX_CONTENT_LENGTH']=4096
        @app.post('/register')
        def authorize():
            token=self.token
            if time.time()>=token.get('expires',0) or not hmac.compare_digest(request.headers.get('Authorization','').encode(),('Bearer '+token['value']).encode()):
                return jsonify(error='Pairing expired or revoked'),401
            data=request.get_json(silent=True)
            if request.path!='/register' or request.method!='POST' or not isinstance(data,dict):return jsonify(error='Invalid request'),400
            try:return jsonify(reg.register(data.get('device_id'),data.get('key')))
            except ValueError as e:return jsonify(error=str(e)),409
        self.server=make_server(host,15052,app,threaded=True,ssl_context=(str(self.cert),str(key)))
        self.loop=asyncio.new_event_loop()
        threading.Thread(target=self.loop.run_forever,daemon=True).start()
        asyncio.run_coroutine_threadsafe(self.start(),self.loop).result(12)
        threading.Thread(target=self.server.serve_forever,daemon=True).start()

    async def start(self):
        self.broker=Broker({'listeners':{'default':{'type':'tcp','bind':self.host+':11883','max_connections':512}},
          'plugins':{'fleet.Auth':{},'fleet.Topics':{}}})
        await self.broker.start()

    async def clients(self,disconnect=None):
        peers={}
        for session,handler in list(self.broker.sessions.values()):
            if not session.transitions.is_connected() or session.username=='station':continue
            if session.username==disconnect:
                await handler.handle_connection_closed()
            elif session.client_id=='apex-flight-'+session.username:
                peers[session.username]=session.remote_address
        return peers

    def peers(self,disconnect=None):
        return asyncio.run_coroutine_threadsafe(self.clients(disconnect),self.loop).result(3)

    def pairing(self,revoke=False):
        if revoke or time.time()>=self.token.get('expires',0):
            self.token={} if revoke else {'value':secrets.token_urlsafe(32),'expires':int(time.time())+86400}
            self.token_file.write_text(json.dumps(self.token))
        return self.token
